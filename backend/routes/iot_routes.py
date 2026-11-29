"""
REST API routes for Phase 7: IoT & Edge MQTT Communication.
"""

from datetime import datetime, timezone
import logging
from flask import Blueprint, jsonify, request, current_app

from iot.mqtt_service import get_mqtt_service
from iot.simulator_manager import get_simulator_manager
from backend.services.iot_service import (
    get_recent_commands,
    get_recent_iot_events,
    get_all_devices,
)
from backend.services.exceptions import ValidationError

logger = logging.getLogger(__name__)

iot_bp = Blueprint("iot", __name__)


@iot_bp.route("/status", methods=["GET"])
def get_iot_status():
    """
    Retrieve comprehensive live MQTT broker telemetry, ESP32 edge device health,
    actuator states, and simulator process status.
    """
    mqtt_service = get_mqtt_service()
    sim_manager = get_simulator_manager()

    status_data = mqtt_service.get_status()
    status_data["simulator"] = sim_manager.get_status()
    status_data["registered_devices"] = get_all_devices(db_path=mqtt_service.db_path)
    status_data["timestamp"] = datetime.now(timezone.utc).isoformat()

    return jsonify({
        "status": "success",
        "data": status_data,
    }), 200


@iot_bp.route("/events", methods=["GET"])
def get_iot_events():
    """
    Retrieve audit trail of recent MQTT edge sensor telemetry events.
    """
    limit = request.args.get("limit", default=50, type=int)
    sensor_type = request.args.get("sensor_type", default=None, type=str)
    mqtt_service = get_mqtt_service()

    events = get_recent_iot_events(limit=limit, db_path=mqtt_service.db_path)
    if sensor_type:
        clean_t = sensor_type.strip().lower()
        events = [e for e in events if e.get("sensor_type") == clean_t]

    return jsonify({
        "status": "success",
        "count": len(events),
        "data": events,
    }), 200


@iot_bp.route("/commands", methods=["GET"])
def get_commands_history():
    """
    Retrieve audit trail of issued hardware commands and their acknowledgement statuses.
    Supports optional ?type=barrier or ?command_type=barrier filter.
    """
    limit = request.args.get("limit", default=50, type=int)
    cmd_type = request.args.get("type", default=None, type=str) or request.args.get("command_type", default=None, type=str)
    mqtt_service = get_mqtt_service()
    active_db = str(current_app.config.get("DATABASE_PATH")) if current_app and current_app.config.get("DATABASE_PATH") else mqtt_service.db_path
    commands = get_recent_commands(limit=limit, command_type=cmd_type, db_path=active_db)

    return jsonify({
        "status": "success",
        "count": len(commands),
        "data": commands,
    }), 200


@iot_bp.route("/traffic-light", methods=["POST"])
def post_traffic_light():
    """
    Dispatch a traffic light state command (RED, GREEN, YELLOW) via MQTT.
    """
    data = request.get_json(silent=True)
    if not data or not isinstance(data, dict):
        raise ValidationError("Request body must be a valid JSON object")

    state = data.get("state") or data.get("value")
    if not state:
        raise ValidationError("Field 'state' is required (RED, GREEN, YELLOW)")

    target_device = data.get("target_device")
    mqtt_service = get_mqtt_service()
    ctrl = mqtt_service.command_controller

    res = ctrl.send_traffic_light(state=state, target_device=target_device, db_path=mqtt_service.db_path)
    status_code = 200 if res.get("success") else 503

    return jsonify({
        "status": "success" if res.get("success") else "error",
        "data": res,
    }), status_code


