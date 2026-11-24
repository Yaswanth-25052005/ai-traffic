"""
Violation service module managing traffic infractions, validation, and review statuses.
"""

from datetime import datetime, timezone
import sqlite3
from database.db import get_db, get_db_context
from backend.services.exceptions import (
    ValidationError,
    ResourceNotFoundError,
)

SUPPORTED_VIOLATION_TYPES = {"red_light", "no_helmet", "triple_riding", "overspeeding"}
SUPPORTED_REVIEW_STATUSES = {"pending", "approved", "rejected"}


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def get_all_violations(
    violation_type: str | None = None,
    plate_number: str | None = None,
    review_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Retrieve violations with filtering by type, plate number, and status."""
    db = get_db()
    cursor = db.cursor()

    conditions = []
    params = []

    if violation_type:
        clean_type = violation_type.strip().lower()
        if clean_type not in SUPPORTED_VIOLATION_TYPES:
            raise ValidationError(
                f"Invalid violation_type filter '{violation_type}'. Supported: {', '.join(sorted(SUPPORTED_VIOLATION_TYPES))}"
            )
        conditions.append("violation_type = ?")
        params.append(clean_type)

    if plate_number:
        clean_plate = plate_number.strip().upper()
        conditions.append("UPPER(plate_number) LIKE ?")
        params.append(f"%{clean_plate}%")

    if review_status:
        clean_status = review_status.strip().lower()
        if clean_status not in SUPPORTED_REVIEW_STATUSES:
            raise ValidationError(
                f"Invalid review_status filter '{review_status}'. Supported: {', '.join(sorted(SUPPORTED_REVIEW_STATUSES))}"
            )
        conditions.append("review_status = ?")
        params.append(clean_status)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    query = f"""
        SELECT * FROM violations
        {where_clause}
        ORDER BY timestamp DESC, id DESC
        LIMIT ? OFFSET ?;
    """
    params.extend([max(1, min(limit, 500)), max(0, offset)])

    cursor.execute(query, tuple(params))
    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_violation_by_id(violation_id: int) -> dict:
    """Retrieve a single violation by ID."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM violations WHERE id = ?;", (violation_id,))
    row = cursor.fetchone()
    if not row:
        raise ResourceNotFoundError(f"Violation with ID {violation_id} not found")
    return _row_to_dict(row)


def create_violation(data: dict) -> dict:
    """
    Record a new traffic violation.
    Validates violation_type, confidence (0.0 to 1.0), and review_status.
    """
    if not isinstance(data, dict):
        raise ValidationError("Request payload must be a JSON object")

    violation_type = data.get("violation_type")
    if not violation_type or not isinstance(violation_type, str):
        raise ValidationError("Field 'violation_type' is required")

    clean_type = violation_type.strip().lower()
    if clean_type not in SUPPORTED_VIOLATION_TYPES:
        raise ValidationError(
            f"Invalid violation_type '{violation_type}'. Supported: {', '.join(sorted(SUPPORTED_VIOLATION_TYPES))}"
        )

    confidence = data.get("confidence")
    if confidence is not None:
        try:
            confidence = float(confidence)
            if not (0.0 <= confidence <= 1.0):
                raise ValueError()
        except (ValueError, TypeError):
            raise ValidationError("Field 'confidence' must be a numeric value between 0.0 and 1.0")

    review_status = data.get("review_status", "pending")
    if not isinstance(review_status, str):
        raise ValidationError("Field 'review_status' must be a string")
    clean_status = review_status.strip().lower()
    if clean_status not in SUPPORTED_REVIEW_STATUSES:
        raise ValidationError(
            f"Invalid review_status '{review_status}'. Supported: {', '.join(sorted(SUPPORTED_REVIEW_STATUSES))}"
        )

    timestamp = data.get("timestamp")
    if timestamp:
        if not isinstance(timestamp, str) or not timestamp.strip():
            raise ValidationError("Field 'timestamp' must be a valid ISO datetime string")
    else:
        timestamp = datetime.now(timezone.utc).isoformat()

    plate_number = (data.get("plate_number") or "").strip().upper() or None
    vehicle_id = data.get("vehicle_id")

    db = get_db()
    if vehicle_id is not None:
        try:
            vehicle_id = int(vehicle_id)
        except (ValueError, TypeError):
            raise ValidationError("Field 'vehicle_id' must be an integer")
        cursor = db.cursor()
        cursor.execute("SELECT plate_number FROM vehicles WHERE id = ?;", (vehicle_id,))
        v_row = cursor.fetchone()
        if not v_row:
            raise ValidationError(f"Referenced vehicle ID {vehicle_id} does not exist")
        if not plate_number:
            plate_number = v_row["plate_number"]
    elif plate_number:
        # Check if plate belongs to a registered vehicle
        cursor = db.cursor()
        cursor.execute("SELECT id FROM vehicles WHERE UPPER(plate_number) = ?;", (plate_number,))
        v_row = cursor.fetchone()
        if v_row:
            vehicle_id = v_row["id"]

    evidence_path = (data.get("evidence_path") or "").strip() or None
    notes = (data.get("notes") or "").strip() or None
    created_at = datetime.now(timezone.utc).isoformat()
    tracking_id = data.get("tracking_id")
    if tracking_id is not None:
        try:
            tracking_id = int(tracking_id)
        except (ValueError, TypeError):
            tracking_id = None

    with get_db_context() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO violations (
                vehicle_id, plate_number, violation_type, confidence,
                timestamp, evidence_path, review_status, notes, created_at, tracking_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                vehicle_id,
                plate_number,
                clean_type,
                confidence,
                timestamp,
                evidence_path,
                clean_status,
                notes,
                created_at,
                tracking_id,
            ),
        )
        new_id = cursor.lastrowid

    return get_violation_by_id(new_id)


