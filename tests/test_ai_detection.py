"""
Unit and integration tests for Phase 4: AI Vehicle Detection and Tracking.

Covers:
- VehicleDetector class filtering and prediction parsing.
- VehicleCounter line crossing geometry and duplicate suppression.
- FrameAnnotator visual rendering and HUD statistics.
- VideoSource file validation and capture handling.
- VideoPipeline thread-safe state lifecycle.
- AI REST API endpoints (/api/ai/status, /api/ai/stats, /api/ai/start, /api/ai/stop, /api/ai/video_feed).
"""

from pathlib import Path
from unittest.mock import MagicMock, patch
import numpy as np
import pytest
import torch
import cv2

from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.annotator import FrameAnnotator
from ai.video_source import VideoSource
from ai.video_pipeline import VideoPipeline


# ==============================================================================
# 1. VehicleDetector Tests
# ==============================================================================

def test_vehicle_detector_init():
    """Verify VehicleDetector initializes with correct COCO vehicle class mappings."""
    detector = VehicleDetector(conf_threshold=0.4, imgsz=640)
    assert detector.conf_threshold == 0.4
    assert detector.imgsz == 640
    # COCO classes: 2: Car, 3: Motorcycle, 5: Bus, 7: Truck
    assert set(detector.TARGET_CLASSES.keys()) == {2, 3, 5, 7}
    assert detector.TARGET_CLASSES[2] == "car"
    assert detector.TARGET_CLASSES[3] == "motorcycle"
    assert detector.TARGET_CLASSES[5] == "bus"
    assert detector.TARGET_CLASSES[7] == "truck"


def test_vehicle_detector_missing_model():
    """Verify that attempting to load a non-existent model raises FileNotFoundError."""
    detector = VehicleDetector(model_path="models/non_existent_model.pt")
    with pytest.raises(FileNotFoundError):
        detector.load_model()


def _make_box(cls_id: int, conf: float, xyxy: list[float], track_id: int | None = None):
    """Helper to create torch-compatible box mocks for detection assertions."""
    box = MagicMock()
    box.cls = torch.tensor([float(cls_id)])
    box.conf = torch.tensor([float(conf)])
    box.xyxy = torch.tensor([xyxy])
    box.id = torch.tensor([float(track_id)]) if track_id is not None else None
    return box


def test_vehicle_detector_class_filtering():
    """Verify that only vehicle classes (2, 3, 5, 7) are retained and non-vehicles are filtered out."""
    detector = VehicleDetector(model_path="dummy.pt")
    detector.is_loaded = True

    mock_model = MagicMock()
    mock_result = MagicMock()
    mock_result.boxes = [
        _make_box(cls_id=0, conf=0.90, xyxy=[10.0, 10.0, 50.0, 100.0], track_id=1),   # Person (COCO 0)
        _make_box(cls_id=1, conf=0.85, xyxy=[20.0, 20.0, 60.0, 80.0], track_id=2),    # Bicycle (COCO 1)
        _make_box(cls_id=2, conf=0.92, xyxy=[100.0, 150.0, 220.0, 260.0], track_id=10), # Car (COCO 2)
        _make_box(cls_id=3, conf=0.78, xyxy=[300.0, 200.0, 360.0, 280.0], track_id=11), # Motorcycle (COCO 3)
        _make_box(cls_id=5, conf=0.88, xyxy=[50.0, 50.0, 250.0, 350.0], track_id=12),   # Bus (COCO 5)
        _make_box(cls_id=7, conf=0.84, xyxy=[400.0, 100.0, 550.0, 300.0], track_id=13), # Truck (COCO 7)
    ]
    mock_model.track.return_value = [mock_result]
    detector.model = mock_model

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = detector.detect_and_track(dummy_frame)

    # Exactly 4 vehicles should be detected (Car, Motorcycle, Bus, Truck)
    assert len(detections) == 4
    detected_classes = [d["class_name"] for d in detections]
    assert detected_classes == ["car", "motorcycle", "bus", "truck"]
    assert all(d["track_id"] in (10, 11, 12, 13) for d in detections)
    # Check center coordinate computation
    car_det = detections[0]
    assert car_det["centroid"] == (160, 205)  # (100+220)/2, (150+260)/2


