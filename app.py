"""
Main Flask Application for AI-Based Smart Traffic Violation Detection System.

Phase 2:
- Application initialization with factory pattern
- Centralized configuration and logging
- SQLite database integration, schema initialization, and context teardown
- Root route (/)
- Health-check endpoint (/health) with database connectivity status
- REST API Blueprint registration (/api/vehicles, /api/violations, /api/sensors, /api/evidence)
- Custom 404, 500, and domain ServiceError error handlers
"""

import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone
from flask import Flask, jsonify, request

from config.config import get_config, Config
from database.db import init_db, close_db, check_db_health
from backend.routes import api_bp, web_bp
from backend.services.exceptions import ServiceError


def setup_logging(app: Flask, config_class: type[Config]) -> None:
    """
    Configure application logging to write to both stdout and a log file.
    
    :param app: Flask application instance
    :param config_class: Configuration class containing logging paths and levels
    """
    config_class.ensure_directories()

    log_level = getattr(logging, str(config_class.LOG_LEVEL).upper(), logging.INFO)
    log_format = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] [PID %(process)d]: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Root logger configuration
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Avoid adding duplicate handlers if re-initialized
    if not root_logger.handlers:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(log_format)
        console_handler.setLevel(log_level)
        root_logger.addHandler(console_handler)

        file_handler = RotatingFileHandler(
            filename=str(config_class.LOG_FILE),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(log_format)
        file_handler.setLevel(log_level)
        root_logger.addHandler(file_handler)

    # Remove Flask's default handler so it delegates cleanly to root logger
    app.logger.handlers.clear()
    app.logger.propagate = True
    app.logger.setLevel(log_level)

    app.logger.info("Logging successfully initialized. Output directed to console and %s", config_class.LOG_FILE)


def create_app(config_name: str | None = None) -> Flask:
    """
    Application factory pattern to create and configure the Flask application.
    
    :param config_name: Configuration environment name ('development', 'testing', 'production')
    :return: Configured Flask application instance
    """
    app = Flask(
        __name__,
        template_folder="frontend/templates",
        static_folder="frontend/static",
    )

    # Load configuration
    cfg = get_config(config_name)
    app.config.from_object(cfg)

    # Ensure required runtime directories exist
    cfg.ensure_directories()

    # Setup centralized logging
    setup_logging(app, cfg)
    app.logger.info("Starting %s (%s)", cfg.APP_NAME, cfg.PHASE)

    # Initialize SQLite database schema
    init_db(app)

    # Register teardown function to close database connections per request
    app.teardown_appcontext(close_db)

    # Register Web Dashboard and REST API Blueprints
    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)

    # --------------------------------------------------------------------------
    # Health Check Route
    # --------------------------------------------------------------------------

    @app.route("/health", methods=["GET"])
    def health_check():
        """
        Health-check endpoint indicating application and database status.
        Preserves compatibility with Phase 1 while reporting database health.
        """
        app.logger.debug("Health check accessed from %s", request.remote_addr)
        db_healthy, db_message = check_db_health(app.config.get("DATABASE_PATH"))

        return jsonify(
            {
                "status": "healthy" if db_healthy else "unhealthy",
                "system": app.config.get("APP_NAME"),
                "version": app.config.get("VERSION"),
                "environment": "testing" if app.config.get("TESTING") else ("development" if app.config.get("DEBUG") else "production"),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "database": {
                    "status": "connected" if db_healthy else "unhealthy",
                    "message": db_message,
                },
            }
        ), 200

    # --------------------------------------------------------------------------
    # Error Handlers
    # --------------------------------------------------------------------------

    @app.errorhandler(ServiceError)
    def handle_service_exception(error: ServiceError):
        """Global handler for domain service exceptions across the application."""
        app.logger.warning("Domain exception: %s [status: %s]", error.message, error.status_code)
        return jsonify(
            {
                "error": error.__class__.__name__,
                "message": error.message,
                "status_code": error.status_code,
            }
        ), error.status_code

    @app.errorhandler(404)
    def handle_not_found(error):
        """Handle 404 Not Found errors with a consistent JSON response."""
        app.logger.warning("404 Not Found: %s [URI: %s]", error, request.path)
        return jsonify(
            {
                "error": "Not Found",
                "message": "The requested resource was not found on this server.",
                "status_code": 404,
                "path": request.path,
            }
        ), 404

    @app.errorhandler(500)
    def handle_internal_server_error(error):
        """Handle 500 Internal Server Error with a consistent JSON response."""
        app.logger.error("500 Internal Server Error: %s", error, exc_info=True)
        return jsonify(
            {
                "error": "Internal Server Error",
                "message": "An unexpected error occurred on the server.",
                "status_code": 500,
            }
        ), 500

    return app


# Expose application instance for WSGI runners and development execution
app = create_app()

if __name__ == "__main__":
    host = app.config.get("HOST", "127.0.0.1")
    port = app.config.get("PORT", 5000)
    debug = app.config.get("DEBUG", False)
    app.logger.info("Launching Flask server on http://%s:%s (Debug: %s)", host, port, debug)
    app.run(host=host, port=port, debug=debug)
