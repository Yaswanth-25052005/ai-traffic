"""
Background video processing pipeline and streaming manager.

Runs detection, tracking, counting, and frame annotation in a dedicated thread,
exposing a thread-safe MJPEG stream and real-time telemetry metrics.
"""

from datetime import datetime, timezone
import time
import logging
import threading
from pathlib import Path
from typing import Any, Generator

import cv2
import numpy as np

from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.annotator import FrameAnnotator
from ai.video_source import VideoSource

logger = logging.getLogger(__name__)


class VideoPipeline:
    """
    Singleton-capable background video processing pipeline.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

        # Components
        self.detector: VehicleDetector | None = None
        self.counter: VehicleCounter | None = None
        self.annotator: FrameAnnotator = FrameAnnotator()
        self.video_source: VideoSource | None = None
        self.anpr: Any | None = None
        self.violation_manager: Any | None = None
        self.automation_controller: Any | None = None

        # State management
        self.state: str = "stopped"  # 'stopped', 'starting', 'running', 'error'
        self.source_type: str = "sample"
        self.source_name: str = "None"
        self.error_message: str | None = None

        # Latest frame (JPEG encoded bytes)
        self._latest_jpeg: bytes | None = None
        self._frame_id: int = 0
        self._frame_condition = threading.Condition(self._lock)

        # Performance and counts telemetry
        self.stats: dict[str, Any] = {
            "total_count": 0,
            "car_count": 0,
            "motorcycle_count": 0,
            "bus_count": 0,
            "truck_count": 0,
            "active_tracked": 0,
            "fps": 0.0,
            "red_light_violations": 0,
            "no_helmet_violations": 0,
            "total_violations": 0,
        }

    def get_status(self) -> dict[str, Any]:
        """Return thread-safe snapshot of pipeline status."""
        with self._lock:
            status = {
                "state": self.state,
                "is_running": self.state == "running",
                "source_type": self.source_type,
                "source_name": self.source_name,
                "error": self.error_message,
                "stats": self.stats.copy(),
            }
            if self.anpr:
                try:
                    status["anpr"] = self.anpr.get_status()
                except Exception:
                    status["anpr"] = {"available": False}
            else:
                status["anpr"] = {"available": False}

            if self.violation_manager:
                try:
                    status["violations"] = self.violation_manager.get_status()
                except Exception:
                    status["violations"] = {"available": False}
            else:
                status["violations"] = {"available": False}

            if self.automation_controller:
                try:
                    status["automation"] = self.automation_controller.get_status()
                except Exception:
                    status["automation"] = {"available": False}
            else:
                status["automation"] = {"available": False}

            return status

    def get_stats(self) -> dict[str, Any]:
        """Return thread-safe copy of counting metrics."""
        with self._lock:
            return self.stats.copy()

    def start(
        self,
        source_type: str = "sample",
        video_path: str | Path | None = None,
        webcam_index: int = 0,
        conf_threshold: float = 0.35,
        counting_line: tuple[tuple[float, float], tuple[float, float]] | None = None,
        direction: str = "both",
    ) -> bool:
        """
        Start detection and tracking loop in background thread.
        Prevents multiple simultaneous inference loops.
        """
        with self._lock:
            if self.state in ("running", "starting"):
                logger.warning("Pipeline is already active. Ignoring start request.")
                return False

            self.state = "starting"
            self.error_message = None
            self.source_type = source_type
            self._stop_event.clear()

        # Initialize detector outside the critical lock
        try:
            from config.config import get_config
            cfg = get_config()

            self.detector = VehicleDetector(
                model_path=cfg.YOLO_MODEL_PATH,
                conf_threshold=conf_threshold or cfg.YOLO_CONFIDENCE_THRESHOLD,
                imgsz=cfg.YOLO_IMAGE_SIZE,
                tracker_type=cfg.YOLO_TRACKER,
            )
            # Validate model load
            self.detector.load_model()

            line_start = counting_line[0] if counting_line else cfg.COUNTING_LINE_START
            line_end = counting_line[1] if counting_line else cfg.COUNTING_LINE_END
            self.counter = VehicleCounter(line_start=line_start, line_end=line_end, direction=direction)

            # Initialize ANPR Pipeline (Phase 5)
            if getattr(cfg, "ANPR_ENABLED", True):
                try:
                    from ai.anpr_pipeline import ANPRPipeline
                    self.anpr = ANPRPipeline(
                        ocr_interval_frames=getattr(cfg, "OCR_INTERVAL_FRAMES", 5),
                        min_ocr_conf=getattr(cfg, "OCR_CONFIDENCE_THRESHOLD", 0.35),
                        max_attempts_per_track=getattr(cfg, "OCR_MAX_ATTEMPTS_PER_TRACK", 5),
                    )
                    logger.info("ANPR Pipeline attached successfully.")
                except Exception as anpr_exc:
                    logger.warning("ANPR Pipeline could not be initialized: %s", anpr_exc)
                    self.anpr = None
            else:
                self.anpr = None

            # Initialize Violation Manager (Phase 6)
            if getattr(cfg, "RED_LIGHT_DETECTION_ENABLED", True) or getattr(cfg, "HELMET_DETECTION_ENABLED", True):
                try:
                    from ai.violation_manager import ViolationManager
                    self.violation_manager = ViolationManager()
                    logger.info("Violation Manager attached successfully.")
                except Exception as vm_exc:
                    logger.warning("Violation Manager could not be initialized: %s", vm_exc)
                    self.violation_manager = None
            else:
                self.violation_manager = None

            # Initialize Hardware Automation Controller (Phase 8)
            if getattr(cfg, "HARDWARE_AUTOMATION_ENABLED", True):
                try:
                    from iot.automation_controller import get_automation_controller
                    from iot.mqtt_service import get_mqtt_service
                    mqtt_svc = get_mqtt_service()
                    self.automation_controller = get_automation_controller(
                        command_controller=mqtt_svc.command_controller,
                        mqtt_service=mqtt_svc,
                        db_path=getattr(cfg, "DATABASE_PATH", None),
                    )
                    logger.info("Hardware Automation Controller attached successfully.")
                except Exception as auto_exc:
                    logger.warning("Hardware Automation Controller could not be attached: %s", auto_exc)
                    self.automation_controller = None
            else:
                self.automation_controller = None

            # Open video source
            if source_type == "stream":
                if not video_path:
                    raise ValueError("Stream URL must be provided for stream source type")
                resolved_video_path = str(video_path)
            elif source_type == "sample":
                resolved_video_path = video_path or cfg.SAMPLE_VIDEO_PATH
            else:
                resolved_video_path = None

            self.video_source = VideoSource(
                source_type=source_type,
                video_path=resolved_video_path,
                webcam_index=webcam_index,
                loop=True,
            )
            self.video_source.open()

            if source_type == "webcam":
                self.source_name = f"Webcam #{webcam_index}"
            elif source_type == "stream":
                from urllib.parse import urlparse
                try:
                    host = urlparse(str(resolved_video_path)).hostname
                    self.source_name = f"ESP32-CAM ({host})" if host else "ESP32-CAM"
                except Exception:
                    self.source_name = "ESP32-CAM"
            else:
                self.source_name = Path(self.video_source.video_path).name

        except Exception as exc:
            with self._lock:
                self.state = "error"
                self.error_message = str(exc)
            logger.error("Failed to start AI VideoPipeline: %s", exc)
            if self.video_source:
                self.video_source.release()
            return False

        # Launch background processing thread
        self._worker_thread = threading.Thread(
            target=self._processing_loop,
            daemon=True,
            name="AIVideoPipelineWorker",
        )
        self._worker_thread.start()

        with self._lock:
            self.state = "running"
        logger.info("AI VideoPipeline started successfully on %s.", self.source_name)
        return True

    def stop(self) -> bool:
        """Stop background processing thread and release video hardware."""
        logger.info("Stopping AI VideoPipeline...")
        self._stop_event.set()

        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=3.0)

        if self.anpr:
            try:
                self.anpr.reset()
            except Exception:
                pass

        if self.violation_manager:
            try:
                self.violation_manager.reset()
            except Exception:
                pass

        if self.automation_controller:
            try:
                self.automation_controller.reset()
            except Exception:
                pass

        with self._lock:
            if self.video_source:
                self.video_source.release()
            self.state = "stopped"
            self._latest_jpeg = None
            self._frame_condition.notify_all()

        logger.info("AI VideoPipeline stopped.")
        return True

    def _processing_loop(self) -> None:
        """Core inference and annotation loop running on dedicated worker thread."""
        logger.info("Inference loop commenced.")
        from config.config import get_config
        cfg = get_config()
        max_processing_dim = getattr(cfg, "AI_MAX_PROCESSING_DIMENSION", 1280)

        prev_time = time.time()
        fps = 0.0
        frame_idx = 0
        last_signal_check_time = 0.0
        cached_sig_state = None

        try:
            while not self._stop_event.is_set():
                if not self.video_source or not self.video_source.is_opened:
                    break

                ret, frame = self.video_source.read()
                if not ret or frame is None:
                    if self.source_type == "stream":
                        logger.warning("Stream frame read failed. Retrying in 0.1s...")
                        time.sleep(0.1)
                    else:
                        time.sleep(0.01)
                    continue

                # Phase 9: Aspect-ratio preserving downscaling for high-resolution frames (e.g. 4K)
                if max_processing_dim > 0:
                    fh, fw = frame.shape[:2]
                    max_dim = max(fh, fw)
                    if max_dim > max_processing_dim:
                        scale = max_processing_dim / float(max_dim)
                        new_w = int(fw * scale)
                        new_h = int(fh * scale)
                        frame = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)

                # Immediately record frame capture timestamp and sync flags
                frame_timestamp = datetime.now(timezone.utc).isoformat()
                is_live_stream = (self.source_type in ("webcam", "stream"))
                has_aligned_timeline = (self.source_type == "webcam")

                frame_idx += 1
                curr_time = time.time()
                dt = curr_time - prev_time
                if dt > 0:
                    fps = 0.9 * fps + 0.1 * (1.0 / dt) if fps > 0 else (1.0 / dt)
                prev_time = curr_time

                # 1. Run detection & ByteTrack tracking
                detections = []
                if self.detector:
                    detections = self.detector.detect_and_track(frame, persist=True)

                # 1.5 Run ANPR pipeline (Phase 5)
                if self.anpr:
                    try:
                        detections = self.anpr.process_frame(frame, detections, frame_idx)
                    except Exception as anpr_err:
                        logger.debug("ANPR processing error on frame %d: %s", frame_idx, anpr_err)

                # 1.6 Run Violation detection pipeline (Phase 6)
                new_violations = []
                if self.violation_manager:
                    try:
                        new_violations = self.violation_manager.process_frame(
                            frame=frame,
                            detections=detections,
                            frame_idx=frame_idx,
                            anpr_pipeline=self.anpr,
                            frame_timestamp=frame_timestamp,
                            is_live_stream=is_live_stream,
                            has_aligned_timeline=has_aligned_timeline,
                        )
                    except Exception as viol_err:
                        logger.debug("Violation processing error on frame %d: %s", frame_idx, viol_err)

                # 1.7 Run Hardware Automation rules (Phase 8)
                if self.automation_controller:
                    try:
                        if new_violations:
                            for viol in new_violations:
                                self.automation_controller.on_violation(viol)
                        elif detections:
                            self.automation_controller.on_vehicle_detections(detections)
                    except Exception as auto_err:
                        logger.debug("Hardware automation dispatch error: %s", auto_err)

                # 2. Update line counting
                if self.counter:
                    self.counter.update(detections, frame.shape)
                    current_counts = self.counter.get_stats()
                else:
                    current_counts = {}

                # 3. Annotate frame
                abs_line = self.counter.get_absolute_line(frame.shape) if self.counter else None
                abs_stop_line = None
                sig_state = None
                v_counts = None
                if self.violation_manager:
                    h, w = frame.shape[:2]
                    abs_stop_line = self.violation_manager.red_light_detector.get_stop_line_pixels(w, h)
                    # Cache signal query for 0.5s to reduce SQLite polling overhead
                    if (curr_time - last_signal_check_time) >= 0.5 or cached_sig_state is None:
                        sig_info = self.violation_manager.red_light_detector.get_traffic_signal_state(
                            crossing_timestamp=frame_timestamp,
                            is_live_stream=is_live_stream,
                            has_aligned_timeline=has_aligned_timeline,
                        )
                        cached_sig_state = sig_info.get("state")
                        last_signal_check_time = curr_time
                    sig_state = cached_sig_state
                    v_counts = {
                        "red_light": self.violation_manager.red_light_count,
                        "no_helmet": self.violation_manager.no_helmet_count,
                        "total": self.violation_manager.total_violations,
                    }

                annotated_frame = self.annotator.annotate(
                    frame=frame,
                    detections=detections,
                    counting_line=abs_line,
                    stop_line=abs_stop_line,
                    signal_state=sig_state,
                    counts=current_counts,
                    violations=v_counts,
                    fps=fps,
                )

                # 4. Encode frame to JPEG
                ret_encode, jpeg_buf = cv2.imencode(".jpg", annotated_frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ret_encode:
                    jpeg_bytes = jpeg_buf.tobytes()
                    with self._frame_condition:
                        self._latest_jpeg = jpeg_bytes
                        self._frame_id += 1
                        self.stats.update(current_counts)
                        self.stats["fps"] = round(fps, 1)
                        self.stats["active_tracked"] = len(detections)
                        if self.violation_manager:
                            self.stats["red_light_violations"] = self.violation_manager.red_light_count
                            self.stats["no_helmet_violations"] = self.violation_manager.no_helmet_count
                            self.stats["total_violations"] = self.violation_manager.total_violations
                        self._frame_condition.notify_all()

                # Yield small CPU slice
                time.sleep(0.01)

        except Exception as exc:
            logger.error("Exception in processing loop: %s", exc, exc_info=True)
            with self._lock:
                self.state = "error"
                self.error_message = str(exc)
        finally:
            if self.video_source:
                self.video_source.release()
            with self._lock:
                if self.state != "error":
                    self.state = "stopped"
            logger.info("Inference worker loop terminated.")

    def generate_mjpeg_stream(self) -> Generator[bytes, None, None]:
        """
        Generator yielding MJPEG multipart frames for Flask Response.
        Rate-limited to prevent CPU spinning and thread starvation.
        """
        from config.config import get_config
        cfg = get_config()
        target_fps = max(1, getattr(cfg, "MJPEG_STREAM_TARGET_FPS", 25))
        min_frame_interval = 1.0 / target_fps
        last_yielded_id = -1

        while not self._stop_event.is_set():
            frame_data = None
            with self._frame_condition:
                if self.state != "running":
                    break
                # Wait until a fresh frame arrives or timeout
                while self._frame_id == last_yielded_id and not self._stop_event.is_set() and self.state == "running":
                    self._frame_condition.wait(timeout=0.1)

                if self._latest_jpeg is not None and self._frame_id != last_yielded_id:
                    frame_data = self._latest_jpeg
                    last_yielded_id = self._frame_id

            if frame_data is not None:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame_data + b"\r\n"
                )
                time.sleep(min_frame_interval)
            else:
                time.sleep(0.02)


# Global singleton pipeline instance
pipeline = VideoPipeline()


def get_pipeline() -> VideoPipeline:
    """Retrieve global video processing pipeline instance."""
    return pipeline
