"""
Comprehensive automated tests for Phase 6: Traffic Violation Detection.

Covers:
- Red-Light Violation Detector (Line math, RED, GREEN, YELLOW, UNKNOWN, STALE, Direction, Suppression)
- Helmet Violation Detector (Ultralytics, With-Helmet, No-Helmet, Uncertain safety rule, Suppression)
- Violation Evidence Generator (Image annotation, relative path, safety validation)
- Violation Manager Coordinator (Frame processing, plate attachment, SQLite persistence)
- REST APIs (/api/violations/stats, /api/violations/status, tracking_id support, status updates)
"""

from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from ai.red_light_detector import RedLightDetector
from ai.helmet_detector import HelmetDetector
from ai.violation_evidence import save_violation_evidence, sanitize_filename_component
from ai.violation_manager import ViolationManager
from database.db import get_db, get_db_context
from backend.services.sensor_service import create_sensor_event
from backend.services.violation_service import create_violation, get_violation_by_id


# =============================================================================
# 1. RED-LIGHT VIOLATION DETECTOR TESTS
# =============================================================================

def test_red_light_line_crossing_math():
    """Verify 2D line crossing intersection logic."""
    stop_p1 = (50.0, 300.0)
    stop_p2 = (550.0, 300.0)

    # Downward crossing: crosses from y=250 to y=350
    crossed, t, u = RedLightDetector.check_line_crossing((300.0, 250.0), (300.0, 350.0), stop_p1, stop_p2)
    assert crossed is True
    assert 0.0 <= u <= 1.0
    assert 0.0 <= t <= 1.0

    # Non-crossing trajectory (above the line)
    crossed_no, _, _ = RedLightDetector.check_line_crossing((300.0, 100.0), (300.0, 200.0), stop_p1, stop_p2)
    assert crossed_no is False

    # Parallel trajectory along line
    crossed_parallel, _, _ = RedLightDetector.check_line_crossing((100.0, 310.0), (400.0, 310.0), stop_p1, stop_p2)
    assert crossed_parallel is False

    # Stationary vehicle (no movement)
    crossed_stat, _, _ = RedLightDetector.check_line_crossing((300.0, 300.0), (300.0, 300.0), stop_p1, stop_p2)
    assert crossed_stat is False


def test_red_light_crossing_active_red():
    """Test vehicle crossing stop line under active RED signal triggers violation."""
    detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
        enabled=True,
    )
    frame_shape = (600, 800, 3)

    sig_red = {"state": "RED", "is_active_red": True, "age_seconds": 5.0, "source": "test"}

    # Vehicle crossing from y=250 to y=350 (line is at y=300)
    violation = detector.check_vehicle_crossing(
        track_id=101,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        class_name="car",
        bbox=[360, 310, 440, 390],
        signal_info=sig_red,
    )

    assert violation is not None
    assert violation["violation_type"] == "red_light"
    assert violation["track_id"] == 101
    assert violation["signal_state"] == "RED"
    assert violation["confidence"] >= 0.90
    assert violation["review_status"] == "pending"
    assert detector.red_light_violations == 1


def test_red_light_crossing_non_red_signals():
    """Verify crossing under GREEN, YELLOW, UNKNOWN, or STALE does NOT produce a violation."""
    detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
    )
    frame_shape = (600, 800, 3)

    # 1. GREEN signal
    sig_green = {"state": "GREEN", "is_active_red": False, "age_seconds": 2.0}
    res_green = detector.check_vehicle_crossing(
        track_id=1,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_green,
    )
    assert res_green is None
    assert detector.compliant_crossings == 1

    # 2. YELLOW signal
    sig_yellow = {"state": "YELLOW", "is_active_red": False, "age_seconds": 3.0}
    res_yellow = detector.check_vehicle_crossing(
        track_id=2,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_yellow,
    )
    assert res_yellow is None

    # 3. UNKNOWN signal
    sig_unknown = {"state": "UNKNOWN", "is_active_red": False, "age_seconds": 0.0}
    res_unknown = detector.check_vehicle_crossing(
        track_id=3,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_unknown,
    )
    assert res_unknown is None

    # 4. STALE signal (age > timeout)
    sig_stale = {"state": "STALE", "is_active_red": False, "age_seconds": 120.0}
    res_stale = detector.check_vehicle_crossing(
        track_id=4,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_stale,
    )
    assert res_stale is None
    assert detector.red_light_violations == 0