# ==============================================================================
# 2. VehicleCounter Tests
# ==============================================================================

def test_vehicle_counter_intersection_math():
    """Verify 2D line segment intersection helper correctly identifies crossings."""
    counter = VehicleCounter()

    # Crossing segments: (100, 200)-(100, 400) and (50, 300)-(150, 300)
    p1 = (100, 200)
    p2 = (100, 400)
    p3 = (50, 300)
    p4 = (150, 300)
    assert counter._segments_intersect(p1, p2, p3, p4) is True

    # Non-crossing segments: (100, 100)-(100, 150) and (50, 300)-(150, 300)
    p1_far = (100, 100)
    p2_far = (100, 150)
    assert counter._segments_intersect(p1_far, p2_far, p3, p4) is False


def test_vehicle_counter_tracking_and_duplicate_suppression():
    """Verify that vehicles crossing the virtual line increment counts once and avoid duplicate counting."""
    # Virtual line at y = 300 across frame (640x480)
    # Line from normalized (0.0, 0.625) to (1.0, 0.625) -> y = 300
    counter = VehicleCounter(line_start=(0.0, 0.625), line_end=(1.0, 0.625))
    frame_shape = (480, 640, 3)

    # Frame 1: Car (ID: 101) at y = 250 (above line)
    det_f1 = [{
        "track_id": 101,
        "class_id": 2,
        "class_name": "car",
        "confidence": 0.9,
        "bounding_box": (300, 200, 340, 300),
        "centroid": (320, 250),
    }]
    counter.update(det_f1, frame_shape)
    stats1 = counter.get_stats()
    assert stats1["total_count"] == 0
    assert stats1["car_count"] == 0

    # Frame 2: Car (ID: 101) moves to y = 350 (crossed line)
    det_f2 = [{
        "track_id": 101,
        "class_id": 2,
        "class_name": "car",
        "confidence": 0.9,
        "bounding_box": (300, 300, 340, 400),
        "centroid": (320, 350),
    }]
    counter.update(det_f2, frame_shape)
    stats2 = counter.get_stats()
    assert stats2["total_count"] == 1
    assert stats2["car_count"] == 1

    # Frame 3: Car (ID: 101) moves to y = 400 (further down)
    det_f3 = [{
        "track_id": 101,
        "class_id": 2,
        "class_name": "car",
        "confidence": 0.9,
        "bounding_box": (300, 350, 340, 450),
        "centroid": (320, 400),
    }]
    counter.update(det_f3, frame_shape)
    stats3 = counter.get_stats()
    # Count must remain 1 (duplicate suppression via counted_ids)
    assert stats3["total_count"] == 1
    assert stats3["car_count"] == 1

    # Frame 4: New Motorcycle (ID: 102) crosses from y=280 to y=320
    det_f4_pre = [{
        "track_id": 102,
        "class_id": 3,
        "class_name": "motorcycle",
        "confidence": 0.85,
        "bounding_box": (100, 260, 140, 300),
        "centroid": (120, 280),
    }]
    counter.update(det_f4_pre, frame_shape)
    det_f4_post = [{
        "track_id": 102,
        "class_id": 3,
        "class_name": "motorcycle",
        "confidence": 0.85,
        "bounding_box": (100, 300, 140, 340),
        "centroid": (120, 320),
    }]
    counter.update(det_f4_post, frame_shape)
    stats4 = counter.get_stats()
    assert stats4["total_count"] == 2
    assert stats4["car_count"] == 1
    assert stats4["motorcycle_count"] == 1

    # Test reset
    counter.reset()
    stats_reset = counter.get_stats()
    assert stats_reset["total_count"] == 0
    assert stats_reset["car_count"] == 0
    assert stats_reset["motorcycle_count"] == 0
    assert len(counter.counted_ids) == 0


# ==============================================================================
# 3. FrameAnnotator Tests
# ==============================================================================

