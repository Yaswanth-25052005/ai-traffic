import sys
import os
import sqlite3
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
from ai.anpr_pipeline import ANPRPipeline
from backend.services.anpr_service import ANPRService
from database.seed import seed_database
from database.db import get_db

print("=" * 70)
print("AUDIT TASKS 3, 4 & 5: TRACKING, VALIDATION, DATABASE & EVIDENCE")
print("=" * 70)

# =====================================================================
# TASK 3: VEHICLE TRACKING ASSOCIATION & MULTI-VEHICLE AUDIT
# =====================================================================
print("\n>>> 1. MULTI-VEHICLE TRACKING ASSOCIATION TEST")

# Create a composite frame with 2 vehicles side-by-side
frame = np.ones((480, 800, 3), dtype=np.uint8) * 60

# Vehicle 1 (Left): Track #101 at (40, 120, 360, 420) with plate "TS09EA3456"
cv2.rectangle(frame, (40, 120), (360, 420), (50, 50, 50), -1)
px1, py1, px2, py2 = 100, 280, 300, 340
cv2.rectangle(frame, (px1, py1), (px2, py2), (255, 255, 255), -1)
cv2.rectangle(frame, (px1, py1), (px2, py2), (0, 0, 0), 2)
cv2.putText(frame, "TS 09 EA 3456", (px1 + 10, py1 + 38), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 2)

# Vehicle 2 (Right): Track #102 at (440, 120, 760, 420) with plate "DL01AB1234"
cv2.rectangle(frame, (440, 120), (760, 420), (70, 70, 70), -1)
qx1, qy1, qx2, qy2 = 500, 280, 700, 340
cv2.rectangle(frame, (qx1, qy1), (qx2, qy2), (255, 255, 255), -1)
cv2.rectangle(frame, (qx1, qy1), (qx2, qy2), (0, 0, 0), 2)
cv2.putText(frame, "DL 01 AB 1234", (qx1 + 10, qy1 + 38), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 0), 2)

pipeline = ANPRPipeline(ocr_interval_frames=1, max_attempts_per_track=3)

detections_in = [
    {"track_id": 101, "bounding_box": (40, 120, 360, 420), "class_name": "car"},
    {"track_id": 102, "bounding_box": (440, 120, 760, 420), "class_name": "car"},
]

# Run frame 1
dets_out = pipeline.process_frame(frame, detections_in, frame_idx=1)

print(f"Total active tracks: {len(pipeline.active_tracks)}")
for d in dets_out:
    tid = d["track_id"]
    lp = d.get("license_plate")
    if lp:
        print(f"  Vehicle Track #{tid}: Associated Plate='{lp['plate']}', Conf={lp['confidence']:.2f}, Status='{lp['recognition_status']}', Evidence='{lp['evidence_path']}'")
    else:
        print(f"  Vehicle Track #{tid}: No plate associated")

# Verify coordinates mapping:
for tid, state in pipeline.active_tracks.items():
    res = state.get("best_result")
    if res and res.get("plate_bbox"):
        pbox = res["plate_bbox"]
        print(f"  Track #{tid} plate global coordinates: {pbox}")
        # Verify within vehicle bounds
        matching_det = next(d for d in detections_in if d["track_id"] == tid)
        vx1, vy1, vx2, vy2 = matching_det["bounding_box"]
        inside = (pbox[0] >= vx1 and pbox[1] >= vy1 and pbox[2] <= vx2 and pbox[3] <= vy2)
        print(f"  Plate bbox geometrically inside vehicle bounds: {inside}")

# Verify duplicate control on subsequent frame:
print("\n>>> Duplicate Control Check (Re-running Frame 2 with same tracks):")
recs_before = pipeline.total_successful_recognitions
dets_out2 = pipeline.process_frame(frame, detections_in, frame_idx=2)
recs_after = pipeline.total_successful_recognitions
print(f"  Recognitions before: {recs_before}, after frame 2: {recs_after} (Duplicate count increase: {recs_after - recs_before})")

# Verify track cleanup when tracks disappear:
print("\n>>> Stale Track Cleanup Check:")
empty_frame = np.zeros((480, 800, 3), dtype=np.uint8)
pipeline.process_frame(empty_frame, [], frame_idx=90)
print(f"  Active tracks after frame 90 (no vehicles): {len(pipeline.active_tracks)}")


