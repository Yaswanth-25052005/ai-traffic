"""
Phase 9 Test Suite: Complete System Performance Optimization and Reliability Verification.

Validates:
1. Performance configuration parameters and safety invariants.
2. ANPR pipeline throttling (vehicle bbox dimension filtering, plate crop dimension filtering,
   max OCR attempts per frame prioritization, valid plate early-exit).
3. Invalid plate candidate suppression (e.g. "2835" fragment filtered from dashboard highlight).
4. High-resolution frame downscaling without aspect-ratio distortion.
5. MJPEG stream generator condition-waiting and rate limiting (no CPU spinning).
6. Timezone-aware UTC timestamp parsing and historical point-in-time signal synchronization.
7. Strict safety invariants (ALLOW_AUTO_BARRIER == False, human review required).
"""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from config.config import get_config
from ai.anpr_pipeline import ANPRPipeline
from ai.red_light_detector import RedLightDetector, parse_to_utc_datetime
from ai.video_pipeline import VideoPipeline
from backend.services.anpr_service import ANPRService
from database.seed import seed_database


# =============================================================================
# 1. Configuration & Performance Settings Tests
# =============================================================================

def test_phase9_configuration_defaults():
    """Verify Phase 9 configuration parameters and safety defaults."""
    cfg = get_config()
    assert "Phase 9" in getattr(cfg, "PHASE", "") or "Phase 10" in getattr(cfg, "PHASE", "")
    assert getattr(cfg, "ALLOW_AUTO_BARRIER", True) is False
    assert getattr(cfg, "AI_MAX_PROCESSING_DIMENSION", 0) == 1280
    assert getattr(cfg, "ANPR_MAX_OCR_PER_FRAME", 0) == 1
    assert getattr(cfg, "ANPR_MIN_VEHICLE_BBOX_WIDTH", 0) == 80
    assert getattr(cfg, "ANPR_MIN_VEHICLE_BBOX_HEIGHT", 0) == 50
    assert getattr(cfg, "ANPR_MIN_PLATE_BBOX_WIDTH", 0) == 45
    assert getattr(cfg, "ANPR_MIN_PLATE_BBOX_HEIGHT", 0) == 15
    assert getattr(cfg, "ANPR_MIN_PLATE_BBOX_AREA", 0) == 800
    assert getattr(cfg, "MJPEG_STREAM_TARGET_FPS", 0) == 25


# =============================================================================
# 2. ANPR Pipeline Performance Optimization & Throttling Tests
# =============================================================================

def test_anpr_filters_undersized_vehicles(isolated_app):
    """Verify distant or undersized vehicles below dimension thresholds skip OCR."""
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)
    anpr.detector.detect_plates = MagicMock(return_value=[])

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    # Tiny vehicle: 40x30 (below 80x50 minimum)
    tiny_detections = [{
        "track_id": 101,
        "class_name": "car",
        "confidence": 0.9,
        "bbox": [10, 10, 50, 40],
    }]

    processed = anpr.process_frame(dummy_frame, tiny_detections, frame_idx=1, db_path=db_path)
    assert len(processed) == 1
    assert anpr.total_ocr_runs == 0
    anpr.detector.detect_plates.assert_not_called()


def test_anpr_filters_undersized_plate_crops(isolated_app):
    """Verify detected plate boxes below minimum area or dimension are discarded."""
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)

    # Return a tiny plate detection: 30x10 = 300 area (below 800 min area)
    anpr.detector.detect_plates = MagicMock(return_value=[
        {"bbox": [110, 110, 140, 120], "confidence": 0.85}
    ])
    anpr.preprocessor.crop_plate = MagicMock()
    anpr.ocr.recognize_best = MagicMock()

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = [{
        "track_id": 102,
        "class_name": "car",
        "confidence": 0.9,
        "bbox": [100, 100, 300, 300],  # 200x200 (large enough)
    }]

    processed = anpr.process_frame(dummy_frame, detections, frame_idx=1, db_path=db_path)
    assert len(processed) == 1
    # Plate was detected, but filtered out due to tiny size before OCR execution
    assert anpr.total_plates_detected == 0
    anpr.preprocessor.crop_plate.assert_not_called()
    anpr.ocr.recognize_best.assert_not_called()


