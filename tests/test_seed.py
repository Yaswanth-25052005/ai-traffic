"""
Tests for database seeding script (database/seed.py).
"""

from database.seed import seed_database
from database.db import init_db
from backend.services.vehicle_service import get_all_vehicles


def test_seed_database_idempotent(tmp_path, isolated_app):
    """Verify that seed_database populates vehicles initially and does not duplicate on re-run."""
    with isolated_app.app_context():
        # Clean state has 0 vehicles
        assert len(get_all_vehicles()) == 0

        # First run inserts demo vehicles
        inserted = seed_database()
        assert inserted == 5
        assert len(get_all_vehicles()) == 5

        # Second run should skip and insert 0 vehicles
        inserted_again = seed_database()
        assert inserted_again == 0
        assert len(get_all_vehicles()) == 5
