"""
Main API Blueprint registration and centralized domain error handling.
"""

import logging
from flask import Blueprint, jsonify
from backend.services.exceptions import ServiceError
from backend.routes.vehicle_routes import vehicle_bp
from backend.routes.violation_routes import violation_bp
from backend.routes.sensor_routes import sensor_bp
from backend.routes.evidence_routes import evidence_bp
from backend.routes.dashboard_routes import dashboard_api_bp, web_bp
from backend.routes.ai_routes import ai_bp
from backend.routes.anpr_routes import anpr_bp
from backend.routes.iot_routes import iot_bp

logger = logging.getLogger(__name__)

# Parent API Blueprint with /api prefix
api_bp = Blueprint("api", __name__, url_prefix="/api")

# Register child resource blueprints
api_bp.register_blueprint(vehicle_bp, url_prefix="/vehicles")
api_bp.register_blueprint(violation_bp, url_prefix="/violations")
api_bp.register_blueprint(sensor_bp, url_prefix="/sensors")
api_bp.register_blueprint(evidence_bp, url_prefix="/evidence")
api_bp.register_blueprint(dashboard_api_bp, url_prefix="/dashboard")
api_bp.register_blueprint(ai_bp, url_prefix="/ai")
api_bp.register_blueprint(anpr_bp, url_prefix="/anpr")
api_bp.register_blueprint(iot_bp, url_prefix="/iot")



@api_bp.errorhandler(ServiceError)
def handle_service_error(error: ServiceError):
    """Handle all domain service errors with appropriate HTTP status codes."""
    logger.warning("API domain error: %s [status: %s]", error.message, error.status_code)
    return jsonify({
        "error": error.__class__.__name__,
        "message": error.message,
        "status_code": error.status_code
    }), error.status_code