def test_annotator_draws_visual_elements():
    """Verify FrameAnnotator renders boxes, counting line, and HUD without altering shape."""
    annotator = FrameAnnotator()
    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)

    detections = [
        {
            "track_id": 42,
            "class_id": 2,
            "class_name": "car",
            "confidence": 0.95,
            "bounding_box": (100, 100, 200, 200),
            "centroid": (150, 150),
        }
    ]
    counts = {"total_count": 5, "car_count": 3, "motorcycle_count": 2, "bus_count": 0, "truck_count": 0}
    counting_line = ((50, 300), (590, 300))

    annotated = annotator.annotate(
        frame=dummy_frame,
        detections=detections,
        counting_line=counting_line,
        counts=counts,
        fps=24.5,
    )

    assert annotated.shape == (480, 640, 3)
    # The canvas shouldn't be completely black anymore
    assert np.any(annotated > 0)


# ==============================================================================
# 4. VideoSource Tests
# ==============================================================================

def test_video_source_missing_file_raises():
    """Verify VideoSource raises FileNotFoundError for non-existent video files."""
    source = VideoSource(source_type="sample", video_path="non_existent_clip.mp4")
    with pytest.raises(FileNotFoundError):
        source.open()


def test_video_source_read_sample(tmp_path):
    """Verify VideoSource can read frames from a valid video file and releases cleanly."""
    from sample_videos.generate_sample import generate_sample_video

    sample_path = tmp_path / "test_clip.mp4"
    created_path = generate_sample_video(output_path=sample_path, duration_sec=1, fps=10)
    assert created_path.exists()

    source = VideoSource(source_type="sample", video_path=str(sample_path), loop=False)
    assert source.open() is True
    assert source.is_opened is True

    ret, frame = source.read()
    assert ret is True
    assert frame is not None
    assert frame.shape == (480, 640, 3)

    source.release()
    assert source.is_opened is False


def test_video_source_stream_url_handling():
    """A. Verify VideoSource preserves stream URL string, passes to cv2.VideoCapture, and releases."""
    stream_url = "http://192.168.29.89:81/stream"
    source = VideoSource(source_type="stream", video_path=stream_url, loop=False)

    # Verify video_path is exact string and not converted to Path on Windows
    assert isinstance(source.video_path, str)
    assert source.video_path == stream_url

    with patch("ai.video_source.cv2.VideoCapture") as mock_cap_cls:
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.get.side_effect = lambda prop: {
            cv2.CAP_PROP_FPS: 25.0,
            cv2.CAP_PROP_FRAME_WIDTH: 640.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 480.0,
        }.get(prop, 0.0)
        mock_cap_cls.return_value = mock_cap

        assert source.open() is True
        assert source.is_opened is True
        mock_cap_cls.assert_called_once_with(stream_url)
        assert source.fps == 25.0
        assert source.frame_width == 640
        assert source.frame_height == 480

        source.release()
        assert source.is_opened is False
        mock_cap.release.assert_called_once()


def test_video_source_stream_read_failure_no_seek():
    """B. Verify failed stream read does not seek to frame 0 and returns (False, None)."""
    stream_url = "http://192.168.29.89:81/stream"
    source = VideoSource(source_type="stream", video_path=stream_url, loop=True)

    with patch("ai.video_source.cv2.VideoCapture") as mock_cap_cls:
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.read.return_value = (False, None)
        mock_cap_cls.return_value = mock_cap

        source.open()
        ret, frame = source.read()

        assert ret is False
        assert frame is None
        # Verify set(cv2.CAP_PROP_POS_FRAMES, 0) was NEVER called on stream source
        mock_cap.set.assert_not_called()


# ==============================================================================
# 5. VideoPipeline Lifecycle Tests
# ==============================================================================

