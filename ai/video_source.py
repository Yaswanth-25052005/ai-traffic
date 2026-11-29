"""
Video source abstraction for sample files, webcams, and network streams.
"""

import logging
from pathlib import Path
import cv2
import numpy as np

logger = logging.getLogger(__name__)


class VideoSource:
    """
    Manages video frame ingestion with validation, loopback support, and safe resource disposal.
    Supports sample video files, local webcams, and network MJPEG/RTSP streams (e.g. ESP32-CAM).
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
        :param video_path: Path to sample video file (sample) or network stream URL string (stream)
        :param webcam_index: Integer index for local webcam device (webcam)
        :param loop: Loop sample video files continuously when EOF is reached
        """
        self.source_type: str = source_type.lower()
        if self.source_type == "sample":
            self.video_path: Path | str | None = Path(video_path) if video_path else None
        elif self.source_type == "stream":
            # Preserve stream URL exactly as a normal string (do not convert to Path on Windows)
            self.video_path: Path | str | None = str(video_path) if video_path else None
        else:
            self.video_path = None

        self.webcam_index: int = int(webcam_index)
        self.loop: bool = loop

        self.cap: cv2.VideoCapture | None = None
        self.is_opened: bool = False
        self.fps: float = 30.0
        self.frame_width: int = 640
        self.frame_height: int = 480

    def open(self) -> bool:
        """
        Validate and open video capture stream.
        Raises descriptive exceptions on validation or connection failure.
        """
        self.release()

        if self.source_type == "sample":
            if not self.video_path:
                from config.config import get_config
                self.video_path = Path(get_config().SAMPLE_VIDEO_PATH)
            elif isinstance(self.video_path, str):
                self.video_path = Path(self.video_path)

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
            stream_url = str(self.video_path)
            logger.info("Opening network video stream: %s", stream_url)
            self.cap = cv2.VideoCapture(stream_url)

        else:
            raise ValueError(f"Unsupported source type '{self.source_type}'. Choose 'sample', 'webcam', or 'stream'.")

        if not self.cap.isOpened():
            if self.source_type == "webcam":
                err_msg = (
                    f"Failed to open webcam index {self.webcam_index}. "
                    "Device may be in use, disconnected, or permission denied."
                )
            elif self.source_type == "stream":
                err_msg = f"Could not open network video stream from '{self.video_path}'."
            else:
                err_msg = f"Could not read video stream from '{self.video_path}'."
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
        """
        Read the next video frame.
        Rewinds sample video if EOF is reached and loop is enabled.
        Never seeks or rewinds on network streams or live webcams.
        """
        if not self.is_opened or self.cap is None:
            return False, None

        ret, frame = self.cap.read()
        if not ret:
            if self.source_type == "sample" and self.loop:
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
