"""
Sensor event telemetry REST API endpoints.
"""

from flask import Blueprint, request, jsonify
from backend.services.sensor_service import (
    get_all_sensor_events,
    create_sensor_event,
)

sensor_bp = Blueprint("sensors", __name__)


@sensor_bp.route("/events", methods=["GET"])
def list_sensor_events():
    """Retrieve telemetry log of sensor events."""
    sensor_type = request.args.get("sensor_type")
    limit = request.args.get("limit", default=100, type=int)
    offset = request.args.get("offset", default=0, type=int)

    events = get_all_sensor_events(sensor_type=sensor_type, limit=limit, offset=offset)
    return jsonify({"success": True, "count": len(events), "data": events}), 200


@sensor_bp.route("/events", methods=["POST"])
def record_sensor_event():
    """Record an incoming sensor event."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    event = create_sensor_event(payload)
    return jsonify({"success": True, "message": "Sensor event recorded successfully", "data": event}), 201