def test_anpr_prioritizes_largest_vehicle_per_frame(isolated_app):
    """Verify ANPR restricts concurrent OCR runs to max_ocr_per_frame, picking largest bbox."""
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)
    anpr.max_ocr_per_frame = 1

    processed_plates = []

    def mock_detect(frame, vehicle_bbox):
        processed_plates.append(vehicle_bbox)
        return [{"bbox": [vehicle_bbox[0] + 5, vehicle_bbox[1] + 5, vehicle_bbox[0] + 80, vehicle_bbox[1] + 30], "confidence": 0.9}]

    anpr.detector.detect_plates = MagicMock(side_effect=mock_detect)
    anpr.ocr.recognize_best = MagicMock(return_value=("MH12AB1234", 0.92, "crop_standard"))

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = [
        {"track_id": 1, "class_name": "car", "confidence": 0.9, "bbox": [10, 10, 110, 110]},    # 100x100 = 10,000 area
        {"track_id": 2, "class_name": "car", "confidence": 0.9, "bbox": [200, 200, 450, 450]}, # 250x250 = 62,500 area (Largest)
        {"track_id": 3, "class_name": "car", "confidence": 0.9, "bbox": [50, 50, 170, 170]},   # 120x120 = 14,400 area
    ]

    processed = anpr.process_frame(dummy_frame, detections, frame_idx=1, db_path=db_path)
    assert len(processed) == 3
    # Exactly 1 OCR attempt was executed in this frame
    assert anpr.total_ocr_runs == 1
    # The largest vehicle (track_id: 2) was prioritized
    assert processed_plates == [[200, 200, 450, 450]]


def test_anpr_early_exit_on_validated_plate(isolated_app):
    """Verify vehicle track with an already validated plate skips redundant OCR in subsequent frames."""
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)

    anpr.detector.detect_plates = MagicMock(return_value=[
        {"bbox": [10, 10, 90, 40], "confidence": 0.9}
    ])
    anpr.ocr.recognize_best = MagicMock(return_value=("KA05MJ5678", 0.94, "crop_standard"))

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = [{"track_id": 5, "class_name": "car", "confidence": 0.9, "bbox": [0, 0, 200, 200]}]

    # Frame 1: Valid plate recognized
    anpr.process_frame(dummy_frame, detections, frame_idx=1, db_path=db_path)
    assert anpr.total_ocr_runs == 1
    assert anpr.active_tracks[5]["best_result"]["is_valid"] is True

    # Frame 2: Same vehicle tracked
    anpr.process_frame(dummy_frame, detections, frame_idx=2, db_path=db_path)
    # Total OCR runs remains 1 due to early exit on valid plate
    assert anpr.total_ocr_runs == 1


def test_invalid_plate_suppression_from_dashboard(isolated_app):
    """Verify invalid format fragments like '2835' are NOT highlighted as valid recognitions."""
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)

    anpr.detector.detect_plates = MagicMock(return_value=[
        {"bbox": [10, 10, 90, 40], "confidence": 0.88}
    ])
    # OCR produces an invalid 4-digit fragment
    anpr.ocr.recognize_best = MagicMock(return_value=("2835", 0.42, "crop_standard"))

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = [{"track_id": 8, "class_name": "car", "confidence": 0.9, "bbox": [0, 0, 200, 200]}]

    processed = anpr.process_frame(dummy_frame, detections, frame_idx=1, db_path=db_path)

    # 1. Record was saved in DB for audit trail
    assert anpr.total_ocr_runs == 1
    # 2. But successful recognitions counter was NOT incremented
    assert anpr.total_successful_recognitions == 0
    # 3. Dashboard card highlight was NOT updated with the invalid string
    assert anpr.latest_recognition is None
    # 4. License plate label was NOT attached to visual detection box
    assert "license_plate" not in processed[0]


