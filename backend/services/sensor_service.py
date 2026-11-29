"""
Sensor service module managing simulated and physical IoT sensor events.
"""

from datetime import datetime, timezone
import json
import sqlite3
from database.db import get_db, get_db_context
from backend.services.exceptions import ValidationError

SUPPORTED_SENSOR_TYPES = {"ir_vehicle", "traffic_light", "speed_sensor", "barrier", "system"}


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def get_all_sensor_events(sensor_type: str | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
    """Retrieve history of sensor events, with optional sensor_type filter."""
    db = get_db()
    cursor = db.cursor()

    conditions = []
    params = []

    if sensor_type:
        clean_type = sensor_type.strip().lower()
        if clean_type not in SUPPORTED_SENSOR_TYPES:
            raise ValidationError(
                f"Invalid sensor_type filter '{sensor_type}'. Supported: {', '.join(sorted(SUPPORTED_SENSOR_TYPES))}"
            )
        conditions.append("sensor_type = ?")
        params.append(clean_type)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    query = f"""
        SELECT * FROM sensor_events
        {where_clause}
        ORDER BY received_at DESC, id DESC
        LIMIT ? OFFSET ?;
    """
    params.extend([max(1, min(limit, 1000)), max(0, offset)])

    cursor.execute(query, tuple(params))
    return [_row_to_dict(r) for r in cursor.fetchall()]


def create_sensor_event(data: dict) -> dict:
    """Record an incoming sensor event."""
    if not isinstance(data, dict):
        raise ValidationError("Request payload must be a JSON object")

    sensor_type = data.get("sensor_type")
    if not sensor_type or not isinstance(sensor_type, str):
        raise ValidationError("Field 'sensor_type' is required")

    clean_type = sensor_type.strip().lower()
    if clean_type not in SUPPORTED_SENSOR_TYPES:
        raise ValidationError(
            f"Invalid sensor_type '{sensor_type}'. Supported: {', '.join(sorted(SUPPORTED_SENSOR_TYPES))}"
        )

    sensor_id = (data.get("sensor_id") or "").strip() or None
    event_value = data.get("event_value")
    if event_value is not None:
        event_value = str(event_value).strip()

    source = (data.get("source") or "simulation").strip()

    received_at = data.get("received_at")
    if received_at:
        if not isinstance(received_at, str) or not received_at.strip():
            raise ValidationError("Field 'received_at' must be a valid ISO datetime string")
    else:
        received_at = datetime.now(timezone.utc).isoformat()

    device_timestamp = data.get("device_timestamp") or data.get("timestamp")
    if device_timestamp and isinstance(device_timestamp, str):
        device_timestamp = device_timestamp.strip()
    else:
        device_timestamp = None

    raw_payload = data.get("raw_payload")
    if raw_payload is not None:
        if isinstance(raw_payload, (dict, list)):
            raw_payload = json.dumps(raw_payload)
        else:
            raw_payload = str(raw_payload)

    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO sensor_events (sensor_id, sensor_type, event_value, source, received_at, device_timestamp, raw_payload)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (sensor_id, clean_type, event_value, source, received_at, device_timestamp, raw_payload),
        )
        new_id = cursor.lastrowid

    cursor = get_db().cursor()
    cursor.execute("SELECT * FROM sensor_events WHERE id = ?;", (new_id,))
    return _row_to_dict(cursor.fetchone())
