"""
ANPR REST API routes for number plate recognition, verification, and lookup.

Provides endpoints to query ANPR system status, list recent plate recognitions,
retrieve specific recognition metadata, and perform registered vehicle lookups.
"""

import logging
from flask import Blueprint, jsonify, request, current_app

from ai.video_pipeline import get_pipeline
from backend.services.anpr_service import ANPRService

logger = logging.getLogger(__name__)

anpr_bp = Blueprint("anpr", __name__)


@anpr_bp.route("/status", methods=["GET"])
def get_anpr_status():
    """
    Retrieve current runtime and configuration status of the ANPR engine.
    
    Response:
        JSON object with operational flags, threshold configurations,
        and real-time inference statistics.
    """
    pipeline = get_pipeline()
    pipeline_status = pipeline.get_status()
    anpr_info = pipeline_status.get("anpr", {})

    cfg = current_app.config
    status_payload = {
        "enabled": cfg.get("ANPR_ENABLED", True),
        "model_loaded": anpr_info.get("model_loaded", False),
        "ocr_ready": anpr_info.get("ocr_ready", False),
        "ocr_interval_frames": cfg.get("OCR_INTERVAL_FRAMES", 5),
        "ocr_confidence_threshold": cfg.get("OCR_CONFIDENCE_THRESHOLD", 0.40),
        "plate_confidence_threshold": cfg.get("PLATE_CONFIDENCE_THRESHOLD", 0.30),
        "evidence_dir": str(cfg.get("PLATE_EVIDENCE_DIR", "evidence/plates")),
        "pipeline_state": pipeline_status.get("state", "stopped"),
        "metrics": anpr_info.get("metrics", {
            "total_tracks_processed": 0,
            "plates_detected": 0,
            "plates_recognized": 0,
            "plates_validated": 0,
            "db_matches": 0,
        }),
    }
    return jsonify({"success": True, "data": status_payload}), 200


@anpr_bp.route("/recognitions", methods=["GET"])
def list_recognitions():
    """
    Retrieve paginated list of recent license plate recognition events.
    
    Query Params:
        limit (int): Maximum records to retrieve (default: 20, max: 100)
        offset (int): Pagination offset (default: 0)
    """
    limit = request.args.get("limit", default=20, type=int)
    offset = request.args.get("offset", default=0, type=int)

    if limit < 1:
        limit = 20
    if limit > 100:
        limit = 100
    if offset < 0:
        offset = 0

    items = ANPRService.get_recent_recognitions(limit=limit, offset=offset)
    return jsonify({
        "success": True,
        "count": len(items),
        "limit": limit,
        "offset": offset,
        "data": items,
    }), 200


@anpr_bp.route("/recognitions/<int:rec_id>", methods=["GET"])
def get_recognition(rec_id: int):
    """
    Retrieve detailed metadata for a specific plate recognition record.
    """
    item = ANPRService.get_recognition_by_id(rec_id)
    return jsonify({"success": True, "data": item}), 200


@anpr_bp.route("/lookup/<string:plate_number>", methods=["GET"])
def lookup_plate(plate_number: str):
    """
    Query the demonstration vehicle registry by license plate number.
    Returns matched vehicle details or None if not found in the demonstration database.
    """
    clean_plate = plate_number.strip().upper()
    vehicle = ANPRService.lookup_vehicle(clean_plate)
    return jsonify({
        "success": True,
        "plate_number": clean_plate,
        "matched": vehicle is not None,
        "vehicle": vehicle,
    }), 200
