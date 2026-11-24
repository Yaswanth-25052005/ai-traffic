"""
ANPR Service Module for License Plate Persistence, Matching, and Evidence Storage.

Handles queries against the registered vehicles table, saves cropped plate evidence,
and records recognition history in SQLite.
"""

import os
import re
import time
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from database.db import get_db, get_db_context
from backend.services.exceptions import ResourceNotFoundError, ValidationError

logger = logging.getLogger(__name__)


class ANPRService:
    """
    Domain service for ANPR records, vehicle lookups, and plate evidence files.
    """

    @classmethod
    def lookup_vehicle(cls, plate_number: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
        """
        Search registered demonstration vehicles table by license plate.

        :param plate_number: Cleaned/normalized plate string (e.g. 'TS09AB1234')
        :param db_path: Optional explicit DB path
        :return: Vehicle dict or None if not registered
        """
        if not plate_number:
            return None

        clean_plate = re.sub(r"[^A-Za-z0-9]", "", plate_number).upper()

        conn = get_db(db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, plate_number, vehicle_type, owner_name, vehicle_model, color, created_at, updated_at
            FROM vehicles
            WHERE UPPER(REPLACE(REPLACE(plate_number, ' ', ''), '-', '')) = ?
            """,
            (clean_plate,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    @classmethod
    def save_plate_evidence(
        cls,
        crop: np.ndarray,
        tracking_id: int | None,
        plate_text: str,
        output_dir: Path | str | None = None,
    ) -> str | None:
        """
        Safely write cropped plate image to evidence storage directory.

        :param crop: Cropped plate image (BGR)
        :param tracking_id: Vehicle tracking ID
        :param plate_text: Recognized plate string
        :param output_dir: Optional custom storage directory
        :return: Relative file path string or None on failure
        """
        if crop is None or not isinstance(crop, np.ndarray) or crop.size == 0:
            return None

        if output_dir is None:
            from config.config import get_config
            output_dir = get_config().PLATE_EVIDENCE_DIR

        out_path_dir = Path(output_dir)
        out_path_dir.mkdir(parents=True, exist_ok=True)

        clean_tag = re.sub(r"[^A-Za-z0-9]", "", plate_text or "UNKNOWN")
        tid_str = f"track_{tracking_id}" if tracking_id is not None else "track_unknown"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        filename = f"plate_{timestamp}_{tid_str}_{clean_tag}.jpg"
        full_path = out_path_dir / filename

        try:
            cv2.imwrite(str(full_path), crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
            # Return relative path for database storage (e.g., 'evidence/plates/...')
            from config.config import Config
            try:
                rel_path = full_path.relative_to(Config.BASE_DIR)
                return str(rel_path).replace("\\", "/")
            except ValueError:
                return str(full_path).replace("\\", "/")
        except Exception as exc:
            logger.error("Failed to save plate evidence crop: %s", exc)
            return None

    @classmethod
    def record_recognition(
        cls,
        tracking_id: int | None,
        original_ocr_text: str,
        normalized_plate: str,
        ocr_confidence: float,
        plate_detection_confidence: float = 0.0,
        is_valid_format: bool = True,
        vehicle_id: int | None = None,
        recognition_status: str = "recognized",
        evidence_path: str | None = None,
        db_path: Path | str | None = None,
    ) -> dict[str, Any]:
        """
        Persist a plate recognition event into the plate_recognitions table.

        :return: Dict representation of newly inserted recognition record
        """
        if not normalized_plate:
            raise ValidationError("normalized_plate is required")

        valid_statuses = ("matched", "unknown", "low_confidence", "invalid_format", "recognized")
        if recognition_status not in valid_statuses:
            recognition_status = "recognized"

        with get_db_context(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO plate_recognitions (
                    tracking_id, original_ocr_text, normalized_plate,
                    ocr_confidence, plate_detection_confidence, is_valid_format,
                    vehicle_id, recognition_status, evidence_path, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    tracking_id,
                    original_ocr_text,
                    normalized_plate,
                    float(ocr_confidence),
                    float(plate_detection_confidence),
                    1 if is_valid_format else 0,
                    vehicle_id,
                    recognition_status,
                    evidence_path,
                ),
            )
            rec_id = cursor.lastrowid

            cursor.execute(
                """
                SELECT r.*, v.owner_name, v.vehicle_type, v.vehicle_model
                FROM plate_recognitions r
                LEFT JOIN vehicles v ON r.vehicle_id = v.id
                WHERE r.id = ?
                """,
                (rec_id,),
            )
            row = cursor.fetchone()
            return dict(row) if row else {"id": rec_id, "normalized_plate": normalized_plate}

    @classmethod
    def get_recent_recognitions(
        cls,
        limit: int = 20,
        offset: int = 0,
        db_path: Path | str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve recent plate recognition events joined with registered vehicle metadata."""
        conn = get_db(db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT r.id, r.tracking_id, r.original_ocr_text, r.normalized_plate,
                   r.ocr_confidence, r.plate_detection_confidence, r.is_valid_format,
                   r.vehicle_id, r.recognition_status, r.evidence_path, r.timestamp,
                   v.owner_name, v.vehicle_type, v.vehicle_model, v.color
            FROM plate_recognitions r
            LEFT JOIN vehicles v ON r.vehicle_id = v.id
            ORDER BY r.timestamp DESC, r.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        rows = cursor.fetchall()
        return [dict(r) for r in rows]

    @classmethod
    def get_recognition_by_id(cls, rec_id: int, db_path: Path | str | None = None) -> dict[str, Any]:
        """Retrieve single recognition record by ID."""
        conn = get_db(db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT r.*, v.owner_name, v.vehicle_type, v.vehicle_model, v.color
            FROM plate_recognitions r
            LEFT JOIN vehicles v ON r.vehicle_id = v.id
            WHERE r.id = ?
            """,
            (rec_id,),
        )
        row = cursor.fetchone()
        if not row:
            raise ResourceNotFoundError(f"Plate recognition record #{rec_id} not found")
        return dict(row)
