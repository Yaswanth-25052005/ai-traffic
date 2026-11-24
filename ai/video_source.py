"""
Video source abstraction for sample files, webcams, and network streams.
"""

import logging
from pathlib import Path
from typing import Any
import cv2
import numpy as np

logger = logging.getLogger(__name__)


class VideoSource:
    """
    Manages video frame ingestion with validation, loopback support, and safe resource disposal.
    """

    def __init__(
        self,
        source_type: str = "sample",
        video_path: str | Path | None = None,
        webcam_index: int = 0,
        loop: bool = True,
    ):
        """
        :param source_type: 'sample', 'webcam', or 'stream'
        :param video_path: Path to sample video file
        :param webcam_index: Integer index for local webcam device
        :param loop: Loop sample video files continuously when EOF is reached
        """
        self.source_type = source_type.lower()
        self.video_path = Path(video_path) if video_path else None
        self.webcam_index = int(webcam_index)
        self.loop = loop

        self.cap: cv2.VideoCapture | None = None
        self.is_opened: bool = False
        self.fps: float = 30.0
        self.frame_width: int = 640
        self.frame_height: int = 480

    def open(self) -> bool:
        """
        Validate and open video capture stream.
        Raises descriptive exceptions on validation failure.
        """
        self.release()

        if self.source_type == "sample":
            if not self.video_path:
                from config.config import get_config
                self.video_path = get_config().SAMPLE_VIDEO_PATH

            if not self.video_path.exists():
                raise FileNotFoundError(f"Sample video file not found at '{self.video_path}'")

            logger.info("Opening sample video file: %s", self.video_path)
            self.cap = cv2.VideoCapture(str(self.video_path))

        elif self.source_type == "webcam":
            logger.info("Attempting to open webcam device index: %d", self.webcam_index)
            # Use CAP_DSHOW on Windows for fast webcam device acquisition
            self.cap = cv2.VideoCapture(self.webcam_index, cv2.CAP_DSHOW)

        elif self.source_type == "stream":
            if not self.video_path:
                raise ValueError("Stream URL must be provided for stream source type")
            logger.info("Opening network video stream: %s", self.video_path)
            self.cap = cv2.VideoCapture(str(self.video_path))
        else:
            raise ValueError(f"Unsupported source type '{self.source_type}'. Choose 'sample', 'webcam', or 'stream'.")

        if not self.cap.isOpened():
            err_msg = (
                f"Failed to open webcam index {self.webcam_index}. Device may be in use, disconnected, or permission denied."
                if self.source_type == "webcam"
                else f"Could not read video stream from '{self.video_path}'."
            )
            logger.error(err_msg)
            self.release()
            raise RuntimeError(err_msg)

        self.is_opened = True
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.frame_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
        self.frame_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)
        logger.info(
            "Video source opened successfully (%dx%d @ %.1f FPS).",
            self.frame_width,
            self.frame_height,
            self.fps,
        )
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        """Read the next video frame, rewinding sample video if loop is enabled."""
        if not self.is_opened or self.cap is None:
            return False, None

        ret, frame = self.cap.read()
        if not ret:
            if self.source_type in ("sample", "stream") and self.loop:
                logger.debug("End of sample video reached. Rewinding to frame 0.")
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()

        return ret, frame

    def get_pts_msec(self) -> float:
        """Return video Presentation Timestamp (PTS) in milliseconds from OpenCV capture."""
        if self.is_opened and self.cap is not None:
            return float(self.cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
        return 0.0

    def release(self) -> None:
        """Release underlying OpenCV VideoCapture object cleanly."""
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception as exc:
                logger.warning("Error releasing VideoCapture: %s", exc)
            self.cap = None

        self.is_opened = False
        logger.debug("Video source released.")

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()
