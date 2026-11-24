"""
Vehicle management REST API endpoints.
"""

from flask import Blueprint, request, jsonify
from backend.services.vehicle_service import (
    get_all_vehicles,
    get_vehicle_by_id,
    create_vehicle,
    update_vehicle,
    delete_vehicle,
)
from backend.services.exceptions import ServiceError

vehicle_bp = Blueprint("vehicles", __name__)


@vehicle_bp.route("", methods=["GET"])
def list_vehicles():
    """Retrieve all vehicles with optional plate number search."""
    plate_number = request.args.get("plate_number")
    vehicles = get_all_vehicles(plate_number=plate_number)
    return jsonify({"success": True, "count": len(vehicles), "data": vehicles}), 200


@vehicle_bp.route("/<int:vehicle_id>", methods=["GET"])
def get_vehicle(vehicle_id: int):
    """Retrieve single vehicle by ID."""
    vehicle = get_vehicle_by_id(vehicle_id)
    return jsonify({"success": True, "data": vehicle}), 200


@vehicle_bp.route("", methods=["POST"])
def register_vehicle():
    """Register a new vehicle."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    new_vehicle = create_vehicle(payload)
    return jsonify({"success": True, "message": "Vehicle registered successfully", "data": new_vehicle}), 201


@vehicle_bp.route("/<int:vehicle_id>", methods=["PUT"])
def modify_vehicle(vehicle_id: int):
    """Update details of an existing vehicle."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    updated = update_vehicle(vehicle_id, payload)
    return jsonify({"success": True, "message": "Vehicle updated successfully", "data": updated}), 200


@vehicle_bp.route("/<int:vehicle_id>", methods=["DELETE"])
def remove_vehicle(vehicle_id: int):
    """Safely delete vehicle if not referenced by historical violations."""
    delete_vehicle(vehicle_id)
    return jsonify({"success": True, "message": f"Vehicle ID {vehicle_id} deleted successfully"}), 200
