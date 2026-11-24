import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
from ai.helmet_detector import HelmetDetector
from ultralytics import YOLO

cap = cv2.VideoCapture("sample_videos/sample_vid.mp4")
for i in range(5):
    ret, frame = cap.read()
cap.release()

hd = HelmetDetector()
crop, coords = hd.get_rider_crop(frame, (1908, 3216, 2100, 3507))
print("Crop shape:", crop.shape if crop is not None else None)
print("Crop coords:", coords)
if crop is not None:
    cv2.imwrite("scratch/rider_crop.jpg", crop)
    m = YOLO("models/helmet_detector.pt")
    # Run with very low confidence to see raw predictions
    res = m(crop, conf=0.05, verbose=True)
    print("Boxes detected at conf=0.05:", len(res[0].boxes))
    for b in res[0].boxes:
        print("Class:", b.cls[0].item(), "Conf:", b.conf[0].item(), "Box:", b.xyxy[0].tolist())
