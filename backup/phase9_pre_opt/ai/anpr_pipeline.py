"""
ANPR Coordinator Pipeline.

Integrates license plate detection, image cropping/preprocessing, EasyOCR inference,
Indian registration format validation, tracking ID association, and database persistence.
Optimized for local CPU execution with controlled OCR intervals and confidence aggregation.
"""

import time
import logging
from datetime import datetime
from typing import Any

import numpy as np

from ai.license_plate_detector import LicensePlateDetector
from ai.plate_preprocessor import PlatePreprocessor
from ai.plate_ocr import PlateOCR
from ai.plate_validator import PlateValidator
from backend.services.anpr_service import ANPRService

logger = logging.getLogger(__name__)


class ANPRPipeline:
    """
    Coordinates end-to-end automatic number plate recognition on tracked vehicles.
    """

    def __init__(
        self,
        plate_detector: LicensePlateDetector | None = None,
        plate_preprocessor: PlatePreprocessor | None = None,
        plate_ocr: PlateOCR | None = None,
        ocr_interval_frames: int = 5,
        max_attempts_per_track: int = 5,
        min_ocr_conf: float = 0.35,
    ):
        self.detector = plate_detector or LicensePlateDetector()
        self.preprocessor = plate_preprocessor or PlatePreprocessor()
        self.ocr = plate_ocr or PlateOCR()
        self.validator = PlateValidator()

        self.ocr_interval_frames = ocr_interval_frames
        self.max_attempts_per_track = max_attempts_per_track
        self.min_ocr_conf = min_ocr_conf

        # Tracking ID state: {track_id: {"attempts": int, "last_frame": int, "best_result": dict}}
        self.active_tracks: dict[int, dict[str, Any]] = {}

        # Latest recognized vehicle metadata for live dashboard cards
        self.latest_recognition: dict[str, Any] | None = None

        # Statistics
        self.total_plates_detected: int = 0
        self.total_ocr_runs: int = 0
        self.total_successful_recognitions: int = 0

    @property
    def track_states(self) -> dict[int, dict[str, Any]]:
        """Alias for active_tracks."""
        return self.active_tracks

    @track_states.setter
    def track_states(self, val: dict[int, dict[str, Any]]):
        self.active_tracks = val

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of ANPR engine."""
        return {
            "enabled": True,
            "is_enabled": True,
            "model_loaded": self.detector.is_loaded,
            "plate_detector_loaded": self.detector.is_loaded,
            "ocr_ready": self.ocr.is_available,
            "ocr_reader_available": self.ocr.is_available,
            "ocr_interval_frames": self.ocr_interval_frames,
            "max_attempts_per_track": self.max_attempts_per_track,
            "min_ocr_conf": self.min_ocr_conf,
            "total_plates_detected": self.total_plates_detected,
            "total_ocr_runs": self.total_ocr_runs,
            "total_successful_recognitions": self.total_successful_recognitions,
            "active_tracks_tracked": len(self.active_tracks),
            "latest_recognition": self.latest_recognition,
            "metrics": {
                "total_tracks_processed": len(self.active_tracks),
                "plates_detected": self.total_plates_detected,
                "plates_recognized": self.total_successful_recognitions,
                "plates_validated": self.total_successful_recognitions,
                "db_matches": 0,
            },
        }

    def process_frame(
        self,
        frame: np.ndarray,
        detections: list[dict[str, Any]],
        frame_idx: int,
        db_path=None,
    ) -> list[dict[str, Any]]:
        """
        Process detected vehicles in the current frame, selectively running plate detection
        and OCR on eligible vehicles without overloading the CPU.

        :param frame: Full BGR frame
        :param detections: List of vehicle detections with 'bounding_box', 'track_id', etc.
        :param frame_idx: Monotonically increasing frame sequence counter
        :param db_path: Optional explicit database path
        :return: Updated detections list with 'license_plate' attached where available
        """
        if frame is None or not detections:
            return detections

        current_track_ids = set()

        for det in detections:
            track_id = det.get("track_id")
            if track_id is None:
                continue

            current_track_ids.add(track_id)
            v_bbox = det.get("bounding_box") or det.get("bbox")
            if not v_bbox:
                continue

            # Initialize track state if new
            if track_id not in self.active_tracks:
                self.active_tracks[track_id] = {
                    "attempts": 0,
                    "last_frame": -999,
                    "last_seen_frame": frame_idx,
                    "best_result": None,
                }

            track_state = self.active_tracks[track_id]
            track_state["last_seen_frame"] = frame_idx
            best_res = track_state.get("best_result")

            # Check if eligible to run OCR
            has_high_confidence = best_res is not None and best_res.get("confidence", 0.0) >= 0.85
            reached_max_attempts = track_state["attempts"] >= self.max_attempts_per_track
            too_soon = (frame_idx - track_state["last_frame"]) < self.ocr_interval_frames

            should_run_ocr = not (has_high_confidence or reached_max_attempts or too_soon)

            if should_run_ocr:
                track_state["last_frame"] = frame_idx
                track_state["attempts"] += 1
                self.total_ocr_runs += 1

                # 1. Detect plate within vehicle bounding box
                plate_dets = self.detector.detect_plates(frame, vehicle_bbox=v_bbox)
                if plate_dets:
                    self.total_plates_detected += 1
                    best_plate_det = max(plate_dets, key=lambda p: p["confidence"])
                    plate_bbox = best_plate_det["bbox"]
                    plate_det_conf = best_plate_det["confidence"]

                    # 2. Crop plate
                    crop = self.preprocessor.crop_plate(frame, plate_bbox)
                    if crop is not None:
                        # 3. Preprocess variants
                        variants = self.preprocessor.preprocess_variants(crop)

                        # 4. Run EasyOCR
                        raw_text, ocr_conf, variant_used = self.ocr.recognize_best(variants)

                        # 5. Clean & Validate
                        val_res = self.validator.validate(raw_text)
                        norm_plate = val_res["normalized"]

                        # Check if this result improves on prior best
                        prev_conf = best_res.get("confidence", 0.0) if best_res else 0.0

                        if norm_plate and len(norm_plate) >= 4 and ocr_conf >= self.min_ocr_conf:
                            if ocr_conf > prev_conf:
                                # 6. Database Vehicle Lookup
                                matched_veh = ANPRService.lookup_vehicle(norm_plate, db_path=db_path)
                                veh_id = matched_veh["id"] if matched_veh else None

                                if matched_veh:
                                    rec_status = "matched"
                                elif not val_res["is_valid"]:
                                    rec_status = "invalid_format"
                                elif ocr_conf < 0.45:
                                    rec_status = "low_confidence"
                                else:
                                    rec_status = "unknown"

                                # 7. Save plate crop evidence
                                ev_path = ANPRService.save_plate_evidence(
                                    crop=crop,
                                    tracking_id=track_id,
                                    plate_text=norm_plate,
                                )

                                # 8. Persist recognition record
                                rec_record = ANPRService.record_recognition(
                                    tracking_id=track_id,
                                    original_ocr_text=raw_text,
                                    normalized_plate=norm_plate,
                                    ocr_confidence=ocr_conf,
                                    plate_detection_confidence=plate_det_conf,
                                    is_valid_format=val_res["is_valid"],
                                    vehicle_id=veh_id,
                                    recognition_status=rec_status,
                                    evidence_path=ev_path,
                                    db_path=db_path,
                                )

                                new_best = {
                                    "plate": norm_plate,
                                    "raw_text": raw_text,
                                    "confidence": ocr_conf,
                                    "plate_det_confidence": plate_det_conf,
                                    "is_valid": val_res["is_valid"],
                                    "format_type": val_res["format_type"],
                                    "recognition_status": rec_status,
                                    "plate_bbox": plate_bbox,
                                    "matched_vehicle": matched_veh,
                                    "evidence_path": ev_path,
                                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                }

                                track_state["best_result"] = new_best
                                self.latest_recognition = {
                                    **new_best,
                                    "tracking_id": track_id,
                                    "vehicle_class": det.get("class_name", "vehicle"),
                                }
                                self.total_successful_recognitions += 1

                                logger.info(
                                    "ANPR Recognized: Plate '%s' (Track #%d, Conf: %.2f, Status: %s)",
                                    norm_plate,
                                    track_id,
                                    ocr_conf,
                                    rec_status,
                                )

            # Attach best available recognition result to vehicle detection dictionary
            active_best = track_state.get("best_result")
            if active_best:
                det["license_plate"] = active_best

        # Garbage collect tracks no longer in active video
        if frame_idx % 30 == 0 or len(self.active_tracks) > 300:
            stale_threshold = frame_idx - 60
            stale_ids = [
                tid for tid, s in self.active_tracks.items()
                if s.get("last_seen_frame", frame_idx) < stale_threshold and tid not in current_track_ids
            ]
            for sid in stale_ids:
                self.active_tracks.pop(sid, None)

        return detections

    def reset(self) -> None:
        """Reset internal active track cache and counters."""
        self.active_tracks.clear()
        self.latest_recognition = None
        self.total_plates_detected = 0
        self.total_ocr_runs = 0
        self.total_successful_recognitions = 0
        logger.info("ANPR pipeline state reset.")
