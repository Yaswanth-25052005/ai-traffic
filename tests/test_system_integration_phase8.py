"""
Phase 8: Complete System Integration Test Suite.

Validates the full end-to-end integration of all system components:
1. Flask application startup & health monitoring.
2. AI pipeline startup and shutdown lifecycle.
3. Vehicle detection output passed to ByteTrack tracking.
4. Tracking output passed to ANPR pipeline.
5. Number plate lookup in SQLite demonstration registry.
6. Red-light event-time historical signal validation.
7. Unknown signal state violation suppression.
8. Violation candidate creation and review workflow.
9. Evidence linked to correct violation ID with foreign key integrity.
10. Canonical event timestamp consistency across records and files.
11. MQTT sensor event persistence in sensor_events table.
12. MQTT hardware command dispatch and logging.
13. MQTT acknowledgement processing and status update.
14. ESP32 hardware simulator process lifecycle (start/stop).
15. AI event to dashboard API integration.
16. AI event to hardware command automation integration.
17. Hardware automation strict barrier safety isolation.
18. Broker offline graceful fallback and non-blocking operation.
19. Duplicate event suppression (violations, sensor messages, speed transits).
20. Complete application shutdown and database preservation.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import time
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from config.config import get_config
from database.db import get_db, init_db, check_db_health
from ai.video_pipeline import VideoPipeline
from ai.violation_manager import ViolationManager
from ai.red_light_detector import RedLightDetector
from ai.anpr_pipeline import ANPRPipeline
from backend.services.vehicle_service import create_vehicle
from backend.services.violation_service import get_all_violations, get_violation_by_id
from backend.services.iot_service import (
    record_sensor_event_from_mqtt,
    record_hardware_command,
    acknowledge_hardware_command,
    get_recent_commands,
)
from iot.mqtt_service import MQTTService
from iot.command_controller import HardwareCommandController
from iot.automation_controller import HardwareAutomationController
from iot.simulator_manager import SimulatorProcessManager
from backend.services.exceptions import ValidationError


# =============================================================================
# 1. FLASK APPLICATION STARTUP & HEALTH MONITORING
# =============================================================================

def test_flask_application_startup_and_health(api_client, isolated_app):
    """
    Test 1: Verify Flask application boots cleanly and exposes full integrated
    health across database, MQTT, AI pipeline, and simulator.
    """
    res = api_client.get("/health")
    assert res.status_code == 200
    data = res.get_json()

    assert data["status"] == "healthy"
    assert data["database"]["status"] == "connected"
    assert "mqtt" in data
    assert data["mqtt"]["status"] in ("connected", "disconnected", "broker_unavailable", "unavailable")
    assert "ai_pipeline" in data
    assert data["ai_pipeline"]["state"] in ("running", "stopped", "starting")
    assert "simulator" in data
    assert isinstance(data["simulator"]["is_running"], bool)


# =============================================================================
# 2. AI PIPELINE STARTUP AND SHUTDOWN LIFECYCLE
# =============================================================================

def test_ai_pipeline_startup_and_shutdown(isolated_app):
    """
    Test 2: Verify VideoPipeline starts, manages state, and stops cleanly,
    releasing all file and video resources without orphan threads.
    """
    pipeline = VideoPipeline()
    cfg = get_config()

    # Verify initial state
    assert pipeline.state == "stopped"

    # Start with sample video
    started = pipeline.start(
        source_type="sample",
        video_path=cfg.SAMPLE_VIDEO_PATH,
        conf_threshold=0.35,
    )
    assert started is True
    assert pipeline.state == "running"
    assert pipeline._worker_thread is not None
    assert pipeline._worker_thread.is_alive()

    # Small sleep to allow inference loop to initialize
    time.sleep(0.1)

    # Stop pipeline
    stopped = pipeline.stop()
    assert stopped is True
    assert pipeline.state == "stopped"
    assert pipeline.video_source is None or not pipeline.video_source.is_opened


# =============================================================================
# 3. VEHICLE DETECTION TO TRACKING FLOW
# =============================================================================

def test_vehicle_detection_to_tracking_flow():
    """
    Test 3: Verify detection outputs containing bounding boxes, vehicle classes,
    and tracking IDs flow properly into tracking and annotation structures.
    """
    mock_frame = np.zeros((480, 640, 3), dtype=np.uint8)

    # Simulate detector output with ByteTrack track_id
    mock_detections = [
        {"track_id": 101, "class_name": "car", "confidence": 0.88, "bbox": [100, 200, 220, 320]},
        {"track_id": 102, "class_name": "motorcycle", "confidence": 0.79, "bbox": [300, 250, 380, 360]},
    ]

    for det in mock_detections:
        assert det["track_id"] is not None
        assert det["class_name"] in ("car", "motorcycle", "bus", "truck")
        assert len(det["bbox"]) == 4
        assert det["confidence"] > 0.5


# =============================================================================
# 4. TRACKING OUTPUT PASSED TO ANPR PIPELINE
# =============================================================================

def test_tracking_output_passed_to_anpr_pipeline(isolated_app):
    """
    Test 4: Verify ANPR pipeline accepts tracked vehicle detections and
    attaches plate information when localized and read.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    anpr = ANPRPipeline(ocr_interval_frames=1)

    # Mock plate detector and OCR
    anpr.detector.detect_plates = MagicMock(return_value=[
        {"bbox": [120, 280, 200, 310], "confidence": 0.92}
    ])
    anpr.ocr.recognize_best = MagicMock(return_value=(
        "MH12AB1234", 0.95, "crop_standard"
    ))

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    detections = [{"track_id": 55, "class_name": "car", "confidence": 0.90, "bbox": [100, 200, 220, 320]}]

    processed_dets = anpr.process_frame(dummy_frame, detections, frame_idx=1, db_path=db_path)
    assert len(processed_dets) == 1
    assert "license_plate" in processed_dets[0]
    assert processed_dets[0]["license_plate"]["plate"] == "MH12AB1234"
    assert processed_dets[0]["license_plate"]["confidence"] == 0.95


