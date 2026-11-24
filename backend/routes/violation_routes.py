"""
Violation tracking and review REST API endpoints.
"""

from flask import Blueprint, request, jsonify
from backend.services.violation_service import (
    get_all_violations,
    get_violation_by_id,
    create_violation,
    update_violation_status,
    get_violation_stats,
)

violation_bp = Blueprint("violations", __name__)


@violation_bp.route("/stats", methods=["GET"])
def get_stats():
    """Retrieve summary violation statistics."""
    stats = get_violation_stats()
    return jsonify({"success": True, "data": stats}), 200


@violation_bp.route("/status", methods=["GET"])
def get_violation_engine_status():
    """Return status of violation detection engines, config, and stop line geometry."""
    from ai.video_pipeline import get_pipeline
    from config.config import get_config
    cfg = get_config()
    pipe = get_pipeline()
    pipeline_status = pipe.get_status()
    viol_status = pipeline_status.get("violations", {})

    return jsonify({
        "success": True,
        "data": {
            "red_light_enabled": getattr(cfg, "RED_LIGHT_DETECTION_ENABLED", True),
            "helmet_enabled": getattr(cfg, "HELMET_DETECTION_ENABLED", True),
            "stop_line": {
                "start": getattr(cfg, "RED_LIGHT_STOP_LINE_START", (0.05, 0.65)),
                "end": getattr(cfg, "RED_LIGHT_STOP_LINE_END", (0.95, 0.65)),
                "direction": getattr(cfg, "RED_LIGHT_DIRECTION", "both"),
            },
            "freshness_timeout_sec": getattr(cfg, "SIGNAL_FRESHNESS_TIMEOUT_SEC", 60.0),
            "pipeline_violations": viol_status,
        }
    }), 200


@violation_bp.route("", methods=["GET"])
def list_violations():
    """Retrieve violation history with optional filtering and pagination."""
    violation_type = request.args.get("violation_type")
    plate_number = request.args.get("plate_number")
    review_status = request.args.get("review_status")
    limit = request.args.get("limit", default=50, type=int)
    offset = request.args.get("offset", default=0, type=int)

    violations = get_all_violations(
        violation_type=violation_type,
        plate_number=plate_number,
        review_status=review_status,
        limit=limit,
        offset=offset,
    )
    return jsonify({"success": True, "count": len(violations), "data": violations}), 200


@violation_bp.route("/<int:violation_id>", methods=["GET"])
def get_violation(violation_id: int):
    """Retrieve single violation record by ID."""
    violation = get_violation_by_id(violation_id)
    return jsonify({"success": True, "data": violation}), 200


@violation_bp.route("", methods=["POST"])
def record_violation():
    """Create a violation record."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    violation = create_violation(payload)
    return jsonify({"success": True, "message": "Violation recorded successfully", "data": violation}), 201


@violation_bp.route("/<int:violation_id>/status", methods=["PATCH", "PUT"])
def patch_violation_status(violation_id: int):
    """Update review status of a violation (pending, approved, rejected)."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    review_status = payload.get("review_status")
    notes = payload.get("notes")

    updated = update_violation_status(violation_id, review_status=review_status, notes=notes)
    return jsonify({"success": True, "message": "Violation review status updated", "data": updated}), 200
