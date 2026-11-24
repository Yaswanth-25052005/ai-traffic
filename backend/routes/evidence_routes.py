"""
Evidence metadata REST API endpoints.
"""

from flask import Blueprint, request, jsonify
from backend.services.evidence_service import (
    get_all_evidence,
    get_evidence_by_id,
    create_evidence,
)

evidence_bp = Blueprint("evidence", __name__)


@evidence_bp.route("", methods=["GET"])
def list_evidence():
    """Retrieve list of evidence metadata records."""
    violation_id = request.args.get("violation_id")
    limit = request.args.get("limit", default=100, type=int)
    offset = request.args.get("offset", default=0, type=int)

    evidence_list = get_all_evidence(violation_id=violation_id, limit=limit, offset=offset)
    return jsonify({"success": True, "count": len(evidence_list), "data": evidence_list}), 200


@evidence_bp.route("/<int:evidence_id>", methods=["GET"])
def get_evidence(evidence_id: int):
    """Retrieve a single evidence metadata record."""
    item = get_evidence_by_id(evidence_id)
    return jsonify({"success": True, "data": item}), 200


@evidence_bp.route("", methods=["POST"])
def record_evidence():
    """Create an evidence metadata entry."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Bad Request", "message": "Invalid or missing JSON payload", "status_code": 400}), 400

    item = create_evidence(payload)
    return jsonify({"success": True, "message": "Evidence metadata registered successfully", "data": item}), 201
