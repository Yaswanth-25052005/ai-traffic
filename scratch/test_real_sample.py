import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
from ai.vehicle_detector import VehicleDetector
from ai.helmet_detector import HelmetDetector

vd = VehicleDetector()
vd.load_model()
hd = HelmetDetector()

cap = cv2.VideoCapture("sample_videos/sample_vid.mp4")
print("Reading sample_vid.mp4...")

motorcycle_found = 0
vehicle_counts = {}
start_t = time.time()
evaluated_frames = 0

for i in range(120):
    ret, frame = cap.read()
    if not ret:
        break
    evaluated_frames += 1
    # Downscale for reasonable speed if 4k
    h, w = frame.shape[:2]
    # detect_and_track internally scales with imgsz=640
    dets = vd.detect_and_track(frame, persist=True)
    for d in dets:
        c = d["class_name"]
        vehicle_counts[c] = vehicle_counts.get(c, 0) + 1
        bbox = d.get("bounding_box") or d.get("bbox")
        if c == "motorcycle" and bbox:
            motorcycle_found += 1
            h_res = hd.detect_helmet(frame, bbox, track_id=d.get("track_id"))
            print(f"Frame {i} Motorcycle #{d.get('track_id')} bbox {bbox}: Helmet result -> {h_res}")

elapsed = time.time() - start_t
cap.release()
print(f"Evaluated {evaluated_frames} frames in {elapsed:.2f}s ({evaluated_frames/elapsed:.2f} FPS)")
print(f"Detected vehicle instances: {vehicle_counts}")
print(f"Total motorcycles evaluated for helmet: {motorcycle_found}")