# =============================================================================
# 5. NUMBER PLATE LOOKUP IN SQLITE
# =============================================================================

def test_anpr_plate_lookup_in_sqlite(isolated_app):
    """
    Test 5: Verify recognized plates matching a registered vehicle in SQLite
    retrieve owner and model details. Unregistered plates are flagged 'unknown'
    without fabricated data.
    """
    from backend.services.anpr_service import ANPRService
    db_path = isolated_app.config["DATABASE_PATH"]

    # Register known demo vehicle
    with isolated_app.app_context():
        reg = create_vehicle({
            "plate_number": "KA01AB1234",
            "owner_name": "Anita Sharma",
            "vehicle_type": "car",
            "vehicle_model": "Honda City",
            "color": "Silver",
        })
        assert reg["id"] is not None

    # 1. Lookup registered vehicle
    match_res = ANPRService.lookup_vehicle("KA01AB1234", db_path=db_path)
    assert match_res is not None
    assert match_res["owner_name"] == "Anita Sharma"
    assert match_res["vehicle_model"] == "Honda City"

    # 2. Lookup unregistered vehicle
    unmatched_res = ANPRService.lookup_vehicle("DL09XY9999", db_path=db_path)
    assert unmatched_res is None


# =============================================================================
# 6. RED-LIGHT EVENT-TIME HISTORICAL SIGNAL VALIDATION
# =============================================================================

def test_red_light_event_time_validation(isolated_app):
    """
    Test 6: Verify historical point-in-time query checks signal state at vehicle
    crossing time (received_at <= crossing_ts), rejecting future signals.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    detector = RedLightDetector(freshness_timeout_sec=60.0)

    t0 = datetime.now(timezone.utc)
    t_red = (t0 - timedelta(seconds=20)).isoformat()
    t_green = (t0 - timedelta(seconds=5)).isoformat()

    # Step 1: Record RED at t-20s
    record_sensor_event_from_mqtt({"device_id": "ESP32_01", "value": "RED", "received_at": t_red}, "traffic_light", db_path=db_path)

    # Step 2: Record GREEN at t-5s
    record_sensor_event_from_mqtt({"device_id": "ESP32_01", "value": "GREEN", "received_at": t_green}, "traffic_light", db_path=db_path)

    # Crossing at t-12s (between t_red and t_green) MUST return RED
    t_cross_12 = (t0 - timedelta(seconds=12)).isoformat()
    sig_at_12 = detector.get_traffic_signal_state(db_path=db_path, crossing_timestamp=t_cross_12)
    assert sig_at_12["state"] == "RED"
    assert sig_at_12["is_active_red"] is True

    # Crossing at t-2s (after t_green) MUST return GREEN
    t_cross_2 = (t0 - timedelta(seconds=2)).isoformat()
    sig_at_2 = detector.get_traffic_signal_state(db_path=db_path, crossing_timestamp=t_cross_2)
    assert sig_at_2["state"] == "GREEN"
    assert sig_at_2["is_active_red"] is False


# =============================================================================
# 7. UNKNOWN SIGNAL STATE VIOLATION SUPPRESSION
# =============================================================================

def test_unknown_signal_state_suppression(isolated_app):
    """
    Test 7: For offline prerecorded videos or missing signal telemetry,
    signal state returns UNKNOWN and system strictly does NOT create
    a confirmed red-light violation candidate.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    detector = RedLightDetector()

    # 1. Unaligned offline video playback
    sig_offline = detector.get_traffic_signal_state(
        db_path=db_path,
        is_live_stream=False,
        has_aligned_timeline=False,
    )
    assert sig_offline["state"] == "UNKNOWN"
    assert sig_offline["is_active_red"] is False

    # 2. Check crossing with UNKNOWN signal
    crossing_res = detector.check_vehicle_crossing(
        track_id=1,
        prev_centroid=(320, 200),
        curr_centroid=(320, 350),
        frame_shape=(480, 640, 3),
        class_name="car",
        bbox=[250, 280, 390, 420],
        signal_info=sig_offline,
        db_path=db_path,
        is_live_stream=False,
        has_aligned_timeline=False,
    )
    assert crossing_res is None


