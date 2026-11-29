"""
Database management module for Smart Traffic Violation Detection System.

Handles SQLite connection pooling per request, schema initialization,
safe transactions, foreign key enforcement, and health monitoring.
"""

import sqlite3
import logging
from pathlib import Path
from contextlib import contextmanager
from flask import g, current_app, Flask

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def get_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    """
    Get a database connection. Within Flask application context, the connection
    is cached in `g.db` and reused across the request lifecycle.
    
    :param db_path: Optional explicit database path (for CLI or standalone scripts)
    :return: sqlite3.Connection instance with Row factory and foreign keys enabled
    """
    try:
        from flask import has_app_context
        in_flask = has_app_context()
    except ImportError:
        in_flask = False

    if in_flask and db_path is None:
        if "db" not in g:
            target_path = current_app.config.get("DATABASE_PATH")
            g.db = _create_connection(target_path)
        return g.db

    # Standalone or explicit path provided
    return _create_connection(db_path)


def _create_connection(db_path: Path | str | None) -> sqlite3.Connection:
    """Helper to open and configure a SQLite connection."""
    if db_path is None:
        from config.config import get_config
        db_path = get_config().DATABASE_PATH

    path_obj = Path(db_path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(path_obj),
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    # Enforce SQLite foreign key constraints on every connection
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def close_db(e=None) -> None:
    """Close the database connection registered in Flask's g context."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def get_db_context(db_path: Path | str | None = None):
    """
    Context manager providing safe transaction handling.
    Commits on successful completion, rolls back on exception.
    """
    conn = get_db(db_path)
    try:
        yield conn
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.error("Transaction rolled back due to error: %s", exc)
        raise


def init_db(app: Flask | None = None, db_path: Path | str | None = None) -> None:
    """
    Initialize database tables and indexes from schema.sql.
    Idempotent: uses CREATE TABLE IF NOT EXISTS.
    """
    if app is not None and db_path is None:
        target_path = app.config.get("DATABASE_PATH")
    elif db_path is not None:
        target_path = db_path
    else:
        from config.config import get_config
        target_path = get_config().DATABASE_PATH

    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found at {SCHEMA_PATH}")

    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

    conn = _create_connection(target_path)
    try:
        with conn:
            # Pre-migration for existing databases before running schema script:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='violations';")
            if cursor.fetchone():
                cursor.execute("PRAGMA table_info(violations);")
                cols = [row[1] for row in cursor.fetchall()]
                if "tracking_id" not in cols:
                    cursor.execute("ALTER TABLE violations ADD COLUMN tracking_id INTEGER;")
                    logger.info("Migrated violations table: added tracking_id column")

            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sensor_events';")
            if cursor.fetchone():
                cursor.execute("PRAGMA table_info(sensor_events);")
                sensor_cols = [row[1] for row in cursor.fetchall()]
                if "device_timestamp" not in sensor_cols:
                    cursor.execute("ALTER TABLE sensor_events ADD COLUMN device_timestamp DATETIME;")
                    logger.info("Migrated sensor_events table: added device_timestamp column")

            conn.executescript(schema_sql)
        logger.info("Database initialized successfully at %s", target_path)
    finally:
        conn.close()


def check_db_health(db_path: Path | str | None = None) -> tuple[bool, str]:
    """
    Check database connectivity and verify table integrity.
    
    :param db_path: Optional path to database file
    :return: (is_healthy: bool, message: str)
    """
    try:
        conn = get_db(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT 1;")
        result = cursor.fetchone()
        if not result or result[0] != 1:
            return False, "Database probe query returned unexpected result"

        # Check required tables exist
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = {row[0] for row in cursor.fetchall()}
        required = {"vehicles", "violations", "sensor_events", "evidence", "hardware_commands", "mqtt_devices"}
        missing = required - tables
        if missing:
            return False, f"Missing required tables: {', '.join(missing)}"

        return True, "connected"
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        return False, str(exc)
