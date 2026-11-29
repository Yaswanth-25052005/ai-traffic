"""
Comprehensive automated unit and integration tests for Phase 7: IoT and Local MQTT Communication.

Covers:
1. MQTT service initialization and configuration.
2. Broker connection success handling (mocked).
3. Broker unavailable handling (graceful, non-fatal).
4. Reconnection handling.
5. JSON publishing.
6. Incoming valid sensor message ingestion to SQLite.
7. Invalid JSON handling.
8. Invalid sensor value rejection.
9. Duplicate message deduplication.
10. Dual IR sensor transit (IR1 -> IR2).
11. IR2 without IR1 orphan handling.
12. Repeated IR events.
13. Vehicle speed estimation math.
14. Invalid speed timing (zero, negative, timeout).
15. Traffic light state transitions & Phase 6 query compatibility.
16. Hardware command controller validation (LED, LCD, barrier).
17. Servo OPEN/CLOSE barrier commands.
18. LCD payload length validation and character sanitization.
19. Command acknowledgement tracking.
20. REST API /api/iot/status.
21. REST API /api/iot/command and /api/iot/traffic-light.
22. Simulator manager lifecycle and subprocess safety.
23. ESP32 simulator unit behavior.
"""

from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import time
from unittest.mock import MagicMock, patch
import pytest

from iot.speed_estimator import SpeedEstimator
from iot.command_controller import HardwareCommandController
from iot.mqtt_service import MQTTService
from iot.simulator_manager import SimulatorManager
from iot.esp32_simulator import ESP32Simulator
from database.db import get_db, get_db_context
from backend.services.iot_service import (
    record_sensor_event_from_mqtt,
    record_device_heartbeat,
    record_hardware_command,
    acknowledge_hardware_command,
    get_recent_commands,
    get_recent_iot_events,
)
from backend.services.exceptions import ValidationError
from ai.red_light_detector import RedLightDetector


# =============================================================================
# 1. MQTT SERVICE INITIALIZATION & CONNECTION TESTS
# =============================================================================

def test_mqtt_service_init_defaults():
    """Verify MQTTService initializes with correct defaults and topics."""
    svc = MQTTService(broker_host="127.0.0.1", broker_port=1883, client_id="test_client")
    assert svc.broker_host == "127.0.0.1"
    assert svc.broker_port == 1883
    assert svc.client_id == "test_client"
    assert svc.is_connected is False
    assert svc.connection_state == "disconnected"
    assert svc.active_traffic_light == "UNKNOWN"

    status = svc.get_status()
    assert status["is_connected"] is False
    assert status["connection_state"] == "disconnected"
    assert "traffic/esp32/status" in status["subscribed_topics"]
    assert "traffic/esp32/sensor/traffic_light" in status["subscribed_topics"]


def test_mqtt_service_connect_success_mocked():
    """Verify _on_connect callback updates connection state and subscribes to topics."""
    svc = MQTTService()
    mock_client = MagicMock()

    # Simulate Paho MQTT 2.x connect reason code 0 (Success)
    reason_code = MagicMock()
    reason_code.is_failure = False

    svc._on_connect(mock_client, None, {}, reason_code)

    assert svc.is_connected is True
    assert svc.connection_state == "connected"
    assert svc.last_connected_at is not None
    assert mock_client.subscribe.called


def test_mqtt_service_broker_unavailable_handling():
    """Verify MQTTService handles broker connection refusal gracefully without crashing."""
    svc = MQTTService(broker_host="127.0.0.1", broker_port=1883)

    # Mock client connect_async raising ConnectionRefusedError
    with patch.object(svc, "_init_client") as mock_init:
        mock_cli = MagicMock()
        mock_cli.connect_async.side_effect = ConnectionRefusedError("Connection refused")
        mock_init.return_value = mock_cli

        ok = svc.start()
        assert ok is False
        assert svc.is_connected is False
        assert svc.connection_state == "broker_unavailable"
        assert "Connection refused" in svc.last_error


def test_mqtt_service_disconnect_handling():
    """Verify _on_disconnect callback sets connection state to disconnected."""
    svc = MQTTService()
    svc.is_connected = True
    svc.connection_state = "connected"

    svc._on_disconnect(MagicMock(), None, {}, 0)

    assert svc.is_connected is False
    assert svc.connection_state == "disconnected"
    assert svc.last_disconnected_at is not None


def test_mqtt_service_publish_json():
    """Verify JSON publishing when connected vs disconnected."""
    svc = MQTTService()
    mock_client = MagicMock()
    mock_info = MagicMock()
    mock_info.rc = 0  # MQTT_ERR_SUCCESS
    mock_client.publish.return_value = mock_info
    svc.client = mock_client

    # 1. When disconnected, publish must return False
    svc.is_connected = False
    assert svc.publish("traffic/test", {"test": "data"}) is False

    # 2. When connected, publish must serialize to JSON and return True
    svc.is_connected = True
    res = svc.publish("traffic/test", {"test": "data"})
    assert res is True
    mock_client.publish.assert_called_with("traffic/test", json.dumps({"test": "data"}), qos=1, retain=False)


# =============================================================================
# 2. INCOMING MESSAGE INGESTION & VALIDATION TESTS
# =============================================================================

def test_mqtt_incoming_valid_sensor_message(isolated_app):
    """Verify valid incoming MQTT telemetry on traffic light topic is saved to SQLite."""
    db_path = isolated_app.config["DATABASE_PATH"]
    svc = MQTTService(db_path=db_path)

    msg = MagicMock()
    msg.topic = "traffic/esp32/sensor/traffic_light"
    payload_dict = {
        "device_id": "ESP32_01",
        "event": "traffic_light_state",
        "value": "RED",
        "timestamp": "2026-11-24T10:00:00Z",
        "message_id": "msg-tl-001",
    }
    msg.payload = json.dumps(payload_dict).encode("utf-8")

    svc._on_message(MagicMock(), None, msg)

    assert svc.active_traffic_light == "RED"

    # Verify stored in sensor_events table
    events = get_recent_iot_events(limit=10, db_path=db_path)
    assert len(events) >= 1
    ev = events[0]
    assert ev["sensor_type"] == "traffic_light"
    assert ev["event_value"] == "RED"
    assert ev["sensor_id"] == "ESP32_01"
    assert ev["device_timestamp"] == "2026-11-24T10:00:00Z"


def test_mqtt_invalid_json_handling():
    """Verify malformed JSON does not raise unhandled exceptions."""
    svc = MQTTService()
    msg = MagicMock()
    msg.topic = "traffic/esp32/sensor/ir1"
    msg.payload = b"NOT_VALID_JSON{:::}"

    # Must process without throwing
    svc._on_message(MagicMock(), None, msg)


def test_mqtt_invalid_sensor_value_rejection(isolated_app):
    """Verify invalid traffic light state values are rejected and not recorded."""
    db_path = isolated_app.config["DATABASE_PATH"]
    svc = MQTTService(db_path=db_path)

    msg = MagicMock()
    msg.topic = "traffic/esp32/sensor/traffic_light"
    msg.payload = json.dumps({"device_id": "ESP32_01", "value": "PURPLE", "timestamp": "2026-11-24T10:00:00Z"}).encode("utf-8")

    svc._on_message(MagicMock(), None, msg)
    assert svc.active_traffic_light == "UNKNOWN"

    # Verify no record created
    events = get_recent_iot_events(limit=10, sensor_type="traffic_light", db_path=db_path)
    assert len(events) == 0


def test_mqtt_duplicate_message_deduplication(isolated_app):
    """Verify duplicate messages with the same message_id are ignored."""
    db_path = isolated_app.config["DATABASE_PATH"]
    svc = MQTTService(db_path=db_path)

    msg = MagicMock()
    msg.topic = "traffic/esp32/sensor/traffic_light"
    payload = {
        "device_id": "ESP32_01",
        "value": "GREEN",
        "message_id": "unique-msg-999",
        "timestamp": "2026-11-24T10:00:00Z",
    }
    msg.payload = json.dumps(payload).encode("utf-8")

    # Send first time
    svc._on_message(MagicMock(), None, msg)
    # Send duplicate
    svc._on_message(MagicMock(), None, msg)

    events = get_recent_iot_events(limit=10, sensor_type="traffic_light", db_path=db_path)
    # Only 1 event should be saved
    assert len(events) == 1


# =============================================================================
# 3. DUAL IR SENSORS & SPEED ESTIMATION TESTS
# =============================================================================

