"""
Unit and integration tests for Phase 10: Physical ESP32 DevKit V1 MQTT Integration.

Verifies:
1. Physical device ID (ESP32_TRAFFIC_01) and simulator device ID (SIMULATOR_ESP32_01) separation.
2. Hardware timestamp_ms precision handling and 32-bit unsigned millis() rollover logic.
3. Physical IR sensor payload parsing (using 'event' key instead of 'value').
4. Physical telemetry normalization (uptime, free_heap, rssi, vehicle_count).
5. Dynamic traffic-light synchronization from physical telemetry broadcast with deduplication.
6. Command controller targeting physical ESP32 and resilient ACK parsing.
7. Data isolation between physical device and simulator in SQLite.
"""

from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

import config.config
from config.config import get_config
from iot.speed_estimator import SpeedEstimator
from iot.command_controller import HardwareCommandController
from iot.mqtt_service import MQTTService
from database.db import get_db_context
from backend.services.iot_service import (
    record_sensor_event_from_mqtt,
    get_recent_iot_events,
    get_recent_commands,
)


@pytest.fixture
def isolated_db(tmp_path: Path):
    """Fixture providing an isolated SQLite database initialized with the schema."""
    from database.db import init_db
    from app import create_app

    db_file = tmp_path / "test_phase10.db"
    test_app = create_app("testing")
    test_app.config["DATABASE_PATH"] = db_file
    with test_app.app_context():
        init_db(test_app, db_path=db_file)
        yield str(db_file)


# =============================================================================
# 1. CONFIGURATION & DEVICE IDENTITY SEPARATION
# =============================================================================

def test_config_physical_and_simulator_device_separation():
    """Verify PHYSICAL_DEVICE_ID and SIMULATOR_DEVICE_ID are separated and configurable."""
    cfg = get_config()
    assert hasattr(cfg, "PHYSICAL_DEVICE_ID")
    assert cfg.PHYSICAL_DEVICE_ID == "ESP32_TRAFFIC_01"
    assert hasattr(cfg, "SIMULATOR_DEVICE_ID")
    assert cfg.SIMULATOR_DEVICE_ID == "SIMULATOR_ESP32_01"
    assert cfg.PHYSICAL_DEVICE_ID != cfg.SIMULATOR_DEVICE_ID


def test_config_env_overrides():
    """Verify environment variables override default broker and device IDs."""
    with patch.dict("os.environ", {
        "PHYSICAL_DEVICE_ID": "CUSTOM_ESP32",
        "SIMULATOR_DEVICE_ID": "CUSTOM_SIM",
        "MQTT_BROKER": "192.168.29.141",
        "MQTT_PORT": "1884",
    }):
        importlib.reload(config.config)
        cfg = config.config.get_config()
        assert cfg.PHYSICAL_DEVICE_ID == "CUSTOM_ESP32"
        assert cfg.SIMULATOR_DEVICE_ID == "CUSTOM_SIM"
        assert cfg.MQTT_BROKER == "192.168.29.141"
        assert cfg.MQTT_PORT == 1884

    # Restore default configuration
    importlib.reload(config.config)


# =============================================================================
# 2. SPEED ESTIMATOR HARDWARE MILLISECOND TIMESTAMPS
# =============================================================================

def test_speed_estimator_hardware_timestamp_ms():
    """
    Verify speed estimation with physical ESP32 timestamp_ms values.
    Observed real audit payloads:
    IR1: timestamp_ms=184826
    IR2: timestamp_ms=187900
    Delta = 3074 ms = 3.074 s
    At 5.0m distance: 5.0 / 3.074 = 1.6265 m/s = 5.86 km/h
    """
    estimator = SpeedEstimator(distance_meters=5.0)

    # Beam 1
    res1 = estimator.process_ir_event(
        sensor="ir1",
        value="ACTIVE",
        device_id="ESP32_TRAFFIC_01",
        timestamp_ms=184826,
    )
    assert res1["status"] == "entry_recorded"
    assert res1["sensor"] == "ir1"
    assert res1["is_simulated"] is False

    # Beam 2
    res2 = estimator.process_ir_event(
        sensor="ir2",
        value="ACTIVE",
        device_id="ESP32_TRAFFIC_01",
        timestamp_ms=187900,
    )
    assert res2["status"] == "calculated"
    assert pytest.approx(res2["time_diff_sec"], rel=1e-3) == 3.074
    assert pytest.approx(res2["speed_mps"], rel=1e-2) == 1.626
    assert pytest.approx(res2["speed_kmph"], rel=1e-2) == 5.86
    assert res2["is_simulated"] is False