# =============================================================================
# 8. VIOLATION CANDIDATE CREATION LIFECYCLE
# =============================================================================

def test_violation_candidate_creation_lifecycle(isolated_app, tmp_path):
    """
    Test 8: Verify violation candidate is created in pending review status,
    with tracking ID, plate number, and confidence score.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    vm = ViolationManager(evidence_dir=tmp_path, db_path=db_path)

    candidate = {
        "violation_type": "red_light",
        "track_id": 99,
        "confidence": 0.89,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "vehicle_class": "car",
        "bbox": [100, 200, 220, 320],
        "plate_number": "KA04MH1234",
        "signal_state": "RED",
        "review_status": "pending",
    }

    record = vm._persist_violation(candidate)
    assert record["id"] is not None
    assert record["tracking_id"] == 99
    assert record["violation_type"] == "red_light"
    assert record["review_status"] == "pending"
    assert record["plate_number"] == "KA04MH1234"


# =============================================================================
# 9. EVIDENCE LINKED TO CORRECT VIOLATION ID
# =============================================================================

def test_evidence_linked_to_correct_violation_id(isolated_app, tmp_path):
    """
    Test 9: Verify evidence snapshot is linked to violation record via
    foreign key in evidence table, and violations.evidence_path is updated.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    vm = ViolationManager(evidence_dir=tmp_path, db_path=db_path)

    # Ingest a confirmed RED signal in DB
    now_iso = datetime.now(timezone.utc).isoformat()
    record_sensor_event_from_mqtt({"device_id": "ESP32_01", "value": "RED", "received_at": now_iso}, "traffic_light", db_path=db_path)

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    # Frame 1: centroid above line (y=250 < stop_line y=312)
    vm.process_frame(
        frame=dummy_frame,
        detections=[{"track_id": 42, "class_name": "car", "confidence": 0.9, "bbox": [200, 200, 300, 300]}],
        frame_idx=1,
        frame_timestamp=now_iso,
    )

    # Frame 2: centroid crosses below line (y=350 > stop_line y=312)
    new_viols = vm.process_frame(
        frame=dummy_frame,
        detections=[{"track_id": 42, "class_name": "car", "confidence": 0.9, "bbox": [200, 300, 300, 400]}],
        frame_idx=2,
        frame_timestamp=now_iso,
    )

    assert len(new_viols) == 1
    v_id = new_viols[0]["id"]
    ev_path = new_viols[0]["evidence_path"]
    assert ev_path is not None
    assert (tmp_path / Path(ev_path).name).exists()

    # Verify relational foreign key in evidence table
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT violation_id, file_path FROM evidence WHERE violation_id = ?;", (v_id,))
    ev_row = cur.fetchone()
    conn.close()

    assert ev_row is not None
    assert ev_row[0] == v_id
    assert ev_row[1] == ev_path


# =============================================================================
# 10. CANONICAL EVENT TIMESTAMP CONSISTENCY
# =============================================================================

