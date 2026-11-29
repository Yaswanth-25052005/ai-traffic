import os
import sys
import time
import json
import statistics
import cv2
import psutil

# Ensure project root is on sys.path
sys.path.insert(0, os.path.abspath("."))

from ai.video_source import VideoSource
from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.anpr_pipeline import ANPRPipeline
from ai.violation_manager import ViolationManager
from ai.annotator import FrameAnnotator
from config.config import get_config

def run_benchmark(video_path: str, max_frames: int = 60, warmup_frames: int = 5, imgsz: int = 640, resize_dim: tuple[int, int] | None = None) -> dict:
    cfg = get_config()
    proc = psutil.Process(os.getpid())
    
    detector = VehicleDetector(model_path=cfg.YOLO_MODEL_PATH, conf_threshold=0.35, imgsz=imgsz)
    detector.load_model()
    
    counter = VehicleCounter(line_start=(0.05, 0.75), line_end=(0.95, 0.75), direction="both")
    anpr = ANPRPipeline(ocr_interval_frames=5, min_ocr_conf=0.35, max_attempts_per_track=5)
    violation_mgr = ViolationManager()
    annotator = FrameAnnotator()
    
    source = VideoSource(source_type="sample", video_path=video_path, loop=False)
    if not source.open():
        raise RuntimeError(f"Could not open {video_path}")
    
    w = source.frame_width
    h = source.frame_height
    
    # Warmup
    for _ in range(warmup_frames):
        ret, frame = source.read()
        if not ret or frame is None:
            break
        if resize_dim:
            frame = cv2.resize(frame, resize_dim, interpolation=cv2.INTER_LINEAR)
        dets = detector.detect_and_track(frame, persist=True)
        anpr.process_frame(frame, dets, 1)
        violation_mgr.process_frame(frame=frame, detections=dets, frame_idx=1, is_live_stream=False, has_aligned_timeline=False)
        annotator.annotate(frame=frame, detections=dets, fps=10.0)
        cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    
    # Restart source for clean benchmark
    source.release()
    source = VideoSource(source_type="sample", video_path=video_path, loop=False)
    source.open()
    
    times_decode = []
    times_detect = []
    times_anpr = []
    times_viol = []
    times_annotate = []
    times_encode = []
    times_total = []
    
    cpu_start = proc.cpu_percent(interval=None)
    mem_start = proc.memory_info().rss / (1024 * 1024)
    start_wall = time.perf_counter()
    
    frame_idx = 0
    all_detections_count = 0
    unique_tracks = set()
    
    while frame_idx < max_frames:
        t0 = time.perf_counter()
        ret, frame = source.read()
        t1 = time.perf_counter()
        if not ret or frame is None:
            break
        frame_idx += 1
        
        if resize_dim:
            frame = cv2.resize(frame, resize_dim, interpolation=cv2.INTER_LINEAR)
        
        # 1. Detection
        dets = detector.detect_and_track(frame, persist=True)
        t2 = time.perf_counter()
        all_detections_count += len(dets)
        for d in dets:
            if d.get("track_id") is not None:
                unique_tracks.add(d["track_id"])
        
        # 2. ANPR
        dets = anpr.process_frame(frame, dets, frame_idx)
        t3 = time.perf_counter()
        
        # 3. Violation
        new_viols = violation_mgr.process_frame(
            frame=frame,
            detections=dets,
            frame_idx=frame_idx,
            is_live_stream=False,
            has_aligned_timeline=False
        )
        t4 = time.perf_counter()
        
        # 4. Line count
        counter.update(dets, frame.shape)
        
        # 5. Annotate
        annotated = annotator.annotate(frame=frame, detections=dets, counts=counter.get_stats(), fps=10.0)
        t5 = time.perf_counter()
        
        # 6. Encode JPEG
        _, _ = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])
        t6 = time.perf_counter()
        
        times_decode.append(t1 - t0)
        times_detect.append(t2 - t1)
        times_anpr.append(t3 - t2)
        times_viol.append(t4 - t3)
        times_annotate.append(t5 - t4)
        times_encode.append(t6 - t5)
        times_total.append(t6 - t0)
    
    total_wall = time.perf_counter() - start_wall
    cpu_end = proc.cpu_percent(interval=None)
    mem_end = proc.memory_info().rss / (1024 * 1024)
    source.release()
    
    avg_fps = frame_idx / total_wall if total_wall > 0 else 0
    median_fps = 1.0 / statistics.median(times_total) if times_total else 0
    
    return {
        "video_path": video_path,
        "input_resolution": f"{w}x{h}",
        "processed_resolution": f"{frame.shape[1]}x{frame.shape[0]}" if frame_idx > 0 else f"{w}x{h}",
        "frames_processed": frame_idx,
        "total_wall_sec": round(total_wall, 3),
        "avg_fps": round(avg_fps, 2),
        "median_fps": round(median_fps, 2),
        "avg_latency_ms": round(statistics.mean(times_total) * 1000, 1) if times_total else 0,
        "latency_breakdown_ms": {
            "decode": round(statistics.mean(times_decode) * 1000, 2) if times_decode else 0,
            "detect_track": round(statistics.mean(times_detect) * 1000, 2) if times_detect else 0,
            "anpr": round(statistics.mean(times_anpr) * 1000, 2) if times_anpr else 0,
            "violation": round(statistics.mean(times_viol) * 1000, 2) if times_viol else 0,
            "annotate": round(statistics.mean(times_annotate) * 1000, 2) if times_annotate else 0,
            "encode_jpeg": round(statistics.mean(times_encode) * 1000, 2) if times_encode else 0,
        },
        "total_detections": all_detections_count,
        "unique_tracks": len(unique_tracks),
        "counts": counter.get_stats(),
        "memory_mb": round(mem_end, 1),
    }

if __name__ == "__main__":
    video = sys.argv[1] if len(sys.argv) > 1 else "sample_videos/traffic_sample.mp4"
    frames = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    res = run_benchmark(video, max_frames=frames)
    print(json.dumps(res, indent=2))
