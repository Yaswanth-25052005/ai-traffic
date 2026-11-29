import os
import sys
import time
import json
import statistics
import cv2
import psutil

sys.path.insert(0, os.path.abspath("."))

from ai.video_source import VideoSource
from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.anpr_pipeline import ANPRPipeline
from ai.violation_manager import ViolationManager
from ai.annotator import FrameAnnotator
from config.config import get_config

def benchmark_run(video_path: str, max_frames: int = 40, resize_max_dim: int | None = None, optimized_anpr: bool = False):
    cfg = get_config()
    proc = psutil.Process(os.getpid())
    
    detector = VehicleDetector(model_path=cfg.YOLO_MODEL_PATH, conf_threshold=0.35, imgsz=640)
    detector.load_model()
    
    counter = VehicleCounter(line_start=(0.05, 0.75), line_end=(0.95, 0.75), direction="both")
    anpr = ANPRPipeline(ocr_interval_frames=5, min_ocr_conf=0.35, max_attempts_per_track=5)
    violation_mgr = ViolationManager()
    annotator = FrameAnnotator()
    
    source = VideoSource(source_type="sample", video_path=video_path, loop=False)
    if not source.open():
        raise RuntimeError(f"Could not open {video_path}")
    
    orig_w = source.frame_width
    orig_h = source.frame_height
    
    times_total = []
    times_detect = []
    times_anpr = []
    times_encode = []
    
    # Pre-warm
    for _ in range(3):
        ret, frame = source.read()
        if not ret or frame is None:
            break
        if resize_max_dim and max(orig_w, orig_h) > resize_max_dim:
            scale = resize_max_dim / max(orig_w, orig_h)
            frame = cv2.resize(frame, (int(orig_w * scale), int(orig_h * scale)), interpolation=cv2.INTER_LINEAR)
        dets = detector.detect_and_track(frame, persist=True)
        anpr.process_frame(frame, dets, 1)
        cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    
    source.release()
    source = VideoSource(source_type="sample", video_path=video_path, loop=False)
    source.open()
    
    frame_idx = 0
    start_wall = time.perf_counter()
    all_dets = 0
    unique_tracks = set()
    
    # Signal cache for test
    cached_sig = "UNKNOWN"
    last_sig_time = 0.0
    
    while frame_idx < max_frames:
        t0 = time.perf_counter()
        ret, frame = source.read()
        if not ret or frame is None:
            break
        frame_idx += 1
        
        # Scaling if enabled
        if resize_max_dim and max(orig_w, orig_h) > resize_max_dim:
            scale = resize_max_dim / max(orig_w, orig_h)
            frame = cv2.resize(frame, (int(orig_w * scale), int(orig_h * scale)), interpolation=cv2.INTER_LINEAR)
        
        # 1. Detection
        t1 = time.perf_counter()
        dets = detector.detect_and_track(frame, persist=True)
        t2 = time.perf_counter()
        all_dets += len(dets)
        for d in dets:
            if d.get("track_id") is not None:
                unique_tracks.add(d["track_id"])
        
        # 2. ANPR
        t_anpr_start = time.perf_counter()
        if optimized_anpr:
            # Optimized ANPR: filter out tiny bboxes (< 80x60), limit to top 1 candidate per frame
            candidates = []
            for d in dets:
                bbox = d.get("bounding_box") or d.get("bbox")
                tid = d.get("track_id")
                if bbox and tid is not None:
                    bw = bbox[2] - bbox[0]
                    bh = bbox[3] - bbox[1]
                    if bw >= 80 and bh >= 50:
                        candidates.append((bw * bh, d))
            candidates.sort(key=lambda x: x[0], reverse=True)
            # Pass only eligible candidates for OCR to avoid multi-track lockups
            eligible_dets = [c[1] for c in candidates[:1]] if candidates else []
            dets = anpr.process_frame(frame, eligible_dets, frame_idx)
        else:
            dets = anpr.process_frame(frame, dets, frame_idx)
        t_anpr_end = time.perf_counter()
        
        # 3. Violation & counting
        counter.update(dets, frame.shape)
        
        # 4. Cached signal
        now_mono = time.monotonic()
        if now_mono - last_sig_time > 0.5:
            last_sig_time = now_mono
            # query or use cached
            cached_sig = "UNKNOWN"
        
        # 5. Annotate & encode
        annotated = annotator.annotate(frame=frame, detections=dets, counts=counter.get_stats(), fps=10.0)
        t_enc_start = time.perf_counter()
        _, _ = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 80])
        t_enc_end = time.perf_counter()
        
        t_end = time.perf_counter()
        times_total.append(t_end - t0)
        times_detect.append(t2 - t1)
        times_anpr.append(t_anpr_end - t_anpr_start)
        times_encode.append(t_enc_end - t_enc_start)
    
    total_wall = time.perf_counter() - start_wall
    source.release()
    mem = proc.memory_info().rss / (1024 * 1024)
    
    return {
        "max_dim": resize_max_dim or max(orig_w, orig_h),
        "processed_res": f"{frame.shape[1]}x{frame.shape[0]}",
        "frames": frame_idx,
        "wall_time_sec": round(total_wall, 2),
        "avg_fps": round(frame_idx / total_wall, 2),
        "median_fps": round(1.0 / statistics.median(times_total), 2),
        "avg_latency_ms": round(statistics.mean(times_total) * 1000, 1),
        "detect_ms": round(statistics.mean(times_detect) * 1000, 1),
        "anpr_ms": round(statistics.mean(times_anpr) * 1000, 1),
        "encode_ms": round(statistics.mean(times_encode) * 1000, 1),
        "detections": all_dets,
        "unique_tracks": len(unique_tracks),
        "memory_mb": round(mem, 1),
    }

if __name__ == "__main__":
    video = "sample_videos/sample_vid.mp4"
    frames = 30
    
    print("Testing Baseline (4K raw)...")
    base = benchmark_run(video, max_frames=frames, resize_max_dim=None, optimized_anpr=False)
    print("Baseline:", json.dumps(base, indent=2))
    
    print("\nTesting Optimized (Max 1280 + Optimized ANPR)...")
    opt = benchmark_run(video, max_frames=frames, resize_max_dim=1280, optimized_anpr=True)
    print("Optimized:", json.dumps(opt, indent=2))