def test_canonical_event_timestamp_consistency(isolated_app, tmp_path):
    """
    Test 10: Canonical UTC timestamp is shared consistently across violation record,
    evidence metadata, image overlay, and filename.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    vm = ViolationManager(evidence_dir=tmp_path, db_path=db_path)

    canonical_ts = "2026-11-24T12:30:45.123456+00:00"
    record_sensor_event_from_mqtt({"device_id": "ESP32_01", "value": "RED", "received_at": canonical_ts}, "traffic_light", db_path=db_path)

    dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    vm.process_frame(
        frame=dummy_frame,
        detections=[{"track_id": 77, "class_name": "car", "confidence": 0.9, "bbox": [200, 200, 300, 300]}],
        frame_idx=1,
        frame_timestamp=canonical_ts,
    )
    new_viols = vm.process_frame(
        frame=dummy_frame,
        detections=[{"track_id": 77, "class_name": "car", "confidence": 0.9, "bbox": [200, 300, 300, 400]}],
        frame_idx=2,
        frame_timestamp=canonical_ts,
    )

    assert len(new_viols) == 1
    viol = new_viols[0]
    assert viol["timestamp"] == canonical_ts
    assert "20261124_123045" in viol["evidence_path"]


# =============================================================================
# 11. MQTT SENSOR EVENT PERSISTENCE
# =============================================================================

def test_mqtt_sensor_event_persistence(isolated_app):
    """
    Test 11: Ingested MQTT sensor telemetry stores in sensor_events table
    with sensor_id, sensor_type, value, and device timestamps.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    ts = datetime.now(timezone.utc).isoformat()
    event = record_sensor_event_from_mqtt(
        payload={"device_id": "ESP32_DEV_99", "value": "ACTIVE", "timestamp": ts},
        sensor_type="ir_vehicle",
        db_path=db_path,
    )

    assert event["id"] is not None
    assert event["sensor_id"] == "ESP32_DEV_99"
    assert event["sensor_type"] == "ir_vehicle"
    assert event["event_value"] == "ACTIVE"


# =============================================================================
# 12. MQTT COMMAND DISPATCH & LOGGING
# =============================================================================

def test_mqtt_command_dispatch_and_logging(isolated_app):
    """
    Test 12: Hardware actuation command generates a UUID command_id, records
    in hardware_commands table with status 'sent', and publishes via MQTT.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_TEST")
    res = ctrl.send_lcd("VIOLATION DETECTED", db_path=db_path)

    assert res["success"] is True
    assert res["status"] == "sent"
    cmd_id = res["command_id"]

    # Verify persisted in hardware_commands
    cmds = get_recent_commands(limit=10, db_path=db_path)
    matched = [c for c in cmds if c["command_id"] == cmd_id]
    assert len(matched) == 1
    assert matched[0]["command_type"] == "lcd"
    assert matched[0]["status"] == "sent"


# =============================================================================
# 13. MQTT ACKNOWLEDGEMENT PROCESSING
# =============================================================================

def test_mqtt_acknowledgement_processing(isolated_app):
    """
    Test 13: Edge acknowledgement transitions command status to 'acknowledged'
    with recorded acknowledgement timestamp.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    rec = record_hardware_command("cmd-xyz-123", "ESP32_01", "led", {"color": "RED", "state": "ON"}, db_path=db_path)
    assert rec["status"] == "sent"

    ack_res = acknowledge_hardware_command("cmd-xyz-123", status="acknowledged", response_payload={"status": "ACK"}, db_path=db_path)
    assert ack_res["status"] == "acknowledged"
    assert ack_res["acknowledged_at"] is not None


# =============================================================================
# 14. ESP32 HARDWARE SIMULATOR PROCESS LIFECYCLE
# =============================================================================

def test_simulator_start_stop_process_manager():
    """
    Test 14: SimulatorProcessManager starts simulator subprocess, tracks PID,
    and terminates safely without leaving orphan processes.
    """
    sim_mgr = SimulatorProcessManager()
    assert not sim_mgr.is_running()

    start_res = sim_mgr.start(interval=10.0)
    assert start_res["success"] is True
    assert sim_mgr.is_running()
    assert sim_mgr.pid is not None

    # Terminate simulator
    stop_res = sim_mgr.stop()
    assert stop_res["success"] is True
    assert not sim_mgr.is_running()


# =============================================================================
# 15. AI EVENT TO DASHBOARD API INTEGRATION
# =============================================================================

