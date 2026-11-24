import sys
import os
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ["YOLO_CONFIG_DIR"] = str(PROJECT_ROOT / "models" / ".ultralytics")

print("PYTHON_VERSION:", sys.version)

# 1. Test imports and versions
try:
    import torch
    print("TORCH_VERSION:", torch.__version__)
    print("TORCH_CUDA_AVAILABLE:", torch.cuda.is_available())
except Exception as e:
    print("TORCH_IMPORT_ERROR:", e)

try:
    import torchvision
    print("TORCHVISION_VERSION:", torchvision.__version__)
except Exception as e:
    print("TORCHVISION_IMPORT_ERROR:", e)

try:
    import ultralytics
    print("ULTRALYTICS_VERSION:", ultralytics.__version__)
except Exception as e:
    print("ULTRALYTICS_IMPORT_ERROR:", e)

try:
    import easyocr
    print("EASYOCR_VERSION:", easyocr.__version__)
except Exception as e:
    print("EASYOCR_IMPORT_ERROR:", e)

try:
    import cv2
    print("OPENCV_VERSION:", cv2.__version__)
except Exception as e:
    print("OPENCV_IMPORT_ERROR:", e)

# 2. Inspect model files
base_dir = PROJECT_ROOT
models_dir = base_dir / "models"

print("\n--- MODEL FILES INSPECTION ---")
for p in models_dir.glob("**/*"):
    if p.is_file():
        size_bytes = p.stat().st_size
        size_mb = size_bytes / (1024 * 1024)
        print(f"File: {p.relative_to(base_dir)} | Size: {size_bytes} bytes ({size_mb:.2f} MB)")

# 3. Test plate model loading
print("\n--- PLATE DETECTOR LOAD TEST ---")
try:
    from ai.license_plate_detector import LicensePlateDetector
    detector = LicensePlateDetector()
    loaded = detector.load_model()
    print("PlateDetector.load_model() success:", loaded)
    print("PlateDetector model object:", detector.model)
    if detector.model:
        print("Model names:", detector.model.names)
except Exception as e:
    print("PlateDetector load error:", e)

# 4. Check EasyOCR reader loading offline
print("\n--- EASYOCR INITIALIZATION TEST ---")
try:
    from ai.plate_ocr import get_ocr_reader, PlateOCR
    ocr = PlateOCR(lazy_init=False)
    print("PlateOCR.is_available:", ocr.is_available)
    print("PlateOCR reader instance:", ocr._reader is not None)
except Exception as e:
    print("EasyOCR load error:", e)