def test_red_light_direction_filtering():
    """Verify direction filtering correctly accepts or rejects vehicles."""
    frame_shape = (600, 800, 3)
    sig_red = {"state": "RED", "is_active_red": True, "age_seconds": 5.0}

    # Downward only detector
    detector_down = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="down",
    )

    # Vehicle moving UPWARD (y: 350 -> 250) should be REJECTED
    res_wrong_dir = detector_down.check_vehicle_crossing(
        track_id=1,
        prev_centroid=(400.0, 350.0),
        curr_centroid=(400.0, 250.0),
        frame_shape=frame_shape,
        signal_info=sig_red,
    )
    assert res_wrong_dir is None

    # Vehicle moving DOWNWARD (y: 250 -> 350) should be ACCEPTED
    res_correct_dir = detector_down.check_vehicle_crossing(
        track_id=2,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_red,
    )
    assert res_correct_dir is not None
    assert res_correct_dir["track_id"] == 2


def test_red_light_duplicate_suppression():
    """Verify duplicate red light violations are suppressed within suppression window."""
    detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
        duplicate_suppression_sec=10.0,
    )
    frame_shape = (600, 800, 3)
    sig_red = {"state": "RED", "is_active_red": True, "age_seconds": 5.0}

    # First crossing at t=100.0
    v1 = detector.check_vehicle_crossing(
        track_id=5,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_red,
        current_time=100.0,
    )
    assert v1 is not None

    # Immediate second crossing at t=102.0 (suppressed)
    v2 = detector.check_vehicle_crossing(
        track_id=5,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_red,
        current_time=102.0,
    )
    assert v2 is None

    # Crossing after suppression window at t=115.0 (accepted)
    v3 = detector.check_vehicle_crossing(
        track_id=5,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        signal_info=sig_red,
        current_time=115.0,
    )
    assert v3 is not None


def test_red_light_signal_state_db_lookup(isolated_app):
    """Test retrieving traffic signal telemetry from sensor_events table with freshness checking."""
    detector = RedLightDetector(freshness_timeout_sec=30.0)

    # 1. When no sensor event exists
    state1 = detector.get_traffic_signal_state()
    assert state1["state"] == "UNKNOWN"
    assert state1["is_active_red"] is False

    # 2. Insert fresh RED sensor event
    now_iso = datetime.now(timezone.utc).isoformat()
    create_sensor_event({
        "sensor_id": "TL_JUNCTION_01",
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": now_iso,
        "source": "simulation",
    })

    state2 = detector.get_traffic_signal_state()
    assert state2["state"] == "RED"
    assert state2["is_active_red"] is True
    assert state2["age_seconds"] < 5.0

    # 3. Insert STALE RED sensor event (older than 30s)
    stale_iso = (datetime.now(timezone.utc) - timedelta(seconds=45)).isoformat()
    create_sensor_event({
        "sensor_id": "TL_JUNCTION_01",
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": stale_iso,
        "source": "simulation",
    })
    # Since query sorts by received_at DESC, the fresh one is still latest
    # Let's clean and insert ONLY stale event
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
        db.execute(
            "INSERT INTO sensor_events (sensor_id, sensor_type, event_value, received_at) VALUES ('TL_01', 'traffic_light', 'RED', ?);",
            (stale_iso,),
        )

    state_stale = detector.get_traffic_signal_state()
    assert state_stale["state"] == "STALE"
    assert state_stale["is_active_red"] is False