def test_speed_estimator_millis_32bit_rollover():
    """
    Verify ESP32 millis() 32-bit unsigned rollover (~49.7 days) is handled cleanly.
    T1 near max: 4,294,967,000 ms
    T2 wrapped: 2,705 ms
    Elapsed should be (4294967296 - 4294967000) + 2705 = 296 + 2705 = 3001 ms ~ 3.0 s
    """
    estimator = SpeedEstimator(distance_meters=10.0)

    res1 = estimator.process_ir_event(
        sensor="ir1",
        value="ACTIVE",
        device_id="ESP32_TRAFFIC_01",
        timestamp_ms=4294967000,
    )
    assert res1["status"] == "entry_recorded"

    res2 = estimator.process_ir_event(
        sensor="ir2",
        value="ACTIVE",
        device_id="ESP32_TRAFFIC_01",
        timestamp_ms=2705,
    )
    assert res2["status"] == "calculated"
    assert 2.99 <= res2["time_diff_sec"] <= 3.01
    assert pytest.approx(res2["speed_mps"], rel=1e-2) == 10.0 / 3.001


def test_speed_estimator_invalid_timestamp_ms_rejection():
    """Verify negative or zero delta times with hardware timestamps are rejected."""
    estimator = SpeedEstimator(distance_meters=5.0)

    estimator.process_ir_event("ir1", "ACTIVE", "ESP32_TRAFFIC_01", timestamp_ms=200000)
    # T2 earlier than T1 without rollover
    res = estimator.process_ir_event("ir2", "ACTIVE", "ESP32_TRAFFIC_01", timestamp_ms=100000)
    assert res["status"] == "invalid_timing"
    assert "zero or negative" in res["message"].lower()


def test_speed_estimator_fallback_when_timestamp_ms_omitted():
    """Verify fallback to monotonic clock when timestamp_ms is not provided."""
    estimator = SpeedEstimator(distance_meters=5.0)

    res1 = estimator.process_ir_event("ir1", "ACTIVE", "SIM_01", mono_time=100.0)
    assert res1["status"] == "entry_recorded"

    res2 = estimator.process_ir_event("ir2", "ACTIVE", "SIM_01", mono_time=102.0)
    assert res2["status"] == "calculated"
    assert pytest.approx(res2["time_diff_sec"], abs=0.01) == 2.0
    assert pytest.approx(res2["speed_mps"], abs=0.01) == 2.5
    assert pytest.approx(res2["speed_kmph"], abs=0.01) == 9.0
    assert res2["is_simulated"] is True


# =============================================================================
# 3. MQTT SERVICE PHYSICAL PAYLOAD PARSING
# =============================================================================

def test_mqtt_service_physical_ir_payload_with_event_and_timestamp_ms(isolated_db):
    """
    Verify MQTTService._handle_ir_sensor parses physical ESP32 payloads:
    - uses 'event': 'ACTIVE'
    - uses 'timestamp_ms'
    - marks source as 'mqtt_esp32'
    """
    svc = MQTTService(db_path=isolated_db)

    ir1_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "sensor": "IR1",
        "event": "ACTIVE",
        "timestamp_ms": 184826,
    }
    ir2_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "sensor": "IR2",
        "event": "ACTIVE",
        "timestamp_ms": 187900,
    }

    # Beam 1
    svc._handle_ir_sensor("ir1", "ESP32_TRAFFIC_01", ir1_payload)

    # Beam 2
    svc._handle_ir_sensor("ir2", "ESP32_TRAFFIC_01", ir2_payload)

    # Check database records
    events = get_recent_iot_events(limit=10, db_path=isolated_db)
    assert len(events) >= 3  # 2 IR events + 1 speed_sensor event

    speed_events = [e for e in events if e["sensor_type"] == "speed_sensor"]
    assert len(speed_events) == 1
    speed_evt = speed_events[0]

    assert speed_evt["source"] == "mqtt_esp32"
    assert speed_evt["sensor_id"] == "ESP32_TRAFFIC_01"
    raw_payload = json.loads(speed_evt["raw_payload"])
    assert raw_payload["is_simulated"] is False
    assert raw_payload["source"] == "mqtt_esp32"
    assert raw_payload["timestamp_ms"] == 187900
    assert pytest.approx(raw_payload["speed_kmph"], rel=1e-2) == 5.86


