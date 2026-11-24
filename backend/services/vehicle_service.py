"""
Vehicle service module for vehicle registration, queries, and lifecycle management.
"""

from datetime import datetime, timezone
import sqlite3
from database.db import get_db, get_db_context
from backend.services.exceptions import (
    ValidationError,
    ResourceNotFoundError,
    DuplicateResourceError,
    ResourceConflictError,
)


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def get_all_vehicles(plate_number: str | None = None) -> list[dict]:
    """Retrieve all vehicles, with optional plate_number case-insensitive search."""
    db = get_db()
    cursor = db.cursor()
    if plate_number:
        clean_plate = plate_number.strip().upper()
        cursor.execute(
            "SELECT * FROM vehicles WHERE UPPER(plate_number) LIKE ? ORDER BY id DESC;",
            (f"%{clean_plate}%",),
        )
    else:
        cursor.execute("SELECT * FROM vehicles ORDER BY id DESC;")

    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_vehicle_by_id(vehicle_id: int) -> dict:
    """Retrieve single vehicle by its primary key ID."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM vehicles WHERE id = ?;", (vehicle_id,))
    row = cursor.fetchone()
    if not row:
        raise ResourceNotFoundError(f"Vehicle with ID {vehicle_id} not found")
    return _row_to_dict(row)


def get_vehicle_by_plate(plate_number: str) -> dict | None:
    """Retrieve single vehicle by plate number."""
    if not plate_number:
        return None
    clean_plate = plate_number.strip().upper()
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM vehicles WHERE UPPER(plate_number) = ?;", (clean_plate,))
    return _row_to_dict(cursor.fetchone())


def create_vehicle(data: dict) -> dict:
    """
    Register a new vehicle.
    Requires plate_number. Optional: vehicle_type, owner_name, vehicle_model, color.
    """
    if not isinstance(data, dict):
        raise ValidationError("Request payload must be a JSON object")

    plate_number = data.get("plate_number")
    if not plate_number or not isinstance(plate_number, str) or not plate_number.strip():
        raise ValidationError("Field 'plate_number' is required and cannot be empty")

    clean_plate = plate_number.strip().upper()
    if len(clean_plate) > 32:
        raise ValidationError("Field 'plate_number' cannot exceed 32 characters")

    # Check for existing vehicle with same plate
    existing = get_vehicle_by_plate(clean_plate)
    if existing:
        raise DuplicateResourceError(f"Vehicle with plate number '{clean_plate}' already exists")

    vehicle_type = (data.get("vehicle_type") or "").strip() or None
    owner_name = (data.get("owner_name") or "").strip() or None
    vehicle_model = (data.get("vehicle_model") or "").strip() or None
    color = (data.get("color") or "").strip() or None

    now = datetime.now(timezone.utc).isoformat()

    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO vehicles (plate_number, vehicle_type, owner_name, vehicle_model, color, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (clean_plate, vehicle_type, owner_name, vehicle_model, color, now, now),
        )
        new_id = cursor.lastrowid

    return get_vehicle_by_id(new_id)


def update_vehicle(vehicle_id: int, data: dict) -> dict:
    """Update details of an existing vehicle."""
    if not isinstance(data, dict):
        raise ValidationError("Request payload must be a JSON object")

    current_vehicle = get_vehicle_by_id(vehicle_id)

    # If updating plate_number, check uniqueness
    new_plate = data.get("plate_number")
    if new_plate is not None:
        if not isinstance(new_plate, str) or not new_plate.strip():
            raise ValidationError("Field 'plate_number' cannot be empty")
        clean_plate = new_plate.strip().upper()
        if clean_plate != current_vehicle["plate_number"]:
            conflict = get_vehicle_by_plate(clean_plate)
            if conflict and conflict["id"] != vehicle_id:
                raise DuplicateResourceError(f"Vehicle with plate number '{clean_plate}' already exists")
    else:
        clean_plate = current_vehicle["plate_number"]

    vehicle_type = data.get("vehicle_type", current_vehicle["vehicle_type"])
    owner_name = data.get("owner_name", current_vehicle["owner_name"])
    vehicle_model = data.get("vehicle_model", current_vehicle["vehicle_model"])
    color = data.get("color", current_vehicle["color"])

    now = datetime.now(timezone.utc).isoformat()

    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute(
            """
            UPDATE vehicles
            SET plate_number = ?, vehicle_type = ?, owner_name = ?, vehicle_model = ?, color = ?, updated_at = ?
            WHERE id = ?;
            """,
            (clean_plate, vehicle_type, owner_name, vehicle_model, color, now, vehicle_id),
        )

    return get_vehicle_by_id(vehicle_id)


def delete_vehicle(vehicle_id: int) -> bool:
    """
    Delete a vehicle safely.
    Prevents deletion if referenced by historical violations to preserve audit integrity.
    """
    get_vehicle_by_id(vehicle_id)  # Will raise 404 if not found

    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT COUNT(*) FROM violations WHERE vehicle_id = ?;", (vehicle_id,))
    violation_count = cursor.fetchone()[0]

    if violation_count > 0:
        raise ResourceConflictError(
            f"Cannot delete vehicle ID {vehicle_id}: referenced by {violation_count} historical violation record(s)"
        )

    with get_db_context() as conn:
        del_cursor = conn.cursor()
        del_cursor.execute("DELETE FROM vehicles WHERE id = ?;", (vehicle_id,))

    return True