def test_video_pipeline_lifecycle():
    """Verify VideoPipeline start/stop lifecycle and duplicate start suppression."""
    pipeline = VideoPipeline()
    assert pipeline.state == "stopped"

    # Mock detector and video source to avoid hardware dependency
    with patch("ai.video_pipeline.VehicleDetector") as mock_det_cls, \
         patch("ai.video_pipeline.VideoSource") as mock_src_cls:

        mock_det = MagicMock()
        mock_det_cls.return_value = mock_det

        mock_src = MagicMock()
        mock_src.is_opened = True
        mock_src.read.return_value = (True, np.zeros((480, 640, 3), dtype=np.uint8))
        mock_src_cls.return_value = mock_src

        # Start pipeline
        started = pipeline.start(source_type="sample")
        assert started is True
        assert pipeline.state == "running"

        # Attempt duplicate start while already running
        dup_start = pipeline.start(source_type="sample")
        assert dup_start is False

        # Status inspection
        status = pipeline.get_status()
        assert status["state"] == "running"
        assert status["is_running"] is True

        # Stop pipeline
        stopped = pipeline.stop()
        assert stopped is True
        assert pipeline.state == "stopped"


def test_video_pipeline_stream_lifecycle_and_flags():
    """E. Verify pipeline start with stream sets source_type, source_name, and flags correctly."""
    pipeline = VideoPipeline()
    stream_url = "http://192.168.29.89:81/stream"

    with patch("ai.video_pipeline.VehicleDetector") as mock_det_cls, \
         patch("ai.video_pipeline.VideoSource") as mock_src_cls, \
         patch.object(pipeline, "_processing_loop"):

        mock_det = MagicMock()
        mock_det_cls.return_value = mock_det

        mock_src = MagicMock()
        mock_src.is_opened = True
        mock_src_cls.return_value = mock_src

        started = pipeline.start(source_type="stream", video_path=stream_url)
        assert started is True
        assert pipeline.state == "running"
        assert pipeline.source_type == "stream"
        assert "ESP32-CAM" in pipeline.source_name
        assert "192.168.29.89" in pipeline.source_name

        # Verify VideoSource constructor received unchanged URL string
        mock_src_cls.assert_called_once()
        assert mock_src_cls.call_args.kwargs["source_type"] == "stream"
        assert mock_src_cls.call_args.kwargs["video_path"] == stream_url

        pipeline.stop()
        assert pipeline.state == "stopped"


def test_video_pipeline_stream_sync_flags_in_loop():
    """E. Verify that in processing loop, stream has is_live_stream=True but has_aligned_timeline=False."""
    pipeline = VideoPipeline()
    pipeline.source_type = "stream"
    pipeline._stop_event.clear()

    mock_src = MagicMock()
    mock_src.is_opened = True
    mock_src.read.side_effect = [
        (True, np.zeros((480, 640, 3), dtype=np.uint8)),
        (False, None),
    ]
    pipeline.video_source = mock_src

    mock_vm = MagicMock()
    mock_vm.red_light_detector.get_stop_line_pixels.return_value = None
    mock_vm.red_light_detector.get_traffic_signal_state.return_value = {"state": "GREEN"}
    mock_vm.red_light_count = 0
    mock_vm.no_helmet_count = 0
    mock_vm.total_violations = 0
    pipeline.violation_manager = mock_vm

    mock_det = MagicMock()
    mock_det.detect_and_track.return_value = []
    pipeline.detector = mock_det

    def stop_after_one(*args, **kwargs):
        pipeline._stop_event.set()
        return []
    mock_vm.process_frame.side_effect = stop_after_one

    pipeline._processing_loop()

    mock_vm.process_frame.assert_called_once()
    call_kwargs = mock_vm.process_frame.call_args.kwargs
    assert call_kwargs["is_live_stream"] is True
    assert call_kwargs["has_aligned_timeline"] is False


# ==============================================================================
# 6. AI REST API Tests
# ==============================================================================

def test_api_ai_status(api_client):
    """Verify GET /api/ai/status returns valid state and telemetry schema."""
    res = api_client.get("/api/ai/status")
    assert res.status_code == 200
    assert res.is_json

    data = res.get_json()
    assert "state" in data
    assert "is_running" in data
    assert "source_type" in data
    assert "stats" in data
    stats = data["stats"]
    assert "total_count" in stats
    assert "car_count" in stats
    assert "motorcycle_count" in stats
    assert "bus_count" in stats
    assert "truck_count" in stats
    assert "active_tracked" in stats
    assert "fps" in stats


