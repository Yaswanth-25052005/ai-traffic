"""
Unit and Integration Tests for Smart Traffic Violation Detection System (Phase 1).

Covers:
- Flask application initialization and configuration
- Home route (/)
- Health-check endpoint (/health)
- 404 Not Found error handling
- 500 Internal Server Error handling
- Multi-environment configuration loading
"""

import pytest
from flask import Flask
from app import create_app
from config.config import get_config, DevelopmentConfig, TestingConfig, ProductionConfig


@pytest.fixture
def app():
    """Create and configure a Flask application instance for testing."""
    test_app = create_app("testing")
    yield test_app


@pytest.fixture
def client(app: Flask):
    """Provide a test client for simulating HTTP requests."""
    return app.test_client()


def test_app_initialization(app: Flask):
    """Verify that the application initializes properly with test configuration."""
    assert app is not None
    assert isinstance(app, Flask)
    assert app.config["TESTING"] is True
    assert app.config["APP_NAME"] == "Smart Traffic Violation Detection System"
    assert app.config["DATABASE_PATH"].name == "test_traffic_system.db"


def test_configuration_environments():
    """Verify that configuration classes load properly according to environment name."""
    dev_cfg = get_config("development")
    test_cfg = get_config("testing")
    prod_cfg = get_config("production")
    default_cfg = get_config("unknown_environment")

    assert issubclass(dev_cfg, DevelopmentConfig)
    assert issubclass(test_cfg, TestingConfig)
    assert issubclass(prod_cfg, ProductionConfig)
    assert issubclass(default_cfg, DevelopmentConfig)


def test_home_endpoint(client):
    """Verify the root (/) endpoint returns HTTP 200 and valid JSON data."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.is_json

    data = response.get_json()
    assert data["status"] == "online"
    assert data["system"] == "Smart Traffic Violation Detection System"
    assert "version" in data
    assert "phase" in data
    assert "message" in data


def test_health_check_endpoint(client):
    """Verify the health-check (/health) endpoint returns HTTP 200 and healthy status."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.is_json

    data = response.get_json()
    assert data["status"] == "healthy"
    assert data["system"] == "Smart Traffic Violation Detection System"
    assert data["environment"] == "testing"
    assert "timestamp" in data


def test_404_not_found_handling(client):
    """Verify that requesting an unregistered route triggers the custom 404 handler."""
    invalid_path = "/api/v1/non_existent_route"
    response = client.get(invalid_path)
    assert response.status_code == 404
    assert response.is_json

    data = response.get_json()
    assert data["error"] == "Not Found"
    assert data["status_code"] == 404
    assert data["path"] == invalid_path
    assert "message" in data


def test_500_internal_server_error_handling():
    """Verify that unhandled server exceptions trigger the custom 500 handler."""
    error_app = create_app("testing")

    # Add a faulty route to trigger a 500 error
    @error_app.route("/trigger-500-error")
    def faulty_route():
        raise RuntimeError("Simulated internal server error")

    test_client = error_app.test_client()
    # By default, Flask testing client might propagate exceptions unless handled
    # We disable propagate_exceptions to test the errorhandler
    error_app.config["PROPAGATE_EXCEPTIONS"] = False

    response = test_client.get("/trigger-500-error")
    assert response.status_code == 500
    assert response.is_json

    data = response.get_json()
    assert data["error"] == "Internal Server Error"
    assert data["status_code"] == 500
    assert "message" in data