# =============================================================================
# 2. HELMET VIOLATION DETECTOR TESTS
# =============================================================================

def test_helmet_motorcycle_class_detection():
    """Verify motorcycle class identification."""
    assert HelmetDetector.is_motorcycle_class("motorcycle") is True
    assert HelmetDetector.is_motorcycle_class("Motor Bike") is True
    assert HelmetDetector.is_motorcycle_class("scooter") is True
    assert HelmetDetector.is_motorcycle_class("car") is False
    assert HelmetDetector.is_motorcycle_class("bus") is False
    assert HelmetDetector.is_motorcycle_class("truck") is False
    assert HelmetDetector.is_motorcycle_class(None) is False


def test_helmet_detector_fallback_when_model_missing():
    """Verify safe fallback and 'uncertain' return when model weights are not loaded."""
    detector = HelmetDetector(model_path="nonexistent_model.pt", enabled=True)
    assert detector.is_loaded is False

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    res = detector.detect_helmet(frame, [100, 100, 300, 400], track_id=1)

    assert res["status"] == "uncertain"
    assert res["violation_candidate"] is False
    assert res["confidence"] == 0.0
    assert detector.uncertain_count == 1


def test_helmet_detector_inference_mocked():
    """Test helmet compliance evaluation with mocked YOLO detections."""
    detector = HelmetDetector(model_path="dummy.pt", conf_threshold=0.35, enabled=True)
    detector.is_loaded = True
    detector.class_mapping = {0: "with helmet", 1: "without helmet"}

    # Mock detection result boxes
    class MockBox:
        def __init__(self, cls_id, conf, xyxy):
            self.cls = [MagicMock(item=lambda: cls_id)]
            self.conf = [MagicMock(item=lambda: conf)]
            self.xyxy = [MagicMock(tolist=lambda: xyxy)]

    class MockResult:
        def __init__(self, boxes):
            self.boxes = boxes

    # 1. Test "without helmet" detection (Infraction Candidate)
    mock_model = MagicMock()
    mock_model.return_value = [MockResult([MockBox(cls_id=1, conf=0.88, xyxy=[10, 10, 50, 50])])]
    detector.model = mock_model

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    res_infraction = detector.detect_helmet(frame, [100, 100, 300, 400], track_id=10, current_time=100.0)

    assert res_infraction["status"] == "no_helmet"
    assert res_infraction["violation_candidate"] is True
    assert res_infraction["confidence"] == 0.88
    assert res_infraction["bbox"] is not None
    assert detector.no_helmet_count == 1

    # 2. Test duplicate suppression for same track
    res_dup = detector.detect_helmet(frame, [100, 100, 300, 400], track_id=10, current_time=102.0)
    assert res_dup["status"] == "suppressed"
    assert res_dup["violation_candidate"] is False

    # 3. Test "with helmet" detection (Compliant)
    mock_model.return_value = [MockResult([MockBox(cls_id=0, conf=0.92, xyxy=[10, 10, 50, 50])])]
    res_compliant = detector.detect_helmet(frame, [100, 100, 300, 400], track_id=20, current_time=100.0)

    assert res_compliant["status"] == "with_helmet"
    assert res_compliant["violation_candidate"] is False
    assert res_compliant["confidence"] == 0.92
    assert detector.with_helmet_count == 1

    # 4. Test low confidence (Conservative Safety Rule: must be UNCERTAIN, not false violation)
    mock_model.return_value = [MockResult([MockBox(cls_id=1, conf=0.20, xyxy=[10, 10, 50, 50])])]
    res_low_conf = detector.detect_helmet(frame, [100, 100, 300, 400], track_id=30, current_time=100.0)

    assert res_low_conf["status"] == "uncertain"
    assert res_low_conf["violation_candidate"] is False
    assert detector.uncertain_count >= 1


# =============================================================================
# 3. VIOLATION EVIDENCE GENERATOR TESTS
# =============================================================================