def test_mqtt_service_physical_telemetry_and_signal_sync(isolated_db):
    """
    Verify physical telemetry payload normalization and dynamic signal synchronization:
    Payload: {"device_id":"ESP32_TRAFFIC_01","rssi":-46,"uptime":190,"free_heap":224268,"vehicle_count":3,"signal":"RED"}
    """
    svc = MQTTService(db_path=isolated_db)
    telemetry_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "rssi": -46,
        "uptime": 190,
        "free_heap": 224268,
        "vehicle_count": 3,
        "signal": "RED",
    }

    svc._handle_telemetry("ESP32_TRAFFIC_01", telemetry_payload)

    # Check in-memory state
    assert "ESP32_TRAFFIC_01" in svc.active_devices
    dev = svc.active_devices["ESP32_TRAFFIC_01"]
    assert dev["telemetry"]["uptime"] == 190
    assert dev["telemetry"]["uptime_sec"] == 190
    assert dev["telemetry"]["free_heap"] == 224268
    assert dev["telemetry"]["free_heap_bytes"] == 224268
    assert dev["telemetry"]["rssi"] == -46
    assert dev["telemetry"]["vehicle_count"] == 3

    # Check traffic light sync
    assert svc.active_traffic_light == "RED"

    # Check SQLite recorded signal event
    events = get_recent_iot_events(limit=5, db_path=isolated_db)
    tl_events = [e for e in events if e["sensor_type"] == "traffic_light"]
    assert len(tl_events) == 1
    assert tl_events[0]["event_value"] == "RED"


def test_mqtt_service_telemetry_signal_deduplication(isolated_db):
    """Verify repeated telemetry with identical signal state does not create duplicate events."""
    svc = MQTTService(db_path=isolated_db)
    payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "rssi": -48,
        "uptime": 200,
        "free_heap": 224000,
        "signal": "RED",
    }

    # First telemetry packet
    svc._handle_telemetry("ESP32_TRAFFIC_01", payload)
    events1 = [e for e in get_recent_iot_events(limit=10, db_path=isolated_db) if e["sensor_type"] == "traffic_light"]
    assert len(events1) == 1

    # Second telemetry packet with SAME signal
    payload["uptime"] = 205
    svc._handle_telemetry("ESP32_TRAFFIC_01", payload)
    events2 = [e for e in get_recent_iot_events(limit=10, db_path=isolated_db) if e["sensor_type"] == "traffic_light"]
    assert len(events2) == 1  # No duplicate recorded

    # Third telemetry packet with CHANGED signal
    payload["uptime"] = 210
    payload["signal"] = "GREEN"
    svc._handle_telemetry("ESP32_TRAFFIC_01", payload)
    assert svc.active_traffic_light == "GREEN"
    events3 = [e for e in get_recent_iot_events(limit=10, db_path=isolated_db) if e["sensor_type"] == "traffic_light"]
    assert len(events3) == 2


def test_mqtt_service_physical_status_online(isolated_db):
    """Verify physical ESP32 status message registers device online."""
    svc = MQTTService(db_path=isolated_db)
    status_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "status": "ONLINE",
    }

    svc._handle_status("ESP32_TRAFFIC_01", status_payload)

    assert "ESP32_TRAFFIC_01" in svc.active_devices
    assert svc.active_devices["ESP32_TRAFFIC_01"]["status"] == "online"


# =============================================================================
# 4. COMMAND CONTROLLER TARGETING & ACK HANDLING
# =============================================================================

def test_command_controller_defaults_to_physical_device():
    """Verify HardwareCommandController defaults to PHYSICAL_DEVICE_ID."""
    ctrl = HardwareCommandController()
    assert ctrl.default_device_id == "ESP32_TRAFFIC_01"


