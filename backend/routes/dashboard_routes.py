"""
Web dashboard routes and stats API for Smart Traffic Violation Detection System.
"""

from pathlib import Path
from flask import Blueprint, render_template, request, jsonify, current_app, abort, send_from_directory
from backend.services.dashboard_service import get_dashboard_stats

web_bp = Blueprint("web", __name__)
dashboard_api_bp = Blueprint("dashboard_api", __name__)


@dashboard_api_bp.route("/stats", methods=["GET"])
def api_dashboard_stats():
    """Retrieve summary counts and analytics data for dashboard views."""
    stats = get_dashboard_stats()
    return jsonify({"success": True, "data": stats}), 200


@web_bp.route("/", methods=["GET"])
def index():
    """
    Root endpoint.
    If requested by a browser (Accept: text/html), renders the Dashboard UI.
    If requested by API or Phase 1 test client, returns JSON system status.
    """
    accept_header = request.headers.get("Accept", "")
    if "text/html" in accept_header:
        return render_template("dashboard.html", active_page="dashboard")

    return jsonify(
        {
            "status": "online",
            "system": current_app.config.get("APP_NAME"),
            "version": current_app.config.get("VERSION"),
            "phase": current_app.config.get("PHASE"),
            "message": "AI-Based Smart Traffic Violation Detection System server is running.",
        }
    ), 200


@web_bp.route("/dashboard", methods=["GET"])
def dashboard_view():
    """Explicit dashboard view route."""
    return render_template("dashboard.html", active_page="dashboard")


@web_bp.route("/monitoring", methods=["GET"])
def monitoring_view():
    """Live traffic junction and sensor monitoring page."""
    return render_template("monitoring.html", active_page="monitoring")


@web_bp.route("/vehicles", methods=["GET"])
def vehicles_view():
    """Vehicle management UI page."""
    return render_template("vehicles.html", active_page="vehicles")


@web_bp.route("/violations", methods=["GET"])
def violations_view():
    """Violation tracking and review UI page."""
    return render_template("violations.html", active_page="violations")


@web_bp.route("/evidence", methods=["GET"])
def evidence_view():
    """Evidence records and visual preview UI page."""
    return render_template("evidence.html", active_page="evidence")


@web_bp.route("/sensors", methods=["GET"])
def sensors_view():
    """IoT sensor event telemetry UI page."""
    return render_template("sensors.html", active_page="sensors")


@web_bp.route("/system", methods=["GET"])
def system_view():
    """System health and infrastructure status UI page."""
    return render_template("system.html", active_page="system")


@web_bp.route("/evidence/file/<path:filename>", methods=["GET"])
def serve_evidence_file(filename: str):
    """
    Safely serve evidence image files from the designated evidence directory.
    Strictly prevents path traversal and blocks access outside evidence directory.
    """
    config = current_app.config
    base_evidence = (config.get("BASE_DIR") / "evidence").resolve()
    viol_evidence = Path(config.get("EVIDENCE_DIR")).resolve()

    for root_dir in [viol_evidence, base_evidence]:
        try:
            # Direct resolution
            target_path = (root_dir / filename).resolve()
            if target_path.is_relative_to(root_dir) and target_path.is_file():
                return send_from_directory(str(target_path.parent), target_path.name)

            # Strip leading 'evidence/' if included in filename
            clean_name = filename
            if clean_name.startswith("evidence/"):
                clean_name = clean_name[len("evidence/"):]
            sub_target = (root_dir / clean_name).resolve()
            if sub_target.is_relative_to(root_dir) and sub_target.is_file():
                return send_from_directory(str(sub_target.parent), sub_target.name)
        except Exception:
            continue

    abort(404)