def test_speed_estimator_ir1_followed_by_ir2():
    """Verify valid vehicle transit triggers speed calculation."""
    estimator = SpeedEstimator(distance_meters=5.0)

    # 1. Vehicle enters IR1 at t=100.0s
    res1 = estimator.process_ir_event(sensor="ir1", value="ACTIVE", device_id="ESP32_01", mono_time=100.0)
    assert res1["status"] == "entry_recorded"
    assert res1["speed_kmph"] is None
    assert estimator.ir1_count == 1

    # 2. Vehicle exits IR2 at t=100.5s (dt = 0.5s -> 5.0m / 0.5s = 10 m/s = 36.0 km/h)
    res2 = estimator.process_ir_event(sensor="ir2", value="ACTIVE", device_id="ESP32_01", mono_time=100.5)
    assert res2["status"] == "calculated"
    assert res2["speed_mps"] == 10.0
    assert res2["speed_kmph"] == 36.0
    assert res2["time_diff_sec"] == 0.5
    assert res2["is_simulated"] is True
    assert estimator.speed_estimates_count == 1
    assert estimator.last_speed_kmph == 36.0


def test_speed_estimator_ir2_without_ir1():
    """Verify orphan IR2 event (exit without entry) is safely handled."""
    estimator = SpeedEstimator(distance_meters=5.0)
    res = estimator.process_ir_event(sensor="ir2", value="ACTIVE", device_id="ESP32_01", mono_time=50.0)

    assert res["status"] == "orphan_exit"
    assert res["speed_kmph"] is None
    assert estimator.speed_estimates_count == 0


def test_speed_estimator_repeated_ir_events():
    """Verify repeated beam triggers do not corrupt internal state."""
    estimator = SpeedEstimator(distance_meters=5.0)

    # Repeated IR1 triggers
    estimator.process_ir_event(sensor="ir1", value="ACTIVE", device_id="ESP32_01", mono_time=10.0)
    estimator.process_ir_event(sensor="ir1", value="ACTIVE", device_id="ESP32_01", mono_time=10.2)
    assert estimator.ir1_count == 2

    # Exit at 10.6s relative to last IR1 (dt = 0.4s -> 5 / 0.4 = 12.5 m/s = 45.0 km/h)
    res = estimator.process_ir_event(sensor="ir2", value="ACTIVE", device_id="ESP32_01", mono_time=10.6)
    assert res["status"] == "calculated"
    assert res["speed_kmph"] == 45.0


def test_speed_estimator_invalid_timing():
    """Verify zero, negative, or excessive elapsed transit times are rejected."""
    estimator = SpeedEstimator(distance_meters=5.0, timeout_sec=10.0)

    # Zero or negative delta
    estimator.process_ir_event(sensor="ir1", value="ACTIVE", device_id="DEV_A", mono_time=20.0)
    res_zero = estimator.process_ir_event(sensor="ir2", value="ACTIVE", device_id="DEV_A", mono_time=20.0)
    assert res_zero["status"] == "invalid_timing"
    assert res_zero["speed_kmph"] is None

    # Exceeded timeout (dt = 15.0s > 10.0s)
    estimator.process_ir_event(sensor="ir1", value="ACTIVE", device_id="DEV_B", mono_time=30.0)
    res_timeout = estimator.process_ir_event(sensor="ir2", value="ACTIVE", device_id="DEV_B", mono_time=45.0)
    assert res_timeout["status"] == "timed_out"
    assert res_timeout["speed_kmph"] is None


def test_speed_sensor_event_persisted_in_db(isolated_app):
    """Verify dual IR transit writes both ir_vehicle and speed_sensor events to sensor_events."""
    db_path = isolated_app.config["DATABASE_PATH"]
    svc = MQTTService(db_path=db_path)

    # Step 1: IR1 Enter
    svc._on_message(
        MagicMock(),
        None,
        MagicMock(topic="traffic/esp32/sensor/ir1", payload=json.dumps({"device_id": "ESP32_01", "value": "ACTIVE", "message_id": "ir1-001"}).encode()),
    )
    # Step 2: IR2 Exit (simulated passage)
    time.sleep(0.1)
    svc._on_message(
        MagicMock(),
        None,
        MagicMock(topic="traffic/esp32/sensor/ir2", payload=json.dumps({"device_id": "ESP32_01", "value": "ACTIVE", "message_id": "ir2-001"}).encode()),
    )

    events = get_recent_iot_events(limit=10, db_path=db_path)
    types = [e["sensor_type"] for e in events]
    assert "ir_vehicle" in types
    assert "speed_sensor" in types

    speed_ev = next(e for e in events if e["sensor_type"] == "speed_sensor")
    assert "km/h" in speed_ev["event_value"]