def test_command_controller_resilient_ack_handling(isolated_db):
    """Verify ACK handler accepts various firmware status keywords (executed, ok, ack, done)."""
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_TRAFFIC_01")

    # Dispatch command to record in DB
    cmd = ctrl.send_lcd("TEST MSG", db_path=isolated_db)
    cmd_id = cmd["command_id"]

    # 1. ACK with status="executed"
    res1 = ctrl.handle_acknowledgement({"command_id": cmd_id, "status": "executed"}, db_path=isolated_db)
    assert res1 is not None
    assert res1["status"] == "acknowledged"

    # 2. ACK with status="ok"
    res2 = ctrl.handle_acknowledgement({"command_id": cmd_id, "status": "ok"}, db_path=isolated_db)
    assert res2 is not None
    assert res2["status"] == "acknowledged"

    # 3. ACK with status="failed"
    res3 = ctrl.handle_acknowledgement({"command_id": cmd_id, "status": "failed"}, db_path=isolated_db)
    assert res3 is not None
    assert res3["status"] == "failed"


# =============================================================================
# 5. DATA ISOLATION: SIMULATOR VS PHYSICAL ESP32
# =============================================================================

def test_data_isolation_between_physical_and_simulator(isolated_db):
    """Verify events from physical ESP32 and simulator are correctly tagged with distinct sources."""
    svc = MQTTService(db_path=isolated_db)

    # Physical event
    svc._handle_ir_sensor(
        sensor="ir1",
        device_id="ESP32_TRAFFIC_01",
        payload={"device_id": "ESP32_TRAFFIC_01", "event": "ACTIVE", "timestamp_ms": 1000},
    )

    # Simulator event
    svc._handle_ir_sensor(
        sensor="ir1",
        device_id="SIMULATOR_ESP32_01",
        payload={"device_id": "SIMULATOR_ESP32_01", "event": "ACTIVE", "is_simulated": True},
    )

    events = get_recent_iot_events(limit=10, db_path=isolated_db)
    phys_event = next(e for e in events if e["sensor_id"] == "ESP32_TRAFFIC_01")
    sim_event = next(e for e in events if e["sensor_id"] == "SIMULATOR_ESP32_01")

    assert phys_event["source"] == "mqtt_esp32"
    assert sim_event["source"] == "simulation"


# =============================================================================
# 6. SERVO BARRIER HARDWARE INTEGRATION & ACKNOWLEDGEMENT TESTS
# =============================================================================

def test_barrier_command_publish_format_and_esp32_ack(isolated_db):
    """
    Verify barrier OPEN command publishes expected MQTT topic and payload,
    and processes the physical ESP32 acknowledgement:
    Topic: traffic/esp32/control/barrier
    ACK: {"device_id":"ESP32_TRAFFIC_01","command_id":"...","status":"ACKNOWLEDGED","message":"BARRIER OPEN"}
    """
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_TRAFFIC_01")

    # 1. Dispatch barrier OPEN
    res = ctrl.send_barrier("OPEN", db_path=isolated_db)
    assert res["success"] is True
    cmd_id = res["command_id"]
    assert res["topic"] == "traffic/esp32/control/barrier"
    assert res["target_device"] == "ESP32_TRAFFIC_01"
    assert res["payload"]["command"] == "SET_BARRIER"
    assert res["payload"]["action"] == "OPEN"

    # Verify MQTT publish call
    mock_mqtt.publish.assert_called_once()
    pub_topic, pub_payload = mock_mqtt.publish.call_args[0]
    assert pub_topic == "traffic/esp32/control/barrier"
    assert pub_payload["command_id"] == cmd_id
    assert pub_payload["target_device"] == "ESP32_TRAFFIC_01"
    assert pub_payload["command"] == "SET_BARRIER"
    assert pub_payload["action"] == "OPEN"

    # 2. Receive physical ESP32 ACK
    ack_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "command_id": cmd_id,
        "status": "ACKNOWLEDGED",
        "message": "BARRIER OPEN",
    }
    ack_res = ctrl.handle_acknowledgement(ack_payload, db_path=isolated_db)
    assert ack_res is not None
    assert ack_res["status"] == "acknowledged"
    assert ack_res["acknowledged_at"] is not None

    raw_resp = json.loads(ack_res["response_payload"])
    assert raw_resp["status"] == "ACKNOWLEDGED"
    assert raw_resp["message"] == "BARRIER OPEN"


