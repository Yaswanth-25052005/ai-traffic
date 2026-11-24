import os
import requests
from pathlib import Path

target_dir = Path("models")
target_dir.mkdir(parents=True, exist_ok=True)
dest_file = target_dir / "helmet_detector.pt"

url = "https://huggingface.co/sharathhhhh/safetyHelmet-detection-yolov8/resolve/main/best.pt"
headers = {"User-Agent": "Mozilla/5.0"}

if dest_file.exists() and dest_file.stat().st_size > 1000000:
    print(f"{dest_file} already exists ({dest_file.stat().st_size / (1024*1024):.2f} MB).")
else:
    print(f"Downloading helmet model from {url} to {dest_file}...")
    resp = requests.get(url, headers=headers, stream=True, timeout=60)
    resp.raise_for_status()
    with open(dest_file, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
    print(f"Downloaded successfully: {dest_file.stat().st_size / (1024*1024):.2f} MB")

# Verify loading with Ultralytics
try:
    from ultralytics import YOLO
    model = YOLO(str(dest_file))
    print("Model loaded successfully!")
    print("Class names:", model.names)
except Exception as e:
    print("Model loading error:", e)
