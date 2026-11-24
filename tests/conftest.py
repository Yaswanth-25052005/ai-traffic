"""
Pytest configuration and shared fixtures for Phase 2 test suite.
Ensures every test runs in an isolated temporary SQLite database.
"""

import tempfile
from pathlib import Path
import pytest
from flask import Flask
from app import create_app
from database.db import init_db


@pytest.fixture
def isolated_app(tmp_path: Path):
    """
    Creates a Flask application with an isolated temporary SQLite database file.
    Ensures tests never modify the development or test databases on disk.
    """
    db_file = tmp_path / "test_isolated.db"
    test_app = create_app("testing")
    test_app.config["DATABASE_PATH"] = db_file

    with test_app.app_context():
        init_db(test_app, db_path=db_file)
        yield test_app


@pytest.fixture
def api_client(isolated_app: Flask):
    """Provides a test client configured with an isolated database."""
    return isolated_app.test_client()