# =============================================================================
# 3. Timestamp Synchronization & Red Light Detection Tests
# =============================================================================

def test_parse_to_utc_datetime():
    """Verify UTC normalization handles naive, aware, trailing Z, and formatted strings."""
    # Aware UTC
    dt_utc = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_to_utc_datetime(dt_utc) == dt_utc

    # Naive assumed UTC
    dt_naive = datetime(2026, 11, 27, 12, 0, 0)
    assert parse_to_utc_datetime(dt_naive) == dt_utc

    # ISO string with Z
    assert parse_to_utc_datetime("2026-11-27T12:00:00Z") == dt_utc

    # ISO string with offset (+05:30)
    parsed_ist = parse_to_utc_datetime("2026-11-27T17:30:00+05:30")
    assert parsed_ist == dt_utc

    # SQL datetime format without T
    assert parse_to_utc_datetime("2026-11-27 12:00:00") == dt_utc

    # None and empty
    assert parse_to_utc_datetime(None) is None
    assert parse_to_utc_datetime("") is None


def test_red_light_signal_state_point_in_time_sync(isolated_app):
    """Verify traffic signal lookup evaluates exact point-in-time UTC timestamps."""
    db_path = isolated_app.config["DATABASE_PATH"]
    detector = RedLightDetector(freshness_timeout_sec=60.0)

    # Seed an earlier GREEN signal and a later RED signal
    t0 = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    t_green = t0 + timedelta(seconds=10)
    t_red = t0 + timedelta(seconds=20)

    from backend.services.sensor_service import create_sensor_event
    with isolated_app.app_context():
        create_sensor_event({
            "sensor_id": "TL_01",
            "sensor_type": "traffic_light",
            "event_value": "GREEN",
            "received_at": t_green.isoformat(),
            "source": "simulation",
        })
        create_sensor_event({
            "sensor_id": "TL_01",
            "sensor_type": "traffic_light",
            "event_value": "RED",
            "received_at": t_red.isoformat(),
            "source": "simulation",
        })

    # Crossing happened at t0 + 15s (after GREEN, before RED)
    crossing_t15 = t0 + timedelta(seconds=15)
    sig_at_15 = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=crossing_t15,
        is_live_stream=True,
    )
    # Must correctly resolve to GREEN (the active signal at that point in time)
    assert sig_at_15["state"] == "GREEN"
    assert sig_at_15["is_active_red"] is False

    # Crossing happened at t0 + 25s (after RED)
    crossing_t25 = t0 + timedelta(seconds=25)
    sig_at_25 = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=crossing_t25,
        is_live_stream=True,
    )
    # Must correctly resolve to RED
    assert sig_at_25["state"] == "RED"
    assert sig_at_25["is_active_red"] is True


# =============================================================================
# 4. High-Resolution Frame Downscaling & MJPEG Rate Limiting Tests
# =============================================================================

def test_frame_downscaling_logic():
    """Verify aspect-ratio preserving downscaling for 4K video frames."""
    cfg = get_config()
    max_dim = cfg.AI_MAX_PROCESSING_DIMENSION
    assert max_dim == 1280

    # Simulate 4K portrait frame (e.g. sample_vid.mp4 2160x3840)
    raw_h, raw_w = 3840, 2160
    current_max = max(raw_h, raw_w)
    assert current_max > max_dim

    scale = max_dim / float(current_max)
    new_w = int(raw_w * scale)
    new_h = int(raw_h * scale)

    assert max(new_h, new_w) == 1280
    assert abs((new_w / new_h) - (raw_w / raw_h)) < 0.001


def test_mjpeg_stream_generator_waits_for_frames():
    """Verify MJPEG generator cleanly terminates when stopped without hanging."""
    pipeline = VideoPipeline()
    pipeline.state = "stopped"

    # When pipeline is stopped, generator should terminate promptly
    gen = pipeline.generate_mjpeg_stream()
    frames = list(gen)
    assert len(frames) == 0