@iot_bp.route("/command", methods=["POST"])
def post_hardware_command():
    """
    Dispatch general actuator hardware command to ESP32:
    - led: {"command_type": "led", "color": "RED", "state": "ON"}
    - lcd: {"command_type": "lcd", "text": "SYSTEM READY"}
    - barrier: {"command_type": "barrier", "action": "OPEN"|"CLOSE"}
    """
    data = request.get_json(silent=True)
    if not data or not isinstance(data, dict):
        raise ValidationError("Request body must be a valid JSON object")

    command_type = data.get("command_type") or data.get("type")
    if not command_type or not isinstance(command_type, str):
        raise ValidationError("Field 'command_type' is required (traffic_light, led, lcd, barrier)")

    c_type = command_type.strip().lower()
    target_device = data.get("target_device")
    mqtt_service = get_mqtt_service()
    ctrl = mqtt_service.command_controller

    if c_type == "traffic_light":
        state = data.get("state") or data.get("value")
        if not state:
            raise ValidationError("Field 'state' is required for traffic_light")
        res = ctrl.send_traffic_light(state=state, target_device=target_device, db_path=mqtt_service.db_path)

    elif c_type == "led":
        color = data.get("color")
        state = data.get("state") or data.get("value")
        if not color or not state:
            raise ValidationError("Fields 'color' (RED/YELLOW/GREEN) and 'state' (ON/OFF) are required for LED")
        res = ctrl.send_led(color=color, state=state, target_device=target_device, db_path=mqtt_service.db_path)

    elif c_type == "lcd":
        text = data.get("text") or data.get("message")
        if not text:
            raise ValidationError("Field 'text' is required for LCD command")
        res = ctrl.send_lcd(text=text, target_device=target_device, db_path=mqtt_service.db_path)

    elif c_type == "barrier":
        action = data.get("action") or data.get("value")
        if not action:
            raise ValidationError("Field 'action' is required for barrier command (OPEN, CLOSE)")
        res = ctrl.send_barrier(action=action, target_device=target_device, db_path=mqtt_service.db_path)

    else:
        raise ValidationError(f"Unsupported command_type '{command_type}'. Supported: traffic_light, led, lcd, barrier")

    status_code = 200 if res.get("success") else 503
    return jsonify({
        "status": "success" if res.get("success") else "error",
        "data": res,
    }), status_code


@iot_bp.route("/simulator/start", methods=["POST"])
def start_simulator():
    """
    Safely start the ESP32 hardware simulator subprocess.
    """
    data = request.get_json(silent=True) or {}
    host = data.get("host")
    port = data.get("port")
    device_id = data.get("device_id")
    interval = data.get("interval")

    sim_manager = get_simulator_manager()
    res = sim_manager.start(host=host, port=port, device_id=device_id, interval=interval)
    status_code = 200 if res.get("success") else 500

    return jsonify({
        "status": "success" if res.get("success") else "error",
        "data": res,
    }), status_code


@iot_bp.route("/simulator/stop", methods=["POST"])
def stop_simulator():
    """
    Safely terminate the ESP32 hardware simulator subprocess.
    """
    sim_manager = get_simulator_manager()
    res = sim_manager.stop()

    return jsonify({
        "status": "success" if res.get("success") else "error",
        "data": res,
    }), 200


@iot_bp.route("/automation", methods=["GET"])
def get_automation_status():
    """
    Retrieve Phase 8 Hardware Automation Controller status, rules, and metrics.
    """
    from iot.automation_controller import get_automation_controller
    auto_ctrl = get_automation_controller()
    return jsonify({
        "status": "success",
        "data": auto_ctrl.get_status(),
    }), 200


@iot_bp.route("/automation", methods=["POST"])
def update_automation_settings():
    """
    Update Phase 8 Hardware Automation rules (e.g. enable/disable, cooldown).
    """
    data = request.get_json(silent=True) or {}
    from iot.automation_controller import get_automation_controller
    auto_ctrl = get_automation_controller()

    if "enabled" in data:
        auto_ctrl.enabled = bool(data["enabled"])
    if "cooldown_sec" in data:
        try:
            val = float(data["cooldown_sec"])
            if val >= 0.5:
                auto_ctrl.cooldown_sec = val
        except (ValueError, TypeError):
            pass

    return jsonify({
        "status": "success",
        "data": auto_ctrl.get_status(),
    }), 200


