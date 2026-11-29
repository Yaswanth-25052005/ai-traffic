"""
IoT database service layer for MQTT device tracking, command history, and telemetry persistence.
"""

from datetime import datetime, timezone
import json
import logging
from typing import Any
import sqlite3

from database.db import get_db, get_db_context
from backend.services.exceptions import ValidationError, ResourceNotFoundError

logger = logging.getLogger(__name__)

SUPPORTED_COMMAND_TYPES = {"traffic_light", "led", "lcd", "barrier", "system"}
SUPPORTED_COMMAND_STATUSES = {"pending", "sent", "acknowledged", "failed"}
SUPPORTED_SENSOR_TYPES = {"ir_vehicle", "traffic_light", "speed_sensor", "barrier", "system"}


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def record_sensor_event_from_mqtt(
    payload: dict[str, Any],
    sensor_type: str,
    db_path: str | None = None,
) -> dict[str, Any]:
    """
    Persist an incoming MQTT telemetry message into the sensor_events table.
    Preserves exact distinction between ESP32 event time (device_timestamp)
    and server arrival time (received_at).
    """
    if not isinstance(payload, dict):
        raise ValidationError("MQTT payload must be a JSON dictionary")

    clean_type = str(sensor_type).strip().lower()
    if clean_type not in SUPPORTED_SENSOR_TYPES:
        raise ValidationError(f"Invalid sensor_type '{sensor_type}'. Supported: {', '.join(sorted(SUPPORTED_SENSOR_TYPES))}")

    device_id = str(payload.get("device_id") or "ESP32_UNKNOWN").strip()
    raw_val = payload.get("value")
    if raw_val is None:
        raw_val = payload.get("event", "UNKNOWN")
    event_value = str(raw_val).strip()

    source = str(payload.get("source") or ("simulation" if "sim" in device_id.lower() else "mqtt_esp32")).strip()
    device_ts = payload.get("timestamp") or payload.get("device_timestamp")
    if device_ts and isinstance(device_ts, str):
        device_timestamp = device_ts.strip()
    else:
        device_timestamp = None

    # Preserve explicit received_at / device_ts for point-in-time timeline synchronization
    received_at = payload.get("received_at") or device_timestamp or datetime.now(timezone.utc).isoformat()
    raw_payload_str = json.dumps(payload)

    with get_db_context(db_path) as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO sensor_events (
                sensor_id, sensor_type, event_value, source,
                received_at, device_timestamp, raw_payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (device_id, clean_type, event_value, source, received_at, device_timestamp, raw_payload_str),
        )
        new_id = cursor.lastrowid

    cursor = get_db(db_path).cursor()
    cursor.execute("SELECT * FROM sensor_events WHERE id = ?;", (new_id,))
    row = cursor.fetchone()
    logger.debug("Recorded MQTT sensor event #%d for device '%s' (type: %s, val: %s)", new_id, device_id, clean_type, event_value)
    return dict(row)


def record_device_heartbeat(
    device_id: str,
    status: str = "online",
    ip_address: str | None = None,
    firmware: str | None = None,
    metadata: dict[str, Any] | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """
    Register or update edge device heartbeat and operational status in mqtt_devices.
    """
    clean_id = str(device_id).strip()
    if not clean_id:
        raise ValidationError("Device ID must not be empty")

    clean_status = str(status).strip().lower()
    if clean_status not in ("online", "offline"):
        clean_status = "online"

    now_iso = datetime.now(timezone.utc).isoformat()
    meta_json = json.dumps(metadata) if metadata else None

    with get_db_context(db_path) as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO mqtt_devices (
                device_id, device_type, status, last_heartbeat,
                ip_address, firmware_version, metadata, updated_at
            ) VALUES (?, 'esp32', ?, ?, ?, ?, ?, ?)
            ON CONFLICT(device_id) DO UPDATE SET
                status = excluded.status,
                last_heartbeat = excluded.last_heartbeat,
                ip_address = COALESCE(excluded.ip_address, mqtt_devices.ip_address),
                firmware_version = COALESCE(excluded.firmware_version, mqtt_devices.firmware_version),
                metadata = COALESCE(excluded.metadata, mqtt_devices.metadata),
                updated_at = excluded.updated_at;
            """,
            (clean_id, clean_status, now_iso, ip_address, firmware, meta_json, now_iso),
        )

    cursor = get_db(db_path).cursor()
    cursor.execute("SELECT * FROM mqtt_devices WHERE device_id = ?;", (clean_id,))
    return _row_to_dict(cursor.fetchone())


def record_hardware_command(
    command_id: str,
    target_device: str,
    command_type: str,
    payload: dict[str, Any] | str,
    status: str = "sent",
    db_path: str | None = None,
) -> dict[str, Any]:
    """
    Log an issued hardware command in the hardware_commands table.
    """
    c_id = str(command_id).strip()
    t_dev = str(target_device).strip()
    c_type = str(command_type).strip().lower()
    c_status = str(status).strip().lower()

    if c_type not in SUPPORTED_COMMAND_TYPES:
        raise ValidationError(f"Invalid command_type '{command_type}'. Supported: {', '.join(sorted(SUPPORTED_COMMAND_TYPES))}")
    if c_status not in SUPPORTED_COMMAND_STATUSES:
        raise ValidationError(f"Invalid command status '{status}'. Supported: {', '.join(sorted(SUPPORTED_COMMAND_STATUSES))}")

    payload_str = json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_db_context(db_path) as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO hardware_commands (
                command_id, target_device, command_type, payload, status, issued_at
            ) VALUES (?, ?, ?, ?, ?, ?);
            """,
            (c_id, t_dev, c_type, payload_str, c_status, now_iso),
        )
        row_id = cursor.lastrowid

    cursor = get_db(db_path).cursor()
    cursor.execute("SELECT * FROM hardware_commands WHERE id = ?;", (row_id,))
    return _row_to_dict(cursor.fetchone())