def test_save_violation_evidence(isolated_app, tmp_path):
    """Test annotated evidence creation, disk persistence, and DB registration."""
    frame = np.full((480, 640, 3), 120, dtype=np.uint8)

    violation_data = {
        "violation_type": "red_light",
        "track_id": 77,
        "confidence": 0.95,
        "vehicle_class": "car",
        "plate_number": "TS-08-EM-1234",
        "signal_state": "RED",
        "stop_line": ((30, 300), (610, 300)),
        "bbox": [200, 240, 350, 380],
    }

    rel_path, ev_id = save_violation_evidence(
        frame=frame,
        violation_data=violation_data,
        evidence_dir=tmp_path,
        db_path=isolated_app.config["DATABASE_PATH"],
    )

    assert rel_path.startswith("evidence/violations/violation_red_light_")
    assert rel_path.endswith("_track_77.jpg")

    # Check file exists on disk
    saved_file = tmp_path / Path(rel_path).name
    assert saved_file.exists()
    assert saved_file.stat().st_size > 0

    # Check evidence record in database
    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM evidence WHERE id = ?;", (ev_id,))
        row = cursor.fetchone()
        assert row is not None
        assert row["file_path"] == rel_path


def test_sanitize_filename_component():
    """Verify filename sanitization prevents path traversal."""
    assert sanitize_filename_component("../../../etc/passwd") == "_________etc_passwd"
    assert sanitize_filename_component("track#123;drop") == "track_123_drop"
    assert sanitize_filename_component("valid-track_01") == "valid-track_01"


# =============================================================================
# 4. VIOLATION MANAGER COORDINATOR TESTS
# =============================================================================

def test_violation_manager_process_frame(isolated_app, tmp_path):
    """Test full ViolationManager processing loop with ANPR plate resolution."""
    # Seed fresh RED light
    create_sensor_event({
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": datetime.now(timezone.utc).isoformat(),
    })

    red_detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
    )

    manager = ViolationManager(
        red_light_detector=red_detector,
        evidence_dir=tmp_path,
        db_path=isolated_app.config["DATABASE_PATH"],
    )

    frame = np.full((600, 800, 3), 100, dtype=np.uint8)

    # Frame 1: Vehicle above line (y=200)
    det_f1 = [{
        "track_id": 42,
        "class_name": "car",
        "bbox": [350, 180, 450, 220],
        "plate_number": "KA-01-AB-9999",
    }]
    v_f1 = manager.process_frame(frame, det_f1, frame_idx=1)
    assert len(v_f1) == 0

    # Frame 2: Vehicle crosses line (y=380)
    det_f2 = [{
        "track_id": 42,
        "class_name": "car",
        "bbox": [350, 360, 450, 400],
        "plate_number": "KA-01-AB-9999",
    }]
    v_f2 = manager.process_frame(frame, det_f2, frame_idx=2)
    assert len(v_f2) == 1

    record = v_f2[0]
    assert record["violation_type"] == "red_light"
    assert record["tracking_id"] == 42
    assert record["plate_number"] == "KA-01-AB-9999"
    assert record["review_status"] == "pending"

    # Verify persisted in database
    db_record = get_violation_by_id(record["id"])
    assert db_record["tracking_id"] == 42
    assert manager.red_light_count == 1
    assert manager.total_violations == 1


# =============================================================================
# 5. REST API ENDPOINTS TESTS
# =============================================================================

def test_api_violations_stats(api_client):
    """Test /api/violations/stats aggregation endpoint."""
    api_client.post("/api/violations", json={"violation_type": "red_light", "review_status": "pending"})
    api_client.post("/api/violations", json={"violation_type": "red_light", "review_status": "approved"})
    api_client.post("/api/violations", json={"violation_type": "no_helmet", "review_status": "pending"})

    res = api_client.get("/api/violations/stats")
    assert res.status_code == 200
    data = res.get_json()["data"]

    assert data["total"] == 3
    assert data["by_type"]["red_light"] == 2
    assert data["by_type"]["no_helmet"] == 1
    assert data["by_status"]["pending"] == 2
    assert data["by_status"]["approved"] == 1
    assert data["by_status"]["rejected"] == 0


