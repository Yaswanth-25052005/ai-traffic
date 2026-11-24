"""
Phase 6 live audit script.
Validates helmet detector local YOLO model loading, inference speed, and red light engine.
"""

import time
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import cv2

from ai.helmet_detector import HelmetDetector
from ai.red_light_detector import RedLightDetector
from ai.violation_manager import ViolationManager
from database.db import get_db, init_db

def run_audit():
    print("==================================================================")
    print("PHASE 6: TRAFFIC VIOLATION DETECTION - COMPONENT AUDIT")
    print("==================================================================")

    # 1. Inspect Helmet Detector Model Weights
    helmet_model_path = Path("models/helmet_detector.pt")
    assert helmet_model_path.exists(), f"Helmet model missing at {helmet_model_path}"
    model_size_mb = helmet_model_path.stat().st_size / (1024 * 1024)
    print(f"Helmet Model File: {helmet_model_path} ({model_size_mb:.2f} MB)")

    # 2. Instantiate and Load Helmet Detector
    t0 = time.time()
    detector = HelmetDetector(model_path=helmet_model_path, enabled=True)
    load_time = time.time() - t0
    print(f"Model Load Time: {load_time:.3f}s")
    print(f"Detector is_loaded: {detector.is_loaded}")
    print(f"Class Mapping: {detector.class_mapping}")
    assert detector.is_loaded is True

    # 3. Test Inference on Synthetic Frame
    test_frame = np.full((480, 640, 3), 100, dtype=np.uint8)
    # Draw simple simulated motorcycle rider
    cv2.rectangle(test_frame, (200, 150), (350, 400), (40, 40, 40), -1) # bike body
    cv2.circle(test_frame, (275, 180), 30, (200, 180, 160), -1) # rider head

    t_inf_start = time.time()
    res = detector.detect_helmet(test_frame, [200, 150, 350, 400], track_id=1)
    inf_duration = time.time() - t_inf_start
    print(f"Inference Duration: {inf_duration * 1000:.1f}ms")
    print(f"Inference Result: {res}")
    assert "status" in res
    assert res["status"] in ("with_helmet", "no_helmet", "uncertain")

    # 4. Audit Red Light Detector & DB
    print("\nAuditing Red-Light Detector with SQLite database...")
    init_db()
    rl_detector = RedLightDetector()
    sig = rl_detector.get_traffic_signal_state()
    print(f"Current Traffic Signal State: {sig}")

    # 5. Audit Violation Manager
    vm = ViolationManager()
    status = vm.get_status()
    print(f"Violation Manager Initial Status: {status}")

    print("\n[SUCCESS] Phase 6 core inference and engines audited successfully.")

if __name__ == "__main__":
    run_audit()
