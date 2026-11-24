"""
Database tests covering schema initialization, constraints, foreign keys, and health checks.
"""

import sqlite3
import pytest
from database.db import init_db, check_db_health, get_db_context, _create_connection


def test_db_initialization_and_tables(tmp_path):
    """Verify that init_db creates all required tables and indexes."""
    db_file = tmp_path / "schema_test.db"
    init_db(db_path=db_file)

    conn = _create_connection(db_file)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
    tables = {r[0] for r in cursor.fetchall()}

    expected_tables = {"vehicles", "violations", "sensor_events", "evidence"}
    assert expected_tables.issubset(tables)

    # Check indexes exist
    cursor.execute("SELECT name FROM sqlite_master WHERE type='index';")
    indexes = {r[0] for r in cursor.fetchall()}
    assert "idx_vehicles_plate_number" in indexes
    assert "idx_violations_timestamp" in indexes
    assert "idx_violations_violation_type" in indexes
    conn.close()


def test_foreign_key_enforcement(tmp_path):
    """Verify that SQLite foreign key constraints are enforced on connections."""
    db_file = tmp_path / "fk_test.db"
    init_db(db_path=db_file)

    conn = _create_connection(db_file)
    cursor = conn.cursor()

    # Attempt to insert violation pointing to non-existent vehicle_id
    with pytest.raises(sqlite3.IntegrityError):
        cursor.execute(
            """
            INSERT INTO violations (vehicle_id, plate_number, violation_type, timestamp)
            VALUES (99999, 'XX-00-XX-0000', 'red_light', '2026-01-01T00:00:00Z');
            """
        )
    conn.close()


def test_duplicate_plate_prevention_db_level(tmp_path):
    """Verify that plate_number uniqueness constraint is enforced."""
    db_file = tmp_path / "unique_test.db"
    init_db(db_path=db_file)

    conn = _create_connection(db_file)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO vehicles (plate_number, vehicle_type) VALUES ('KA-01-AA-1111', 'car');"
    )
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError):
        cursor.execute(
            "INSERT INTO vehicles (plate_number, vehicle_type) VALUES ('KA-01-AA-1111', 'bike');"
        )
    conn.close()


def test_database_health_check_healthy_and_unhealthy(tmp_path):
    """Verify check_db_health reports accurate status."""
    db_file = tmp_path / "health_test.db"
    init_db(db_path=db_file)

    is_healthy, msg = check_db_health(db_path=db_file)
    assert is_healthy is True
    assert msg == "connected"

    # Corrupt or empty file with missing tables
    empty_file = tmp_path / "empty.db"
    conn = sqlite3.connect(str(empty_file))
    conn.close()

    is_healthy_empty, msg_empty = check_db_health(db_path=empty_file)
    assert is_healthy_empty is False
    assert "Missing required tables" in msg_empty


def test_transaction_rollback_on_error(tmp_path):
    """Verify that get_db_context rolls back transactions when an exception occurs."""
    db_file = tmp_path / "tx_test.db"
    init_db(db_path=db_file)

    with pytest.raises(RuntimeError):
        with get_db_context(db_path=db_file) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO vehicles (plate_number, vehicle_type) VALUES ('TX-01-AA-1234', 'car');"
            )
            raise RuntimeError("Simulated transaction failure")

    # Verify that the vehicle was rolled back
    conn = _create_connection(db_file)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM vehicles WHERE plate_number = 'TX-01-AA-1234';")
    assert cursor.fetchone()[0] == 0
    conn.close()