def test_api_violations_status_endpoint(api_client):
    """Test /api/violations/status diagnostic engine configuration."""
    res = api_client.get("/api/violations/status")
    assert res.status_code == 200
    data = res.get_json()["data"]

    assert "red_light_enabled" in data
    assert "helmet_enabled" in data
    assert "stop_line" in data
    assert "freshness_timeout_sec" in data


def test_api_violation_tracking_id_persistence(api_client):
    """Verify tracking_id is accepted via POST /api/violations and returned."""
    payload = {
        "violation_type": "red_light",
        "tracking_id": 99,
        "confidence": 0.96,
        "plate_number": "MH-12-CD-5678",
    }
    res = api_client.post("/api/violations", json=payload)
    assert res.status_code == 201
    item = res.get_json()["data"]
    assert item["tracking_id"] == 99

    # Retrieve by ID
    get_res = api_client.get(f"/api/violations/{item['id']}")
    assert get_res.status_code == 200
    assert get_res.get_json()["data"]["tracking_id"] == 99


def test_api_violation_review_status_update(api_client):
    """Verify PUT and PATCH status updates for violations."""
    create_res = api_client.post("/api/violations", json={"violation_type": "no_helmet"})
    v_id = create_res.get_json()["data"]["id"]

    # PATCH approve
    patch_res = api_client.patch(f"/api/violations/{v_id}/status", json={"review_status": "approved", "notes": "Confirmed by officer"})
    assert patch_res.status_code == 200
    assert patch_res.get_json()["data"]["review_status"] == "approved"
    assert patch_res.get_json()["data"]["notes"] == "Confirmed by officer"

    # PUT reject
    put_res = api_client.put(f"/api/violations/{v_id}/status", json={"review_status": "rejected", "notes": "False positive"})
    assert put_res.status_code == 200
    assert put_res.get_json()["data"]["review_status"] == "rejected"


def test_api_serve_evidence_file(api_client, isolated_app, tmp_path):
    """Verify safe evidence file retrieval and path traversal blocking."""
    # Create sample evidence file
    evidence_dir = Path(isolated_app.config["EVIDENCE_DIR"])
    evidence_dir.mkdir(parents=True, exist_ok=True)
    test_img = evidence_dir / "test_proof.jpg"
    test_img.write_bytes(b"FAKE_JPEG_DATA")

    # Valid fetch
    res = api_client.get("/evidence/file/test_proof.jpg")
    assert res.status_code == 200
    assert res.data == b"FAKE_JPEG_DATA"

    # Path traversal attack attempt
    res_attack = api_client.get("/evidence/file/../../app.py")
    assert res_attack.status_code in (404, 403)


# =============================================================================
# 6. REGRESSION & AUDIT FIXES TESTS
# =============================================================================

def test_violation_manager_bounding_box_keys_compatibility(isolated_app, tmp_path):
    """Verify ViolationManager accepts both 'bbox' and 'bounding_box' keys."""
    create_sensor_event({
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": datetime.now(timezone.utc).isoformat(),
    })

    red_detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
    )
    manager = ViolationManager(
        red_light_detector=red_detector,
        evidence_dir=tmp_path,
        db_path=isolated_app.config["DATABASE_PATH"],
    )
    frame = np.full((600, 800, 3), 100, dtype=np.uint8)

    # Frame 1 with 'bounding_box' (format returned by VehicleDetector)
    det1 = [{
        "track_id": 501,
        "class_name": "car",
        "bounding_box": [350, 200, 450, 240],
    }]
    manager.process_frame(frame, det1, frame_idx=1)

    # Frame 2 with 'bounding_box' crossing stop line (y=300)
    det2 = [{
        "track_id": 501,
        "class_name": "car",
        "bounding_box": [350, 350, 450, 390],
    }]
    v2 = manager.process_frame(frame, det2, frame_idx=2)
    assert len(v2) == 1
    assert v2[0]["tracking_id"] == 501
    assert v2[0]["violation_type"] == "red_light"

    # Frame 3 with 'bbox' format (ANPR / custom format) for track 502
    det3 = [{
        "track_id": 502,
        "class_name": "car",
        "bbox": [200, 220, 280, 260],
    }]
    manager.process_frame(frame, det3, frame_idx=3)

    det4 = [{
        "track_id": 502,
        "class_name": "car",
        "bbox": [200, 340, 280, 380],
    }]
    v4 = manager.process_frame(frame, det4, frame_idx=4)
    assert len(v4) == 1
    assert v4[0]["tracking_id"] == 502