def test_api_ai_stats(api_client):
    """Verify GET /api/ai/stats returns numeric vehicle counts and FPS."""
    res = api_client.get("/api/ai/stats")
    assert res.status_code == 200
    assert res.is_json

    stats = res.get_json()
    assert isinstance(stats["total_count"], int)
    assert isinstance(stats["car_count"], int)
    assert isinstance(stats["fps"], (int, float))


def test_api_ai_start_validation(api_client):
    """Verify POST /api/ai/start rejects invalid parameters with HTTP 400."""
    # Invalid source_type
    res1 = api_client.post("/api/ai/start", json={"source_type": "invalid_source"})
    assert res1.status_code == 400
    assert "source_type must be" in res1.get_json()["message"]

    # Invalid conf_threshold
    res2 = api_client.post("/api/ai/start", json={"conf_threshold": 2.5})
    assert res2.status_code == 400
    assert "conf_threshold must be" in res2.get_json()["message"]

    # Invalid webcam_index
    res3 = api_client.post("/api/ai/start", json={"source_type": "webcam", "webcam_index": "not_an_int"})
    assert res3.status_code == 400
    assert "webcam_index must be" in res3.get_json()["message"]


def test_api_ai_start_and_stop_flow(api_client):
    """Verify POST /api/ai/start and /api/ai/stop work in sequence with mocked pipeline."""
    from ai.video_pipeline import get_pipeline
    pipeline = get_pipeline()

    with patch.object(pipeline, "start", return_value=True) as mock_start, \
         patch.object(pipeline, "stop", return_value=True) as mock_stop:

        # Test start
        res_start = api_client.post("/api/ai/start", json={"source_type": "sample"})
        assert res_start.status_code == 200
        assert res_start.get_json()["success"] is True
        mock_start.assert_called_once()

        # Test stop
        res_stop = api_client.post("/api/ai/stop")
        assert res_stop.status_code == 200
        assert res_stop.get_json()["success"] is True
        mock_stop.assert_called_once()


def test_api_ai_start_stream_validation(api_client):
    """C. Verify stream URL validation: valid accepted, missing/invalid rejected with HTTP 400."""
    # Missing stream URL
    res_missing = api_client.post("/api/ai/start", json={"source_type": "stream"})
    assert res_missing.status_code == 400
    assert "required when source_type is 'stream'" in res_missing.get_json()["message"]

    # Empty string stream URL
    res_empty = api_client.post("/api/ai/start", json={"source_type": "stream", "video_path": "   "})
    assert res_empty.status_code == 400
    assert "required when source_type is 'stream'" in res_empty.get_json()["message"]

    # Invalid scheme (not http/https)
    res_bad_scheme = api_client.post(
        "/api/ai/start",
        json={"source_type": "stream", "video_path": "rtsp://192.168.29.89/live"},
    )
    assert res_bad_scheme.status_code == 400
    assert "scheme" in res_bad_scheme.get_json()["message"]

    # Missing hostname
    res_bad_host = api_client.post(
        "/api/ai/start",
        json={"source_type": "stream", "video_path": "http:///stream"},
    )
    assert res_bad_host.status_code == 400
    assert "hostname" in res_bad_host.get_json()["message"]

    # Embedded credentials rejected
    res_creds = api_client.post(
        "/api/ai/start",
        json={"source_type": "stream", "video_path": "http://admin:secret@192.168.29.89:81/stream"},
    )
    assert res_creds.status_code == 400
    assert "credentials" in res_creds.get_json()["message"]


def test_api_ai_start_stream_success(api_client):
    """D. Verify POST /api/ai/start with stream source passes unchanged URL to pipeline.start()."""
    from ai.video_pipeline import get_pipeline
    pipeline = get_pipeline()
    stream_url = "http://192.168.29.89:81/stream"

    with patch.object(pipeline, "start", return_value=True) as mock_start:
        res = api_client.post(
            "/api/ai/start",
            json={"source_type": "stream", "video_path": stream_url},
        )
        assert res.status_code == 200
        assert res.get_json()["success"] is True
        mock_start.assert_called_once()
        call_kwargs = mock_start.call_args.kwargs
        assert call_kwargs["source_type"] == "stream"
        assert call_kwargs["video_path"] == stream_url


