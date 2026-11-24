"""
Evidence service module managing violation evidence metadata.
"""

from datetime import datetime, timezone
import json
import sqlite3
from database.db import get_db, get_db_context
from backend.services.exceptions import ValidationError, ResourceNotFoundError


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def get_all_evidence(violation_id: int | None = None, limit: int = 100, offset: int = 0) -> list[dict]:
    """Retrieve evidence records with optional violation_id filter."""
    db = get_db()
    cursor = db.cursor()

    conditions = []
    params = []

    if violation_id is not None:
        try:
            v_id = int(violation_id)
            conditions.append("violation_id = ?")
            params.append(v_id)
        except (ValueError, TypeError):
            raise ValidationError("Filter 'violation_id' must be an integer")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    query = f"""
        SELECT * FROM evidence
        {where_clause}
        ORDER BY captured_at DESC, id DESC
        LIMIT ? OFFSET ?;
    """
    params.extend([max(1, min(limit, 1000)), max(0, offset)])

    cursor.execute(query, tuple(params))
    return [_row_to_dict(r) for r in cursor.fetchall()]


def get_evidence_by_id(evidence_id: int) -> dict:
    """Retrieve a single evidence record by ID."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM evidence WHERE id = ?;", (evidence_id,))
    row = cursor.fetchone()
    if not row:
        raise ResourceNotFoundError(f"Evidence record with ID {evidence_id} not found")
    return _row_to_dict(row)


def create_evidence(data: dict) -> dict:
    """
    Store metadata for a captured evidence item.
    Requires file_path. Optional: violation_id, media_type, captured_at, metadata.
    """
    if not isinstance(data, dict):
        raise ValidationError("Request payload must be a JSON object")

    file_path = data.get("file_path")
    if not file_path or not isinstance(file_path, str) or not file_path.strip():
        raise ValidationError("Field 'file_path' is required and cannot be empty")

    clean_file_path = file_path.strip()

    violation_id = data.get("violation_id")
    if violation_id is not None:
        try:
            violation_id = int(violation_id)
        except (ValueError, TypeError):
            raise ValidationError("Field 'violation_id' must be an integer")

        db = get_db()
        cursor = db.cursor()
        cursor.execute("SELECT id FROM violations WHERE id = ?;", (violation_id,))
        if not cursor.fetchone():
            raise ValidationError(f"Referenced violation ID {violation_id} does not exist")

    media_type = (data.get("media_type") or "image").strip().lower()

    captured_at = data.get("captured_at")
    if captured_at:
        if not isinstance(captured_at, str) or not captured_at.strip():
            raise ValidationError("Field 'captured_at' must be a valid ISO datetime string")
    else:
        captured_at = datetime.now(timezone.utc).isoformat()

    metadata = data.get("metadata")
    if metadata is not None:
        if isinstance(metadata, (dict, list)):
            metadata = json.dumps(metadata)
        else:
            metadata = str(metadata)

    with get_db_context() as db:
        cursor = db.cursor()
        cursor.execute(
            """
            INSERT INTO evidence (violation_id, file_path, media_type, captured_at, metadata)
            VALUES (?, ?, ?, ?, ?);
            """,
            (violation_id, clean_file_path, media_type, captured_at, metadata),
        )
        new_id = cursor.lastrowid

    return get_evidence_by_id(new_id)