def test_evidence_foreign_key_relationship_and_rollback(isolated_app, tmp_path):
    """
    Verify:
    1. Violation candidate is persisted first, obtaining violation_id.
    2. Evidence table correctly references violation_id (FK relationship).
    3. violations.evidence_path is updated with saved evidence file.
    4. If DB insertion fails, disk image is unlinked (rollback) and candidate is retained.
    """
    create_sensor_event({
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": datetime.now(timezone.utc).isoformat(),
    })

    red_detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
    )
    manager = ViolationManager(
        red_light_detector=red_detector,
        evidence_dir=tmp_path,
        db_path=isolated_app.config["DATABASE_PATH"],
    )
    frame = np.full((600, 800, 3), 120, dtype=np.uint8)

    # Trigger violation
    manager.process_frame(frame, [{"track_id": 701, "class_name": "car", "bbox": [300, 200, 400, 240]}], frame_idx=1)
    res = manager.process_frame(frame, [{"track_id": 701, "class_name": "car", "bbox": [300, 350, 400, 390]}], frame_idx=2)
    assert len(res) == 1
    v_record = res[0]
    v_id = v_record["id"]
    assert v_record["evidence_path"] is not None

    # Inspect SQLite database directly to verify foreign key link
    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute("SELECT * FROM evidence WHERE violation_id = ?;", (v_id,))
        ev_row = cursor.fetchone()
        assert ev_row is not None
        assert ev_row["violation_id"] == v_id
        assert ev_row["file_path"] == v_record["evidence_path"]

    # Verify rollback/cleanup: if DB insert fails for evidence, image on disk is cleaned up
    with patch("ai.violation_evidence.get_db_context", side_effect=RuntimeError("Simulated DB lock")):
        bad_path, bad_ev_id = save_violation_evidence(
            frame=frame,
            violation_data={"violation_type": "red_light", "track_id": 888},
            evidence_dir=tmp_path,
            db_path=isolated_app.config["DATABASE_PATH"],
        )
        assert bad_path == ""
        assert bad_ev_id is None
        # Verify no orphaned image file remains in tmp_path
        orphaned = list(tmp_path.glob("*track_888*"))
        assert len(orphaned) == 0


def test_evidence_imwrite_failure_handling(tmp_path):
    """Verify save_violation_evidence gracefully handles image write failure."""
    frame = np.full((100, 100, 3), 50, dtype=np.uint8)
    with patch("cv2.imwrite", return_value=False):
        rel_path, ev_id = save_violation_evidence(
            frame=frame,
            violation_data={"violation_type": "red_light", "track_id": 999},
            evidence_dir=tmp_path,
        )
        assert rel_path == ""
        assert ev_id is None


