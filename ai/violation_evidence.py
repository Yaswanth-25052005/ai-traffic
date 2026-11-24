"""
Violation evidence capture and annotation module.

Generates annotated proof frames with violation classification banners,
tracking bounding boxes, stop line markers, traffic light state badges,
and recognized license plate details, securely saving them to disk.
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any
import cv2
import numpy as np

from config.config import get_config
from database.db import get_db, get_db_context

logger = logging.getLogger(__name__)


def sanitize_filename_component(name: str) -> str:
    """Sanitize components to prevent directory traversal and invalid path characters."""
    return re.sub(r"[^a-zA-Z0-9_\-]", "_", str(name).strip())


def save_violation_evidence(
    frame: np.ndarray,
    violation_data: dict[str, Any],
    evidence_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    violation_id: int | None = None,
) -> tuple[str, int | None]:
    """
    Annotate and securely save a violation evidence snapshot.

    :param frame: Raw or annotated BGR frame from video pipeline
    :param violation_data: Metadata dictionary describing violation
    :param evidence_dir: Storage directory (defaults to Config.EVIDENCE_DIR)
    :param db_path: Optional explicit DB path for evidence table persistence
    :param violation_id: Optional ID of persisted violation record for foreign key link
    :return: (relative_file_path: str, evidence_id: int | None)
    """
    config = get_config()
    target_dir = Path(evidence_dir or config.EVIDENCE_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)

    v_type = sanitize_filename_component(violation_data.get("violation_type", "violation"))
    track_id = sanitize_filename_component(violation_data.get("track_id", "unknown"))

    # Canonical timestamp resolution (synchronize with violation record)
    raw_ts = violation_data.get("timestamp")
    if raw_ts:
        try:
            canonical_dt = datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
            if canonical_dt.tzinfo is None:
                canonical_dt = canonical_dt.replace(tzinfo=timezone.utc)
        except Exception:
            canonical_dt = datetime.now(timezone.utc)
    else:
        canonical_dt = datetime.now(timezone.utc)

    ts_slug = canonical_dt.strftime("%Y%m%d_%H%M%S_%f")[:19]
    filename = f"violation_{v_type}_{ts_slug}_track_{track_id}.jpg"
    full_path = target_dir / filename

    # Prevent path traversal
    try:
        resolved_full = full_path.resolve()
        resolved_dir = target_dir.resolve()
        if not str(resolved_full).startswith(str(resolved_dir)):
            raise ValueError(f"Path traversal detected: {full_path}")
    except Exception as pt_err:
        logger.error("Security validation failed for evidence path: %s", pt_err)
        filename = f"violation_{ts_slug}.jpg"
        full_path = target_dir / filename

    # Create annotated evidence image
    annotated = frame.copy()
    h, w = annotated.shape[:2]

    # 1. Overlay top banner
    banner_h = 50
    overlay = annotated.copy()
    # Dark red / charcoal banner for violation candidates
    cv2.rectangle(overlay, (0, 0), (w, banner_h), (20, 20, 100), -1)
    cv2.addWeighted(overlay, 0.75, annotated, 0.25, 0, annotated)

    # Banner Title
    type_label = v_type.replace("_", " ").upper()
    title_text = f"[VIOLATION CANDIDATE] {type_label}"
    cv2.putText(
        annotated,
        title_text,
        (15, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (0, 50, 255),
        2,
        cv2.LINE_AA,
    )

    # Sub-banner text
    class_name = violation_data.get("vehicle_class", "vehicle").upper()
    conf = float(violation_data.get("confidence", 0.0))
    sig_state = violation_data.get("signal_state", "N/A")
    info_text = f"Track: #{track_id} | Class: {class_name} | Conf: {conf:.2f} | Signal: {sig_state} | {canonical_dt.strftime('%Y-%m-%d %H:%M:%S UTC')}"
    cv2.putText(
        annotated,
        info_text,
        (15, 42),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (220, 220, 220),
        1,
        cv2.LINE_AA,
    )

    # 2. Draw Stop Line if Red-Light Violation
    stop_line = violation_data.get("stop_line")
    if stop_line and len(stop_line) == 2:
        p1, p2 = stop_line
        cv2.line(annotated, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), (0, 0, 255), 2, cv2.LINE_AA)
        cv2.putText(
            annotated,
            "STOP LINE (RED)",
            (int(p1[0]) + 10, int(p1[1]) - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 0, 255),
            1,
            cv2.LINE_AA,
        )

    # 3. Draw Vehicle Bounding Box
    bbox = violation_data.get("bbox")
    if bbox and len(bbox) == 4:
        bx1, by1, bx2, by2 = [int(v) for v in bbox]
        cv2.rectangle(annotated, (bx1, by1), (bx2, by2), (0, 0, 255), 2)

        # Vehicle label
        plate_str = violation_data.get("plate_number")
        badge_label = f"{class_name} #{track_id}"
        if plate_str:
            badge_label += f" [{plate_str}]"

        (tw, th), _ = cv2.getTextSize(badge_label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(annotated, (bx1, max(0, by1 - 22)), (bx1 + tw + 8, max(22, by1)), (0, 0, 255), -1)
        cv2.putText(
            annotated,
            badge_label,
            (bx1 + 4, max(16, by1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    # 4. Draw Helmet / Rider Box if No-Helmet Violation
    if v_type == "no_helmet" and "helmet_bbox" in violation_data:
        h_bbox = violation_data["helmet_bbox"]
        if h_bbox and len(h_bbox) == 4:
            hx1, hy1, hx2, hy2 = [int(v) for v in h_bbox]
            cv2.rectangle(annotated, (hx1, hy1), (hx2, hy2), (0, 140, 255), 2)
            cv2.putText(
                annotated,
                "NO HELMET",
                (hx1, max(15, hy1 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (0, 140, 255),
                1,
                cv2.LINE_AA,
            )

    # Write annotated evidence file
    success = cv2.imwrite(str(full_path), annotated)
    if not success:
        logger.error("Failed to write violation evidence image to %s", full_path)
        return "", None

    # Relative path for web serving and database
    # Standardize to forward slashes: evidence/violations/filename
    rel_path = f"evidence/violations/{filename}"
    evidence_id = None

    # Persist evidence metadata in database
    v_id = violation_id if violation_id is not None else violation_data.get("violation_id")
    try:
        captured_at_str = canonical_dt.isoformat()
        metadata_json = json.dumps(
            {
                "violation_type": v_type,
                "track_id": track_id,
                "confidence": conf,
                "vehicle_class": class_name,
                "plate_number": violation_data.get("plate_number"),
                "signal_state": sig_state,
            }
        )

        with get_db_context(db_path) as db:
            cursor = db.cursor()
            cursor.execute(
                """
                INSERT INTO evidence (violation_id, file_path, media_type, captured_at, metadata)
                VALUES (?, ?, 'image', ?, ?);
                """,
                (v_id, rel_path, captured_at_str, metadata_json),
            )
            evidence_id = cursor.lastrowid
    except Exception as db_err:
        logger.warning("Could not persist evidence record to DB, unlinking %s: %s", full_path, db_err)
        try:
            full_path.unlink(missing_ok=True)
        except Exception:
            pass
        return "", None

    logger.info("Saved violation evidence: %s (id: %s)", rel_path, evidence_id)
    return rel_path, evidence_id
