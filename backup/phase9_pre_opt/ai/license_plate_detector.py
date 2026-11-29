"""
License Plate Detection Module using Ultralytics YOLO.

Detects vehicle registration number plates within full video frames or cropped vehicle ROIs.
Designed to run locally on CPU with graceful fallback when weights are missing.
"""

import os
import logging
from pathlib import Path
from typing import Any

import numpy as np

# Ensure Ultralytics config is local
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(__file__).resolve().parent.parent / "models" / ".ultralytics"))

logger = logging.getLogger(__name__)


class LicensePlateDetector:
    """
    Dedicated YOLO license plate detector.
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        conf_threshold: float = 0.30,
        imgsz: int = 640,
    ):
        """
        Initialize detector with configurable model path and thresholds.

        :param model_path: Path to license plate detector weights (.pt)
        :param conf_threshold: Minimum confidence score to accept a plate bounding box
        :param imgsz: Inference resolution (default: 640)
        """
        if model_path is None:
            from config.config import get_config
            model_path = get_config().YOLO_PLATE_MODEL_PATH

        self.model_path = Path(model_path)
        self.conf_threshold = float(conf_threshold)
        self.imgsz = int(imgsz)
        self.model = None
        self.is_loaded = False

    def load_model(self) -> bool:
        """
        Load YOLO plate detector weights from local filesystem.
        Returns True if loaded, False if file is missing or initialization fails.
        """
        if not self.model_path.exists():
            logger.warning(
                "License plate model weights not found at '%s'. ANPR plate detection will be disabled.",
                self.model_path,
            )
            self.is_loaded = False
            return False

        try:
            from ultralytics import YOLO

            logger.info("Loading license plate detector from %s...", self.model_path)
            self.model = YOLO(str(self.model_path))
            self.is_loaded = True
            logger.info("License plate detector loaded successfully.")
            return True
        except Exception as exc:
            logger.error("Failed to load license plate detector model: %s", exc)
            self.is_loaded = False
            self.model = None
            return False

    @staticmethod
    def crop_plate(frame: np.ndarray, bbox: tuple[int, int, int, int] | list[int]) -> np.ndarray | None:
        """Crop plate region from frame given bounding box [x1, y1, x2, y2]."""
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return None
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1 = max(0, min(x1, w - 1))
        y1 = max(0, min(y1, h - 1))
        x2 = max(x1 + 1, min(x2, w))
        y2 = max(y1 + 1, min(y2, h))
        return frame[y1:y2, x1:x2].copy()

    def detect_plates(
        self,
        frame: np.ndarray,
        vehicle_bbox: tuple[int, int, int, int] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Detect number plates in a full frame or within a vehicle ROI crop.

        :param frame: Full BGR frame or image
        :param vehicle_bbox: Optional (x1, y1, x2, y2) vehicle bounding box to restrict detection
        :return: List of plate detection dicts: [{"bbox": (x1, y1, x2, y2), "confidence": float, "class_name": "license_plate"}]
        """
        if not self.is_loaded or self.model is None:
            if not self.load_model():
                return []

        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return []

        # If vehicle bbox provided, crop ROI to speed up inference and eliminate false positives
        offset_x, offset_y = 0, 0
        inference_img = frame

        if vehicle_bbox is not None:
            vx1, vy1, vx2, vy2 = vehicle_bbox
            h, w = frame.shape[:2]
            vx1, vy1 = max(0, vx1), max(0, vy1)
            vx2, vy2 = min(w, vx2), min(h, vy2)

            if vx2 > vx1 and vy2 > vy1:
                inference_img = frame[vy1:vy2, vx1:vx2]
                offset_x, offset_y = vx1, vy1

        if inference_img.size == 0:
            return []

        try:
            results = self.model.predict(
                source=inference_img,
                conf=self.conf_threshold,
                imgsz=self.imgsz,
                verbose=False,
            )
        except Exception as exc:
            logger.warning("License plate detection inference error: %s", exc)
            return []

        detections = []
        if not results:
            return detections

        first_res = results[0]
        boxes = first_res.boxes
        if boxes is None or len(boxes) == 0:
            return detections

        for box in boxes:
            conf = float(box.conf[0].item())
            xyxy = box.xyxy[0].cpu().numpy().tolist()
            x1, y1, x2, y2 = [int(round(coord)) for coord in xyxy]

            # Map back to full frame coordinate space
            abs_x1 = x1 + offset_x
            abs_y1 = y1 + offset_y
            abs_x2 = x2 + offset_x
            abs_y2 = y2 + offset_y

            # Validate box dimensions (minimum 15x8 px, width > height)
            bw = abs_x2 - abs_x1
            bh = abs_y2 - abs_y1
            if bw >= 15 and bh >= 8:
                detections.append(
                    {
                        "bbox": (abs_x1, abs_y1, abs_x2, abs_y2),
                        "bounding_box": (abs_x1, abs_y1, abs_x2, abs_y2),
                        "confidence": round(conf, 3),
                        "class_name": "license_plate",
                    }
                )

        return detections