def test_canonical_timestamp_alignment(isolated_app, tmp_path):
    """Verify exact timestamp alignment across violation DB, evidence DB, and filename."""
    canonical_ts = "2026-11-24T12:30:45.123456+00:00"
    create_sensor_event({
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "received_at": "2026-11-24T12:30:40.000000+00:00",
    })

    red_detector = RedLightDetector(stop_line_start=(0.0, 0.5), stop_line_end=(1.0, 0.5), direction="both")
    manager = ViolationManager(
        red_light_detector=red_detector,
        evidence_dir=tmp_path,
        db_path=isolated_app.config["DATABASE_PATH"],
    )
    frame = np.full((600, 800, 3), 120, dtype=np.uint8)

    # Frame 1
    manager.process_frame(
        frame,
        [{"track_id": 777, "class_name": "car", "bbox": [300, 200, 400, 240]}],
        frame_idx=1,
        frame_timestamp="2026-11-24T12:30:44.000000+00:00",
    )
    # Frame 2 crossing
    res = manager.process_frame(
        frame,
        [{"track_id": 777, "class_name": "car", "bbox": [300, 350, 400, 390]}],
        frame_idx=2,
        frame_timestamp=canonical_ts,
    )
    assert len(res) == 1
    record = res[0]
    assert record["timestamp"] == canonical_ts

    # Check evidence table timestamp
    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute("SELECT captured_at, file_path FROM evidence WHERE violation_id = ?;", (record["id"],))
        ev_row = cursor.fetchone()
        assert ev_row["captured_at"] == canonical_ts
        # Filename should contain date slug
        assert "20261124_123045" in ev_row["file_path"]