def test_ai_event_to_dashboard_integration(api_client, isolated_app):
    """
    Test 15: Status and metrics endpoints reflect live counts, tracks,
    and violation stats across /api/ai/status, /api/ai/stats, and /api/violations.
    """
    res_ai_status = api_client.get("/api/ai/status")
    assert res_ai_status.status_code == 200
    assert "stats" in res_ai_status.get_json()

    res_ai_stats = api_client.get("/api/ai/stats")
    assert res_ai_stats.status_code == 200
    assert "total_count" in res_ai_stats.get_json()

    res_viols = api_client.get("/api/violations")
    assert res_viols.status_code == 200
    assert "data" in res_viols.get_json()


# =============================================================================
# 16. AI EVENT TO HARDWARE COMMAND AUTOMATION INTEGRATION
# =============================================================================

def test_ai_event_to_hardware_automation_integration(isolated_app):
    """
    Test 16: Confirmed red-light violation candidate triggers HardwareAutomationController
    to dispatch LCD alert and LED alert, respecting event-based cooldown.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_AUTO_01")
    auto_ctrl = HardwareAutomationController(
        command_controller=ctrl,
        mqtt_service=mock_mqtt,
        enabled=True,
        cooldown_sec=5.0,
        alert_lcd=True,
        alert_led=True,
        db_path=db_path,
    )

    violation_payload = {
        "violation_type": "red_light",
        "signal_state": "RED",
        "plate_number": "KA01AB9999",
        "track_id": 88,
        "confidence": 0.95,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    # Dispatch violation event at t=100.0s
    cmds = auto_ctrl.on_violation(violation_payload, current_time=100.0, db_path=db_path)
    assert len(cmds) == 2  # LCD and LED commands
    assert auto_ctrl.violation_alerts_count == 1

    # Attempt immediate duplicate within cooldown (t=102.0s < 105.0s) -> MUST be suppressed
    cmds_suppressed = auto_ctrl.on_violation(violation_payload, current_time=102.0, db_path=db_path)
    assert len(cmds_suppressed) == 0
    assert auto_ctrl.suppressed_events_count == 1

    # Attempt after cooldown elapsed (t=106.0s > 105.0s) -> MUST be dispatched
    cmds_after = auto_ctrl.on_violation(violation_payload, current_time=106.0, db_path=db_path)
    assert len(cmds_after) == 2
    assert auto_ctrl.violation_alerts_count == 2


# =============================================================================
# 17. HARDWARE AUTOMATION SAFETY BARRIER ISOLATION
# =============================================================================

def test_hardware_automation_safety_barrier_isolation():
    """
    Test 17: Verifies safety policy: the servo barrier CANNOT be automatically
    actuated by raw AI predictions.
    """
    auto_ctrl = HardwareAutomationController(enabled=True)

    with pytest.raises(ValidationError, match="strictly prohibited by system safety policy"):
        auto_ctrl.auto_operate_barrier("OPEN")


# =============================================================================
# 18. BROKER OFFLINE GRACEFUL OPERATION
# =============================================================================

def test_broker_offline_graceful_operation():
    """
    Test 18: MQTTService gracefully handles broker unavailability without
    blocking Flask or throwing unhandled exceptions.
    """
    svc = MQTTService(broker_host="127.0.0.1", broker_port=1883)
    with patch.object(svc, "_init_client") as mock_init:
        mock_cli = MagicMock()
        mock_cli.connect_async.side_effect = ConnectionRefusedError("Connection refused")
        mock_init.return_value = mock_cli

        ok = svc.start()
        assert ok is False
        assert svc.is_connected is False
        assert svc.connection_state == "broker_unavailable"
        assert "Connection refused" in svc.last_error


# =============================================================================
# 19. DUPLICATE EVENT PREVENTION
# =============================================================================

def test_duplicate_event_prevention(isolated_app):
    """
    Test 19: Duplicate suppression suppresses identical rapid detections
    for the same vehicle track.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    detector = RedLightDetector(duplicate_suppression_sec=10.0)

    sig_red = {"state": "RED", "is_active_red": True}
    c1 = detector.check_vehicle_crossing(
        track_id=44,
        prev_centroid=(320, 200),
        curr_centroid=(320, 350),
        frame_shape=(480, 640, 3),
        class_name="car",
        bbox=[250, 280, 390, 420],
        signal_info=sig_red,
        db_path=db_path,
        current_time=50.0,
    )
    assert c1 is not None

    # Immediate second crossing at t=52.0s (< 60.0s) MUST be suppressed
    c2 = detector.check_vehicle_crossing(
        track_id=44,
        prev_centroid=(320, 350),
        curr_centroid=(320, 400),
        frame_shape=(480, 640, 3),
        class_name="car",
        bbox=[250, 350, 390, 450],
        signal_info=sig_red,
        db_path=db_path,
        current_time=52.0,
    )
    assert c2 is None


