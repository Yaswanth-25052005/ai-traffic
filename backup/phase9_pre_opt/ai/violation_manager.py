"""
Violation manager orchestrator.

Coordinates red-light crossing detection, motorcycle helmet detection,
ANPR license plate association, evidence capture, and database persistence.
"""

from collections import deque
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any
import numpy as np

from config.config import get_config
from ai.red_light_detector import RedLightDetector
from ai.helmet_detector import HelmetDetector
from ai.violation_evidence import save_violation_evidence
from backend.services.violation_service import create_violation, update_violation_evidence_path

logger = logging.getLogger(__name__)


class ViolationManager:
    """
    Central coordinator for traffic violation detection.
    Processes live video detections, manages detector states, attaches plate recognitions,
    generates proof snapshots, and records infractions to SQLite.
    """

    def __init__(
        self,
        red_light_detector: RedLightDetector | None = None,
        helmet_detector: HelmetDetector | None = None,
        evidence_dir: Path | str | None = None,
        db_path: Path | str | None = None,
        helmet_interval_frames: int | None = None,
    ):
        config = get_config()
        self.evidence_dir = Path(evidence_dir or config.EVIDENCE_DIR)
        self.db_path = db_path
        self.helmet_interval_frames = (
            helmet_interval_frames
            if helmet_interval_frames is not None
            else getattr(config, "HELMET_INTERVAL_FRAMES", 5)
        )

        self.red_light_detector = red_light_detector or RedLightDetector()
        self.helmet_detector = helmet_detector or HelmetDetector()

        # Previous centroids per track ID: track_id -> (cx, cy)
        self.active_centroids: dict[int, tuple[float, float]] = {}

        # Frame counter for periodic checks (e.g. helmet inspection)
        self.frame_counter: int = 0

        # Recent violations cache for dashboard feeds (latest 30)
        self.recent_violations: deque[dict[str, Any]] = deque(maxlen=30)

        # Violation counters
        self.red_light_count: int = 0
        self.no_helmet_count: int = 0
        self.total_violations: int = 0

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of violation engines and counters."""
        signal_state = self.red_light_detector.get_traffic_signal_state(self.db_path)
        return {
            "red_light_enabled": self.red_light_detector.enabled,
            "helmet_enabled": self.helmet_detector.enabled,
            "helmet_model_loaded": self.helmet_detector.is_loaded,
            "signal_state": signal_state.get("state", "UNKNOWN"),
            "is_active_red": signal_state.get("is_active_red", False),
            "signal_age_sec": signal_state.get("age_seconds", 0.0),
            "red_light_count": self.red_light_count,
            "no_helmet_count": self.no_helmet_count,
            "total_violations": self.total_violations,
            "active_tracks_tracked": len(self.active_centroids),
            "latest_violation": self.recent_violations[-1] if self.recent_violations else None,
        }

    def process_frame(
        self,
        frame: np.ndarray,
        detections: list[dict[str, Any]],
        frame_idx: int = 0,
        anpr_pipeline: Any | None = None,
        current_time: float | None = None,
        frame_timestamp: str | datetime | None = None,
        is_live_stream: bool = True,
        has_aligned_timeline: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Evaluate all tracked vehicles in the current frame for infractions.

        :param frame: Full BGR frame
        :param detections: List of detection dicts with 'bbox'/'bounding_box', 'track_id', 'class_name'
        :param frame_idx: Monotonically increasing frame index
        :param anpr_pipeline: Optional ANPR pipeline for license plate association
        :param current_time: Optional simulation timestamp for unit tests
        :param frame_timestamp: Canonical timestamp of the video frame
        :param is_live_stream: Whether video source is live stream (True) or offline file (False)
        :param has_aligned_timeline: Whether video timeline is aligned with sensor telemetry
        :return: List of newly recorded violation dictionaries
        """
        self.frame_counter = frame_idx
        new_violations: list[dict[str, Any]] = []

        if not detections:
            return new_violations

        # Canonical timestamp determination across entire frame processing
        if frame_timestamp is None:
            canonical_ts = datetime.now(timezone.utc).isoformat()
        elif isinstance(frame_timestamp, datetime):
            canonical_ts = frame_timestamp.isoformat()
        else:
            canonical_ts = str(frame_timestamp)

        # 1. Fetch signal state once per frame for red-light evaluation
        signal_info = self.red_light_detector.get_traffic_signal_state(
            db_path=self.db_path,
            crossing_timestamp=canonical_ts,
            is_live_stream=is_live_stream,
            has_aligned_timeline=has_aligned_timeline,
        )

        current_frame_tracks = set()

        for det in detections:
            track_id = det.get("track_id")
            if track_id is None:
                continue

            current_frame_tracks.add(track_id)
            # Support both 'bbox' and 'bounding_box' keys from VehicleDetector / ANPR
            raw_box = det.get("bbox") or det.get("bounding_box") or []
            if not raw_box or len(raw_box) != 4:
                continue
            bbox = [int(v) for v in raw_box]

            class_name = det.get("class_name", "vehicle").lower()
            cx = (bbox[0] + bbox[2]) / 2.0
            cy = (bbox[1] + bbox[3]) / 2.0
            curr_centroid = (cx, cy)

            prev_centroid = self.active_centroids.get(track_id)

            # ---------------------------------------------------------
            # A. RED-LIGHT VIOLATION CHECK
            # ---------------------------------------------------------
            if prev_centroid is not None and self.red_light_detector.enabled:
                red_light_candidate = self.red_light_detector.check_vehicle_crossing(
                    track_id=track_id,
                    prev_centroid=prev_centroid,
                    curr_centroid=curr_centroid,
                    frame_shape=frame.shape,
                    class_name=class_name,
                    bbox=bbox,
                    signal_info=signal_info,
                    db_path=self.db_path,
                    current_time=current_time,
                    crossing_timestamp=canonical_ts,
                    is_live_stream=is_live_stream,
                    has_aligned_timeline=has_aligned_timeline,
                )

                if red_light_candidate:
                    red_light_candidate["timestamp"] = canonical_ts
                    # Associate license plate from ANPR if available
                    plate = self._resolve_plate(det, track_id, anpr_pipeline)
                    if plate:
                        red_light_candidate["plate_number"] = plate

                    # Step 1: Persist violation candidate to database first (evidence_path initially None)
                    record = self._persist_violation(red_light_candidate)
                    if record:
                        v_id = record["id"]
                        red_light_candidate["violation_id"] = v_id

                        # Step 2: Capture and save annotated violation evidence linked to v_id
                        ev_path, ev_id = save_violation_evidence(
                            frame=frame,
                            violation_data=red_light_candidate,
                            evidence_dir=self.evidence_dir,
                            db_path=self.db_path,
                            violation_id=v_id,
                        )

                        # Step 3: Update violation record with evidence_path if saved successfully
                        if ev_path:
                            try:
                                update_violation_evidence_path(v_id, ev_path)
                                record["evidence_path"] = ev_path
                            except Exception as upd_err:
                                logger.warning("Could not update violation evidence_path for ID %d: %s", v_id, upd_err)
                        else:
                            logger.warning("Evidence creation failed for violation %d; candidate retained without evidence", v_id)

                        self.red_light_count += 1
                        self.total_violations += 1
                        self.recent_violations.append(record)
                        new_violations.append(record)

            # ---------------------------------------------------------
            # B. HELMET VIOLATION CHECK (for motorcycles)
            # ---------------------------------------------------------
            if (
                self.helmet_detector.enabled
                and HelmetDetector.is_motorcycle_class(class_name)
                and (frame_idx % self.helmet_interval_frames == 0)
            ):
                helmet_result = self.helmet_detector.detect_helmet(
                    frame=frame,
                    motorcycle_bbox=bbox,
                    track_id=track_id,
                    current_time=current_time,
                )

                if helmet_result.get("violation_candidate"):
                    plate = self._resolve_plate(det, track_id, anpr_pipeline)
                    helmet_candidate = {
                        "violation_type": "no_helmet",
                        "track_id": track_id,
                        "confidence": helmet_result.get("confidence", 0.5),
                        "timestamp": canonical_ts,
                        "vehicle_class": class_name,
                        "bbox": bbox,
                        "helmet_bbox": helmet_result.get("bbox"),
                        "plate_number": plate,
                        "signal_state": signal_info.get("state", "N/A"),
                        "review_status": "pending",
                    }

                    # Step 1: Persist violation candidate to database first (evidence_path initially None)
                    record = self._persist_violation(helmet_candidate)
                    if record:
                        v_id = record["id"]
                        helmet_candidate["violation_id"] = v_id

                        # Step 2: Capture and save annotated violation evidence linked to v_id
                        ev_path, ev_id = save_violation_evidence(
                            frame=frame,
                            violation_data=helmet_candidate,
                            evidence_dir=self.evidence_dir,
                            db_path=self.db_path,
                            violation_id=v_id,
                        )

                        # Step 3: Update violation record with evidence_path if saved successfully
                        if ev_path:
                            try:
                                update_violation_evidence_path(v_id, ev_path)
                                record["evidence_path"] = ev_path
                            except Exception as upd_err:
                                logger.warning("Could not update violation evidence_path for ID %d: %s", v_id, upd_err)
                        else:
                            logger.warning("Evidence creation failed for helmet violation %d; candidate retained without evidence", v_id)

                        self.no_helmet_count += 1
                        self.total_violations += 1
                        self.recent_violations.append(record)
                        new_violations.append(record)

            # Update tracked centroid
            self.active_centroids[track_id] = curr_centroid

        # Clean up lost tracks (older than 120 tracks)
        if len(self.active_centroids) > 200:
            for stale_id in list(self.active_centroids.keys()):
                if stale_id not in current_frame_tracks:
                    self.active_centroids.pop(stale_id, None)

        return new_violations

    def _resolve_plate(
        self,
        detection: dict[str, Any],
        track_id: int,
        anpr_pipeline: Any | None,
    ) -> str | None:
        """Resolve recognized license plate string from detection dict or ANPR pipeline."""
        if detection.get("plate_number"):
            return str(detection["plate_number"]).strip().upper()

        if anpr_pipeline and hasattr(anpr_pipeline, "active_tracks"):
            track_data = anpr_pipeline.active_tracks.get(track_id)
            if track_data and "best_result" in track_data:
                best = track_data["best_result"]
                if best and "normalized_plate" in best:
                    return str(best["normalized_plate"]).strip().upper()

        return None

    def _persist_violation(self, violation_data: dict[str, Any]) -> dict[str, Any] | None:
        """Safely record violation in SQLite via violation_service."""
        try:
            payload = {
                "violation_type": violation_data["violation_type"],
                "tracking_id": violation_data.get("track_id"),
                "confidence": violation_data.get("confidence", 0.9),
                "timestamp": violation_data.get("timestamp"),
                "plate_number": violation_data.get("plate_number"),
                "evidence_path": violation_data.get("evidence_path"),
                "review_status": violation_data.get("review_status", "pending"),
                "notes": f"Auto-detected {violation_data.get('vehicle_class', 'vehicle')} infraction",
            }
            record = create_violation(payload)
            return record
        except Exception as exc:
            logger.error("Failed to record violation to database: %s", exc)
            return None

    def reset(self) -> None:
        """Reset internal detectors, centroids, and counters."""
        self.active_centroids.clear()
        self.recent_violations.clear()
        self.red_light_count = 0
        self.no_helmet_count = 0
        self.total_violations = 0
        if self.red_light_detector:
            self.red_light_detector.reset()
        if self.helmet_detector:
            self.helmet_detector.reset()