def test_signal_timing_all_nine_edge_cases(isolated_app):
    """
    Validate all 9 signal timing synchronization edge cases:
    1. RED at crossing, GREEN at processing -> Flagged as violation.
    2. GREEN at crossing, RED at processing -> Compliant, not flagged.
    3. Unaligned offline video playback -> UNKNOWN, no violation.
    4. Stale signal telemetry (> freshness timeout) -> STALE, rejected.
    5. Future signal telemetry (received_at > crossing) -> Ignored, UNKNOWN.
    6. Multiple transitions over time -> Accurate point-in-time state lookup.
    7. Empty sensor_events table -> UNKNOWN, no violation.
    8. Opposite direction crossing -> Filtered out.
    9. Rapid repeated crossing by same track -> Debounced by suppression window.
    """
    now = datetime.now(timezone.utc)
    t_minus_30 = (now - timedelta(seconds=30)).isoformat()
    t_minus_20 = (now - timedelta(seconds=20)).isoformat()
    t_minus_10 = (now - timedelta(seconds=10)).isoformat()
    t_minus_2 = (now - timedelta(seconds=2)).isoformat()

    detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="down",
        freshness_timeout_sec=40.0,
        duplicate_suppression_sec=10.0,
    )
    frame_shape = (600, 800, 3)

    # -------------------------------------------------------------------------
    # Case 7: Empty database lookup -> UNKNOWN
    # -------------------------------------------------------------------------
    sig_empty = detector.get_traffic_signal_state()
    assert sig_empty["state"] == "UNKNOWN"
    assert sig_empty["is_active_red"] is False

    # -------------------------------------------------------------------------
    # Case 6: Multiple transitions over time (GREEN -> RED -> GREEN -> RED)
    # -------------------------------------------------------------------------
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "GREEN", "received_at": t_minus_30})
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "RED", "received_at": t_minus_20})
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "GREEN", "received_at": t_minus_10})
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "RED", "received_at": t_minus_2})

    # Point-in-time check at t-15s (between RED at t-20s and GREEN at t-10s)
    t_crossing_15 = (now - timedelta(seconds=15)).isoformat()
    sig_at_15 = detector.get_traffic_signal_state(crossing_timestamp=t_crossing_15)
    assert sig_at_15["state"] == "RED"
    assert sig_at_15["is_active_red"] is True

    # Point-in-time check at t-5s (between GREEN at t-10s and RED at t-2s)
    t_crossing_5 = (now - timedelta(seconds=5)).isoformat()
    sig_at_5 = detector.get_traffic_signal_state(crossing_timestamp=t_crossing_5)
    assert sig_at_5["state"] == "GREEN"
    assert sig_at_5["is_active_red"] is False

    # -------------------------------------------------------------------------
    # Case 1: RED at crossing time, even if current signal is GREEN
    # -------------------------------------------------------------------------
    # Vehicle crosses at t_crossing_15 when signal was RED
    viol_case1 = detector.check_vehicle_crossing(
        track_id=1001,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        class_name="car",
        crossing_timestamp=t_crossing_15,
        is_live_stream=True,
        has_aligned_timeline=True,
    )
    assert viol_case1 is not None
    assert viol_case1["violation_type"] == "red_light"
    assert viol_case1["timestamp"] == t_crossing_15

    # -------------------------------------------------------------------------
    # Case 2: GREEN at crossing time, even if current signal is RED
    # -------------------------------------------------------------------------
    # Vehicle crosses at t_crossing_5 when signal was GREEN
    viol_case2 = detector.check_vehicle_crossing(
        track_id=1002,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        class_name="car",
        crossing_timestamp=t_crossing_5,
        is_live_stream=True,
        has_aligned_timeline=True,
    )
    assert viol_case2 is None  # Compliant!

    # -------------------------------------------------------------------------
    # Case 3: Offline prerecorded video without aligned timeline
    # -------------------------------------------------------------------------
    sig_offline = detector.get_traffic_signal_state(
        crossing_timestamp=t_crossing_15,
        is_live_stream=False,
        has_aligned_timeline=False,
    )
    assert sig_offline["state"] == "UNKNOWN"
    assert sig_offline["source"] == "unaligned_video"
    viol_case3 = detector.check_vehicle_crossing(
        track_id=1003,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        crossing_timestamp=t_crossing_15,
        is_live_stream=False,
        has_aligned_timeline=False,
    )
    assert viol_case3 is None  # Blocked from false positive!

    # -------------------------------------------------------------------------
    # Case 4: Stale signal telemetry (> freshness timeout)
    # -------------------------------------------------------------------------
    stale_detector = RedLightDetector(freshness_timeout_sec=5.0)
    sig_stale = stale_detector.get_traffic_signal_state(crossing_timestamp=now.isoformat())
    # t_minus_2 is 2s old, so let's check with crossing time 10s after t_minus_2
    t_after_10 = (now + timedelta(seconds=10)).isoformat()
    sig_stale_res = stale_detector.get_traffic_signal_state(crossing_timestamp=t_after_10)
    assert sig_stale_res["state"] == "STALE"
    assert sig_stale_res["is_active_red"] is False

    # -------------------------------------------------------------------------
    # Case 5: Future signal telemetry (received_at > crossing)
    # -------------------------------------------------------------------------
    t_way_past = (now - timedelta(seconds=50)).isoformat()
    # At t-50s, all inserted records are in the future relative to crossing!
    sig_future = detector.get_traffic_signal_state(crossing_timestamp=t_way_past)
    assert sig_future["state"] == "UNKNOWN"
    assert sig_future["is_active_red"] is False

    # -------------------------------------------------------------------------
    # Case 8: Reverse direction movement (upward when direction is down)
    # -------------------------------------------------------------------------
    viol_case8 = detector.check_vehicle_crossing(
        track_id=1008,
        prev_centroid=(400.0, 350.0),
        curr_centroid=(400.0, 250.0),  # upward
        frame_shape=frame_shape,
        crossing_timestamp=t_crossing_15,
    )
    assert viol_case8 is None

    # -------------------------------------------------------------------------
    # Case 9: Rapid repeated crossing by same track ID (debounced)
    # -------------------------------------------------------------------------
    viol_case9_first = detector.check_vehicle_crossing(
        track_id=1009,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        crossing_timestamp=t_crossing_15,
        current_time=100.0,
    )
    assert viol_case9_first is not None

    viol_case9_second = detector.check_vehicle_crossing(
        track_id=1009,
        prev_centroid=(400.0, 250.0),
        curr_centroid=(400.0, 350.0),
        frame_shape=frame_shape,
        crossing_timestamp=t_crossing_15,
        current_time=102.0,  # 2s later, well within 10s window
    )
    assert viol_case9_second is None