def test_api_ai_video_feed_headers(api_client):
    """Verify GET /api/ai/video_feed returns multipart/x-mixed-replace content type."""
    res = api_client.get("/api/ai/video_feed")
    assert res.status_code == 200
    assert "multipart/x-mixed-replace" in res.content_type


# ==============================================================================
# 7. Reliable Synthetic Movement & Counting Tests (Task 7)
# ==============================================================================

FRAME_SHAPE = (480, 640, 3)
# Horizontal counting line at y = 300 from x = 64 to x = 576 (0.1 to 0.9 of 640)
LINE_Y300_START = (0.1, 0.625)
LINE_Y300_END = (0.9, 0.625)


def test_synthetic_car_crossing_above_to_below():
    """Scenario 1: Car moving straight downwards from above to below horizontal line."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: Car above line (y=260)
    counter.update([{"track_id": 1, "class_name": "car", "centroid": (300, 260)}], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 2: Car crosses line to y=340
    newly_crossed = counter.update([{"track_id": 1, "class_name": "car", "centroid": (300, 340)}], FRAME_SHAPE)
    assert len(newly_crossed) == 1
    assert counter.total_count == 1
    assert counter.counts["car"] == 1


def test_synthetic_car_crossing_below_to_above():
    """Scenario 2: Car moving straight upwards from below to above horizontal line."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: Car below line (y=340)
    counter.update([{"track_id": 2, "class_name": "car", "centroid": (300, 340)}], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 2: Car crosses line upward to y=260
    newly_crossed = counter.update([{"track_id": 2, "class_name": "car", "centroid": (300, 260)}], FRAME_SHAPE)
    assert len(newly_crossed) == 1
    assert counter.total_count == 1
    assert counter.counts["car"] == 1


def test_synthetic_motorcycle_crossing_diagonally():
    """Scenario 3: Motorcycle crossing the line diagonally."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: Motorcycle at (150, 260)
    counter.update([{"track_id": 3, "class_name": "motorcycle", "centroid": (150, 260)}], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 2: Motorcycle moves diagonally to (350, 340)
    newly_crossed = counter.update([{"track_id": 3, "class_name": "motorcycle", "centroid": (350, 340)}], FRAME_SHAPE)
    assert len(newly_crossed) == 1
    assert counter.total_count == 1
    assert counter.counts["motorcycle"] == 1


def test_synthetic_bus_crossing():
    """Scenario 4: Bus crossing the line."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    counter.update([{"track_id": 4, "class_name": "bus", "centroid": (250, 270)}], FRAME_SHAPE)
    newly_crossed = counter.update([{"track_id": 4, "class_name": "bus", "centroid": (250, 330)}], FRAME_SHAPE)
    assert len(newly_crossed) == 1
    assert counter.total_count == 1
    assert counter.counts["bus"] == 1


def test_synthetic_stationary_vehicle_near_line():
    """Scenario 5: Stationary vehicle sitting near the line without crossing."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Vehicle hovers at (300, 290) across multiple frames
    for _ in range(5):
        newly_crossed = counter.update([{"track_id": 5, "class_name": "car", "centroid": (300, 290)}], FRAME_SHAPE)
        assert len(newly_crossed) == 0

    assert counter.total_count == 0
    assert counter.counts["car"] == 0


def test_synthetic_vehicle_moving_without_crossing():
    """Scenario 6: Vehicle moving horizontally parallel to the line without crossing it."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Moves along y=250 from x=100 to x=400 (never reaching y=300)
    for x in range(100, 450, 50):
        newly_crossed = counter.update([{"track_id": 6, "class_name": "truck", "centroid": (x, 250)}], FRAME_SHAPE)
        assert len(newly_crossed) == 0

    assert counter.total_count == 0
    assert counter.counts["truck"] == 0


def test_synthetic_same_vehicle_multiple_frames_no_duplicate():
    """Scenario 7: Same vehicle crossing and remaining in frame for many frames is counted exactly once."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: above line
    counter.update([{"track_id": 7, "class_name": "car", "centroid": (300, 270)}], FRAME_SHAPE)

    # Frame 2: crosses line
    crossed = counter.update([{"track_id": 7, "class_name": "car", "centroid": (300, 320)}], FRAME_SHAPE)
    assert len(crossed) == 1
    assert counter.total_count == 1

    # Frames 3-10: continues moving further away
    for y in range(340, 480, 20):
        c = counter.update([{"track_id": 7, "class_name": "car", "centroid": (300, y)}], FRAME_SHAPE)
        assert len(c) == 0

    assert counter.total_count == 1
    assert counter.counts["car"] == 1


def test_synthetic_two_vehicles_crossing_independently():
    """Scenario 8: Two distinct vehicles crossing independently update their respective categories."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: Car 10 at y=270, Truck 20 at y=350
    counter.update([
        {"track_id": 10, "class_name": "car", "centroid": (200, 270)},
        {"track_id": 20, "class_name": "truck", "centroid": (400, 350)},
    ], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 2: Car 10 crosses downward to y=330, Truck 20 stays below at y=340
    c1 = counter.update([
        {"track_id": 10, "class_name": "car", "centroid": (200, 330)},
        {"track_id": 20, "class_name": "truck", "centroid": (400, 340)},
    ], FRAME_SHAPE)
    assert len(c1) == 1
    assert c1[0]["track_id"] == 10
    assert counter.counts["car"] == 1
    assert counter.counts["truck"] == 0
    assert counter.total_count == 1

    # Frame 3: Truck 20 crosses upward to y=260
    c2 = counter.update([
        {"track_id": 10, "class_name": "car", "centroid": (200, 380)},
        {"track_id": 20, "class_name": "truck", "centroid": (400, 260)},
    ], FRAME_SHAPE)
    assert len(c2) == 1
    assert c2[0]["track_id"] == 20
    assert counter.counts["car"] == 1
    assert counter.counts["truck"] == 1
    assert counter.total_count == 2


def test_synthetic_vehicle_disappears_and_reappears():
    """Scenario 9: Vehicle tracking ID drops for a frame (occlusion) and reappears across the line."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END, direction="both")

    # Frame 1: Vehicle detected at y=270
    counter.update([{"track_id": 99, "class_name": "car", "centroid": (300, 270)}], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 2: Occluded / missed by detector (empty detection list)
    counter.update([], FRAME_SHAPE)
    assert counter.total_count == 0

    # Frame 3: Reappears at y=340 with same track ID
    crossed = counter.update([{"track_id": 99, "class_name": "car", "centroid": (300, 340)}], FRAME_SHAPE)
    assert len(crossed) == 1
    assert counter.total_count == 1
    assert counter.counts["car"] == 1

    # Frame 4: Next frame further down
    c2 = counter.update([{"track_id": 99, "class_name": "car", "centroid": (300, 400)}], FRAME_SHAPE)
    assert len(c2) == 0
    assert counter.total_count == 1


def test_counter_diagnostics_structure():
    """Verify that VehicleCounter.get_stats() exposes comprehensive diagnostic fields."""
    counter = VehicleCounter(line_start=LINE_Y300_START, line_end=LINE_Y300_END)

    # Add detection near the line
    counter.update([{"track_id": 77, "class_name": "car", "centroid": (300, 280)}], FRAME_SHAPE)
    stats = counter.get_stats()

    assert "tracks_with_history" in stats
    assert "crossing_candidates" in stats
    assert "successful_crossings" in stats
    assert "counted_track_ids" in stats
    assert "counting_line_coordinates" in stats
    assert "recent_diagnostics" in stats

    assert stats["tracks_with_history"] == 0  # Only 1 point so far
    assert stats["crossing_candidates"] == 1  # (300, 280) is 20px from y=300

    # Move across line
    counter.update([{"track_id": 77, "class_name": "car", "centroid": (300, 320)}], FRAME_SHAPE)
    stats2 = counter.get_stats()
    assert stats2["tracks_with_history"] == 1
    assert stats2["successful_crossings"] == 1
    assert 77 in stats2["counted_track_ids"]