def test_barrier_command_close_and_rejection_ack(isolated_db):
    """
    Verify barrier CLOSE command and handling of failure acknowledgement:
    ACK: {"device_id":"ESP32_TRAFFIC_01","command_id":"...","status":"FAILED","message":"INVALID BARRIER COMMAND"}
    """
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_TRAFFIC_01")

    # 1. Dispatch barrier CLOSE
    res = ctrl.send_barrier("CLOSE", db_path=isolated_db)
    cmd_id = res["command_id"]
    assert res["payload"]["action"] == "CLOSE"

    # 2. Simulate ESP32 rejection ACK
    ack_payload = {
        "device_id": "ESP32_TRAFFIC_01",
        "command_id": cmd_id,
        "status": "FAILED",
        "message": "INVALID BARRIER COMMAND",
    }
    ack_res = ctrl.handle_acknowledgement(ack_payload, db_path=isolated_db)
    assert ack_res is not None
    assert ack_res["status"] == "failed"


def test_commands_history_type_filtering(isolated_db):
    """
    Verify get_recent_commands supports filtering by command_type (e.g. type=barrier),
    ensuring barrier commands are not buried under automated LCD announcements.
    """
    from backend.services.iot_service import (
        record_hardware_command,
        get_recent_commands,
    )

    # 1. Insert 2 manual barrier commands first
    record_hardware_command(
        command_id="cmd-barr-test-open",
        target_device="ESP32_TRAFFIC_01",
        command_type="barrier",
        payload={"command": "SET_BARRIER", "action": "OPEN"},
        status="acknowledged",
        db_path=isolated_db,
    )
    record_hardware_command(
        command_id="cmd-barr-test-close",
        target_device="ESP32_TRAFFIC_01",
        command_type="barrier",
        payload={"command": "SET_BARRIER", "action": "CLOSE"},
        status="acknowledged",
        db_path=isolated_db,
    )

    # 2. Insert 15 LCD commands after (simulating automated detector announcements pushing barrier off top 10)
    for i in range(15):
        record_hardware_command(
            command_id=f"cmd-lcd-auto-{i}",
            target_device="ESP32_TRAFFIC_01",
            command_type="lcd",
            payload={"text": "VEHICLE DETECTED"},
            status="acknowledged",
            db_path=isolated_db,
        )

    # 1. Default query with limit=10 returns only the most recent commands (all LCD)
    all_cmds = get_recent_commands(limit=10, db_path=isolated_db)
    assert len(all_cmds) == 10
    assert all(c["command_type"] == "lcd" for c in all_cmds)

    # 2. Filtered query command_type='barrier' returns both barrier commands regardless of LCD volume
    barrier_cmds = get_recent_commands(limit=10, command_type="barrier", db_path=isolated_db)
    assert len(barrier_cmds) == 2
    assert all(c["command_type"] == "barrier" for c in barrier_cmds)
    assert barrier_cmds[0]["command_id"] == "cmd-barr-test-close"
    assert barrier_cmds[1]["command_id"] == "cmd-barr-test-open"


def test_api_commands_history_type_filter_endpoint(tmp_path: Path):
    """
    Verify GET /api/iot/commands?type=barrier returns only barrier commands.
    """
    from database.db import init_db
    from app import create_app
    from backend.services.iot_service import record_hardware_command

    db_file = tmp_path / "test_api_cmds.db"
    test_app = create_app("testing")
    test_app.config["DATABASE_PATH"] = db_file
    with test_app.app_context():
        init_db(test_app, db_path=db_file)

        # Record mixed commands
        record_hardware_command(
            command_id="cmd-lcd-1",
            target_device="ESP32_TRAFFIC_01",
            command_type="lcd",
            payload={"text": "VEHICLE DETECTED"},
            db_path=str(db_file),
        )
        record_hardware_command(
            command_id="cmd-barr-1",
            target_device="ESP32_TRAFFIC_01",
            command_type="barrier",
            payload={"action": "OPEN"},
            db_path=str(db_file),
        )

        client = test_app.test_client()
        res = client.get("/api/iot/commands?type=barrier")
        assert res.status_code == 200
        json_data = res.get_json()
        assert json_data["status"] == "success"
        assert json_data["count"] == 1
        assert json_data["data"][0]["command_type"] == "barrier"
        assert json_data["data"][0]["command_id"] == "cmd-barr-1"