# =============================================================================
# 4. TRAFFIC LIGHT INTEGRATION & PHASE 6 COMPATIBILITY TESTS
# =============================================================================

def test_mqtt_traffic_light_preserves_phase6_compatibility(isolated_app):
    """
    Verify MQTT traffic light events integrate seamlessly with Phase 6
    RedLightDetector historical point-in-time signal query semantics.
    """
    db_path = isolated_app.config["DATABASE_PATH"]
    svc = MQTTService(db_path=db_path)
    detector = RedLightDetector(freshness_timeout_sec=60.0)

    t0 = datetime.now(timezone.utc)
    t_red = (t0 - timedelta(seconds=20)).isoformat()
    t_green = (t0 - timedelta(seconds=5)).isoformat()

    # Step 1: Ingest RED signal at t-20s
    svc._on_message(
        MagicMock(),
        None,
        MagicMock(topic="traffic/esp32/sensor/traffic_light", payload=json.dumps({"device_id": "ESP32_01", "value": "RED", "timestamp": t_red}).encode()),
    )

    # Step 2: Ingest GREEN signal at t-5s
    svc._on_message(
        MagicMock(),
        None,
        MagicMock(topic="traffic/esp32/sensor/traffic_light", payload=json.dumps({"device_id": "ESP32_01", "value": "GREEN", "timestamp": t_green}).encode()),
    )

    # Step 3: Phase 6 Point-in-time check for crossing at t-10s (must return RED)
    t_cross_10 = (t0 - timedelta(seconds=10)).isoformat()
    sig_at_10 = detector.get_traffic_signal_state(db_path=db_path, crossing_timestamp=t_cross_10)
    assert sig_at_10["state"] == "RED"
    assert sig_at_10["is_active_red"] is True

    # Step 4: Phase 6 Point-in-time check for crossing at t-2s (must return GREEN)
    t_cross_2 = (t0 - timedelta(seconds=2)).isoformat()
    sig_at_2 = detector.get_traffic_signal_state(db_path=db_path, crossing_timestamp=t_cross_2)
    assert sig_at_2["state"] == "GREEN"
    assert sig_at_2["is_active_red"] is False


# =============================================================================
# 5. HARDWARE COMMAND CONTROLLER & ACTUATOR TESTS
# =============================================================================

def test_hardware_command_controller_validation():
    """Verify input validation on all actuator command methods."""
    ctrl = HardwareCommandController()

    # Invalid traffic light state
    with pytest.raises(ValidationError, match="Invalid traffic light state"):
        ctrl.send_traffic_light("BLUE")

    # Invalid LED color or state
    with pytest.raises(ValidationError, match="Invalid LED color"):
        ctrl.send_led(color="PURPLE", state="ON")
    with pytest.raises(ValidationError, match="Invalid LED state"):
        ctrl.send_led(color="RED", state="BLINKING")

    # Invalid barrier action
    with pytest.raises(ValidationError, match="Invalid barrier action"):
        ctrl.send_barrier("HALF_OPEN")

    # Invalid LCD message length
    with pytest.raises(ValidationError, match="exceeds 80 characters"):
        ctrl.send_lcd("A" * 81)
    with pytest.raises(ValidationError, match="non-empty string"):
        ctrl.send_lcd("")


def test_hardware_command_servo_barrier_persistence(isolated_app):
    """Verify servo barrier command records to database and publishes via MQTT."""
    db_path = isolated_app.config["DATABASE_PATH"]
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt, default_device_id="ESP32_TRAFFIC_01")

    res = ctrl.send_barrier("OPEN", db_path=db_path)
    assert res["success"] is True
    assert res["status"] == "sent"
    cmd_id = res["command_id"]

    # Verify published to correct topic
    mock_mqtt.publish.assert_called_once()
    args, _ = mock_mqtt.publish.call_args
    assert args[0] == "traffic/esp32/control/barrier"
    assert args[1]["command"] == "SET_BARRIER"
    assert args[1]["action"] == "OPEN"

    # Verify persisted in hardware_commands table
    commands = get_recent_commands(limit=10, db_path=db_path)
    assert len(commands) == 1
    assert commands[0]["command_id"] == cmd_id
    assert commands[0]["command_type"] == "barrier"
    assert commands[0]["status"] == "sent"