def get_violation_stats() -> dict:
    """Retrieve aggregated violation statistics by type, status, and totals."""
    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT COUNT(*) AS total FROM violations;")
    total = cursor.fetchone()["total"]

    cursor.execute(
        """
        SELECT violation_type, COUNT(*) AS count
        FROM violations
        GROUP BY violation_type;
        """
    )
    by_type = {row["violation_type"]: row["count"] for row in cursor.fetchall()}

    cursor.execute(
        """
        SELECT review_status, COUNT(*) AS count
        FROM violations
        GROUP BY review_status;
        """
    )
    by_status = {row["review_status"]: row["count"] for row in cursor.fetchall()}

    # Initialize standard counters
    for v_type in sorted(SUPPORTED_VIOLATION_TYPES):
        by_type.setdefault(v_type, 0)
    for v_status in sorted(SUPPORTED_REVIEW_STATUSES):
        by_status.setdefault(v_status, 0)

    return {
        "total": total,
        "by_type": by_type,
        "by_status": by_status,
    }


def update_violation_status(violation_id: int, review_status: str, notes: str | None = None) -> dict:
    """Update review status of a violation (pending, approved, rejected)."""
    get_violation_by_id(violation_id)  # Raises 404 if not found

    if not review_status or not isinstance(review_status, str):
        raise ValidationError("Field 'review_status' is required and must be a string")

    clean_status = review_status.strip().lower()
    if clean_status not in SUPPORTED_REVIEW_STATUSES:
        raise ValidationError(
            f"Invalid review_status '{review_status}'. Supported: {', '.join(sorted(SUPPORTED_REVIEW_STATUSES))}"
        )

    with get_db_context() as db:
        cursor = db.cursor()
        if notes is not None:
            cursor.execute(
                "UPDATE violations SET review_status = ?, notes = ? WHERE id = ?;",
                (clean_status, notes.strip(), violation_id),
            )
        else:
            cursor.execute(
                "UPDATE violations SET review_status = ? WHERE id = ?;",
                (clean_status, violation_id),
            )

    return get_violation_by_id(violation_id)


def update_violation_evidence_path(violation_id: int, evidence_path: str | None) -> dict:
    """Update evidence_path of an existing violation record."""
    get_violation_by_id(violation_id)  # Raises 404 if not found
    clean_path = evidence_path.strip() if evidence_path else None
    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute(
            "UPDATE violations SET evidence_path = ? WHERE id = ?;",
            (clean_path, violation_id),
        )
    return get_violation_by_id(violation_id)