# =====================================================================
# TASK 4: INDIAN REGISTRATION VALIDATION AUDIT
# =====================================================================
print("\n" + "=" * 70)
print(">>> 2. INDIAN REGISTRATION VALIDATION & CONFUSION AUDIT")
print("=" * 70)

audit_strings = [
    # Required positive tests
    "TS09AB1234",
    "AP39CD5678",
    "KA03EF1234",
    "22BH1234AA",
    # Ambiguous characters
    "TSO9ABI234",       # 'O' in pos 2, 'I' in last 4
    "KA03EFS012",       # 'S' in last 4 digits -> 5
    "228H1234AA",       # '8H' in Bharat series -> BH
    # Invalid strings
    "RANDOMINVALID",
    "HELLO",
    "12345",
    "ZZ99ZZ9999",       # Invalid state code 'ZZ'
    "TSABCDEFGH",       # 10 chars with TS but no digits
    "TS1234567890123",  # Too long
    "",                 # Empty
    None,               # None
]

for s in audit_strings:
    val = PlateValidator.validate(s)
    clean = val["cleaned"]
    norm = val["normalized"]
    is_valid = val["is_valid"]
    ftype = val["format_type"]
    corr = val.get("corrections_applied", [])
    corr_str = f" [Corrections: {', '.join(corr)}]" if corr else ""
    print(f"Input: {str(s):<18} -> Clean: '{clean}' -> Norm: '{norm}' | Valid={is_valid:<5} | Format={ftype:<18}{corr_str}")

# Test classify_status logic:
print("\n>>> Status Classification Verification:")
print("  Valid + Matched:    ", PlateValidator.classify_status(is_valid_format=True, is_matched=True, ocr_conf=0.90))
print("  Valid + Unmatched:  ", PlateValidator.classify_status(is_valid_format=True, is_matched=False, ocr_conf=0.90))
print("  Low Confidence:     ", PlateValidator.classify_status(is_valid_format=True, is_matched=False, ocr_conf=0.20))
print("  Invalid Format:     ", PlateValidator.classify_status(is_valid_format=False, is_matched=False, ocr_conf=0.90))


# =====================================================================
# TASK 5: DATABASE & EVIDENCE AUDIT
# =====================================================================
print("\n" + "=" * 70)
print(">>> 3. DATABASE AND EVIDENCE AUDIT")
print("=" * 70)

conn = get_db()
cursor = conn.cursor()

# 1. Check existing vehicle records
cursor.execute("SELECT id, plate_number, vehicle_type, owner_name, vehicle_model FROM vehicles")
vehs = cursor.fetchall()
print(f"Total Registered Vehicles in DB: {len(vehs)}")
for v in vehs:
    print(f"  ID #{v['id']}: Plate='{v['plate_number']}', Type='{v['vehicle_type']}', Owner='{v['owner_name']}'")

# 2. Check plate_recognitions table
cursor.execute("SELECT COUNT(*) FROM plate_recognitions")
total_recs = cursor.fetchone()[0]
print(f"\nTotal Plate Recognition Records in DB: {total_recs}")

cursor.execute("""
    SELECT r.id, r.tracking_id, r.normalized_plate, r.ocr_confidence, r.recognition_status, r.evidence_path, r.vehicle_id, v.owner_name
    FROM plate_recognitions r
    LEFT JOIN vehicles v ON r.vehicle_id = v.id
    ORDER BY r.id DESC LIMIT 5
""")
recent_recs = cursor.fetchall()
print("Recent 5 Recognition Records:")
for r in recent_recs:
    ev_exists = Path(r["evidence_path"]).exists() if r["evidence_path"] else False
    ev_rel = not Path(r["evidence_path"]).is_absolute() if r["evidence_path"] else True
    print(f"  Rec #{r['id']}: Plate='{r['normalized_plate']}' (Track #{r['tracking_id']}), Status='{r['recognition_status']}', Owner={r['owner_name'] or 'None'}, EvPath='{r['evidence_path']}' (Exists: {ev_exists}, IsRelative: {ev_rel})")

# 3. Verify unknown plates do not get fabricated vehicle info
cursor.execute("SELECT COUNT(*) FROM plate_recognitions WHERE recognition_status != 'matched' AND vehicle_id IS NOT NULL")
invalid_vehicle_associations = cursor.fetchone()[0]
print(f"\nIntegrity Check - Non-matched recognitions with non-null vehicle_id: {invalid_vehicle_associations} (Must be 0)")
