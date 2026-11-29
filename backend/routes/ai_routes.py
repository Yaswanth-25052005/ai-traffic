"""
AI Video Pipeline REST API routes for vehicle detection and tracking.

Provides endpoints to start, stop, query status, retrieve telemetry stats,
and stream live annotated MJPEG video.
"""

import logging
from urllib.parse import urlparse
from flask import Blueprint, jsonify, request, Response

from ai.video_pipeline import get_pipeline

logger = logging.getLogger(__name__)

ai_bp = Blueprint("ai", __name__)


@ai_bp.route("/status", methods=["GET"])
def get_ai_status():
    """
    Retrieve current status of the AI video processing pipeline.
    
    Response:
        JSON with state, is_running, source_type, source_name, error, and stats.
    """
    pipeline = get_pipeline()
    return jsonify(pipeline.get_status()), 200


@ai_bp.route("/stats", methods=["GET"])
def get_ai_stats():
    """
    Retrieve real-time vehicle counts, active tracks, and FPS.
    
    Response:
        JSON with total_count, car_count, motorcycle_count, bus_count, truck_count, active_tracked, fps.
    """
    pipeline = get_pipeline()
    return jsonify(pipeline.get_stats()), 200


@ai_bp.route("/start", methods=["POST"])
def start_ai_pipeline():
    """
    Start the AI detection and tracking pipeline.
    
    Optional JSON payload:
        - source_type: 'sample', 'webcam', or 'stream' (default: 'sample')
        - video_path: string path to video file or network stream URL (e.g. ESP32-CAM)
        - webcam_index: integer index for camera device (default: 0)
        - conf_threshold: float confidence threshold between 0.05 and 1.0 (default: 0.35)
        - counting_line: preset ('lower', 'mid', 'upper') or list of two coordinate points
        - direction: 'both', 'down', 'up', 'left', or 'right' (default: 'both')
    
    Response:
        JSON with success status, message, and current status.
    """
    pipeline = get_pipeline()
    
    # Check if already running
    status = pipeline.get_status()
    if status["is_running"]:
        return jsonify({
            "success": False,
            "message": "AI video pipeline is already running.",
            "status": status,
        }), 400

    data = request.get_json(silent=True) or {}
    source_type = str(data.get("source_type", "sample")).lower()
    video_path = data.get("video_path")
    webcam_index = data.get("webcam_index", 0)
    conf_threshold = data.get("conf_threshold", 0.35)
    counting_line_input = data.get("counting_line")
    direction = str(data.get("direction", "both")).lower()

    # Input validation
    if source_type not in ("sample", "webcam", "stream"):
        return jsonify({
            "error": "ValidationError",
            "message": "source_type must be one of: 'sample', 'webcam', 'stream'.",
        }), 400

    if source_type == "stream":
        if not video_path or not isinstance(video_path, str) or not video_path.strip():
            return jsonify({
                "error": "ValidationError",
                "message": "A non-empty stream URL ('video_path') is required when source_type is 'stream'.",
            }), 400

        stream_url = video_path.strip()
        try:
            parsed = urlparse(stream_url)
        except Exception:
            return jsonify({
                "error": "ValidationError",
                "message": "Invalid stream URL provided.",
            }), 400

        if parsed.scheme.lower() not in ("http", "https"):
            return jsonify({
                "error": "ValidationError",
                "message": "Stream URL must use http or https scheme.",
            }), 400

        if not parsed.hostname:
            return jsonify({
                "error": "ValidationError",
                "message": "Stream URL must include a valid hostname or IP address.",
            }), 400

        if parsed.username or parsed.password:
            return jsonify({
                "error": "ValidationError",
                "message": "Stream URLs containing embedded authentication credentials are not permitted.",
            }), 400

        video_path = stream_url

    if direction not in ("both", "down", "up", "left", "right"):
        return jsonify({
            "error": "ValidationError",
            "message": "direction must be one of: 'both', 'down', 'up', 'left', 'right'.",
        }), 400

    try:
        conf_threshold = float(conf_threshold)
        if not (0.05 <= conf_threshold <= 1.0):
            raise ValueError
    except (ValueError, TypeError):
        return jsonify({
            "error": "ValidationError",
            "message": "conf_threshold must be a float between 0.05 and 1.0.",
        }), 400

    try:
        webcam_index = int(webcam_index)
    except (ValueError, TypeError):
        return jsonify({
            "error": "ValidationError",
            "message": "webcam_index must be an integer.",
        }), 400

    # Parse counting line presets or explicit coordinate tuples
    parsed_line = None
    if isinstance(counting_line_input, str):
        presets = {
            "lower": ((0.05, 0.75), (0.95, 0.75)),
            "mid": ((0.05, 0.60), (0.95, 0.60)),
            "upper": ((0.05, 0.40), (0.95, 0.40)),
        }
        parsed_line = presets.get(counting_line_input.lower())
    elif isinstance(counting_line_input, (list, tuple)) and len(counting_line_input) == 2:
        try:
            p1, p2 = counting_line_input
            parsed_line = (
                (float(p1[0]), float(p1[1])),
                (float(p2[0]), float(p2[1])),
            )
        except (ValueError, TypeError, IndexError):
            return jsonify({
                "error": "ValidationError",
                "message": "counting_line must be a preset ('lower', 'mid', 'upper') or list of two (x, y) coordinates.",
            }), 400

    started = pipeline.start(
        source_type=source_type,
        video_path=video_path,
        webcam_index=webcam_index,
        conf_threshold=conf_threshold,
        counting_line=parsed_line,
        direction=direction,
    )

    if not started:
        current_status = pipeline.get_status()
        return jsonify({
            "success": False,
            "message": f"Failed to start AI video pipeline: {current_status.get('error') or 'Unknown error'}",
            "status": current_status,
        }), 500

    return jsonify({
        "success": True,
        "message": f"AI video pipeline started successfully on {pipeline.source_name}.",
        "status": pipeline.get_status(),
    }), 200


@ai_bp.route("/stop", methods=["POST"])
def stop_ai_pipeline():
    """
    Stop the AI video processing pipeline and release hardware/file resources.
    
    Response:
        JSON with message and final pipeline status.
    """
    pipeline = get_pipeline()
    pipeline.stop()

    return jsonify({
        "success": True,
        "message": "AI video pipeline stopped successfully.",
        "status": pipeline.get_status(),
    }), 200


@ai_bp.route("/video_feed", methods=["GET"])
def video_feed():
    """
    Live MJPEG multipart video stream endpoint.
    
    Response:
        multipart/x-mixed-replace response streaming JPEG frames.
    """
    pipeline = get_pipeline()
    return Response(
        pipeline.generate_mjpeg_stream(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )
