"""
Helmet violation detection module.

Loads a local YOLO safety-helmet detection model to classify motorcycle riders
as 'with helmet' (compliant), 'without helmet' (violation candidate), or
'uncertain' (low confidence or missing detection).
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
import time
from typing import Any
import numpy as np

from config.config import get_config

logger = logging.getLogger(__name__)


class HelmetDetector:
    """
    Evaluates helmet compliance for motorcycle riders using local YOLO inference.
    Follows conservative safety principle: missing or low-confidence detections
    are marked 'uncertain' rather than falsely flagged as violations.
    """

    SUPPORTED_MOTORCYCLE_CLASSES = {"motorcycle", "motorbike", "bike", "scooter"}

    @classmethod
    def is_motorcycle_class(cls, class_name: str | None) -> bool:
        """Check if detected vehicle class is a two-wheeler motorcycle."""
        if not class_name:
            return False
        clean = str(class_name).strip().lower().replace(" ", "").replace("_", "")
        return clean in {"motorcycle", "motorbike", "bike", "scooter"}

    def __init__(
        self,
        model_path: Path | str | None = None,
        conf_threshold: float | None = None,
        duplicate_suppression_sec: float | None = None,
        enabled: bool = True,
    ):
        config = get_config()
        self.enabled = enabled if enabled is not None else getattr(config, "HELMET_DETECTION_ENABLED", True)
        self.conf_threshold = (
            conf_threshold
            if conf_threshold is not None
            else getattr(config, "HELMET_CONFIDENCE_THRESHOLD", 0.35)
        )
        self.duplicate_suppression_sec = (
            duplicate_suppression_sec
            if duplicate_suppression_sec is not None
            else getattr(config, "VIOLATION_DUPLICATE_SUPPRESSION_SEC", 10.0)
        )

        resolved_model_path = model_path or getattr(config, "YOLO_HELMET_MODEL_PATH", None)
        self.model_path = Path(resolved_model_path) if resolved_model_path else None

        self.model = None
        self.is_loaded = False
        self.class_mapping: dict[int, str] = {}

        # Violation suppression tracking: track_id -> timestamp
        self._suppression_history: dict[int, float] = {}

        # Stats
        self.total_evaluations = 0
        self.with_helmet_count = 0
        self.no_helmet_count = 0
        self.uncertain_count = 0

        if self.enabled:
            self._load_model()

    def _load_model(self) -> None:
        """Load local YOLO helmet model weights with safe error handling."""
        if not self.model_path or not self.model_path.exists():
            logger.warning(
                "Helmet detection model not found at %s. Operating in uncertain/fallback mode.",
                self.model_path,
            )
            self.model = None
            self.is_loaded = False
            return

        try:
            from ultralytics import YOLO

            logger.info("Loading helmet detector model from %s...", self.model_path)
            self.model = YOLO(str(self.model_path))
            self.is_loaded = True

            # Parse class mapping
            raw_names = getattr(self.model, "names", {})
            for idx, raw_name in raw_names.items():
                clean_name = str(raw_name).strip().lower()
                self.class_mapping[idx] = clean_name

            logger.info("Helmet detector model loaded successfully. Classes: %s", self.class_mapping)
        except Exception as exc:
            logger.error("Failed to load helmet detector model from %s: %s", self.model_path, exc)
            self.model = None
            self.is_loaded = False

    def get_rider_crop(
        self,
        frame: np.ndarray,
        motorcycle_bbox: list[int | float] | tuple[int | float, ...],
        upper_body_ratio: float = 0.65,
    ) -> tuple[np.ndarray | None, tuple[int, int, int, int]]:
        """
        Extract the rider/head region from the motorcycle bounding box.
        Focuses on the upper 65% of the motorcycle bounding box.

        :param frame: Full BGR frame
        :param motorcycle_bbox: [x1, y1, x2, y2]
        :param upper_body_ratio: Fraction of top height to crop (default 0.65)
        :return: (cropped_image, (crop_x1, crop_y1, crop_x2, crop_y2))
        """
        h, w = frame.shape[:2]
        x1 = max(0, int(motorcycle_bbox[0]))
        y1 = max(0, int(motorcycle_bbox[1]))
        x2 = min(w, int(motorcycle_bbox[2]))
        y2 = min(h, int(motorcycle_bbox[3]))

        box_w = x2 - x1
        box_h = y2 - y1

        if box_w < 15 or box_h < 15:
            return None, (x1, y1, x2, y2)

        # Focus on upper portion of motorcycle where rider sits
        crop_y2 = min(h, y1 + int(box_h * upper_body_ratio))
        # Add slight horizontal margin of 5% if possible
        pad_x = int(box_w * 0.05)
        crop_x1 = max(0, x1 - pad_x)
        crop_x2 = min(w, x2 + pad_x)

        crop = frame[y1:crop_y2, crop_x1:crop_x2]
        if crop.size == 0 or crop.shape[0] < 10 or crop.shape[1] < 10:
            return None, (crop_x1, y1, crop_x2, crop_y2)

        return crop, (crop_x1, y1, crop_x2, crop_y2)

    def detect_helmet(
        self,
        frame: np.ndarray,
        motorcycle_bbox: list[int | float] | tuple[int | float, ...],
        track_id: int | None = None,
        current_time: float | None = None,
    ) -> dict[str, Any]:
        """
        Run helmet compliance detection for a motorcycle rider.

        :param frame: Full BGR frame
        :param motorcycle_bbox: [x1, y1, x2, y2]
        :param track_id: ByteTrack tracking ID
        :param current_time: Optional timestamp for deterministic testing
        :return: Assessment dict with keys 'status', 'violation_candidate', 'confidence', etc.
        """
        self.total_evaluations += 1

        if not self.enabled or not self.is_loaded or self.model is None:
            self.uncertain_count += 1
            return {
                "status": "uncertain",
                "violation_candidate": False,
                "confidence": 0.0,
                "reason": "model_not_loaded_or_disabled",
                "track_id": track_id,
            }

        # Duplicate suppression check per track ID
        now_ts = current_time if current_time is not None else time.time()
        if track_id is not None:
            last_viol_ts = self._suppression_history.get(track_id)
            if last_viol_ts is not None and (now_ts - last_viol_ts) < self.duplicate_suppression_sec:
                return {
                    "status": "suppressed",
                    "violation_candidate": False,
                    "confidence": 0.0,
                    "reason": "duplicate_suppressed",
                    "track_id": track_id,
                }

        # Extract rider crop
        crop, crop_coords = self.get_rider_crop(frame, motorcycle_bbox)
        if crop is None:
            self.uncertain_count += 1
            return {
                "status": "uncertain",
                "violation_candidate": False,
                "confidence": 0.0,
                "reason": "rider_crop_too_small",
                "track_id": track_id,
            }

        crop_x1, crop_y1, _, _ = crop_coords

        try:
            results = self.model(crop, verbose=False, conf=self.conf_threshold)
            if not results or len(results) == 0:
                self.uncertain_count += 1
                return {
                    "status": "uncertain",
                    "violation_candidate": False,
                    "confidence": 0.0,
                    "reason": "no_rider_detected",
                    "track_id": track_id,
                }

            result = results[0]
            boxes = getattr(result, "boxes", None)
            if boxes is None or len(boxes) == 0:
                self.uncertain_count += 1
                return {
                    "status": "uncertain",
                    "violation_candidate": False,
                    "confidence": 0.0,
                    "reason": "no_helmet_features_detected",
                    "track_id": track_id,
                }

            best_no_helmet = None
            best_with_helmet = None

            for box in boxes:
                cls_idx = int(box.cls[0].item())
                conf = float(box.conf[0].item())
                xyxy = [int(v) for v in box.xyxy[0].tolist()]

                # Map to full frame coordinates
                abs_xyxy = [
                    crop_x1 + xyxy[0],
                    crop_y1 + xyxy[1],
                    crop_x1 + xyxy[2],
                    crop_y1 + xyxy[3],
                ]

                clean_name = self.class_mapping.get(cls_idx, "").strip().lower()

                # Determine if with or without helmet
                if "without" in clean_name or "no" in clean_name or cls_idx == 1:
                    if best_no_helmet is None or conf > best_no_helmet["confidence"]:
                        best_no_helmet = {
                            "confidence": conf,
                            "bbox": abs_xyxy,
                            "label": "Without Helmet",
                        }
                elif "with" in clean_name or "helmet" in clean_name or cls_idx == 0:
                    if best_with_helmet is None or conf > best_with_helmet["confidence"]:
                        best_with_helmet = {
                            "confidence": conf,
                            "bbox": abs_xyxy,
                            "label": "With Helmet",
                        }

            # Evaluation logic:
            # 1. If without helmet is detected with confidence >= threshold
            if best_no_helmet and best_no_helmet["confidence"] >= self.conf_threshold:
                # If with_helmet is also detected with higher confidence, resolve towards compliant
                if best_with_helmet and best_with_helmet["confidence"] > best_no_helmet["confidence"]:
                    self.with_helmet_count += 1
                    return {
                        "status": "with_helmet",
                        "violation_candidate": False,
                        "confidence": round(best_with_helmet["confidence"], 3),
                        "bbox": best_with_helmet["bbox"],
                        "label": best_with_helmet["label"],
                        "track_id": track_id,
                    }

                # Confirmed violation candidate!
                self.no_helmet_count += 1
                if track_id is not None:
                    self._suppression_history[track_id] = now_ts

                logger.info(
                    "NO-HELMET VIOLATION DETECTED: track %s (conf %.2f)",
                    track_id,
                    best_no_helmet["confidence"],
                )
                return {
                    "status": "no_helmet",
                    "violation_candidate": True,
                    "violation_type": "no_helmet",
                    "confidence": round(best_no_helmet["confidence"], 3),
                    "bbox": best_no_helmet["bbox"],
                    "label": best_no_helmet["label"],
                    "track_id": track_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "review_status": "pending",
                }

            # 2. Compliant with helmet
            if best_with_helmet and best_with_helmet["confidence"] >= self.conf_threshold:
                self.with_helmet_count += 1
                return {
                    "status": "with_helmet",
                    "violation_candidate": False,
                    "confidence": round(best_with_helmet["confidence"], 3),
                    "bbox": best_with_helmet["bbox"],
                    "label": best_with_helmet["label"],
                    "track_id": track_id,
                }

            # 3. Low confidence or uncertain
            self.uncertain_count += 1
            highest_conf = 0.0
            if best_no_helmet:
                highest_conf = max(highest_conf, best_no_helmet["confidence"])
            if best_with_helmet:
                highest_conf = max(highest_conf, best_with_helmet["confidence"])

            return {
                "status": "uncertain",
                "violation_candidate": False,
                "confidence": round(highest_conf, 3),
                "reason": "below_confidence_threshold",
                "track_id": track_id,
            }

        except Exception as exc:
            logger.error("Error during helmet detection inference: %s", exc)
            self.uncertain_count += 1
            return {
                "status": "uncertain",
                "violation_candidate": False,
                "confidence": 0.0,
                "reason": f"inference_error: {str(exc)}",
                "track_id": track_id,
            }

    def reset(self) -> None:
        """Reset internal suppression tracking and metrics."""
        self._suppression_history.clear()
        self.total_evaluations = 0
        self.with_helmet_count = 0
        self.no_helmet_count = 0
        self.uncertain_count = 0
