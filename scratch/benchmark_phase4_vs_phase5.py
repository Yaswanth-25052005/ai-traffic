import sys
import os
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ["YOLO_CONFIG_DIR"] = str(PROJECT_ROOT / "models" / ".ultralytics")

import cv2
import psutil

from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.annotator import FrameAnnotator
from ai.anpr_pipeline import ANPRPipeline
from config.config import get_config

video_path = str(PROJECT_ROOT / "sample_videos" / "traffic_sample.mp4")
process = psutil.Process(os.getpid())

def run_benchmark(enable_anpr: bool, num_frames: int = 125):
    cfg = get_config()
    detector = VehicleDetector(
        model_path=cfg.YOLO_MODEL_PATH,
        conf_threshold=0.35,
        imgsz=cfg.YOLO_IMAGE_SIZE,
        tracker_type=cfg.YOLO_TRACKER,
    )
    detector.load_model()
    counter = VehicleCounter(line_start=cfg.COUNTING_LINE_START, line_end=cfg.COUNTING_LINE_END)
    annotator = FrameAnnotator()

    anpr = None
    if enable_anpr:
        anpr = ANPRPipeline(
            ocr_interval_frames=cfg.OCR_INTERVAL_FRAMES,
            min_ocr_conf=cfg.OCR_CONFIDENCE_THRESHOLD,
            max_attempts_per_track=cfg.OCR_MAX_ATTEMPTS_PER_TRACK,
        )

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError("Could not open sample video.")

    mem_before = process.memory_info().rss / (1024 * 1024)
    frames_processed = 0
    t0 = time.perf_counter()

    while frames_processed < num_frames:
        ret, frame = cap.read()
        if not ret or frame is None:
            # Loop if needed
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = cap.read()
            if not ret or frame is None:
                break

        frames_processed += 1

        # 1. Detect & Track
        detections = detector.detect_and_track(frame, persist=True)

        # 2. ANPR (if enabled)
        if anpr:
            detections = anpr.process_frame(frame, detections, frames_processed)

        # 3. Vehicle Counter
        counter.update(detections, frame.shape)
        counts = counter.get_stats()

        # 4. Annotate
        abs_line = counter.get_absolute_line(frame.shape)
        annotated = annotator.annotate(
            frame=frame,
            detections=detections,
            counting_line=abs_line,
            counts=counts,
            fps=0.0,
        )

    t1 = time.perf_counter()
    duration = t1 - t0
    cap.release()
    mem_after = process.memory_info().rss / (1024 * 1024)
    avg_fps = frames_processed / duration if duration > 0 else 0.0

    stats = {
        "mode": "Phase 5 (With ANPR)" if enable_anpr else "Phase 4 (Without ANPR)",
        "total_frames": frames_processed,
        "duration_sec": duration,
        "avg_fps": avg_fps,
        "plates_detected": anpr.total_plates_detected if anpr else 0,
        "ocr_recognitions": anpr.total_successful_recognitions if anpr else 0,
        "db_matches": 0, # computed from anpr if available
        "memory_rss_mb": mem_after,
        "memory_delta_mb": mem_after - mem_before,
    }

    if anpr:
        # Check db matches
        db_m = sum(1 for s in anpr.active_tracks.values() if s.get("best_result", {}).get("recognition_status") == "matched")
        stats["db_matches"] = db_m

    return stats

print("=" * 65)
print("RUNNING BENCHMARK COMPARISON ON sample_videos/traffic_sample.mp4")
print("Resolution: 640x480 | Fixed Frames: 125")
print("=" * 65)

print("\n--- Running Test A: Phase 4 (Vehicle Detection without ANPR) ---")
res_a = run_benchmark(enable_anpr=False, num_frames=125)
print(f"Test A Result: {res_a['total_frames']} frames in {res_a['duration_sec']:.2f}s -> {res_a['avg_fps']:.2f} FPS | RSS: {res_a['memory_rss_mb']:.1f} MB")

print("\n--- Running Test B: Phase 5 (Vehicle Detection WITH ANPR Enabled) ---")
res_b = run_benchmark(enable_anpr=True, num_frames=125)
print(f"Test B Result: {res_b['total_frames']} frames in {res_b['duration_sec']:.2f}s -> {res_b['avg_fps']:.2f} FPS | RSS: {res_b['memory_rss_mb']:.1f} MB")
print(f"  Plates Detected: {res_b['plates_detected']} | OCR Recognitions: {res_b['ocr_recognitions']} | DB Matches: {res_b['db_matches']}")

print("\n" + "=" * 65)
print("BENCHMARK COMPARISON SUMMARY")
print("=" * 65)
print(f"{'Metric':<30} | {'Phase 4 (No ANPR)':<20} | {'Phase 5 (With ANPR)':<20}")
print("-" * 76)
print(f"{'Total Frames Processed':<30} | {res_a['total_frames']:<20} | {res_b['total_frames']:<20}")
print(f"{'Processing Duration (sec)':<30} | {res_a['duration_sec']:<20.2f} | {res_b['duration_sec']:<20.2f}")
print(f"{'Actual Average FPS':<30} | {res_a['avg_fps']:<20.2f} | {res_b['avg_fps']:<20.2f}")
print(f"{'Plate Detections':<30} | {res_a['plates_detected']:<20} | {res_b['plates_detected']:<20}")
print(f"{'Successful OCR Recognitions':<30} | {res_a['ocr_recognitions']:<20} | {res_b['ocr_recognitions']:<20}")
print(f"{'Database Matches':<30} | {res_a['db_matches']:<20} | {res_b['db_matches']:<20}")
print(f"{'Process Memory RSS (MB)':<30} | {res_a['memory_rss_mb']:<20.1f} | {res_b['memory_rss_mb']:<20.1f}")