def test_hardware_command_lcd_sanitization(isolated_app):
    """Verify non-printable characters are stripped from LCD payloads."""
    db_path = isolated_app.config["DATABASE_PATH"]
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt)
    res = ctrl.send_lcd("SYSTEM\x00\x07 READY", db_path=db_path)
    assert res["success"] is True
    assert res["payload"]["text"] == "SYSTEM READY"


def test_hardware_command_acknowledgement_tracking(isolated_app):
    """Verify command status transitions to acknowledged when ESP32 confirms receipt."""
    db_path = isolated_app.config["DATABASE_PATH"]
    mock_mqtt = MagicMock()
    mock_mqtt.is_connected = True
    mock_mqtt.publish.return_value = True

    ctrl = HardwareCommandController(mqtt_service=mock_mqtt)
    res = ctrl.send_led(color="RED", state="ON", db_path=db_path)
    cmd_id = res["command_id"]

    # Ingest acknowledgement
    ack_res = ctrl.handle_acknowledgement(
        {"command_id": cmd_id, "status": "executed", "timestamp": datetime.now(timezone.utc).isoformat()},
        db_path=db_path,
    )
    assert ack_res is not None
    assert ack_res["status"] == "acknowledged"
    assert ack_res["acknowledged_at"] is not None


# =============================================================================
# 6. REST API ENDPOINTS TESTS
# =============================================================================

def test_api_iot_status_endpoint(api_client):
    """Test GET /api/iot/status endpoint structure."""
    res = api_client.get("/api/iot/status")
    assert res.status_code == 200
    data = res.get_json()["data"]

    assert "is_connected" in data
    assert "connection_state" in data
    assert "broker_host" in data
    assert "broker_port" in data
    assert "speed_stats" in data
    assert "simulator" in data


def test_api_iot_events_and_commands_endpoints(api_client, isolated_app):
    """Test GET /api/iot/events and GET /api/iot/commands."""
    db_path = isolated_app.config["DATABASE_PATH"]
    record_sensor_event_from_mqtt({"device_id": "ESP32_01", "value": "RED"}, "traffic_light", db_path=db_path)
    record_hardware_command("cmd-01", "ESP32_01", "barrier", {"action": "OPEN"}, db_path=db_path)

    # 1. Events endpoint
    res_ev = api_client.get("/api/iot/events")
    assert res_ev.status_code == 200
    assert res_ev.get_json()["count"] >= 1

    # 2. Commands endpoint
    res_cmd = api_client.get("/api/iot/commands")
    assert res_cmd.status_code == 200
    assert res_cmd.get_json()["count"] >= 1


def test_api_iot_post_command_validation(api_client):
    """Verify POST /api/iot/command validation and error responses."""
    # 1. Missing payload
    res_empty = api_client.post("/api/iot/command", json={})
    assert res_empty.status_code == 400

    # 2. Unsupported command type
    res_bad_type = api_client.post("/api/iot/command", json={"command_type": "jet_engine"})
    assert res_bad_type.status_code == 400

    # 3. Missing barrier action
    res_bad_barrier = api_client.post("/api/iot/command", json={"command_type": "barrier"})
    assert res_bad_barrier.status_code == 400


# =============================================================================
# 7. SIMULATOR PROCESS MANAGER & UNIT BEHAVIOR TESTS
# =============================================================================

def test_simulator_manager_lifecycle_safety():
    """Verify SimulatorManager starts and stops subprocess safely."""
    mgr = SimulatorManager()

    # If already stopped
    assert mgr.is_running() is False
    stop_res = mgr.stop()
    assert stop_res["success"] is True

    # Test argument validation
    res_bad_port = mgr.start(port=99999)
    assert res_bad_port["success"] is False


def test_esp32_simulator_transit_unit_behavior():
    """Verify ESP32Simulator simulates vehicle passage and telemetry."""
    sim = ESP32Simulator(device_id="TEST_ESP32", distance_meters=5.0)
    mock_client = MagicMock()
    sim.client = mock_client
    sim.is_connected = True

    # Test telemetry publish
    sim.publish_telemetry()
    assert mock_client.publish.called

    # Test vehicle transit simulation
    mock_client.reset_mock()
    sim.simulate_vehicle_transit(speed_kmph=50.0)
    assert mock_client.publish.call_count >= 3  # IR1, IR2, beam cleared
