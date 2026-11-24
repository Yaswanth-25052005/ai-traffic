"""
Vehicle detection engine using Ultralytics YOLO.

Detects only authorized vehicle classes:
- Car (COCO ID: 2)
- Motorcycle (COCO ID: 3)
- Bus (COCO ID: 5)
- Truck (COCO ID: 7)

Excludes people, bicycles, animals, and background objects.
"""

import os
import logging
from pathlib import Path
from typing import Any

import numpy as np

# Set Ultralytics config dir to writable local path to avoid global warnings
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(__file__).resolve().parent.parent / "models" / ".ultralytics"))

logger = logging.getLogger(__name__)

# COCO Dataset standard IDs for target vehicle classes
TARGET_VEHICLE_CLASSES = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}


class VehicleDetector:
    """
    Ultralytics YOLO wrapper for vehicle detection and ByteTrack tracking.
    """

    TARGET_CLASSES = TARGET_VEHICLE_CLASSES

    def __init__(
        self,
        model_path: str | Path | None = None,
        conf_threshold: float = 0.35,
        imgsz: int = 640,
        tracker_type: str = "bytetrack.yaml",
    ):
        """
        Initialize detector with configurable parameters.

        :param model_path: Path to YOLO weights (.pt file)
        :param conf_threshold: Minimum detection confidence threshold
        :param imgsz: Inference resolution (640 for standard, 320 for high-FPS CPU)
        :param tracker_type: Ultralytics tracking algorithm configuration
        """
        if model_path is None:
            from config.config import get_config
            model_path = get_config().YOLO_MODEL_PATH

        self.model_path = Path(model_path)
        self.conf_threshold = float(conf_threshold)
        self.imgsz = int(imgsz)
        self.tracker_type = tracker_type
        self.model = None
        self.is_loaded = False

    def load_model(self) -> bool:
        """
        Load YOLO weights from local filesystem.
        Does not attempt remote downloads if file is missing.
        """
        if not self.model_path.exists():
            error_msg = f"YOLO model weights not found at '{self.model_path}'. Please ensure model weights are placed in models directory."
            logger.error(error_msg)
            raise FileNotFoundError(error_msg)

        try:
            from ultralytics import YOLO

            logger.info("Loading YOLO model from %s...", self.model_path)
            self.model = YOLO(str(self.model_path))
            self.is_loaded = True
            logger.info("YOLO model successfully loaded.")
            return True
        except Exception as exc:
            self.is_loaded = False
            logger.error("Failed to initialize YOLO model: %s", exc)
            raise RuntimeError(f"Failed to load YOLO model: {exc}") from exc

    def detect_and_track(self, frame: np.ndarray, persist: bool = True) -> list[dict[str, Any]]:
        """
        Process a single image/video frame, detecting vehicles and updating tracking IDs.

        :param frame: BGR numpy image frame
        :param persist: Maintain tracker states across consecutive frames
        :return: List of detection dictionaries
        """
        if not self.is_loaded or self.model is None:
            self.load_model()

        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return []

        # Target class IDs filter
        target_ids = list(TARGET_VEHICLE_CLASSES.keys())

        try:
            # Run Ultralytics track inference
            results = self.model.track(
                source=frame,
                persist=persist,
                conf=self.conf_threshold,
                imgsz=self.imgsz,
                classes=target_ids,
                tracker=self.tracker_type,
                verbose=False,
            )
        except Exception as exc:
            logger.warning("Tracking failed, falling back to standard detection: %s", exc)
            # Fallback to standard detect without tracker if tracker fails
            results = self.model.predict(
                source=frame,
                conf=self.conf_threshold,
                imgsz=self.imgsz,
                classes=target_ids,
                verbose=False,
            )

        detections = []
        if not results:
            return detections

        first_res = results[0]
        boxes = first_res.boxes
        if boxes is None or len(boxes) == 0:
            return detections

        for box in boxes:
            cls_id = int(box.cls[0].item())
            if cls_id not in TARGET_VEHICLE_CLASSES:
                continue

            conf = float(box.conf[0].item())
            xyxy = box.xyxy[0].cpu().numpy().tolist()
            x1, y1, x2, y2 = [int(coord) for coord in xyxy]

            # Tracking ID if assigned by ByteTrack
            track_id = None
            if box.id is not None:
                track_id = int(box.id[0].item())

            # Bounding box center coordinates
            cx = int((x1 + x2) / 2)
            cy = int((y1 + y2) / 2)

            detections.append(
                {
                    "class_id": cls_id,
                    "class_name": TARGET_VEHICLE_CLASSES[cls_id],
                    "confidence": round(conf, 3),
                    "bounding_box": (x1, y1, x2, y2),
                    "centroid": (cx, cy),
                    "track_id": track_id,
                }
            )

        return detections
