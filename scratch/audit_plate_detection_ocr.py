import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ["YOLO_CONFIG_DIR"] = str(PROJECT_ROOT / "models" / ".ultralytics")

import cv2
import numpy as np

from ai.license_plate_detector import LicensePlateDetector
from ai.plate_preprocessor import PlatePreprocessor
from ai.plate_ocr import PlateOCR
from ai.plate_validator import PlateValidator
from backend.services.anpr_service import ANPRService
from database.seed import seed_database

print("=" * 65)
print("AUDIT TASK 2: ACTUAL PLATE DETECTION & OCR VERIFICATION")
print("=" * 65)

# Ensure demo database has vehicles
seed_database()

# Initialize components
detector = LicensePlateDetector(conf_threshold=0.20)
detector.load_model()
preprocessor = PlatePreprocessor()
ocr = PlateOCR(lazy_init=False, min_conf=0.25)

def create_synthetic_plate_image(plate_text: str, plate_box_coords=(180, 260, 460, 340), frame_size=(480, 640)):
    """Create a realistic Indian plate placed on a mock vehicle bumper."""
    frame = np.ones((frame_size[0], frame_size[1], 3), dtype=np.uint8) * 80  # Dark bumper
    
    # Vehicle shape
    cv2.rectangle(frame, (60, 140), (580, 430), (50, 55, 60), -1)
    # Headlights
    cv2.rectangle(frame, (80, 160), (150, 220), (0, 200, 255), -1)
    cv2.rectangle(frame, (490, 160), (560, 220), (0, 200, 255), -1)
    
    # Plate background (White rectangle with black border)
    x1, y1, x2, y2 = plate_box_coords
    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 255, 255), -1)
    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 0), 2)

    # Blue IND strip on the left
    strip_w = 32
    cv2.rectangle(frame, (x1, y1), (x1 + strip_w, y2), (180, 60, 0), -1)  # Blue in BGR
    cv2.putText(frame, "IND", (x1 + 3, y1 + int((y2 - y1)*0.62)), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (255, 255, 255), 1, cv2.LINE_AA)

    # Format plate text
    display_text = plate_text
    if len(plate_text) == 10:
        display_text = f"{plate_text[:2]} {plate_text[2:4]} {plate_text[4:6]} {plate_text[6:]}"

    # Draw registration text
    text_x = x1 + strip_w + 10
    text_y = y1 + int((y2 - y1) * 0.68)
    cv2.putText(frame, display_text, (text_x, text_y), cv2.FONT_HERSHEY_SIMPLEX, 0.95, (0, 0, 0), 2, cv2.LINE_AA)

    return frame

test_plates = ["TS09AB1234", "AP39CD5678", "KA03EF1234"]
synthetic_results = []

for plate in test_plates:
    print(f"\n[SYNTHETIC TEST] Plate: {plate}")
    frame = create_synthetic_plate_image(plate)
    
    # 1. Plate Detection
    detections = detector.detect_plates(frame)
    det_success = len(detections) > 0
    plate_conf = detections[0]["confidence"] if det_success else 0.0
    detected_box = detections[0]["bbox"] if det_success else (180, 260, 460, 340)
    print(f"  Plate Detection: {'SUCCESS' if det_success else 'UNSUCCESSFUL'}")
    print(f"  Confidence: {plate_conf:.3f} | BBox: {detected_box}")

    # 2. Crop plate
    crop = preprocessor.crop_plate(frame, detected_box, margin=0.05)
    
    # 3. Actual OCR (EasyOCR on CPU)
    variants = preprocessor.preprocess_variants(crop)
    best_text, ocr_conf, best_variant = ocr.recognize_best(variants)
    print(f"  OCR Extracted Text: '{best_text}' (variant: {best_variant})")
    print(f"  OCR Confidence: {ocr_conf:.3f}")

    # 4. Normalization and Validation
    val_res = PlateValidator.validate(best_text)
    norm_text = val_res["normalized"]
    is_valid = val_res["is_valid"]
    format_type = val_res["format_type"]
    print(f"  Normalized Text: '{norm_text}'")
    print(f"  Validation Result: is_valid={is_valid}, format={format_type}")

    # 5. Database lookup
    lookup = ANPRService.lookup_vehicle(norm_text)
    lookup_matched = lookup is not None
    print(f"  Database Lookup: {'MATCHED' if lookup_matched else 'NOT REGISTERED (UNKNOWN)'}")
    if lookup_matched:
        print(f"    Owner: {lookup.get('owner_name')} | Model: {lookup.get('vehicle_model')}")

    synthetic_results.append({
        "plate_target": plate,
        "detection_success": det_success,
        "plate_conf": plate_conf,
        "ocr_raw": best_text,
        "ocr_conf": ocr_conf,
        "normalized": norm_text,
        "is_valid": is_valid,
        "format_type": format_type,
        "lookup_matched": lookup_matched,
        "lookup_data": lookup
    })

# Also test on real video frame from sample_videos/traffic_sample.mp4
print("\n" + "=" * 65)
print("[REAL VIDEO FRAME TEST] Inspecting sample_videos/traffic_sample.mp4")
print("=" * 65)
video_path = PROJECT_ROOT / "sample_videos" / "traffic_sample.mp4"
cap = cv2.VideoCapture(str(video_path))
real_frame_results = []
if cap.isOpened():
    frame_count = 0
    plates_found_in_video = 0
    while frame_count < 60:
        ret, vframe = cap.read()
        if not ret or vframe is None:
            break
        frame_count += 1
        v_dets = detector.detect_plates(vframe)
        if v_dets:
            plates_found_in_video += len(v_dets)
            top_det = v_dets[0]
            crop = preprocessor.crop_plate(vframe, top_det["bbox"])
            if crop is not None:
                variants = preprocessor.preprocess_variants(crop)
                txt, conf, var = ocr.recognize_best(variants)
                real_frame_results.append({
                    "frame": frame_count,
                    "bbox": top_det["bbox"],
                    "conf": top_det["confidence"],
                    "ocr": txt,
                    "ocr_conf": conf
                })
    cap.release()
    print(f"Processed {frame_count} frames from sample video.")
    print(f"License plate candidates detected: {plates_found_in_video}")
    for rf in real_frame_results[:3]:
        print(f"  Frame #{rf['frame']}: Plate Conf={rf['conf']:.2f}, OCR='{rf['ocr']}', OCR Conf={rf['ocr_conf']:.2f}")
else:
    print("Could not open sample video for inspection.")

print("\n" + "=" * 65)
print("AUDIT TASK 2 SUMMARY")
print("=" * 65)
for r in synthetic_results:
    print(f"Synthetic {r['plate_target']}: Det={r['detection_success']} ({r['plate_conf']:.2f}) | OCR='{r['ocr_raw']}' ({r['ocr_conf']:.2f}) | Norm='{r['normalized']}' (Valid={r['is_valid']}) | DB={r['lookup_matched']}")