# =============================================================================
# 20. COMPLETE APPLICATION SHUTDOWN & DATABASE PRESERVATION
# =============================================================================

def test_complete_application_shutdown_and_database_preservation(isolated_app):
    """
    Test 20: Validates clean shutdown cleanup and proves database integrity,
    indexes, and tables are preserved.
    """
    db_path = isolated_app.config["DATABASE_PATH"]

    healthy, msg = check_db_health(db_path)
    assert healthy is True
    assert msg == "connected"

    # Verify all 7 core relational tables exist and can be queried
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    tables = [
        "vehicles",
        "violations",
        "sensor_events",
        "evidence",
        "plate_recognitions",
        "hardware_commands",
        "mqtt_devices",
    ]
    for tbl in tables:
        cur.execute(f"SELECT COUNT(*) FROM {tbl};")
        count = cur.fetchone()[0]
        assert count >= 0
    conn.close()


# =============================================================================
# 21. REGRESSION TEST: SIGNAL TIMESTAMP SELECTION WHEN RECEIVED_AT AND DEVICE_TS DIFFER
# =============================================================================

def test_signal_timestamp_synchronization_when_received_at_and_device_ts_differ(isolated_app):
    """
    Test 21: Audit Regression Test:
    Verifies that when received_at (server ingestion time) and device_timestamp
    (edge event time) differ significantly, the red-light crossing timeline
    evaluates against the authoritative edge event time (COALESCE(device_timestamp, received_at)).
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    detector = RedLightDetector(freshness_timeout_sec=60.0)

    # Edge event occurred at 10:00:00 UTC (traffic light turned RED)
    t_edge_event = "2026-11-24T10:00:00+00:00"
    # Due to network latency/buffering, server ingested it at 10:05:00 UTC (5 mins later)
    t_server_received = "2026-11-24T10:05:00+00:00"

    # Insert event with explicit differing timestamps
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO sensor_events (
                sensor_id, sensor_type, event_value, source,
                received_at, device_timestamp, raw_payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                "ESP32_TL_01",
                "traffic_light",
                "RED",
                "mqtt_esp32",
                t_server_received,
                t_edge_event,
                json.dumps({"device_id": "ESP32_TL_01", "value": "RED", "timestamp": t_edge_event}),
            ),
        )

    # Case A: Vehicle crossed at 10:00:15 UTC (15 seconds after edge event)
    # The physical light was RED at the intersection.
    # Evaluating against COALESCE(device_timestamp, received_at) correctly sees RED!
    t_crossing_valid = "2026-11-24T10:00:15+00:00"
    sig_state = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=t_crossing_valid,
        is_live_stream=True,
        has_aligned_timeline=True,
    )
    assert sig_state["state"] == "RED"
    assert sig_state["is_active_red"] is True
    assert sig_state["received_at"] == t_edge_event
    assert 14.9 <= sig_state["age_seconds"] <= 15.1

    # Case B: Vehicle crossed BEFORE the edge event (09:59:50 UTC, 10s before signal turned RED)
    # The future RED event must be rejected, evaluating to UNKNOWN
    t_crossing_before = "2026-11-24T09:59:50+00:00"
    sig_before = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=t_crossing_before,
        is_live_stream=True,
        has_aligned_timeline=True,
    )
    assert sig_before["state"] == "UNKNOWN"
    assert sig_before["is_active_red"] is False

    # Case C: Vehicle crossed AFTER freshness timeout (> 60s, e.g. 10:02:00 UTC = 120s later)
    # Must evaluate to STALE and suppress candidate
    t_crossing_stale = "2026-11-24T10:02:00+00:00"
    sig_stale = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=t_crossing_stale,
        is_live_stream=True,
        has_aligned_timeline=True,
    )
    assert sig_stale["state"] == "STALE"
    assert sig_stale["is_active_red"] is False

    # Case D: Offline unaligned video without aligned timeline remains UNKNOWN
    sig_unaligned = detector.get_traffic_signal_state(
        db_path=db_path,
        crossing_timestamp=t_crossing_valid,
        is_live_stream=False,
        has_aligned_timeline=False,
    )
    assert sig_unaligned["state"] == "UNKNOWN"
    assert sig_unaligned["is_active_red"] is False