def acknowledge_hardware_command(
    command_id: str,
    status: str = "acknowledged",
    response_payload: dict[str, Any] | str | None = None,
    db_path: str | None = None,
) -> dict[str, Any] | None:
    """
    Update command status when an acknowledgement message is received from ESP32.
    """
    c_id = str(command_id).strip()
    resp_str = json.dumps(response_payload) if isinstance(response_payload, (dict, list)) else (str(response_payload) if response_payload else None)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_db_context(db_path) as db:
        cursor = db.cursor()
        cursor.execute(
            """
            UPDATE hardware_commands
            SET status = ?, acknowledged_at = ?, response_payload = ?
            WHERE command_id = ?;
            """,
            (status, now_iso, resp_str, c_id),
        )

    cursor = get_db(db_path).cursor()
    cursor.execute("SELECT * FROM hardware_commands WHERE command_id = ?;", (c_id,))
    row = cursor.fetchone()
    return _row_to_dict(row)


def get_recent_commands(
    limit: int = 50,
    command_type: str | None = None,
    db_path: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve recent hardware command logs ordered by issued_at DESC."""
    db = get_db(db_path)
    cursor = db.cursor()
    params: list[Any] = []
    where_sql = ""
    if command_type:
        clean_t = command_type.strip().lower()
        if clean_t:
            where_sql = "WHERE command_type = ?"
            params.append(clean_t)
    params.append(max(1, min(limit, 500)))
    cursor.execute(
        f"""
        SELECT * FROM hardware_commands
        {where_sql}
        ORDER BY issued_at DESC, id DESC
        LIMIT ?;
        """,
        tuple(params),
    )
    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_recent_iot_events(
    limit: int = 50,
    sensor_type: str | None = None,
    db_path: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve recent sensor events from sensor_events table."""
    db = get_db(db_path)
    cursor = db.cursor()
    params = []
    where_sql = ""
    if sensor_type:
        where_sql = "WHERE sensor_type = ?"
        params.append(sensor_type.strip().lower())
    params.append(max(1, min(limit, 500)))
    cursor.execute(
        f"""
        SELECT * FROM sensor_events
        {where_sql}
        ORDER BY received_at DESC, id DESC
        LIMIT ?;
        """,
        tuple(params),
    )
    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_all_devices(db_path: str | None = None) -> list[dict[str, Any]]:
    """Retrieve all registered edge devices and their last heartbeat status."""
    db = get_db(db_path)
    cursor = db.cursor()
    cursor.execute("SELECT * FROM mqtt_devices ORDER BY updated_at DESC;")
    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_device_by_id(device_id: str, db_path: str | None = None) -> dict[str, Any] | None:
    """Retrieve edge device by ID."""
    db = get_db(db_path)
    cursor = db.cursor()
    cursor.execute("SELECT * FROM mqtt_devices WHERE device_id = ?;", (device_id.strip(),))
    return _row_to_dict(cursor.fetchone())
