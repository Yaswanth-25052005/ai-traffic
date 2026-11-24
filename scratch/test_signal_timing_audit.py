"""
Diagnostic audit script testing the 7 exact signal timing edge cases.
"""

import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.red_light_detector import RedLightDetector
from ai.violation_manager import ViolationManager
from database.db import init_db, get_db_context
from backend.services.sensor_service import create_sensor_event

def test_signal_timing_scenarios():
    print("==================================================================")
    print("AUDIT: SIGNAL TIMING AND SYNCHRONIZATION EXPERIMENTS")
    print("==================================================================")
    init_db()

    # Clean sensor events
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
        db.execute("DELETE FROM violations;")

    detector = RedLightDetector(
        stop_line_start=(0.0, 0.5),
        stop_line_end=(1.0, 0.5),
        direction="both",
        freshness_timeout_sec=60.0,
    )
    frame_shape = (600, 800, 3)

    # -------------------------------------------------------------
    # Scenario 1: RED at crossing time, GREEN at processing time
    # -------------------------------------------------------------
    # Suppose at crossing time (t0), signal was RED.
    # But by the time get_traffic_signal_state() queries the DB, the latest event in DB is GREEN.
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
    now_iso = datetime.now(timezone.utc).isoformat()
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "GREEN", "received_at": now_iso})

    # Crossing evaluation queries DB (sees latest: GREEN)
    res_s1 = detector.check_vehicle_crossing(
        track_id=1,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
    )
    print(f"Scenario 1 (RED at crossing, GREEN at processing): Result={res_s1}")
    # Observation: Because it queries latest DB at processing time, it sees GREEN and produces None! (False Negative)

    # -------------------------------------------------------------
    # Scenario 2: GREEN at crossing time, RED at processing time
    # -------------------------------------------------------------
    # Vehicle crossed when signal was GREEN in video. But processing happened later when signal changed to RED.
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
    now_iso = datetime.now(timezone.utc).isoformat()
    create_sensor_event({"sensor_type": "traffic_light", "event_value": "RED", "received_at": now_iso})

    res_s2 = detector.check_vehicle_crossing(
        track_id=2,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
    )
    print(f"Scenario 2 (GREEN at crossing, RED at processing): Result={'VIOLATION' if res_s2 else 'None'}")
    # Observation: It sees current RED in DB and produces a Violation! (False Positive if frame was from GREEN phase)

    # -------------------------------------------------------------
    # Scenario 3: Delayed frame processing
    # -------------------------------------------------------------
    # Frame is 120s old. Signal in DB is RED but arrived 120s ago.
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
    old_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    with get_db_context() as db:
        db.execute("INSERT INTO sensor_events (sensor_type, event_value, received_at) VALUES ('traffic_light', 'RED', ?);", (old_iso,))
    sig_s3 = detector.get_traffic_signal_state()
    res_s3 = detector.check_vehicle_crossing(
        track_id=3,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
    )
    print(f"Scenario 3 (Delayed frame processing, signal age 120s): SignalState={sig_s3['state']}, Result={res_s3}")

    # -------------------------------------------------------------
    # Scenario 4: Missing signal history
    # -------------------------------------------------------------
    with get_db_context() as db:
        db.execute("DELETE FROM sensor_events WHERE sensor_type = 'traffic_light';")
    sig_s4 = detector.get_traffic_signal_state()
    res_s4 = detector.check_vehicle_crossing(
        track_id=4,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
    )
    print(f"Scenario 4 (Missing signal history): SignalState={sig_s4['state']}, Result={res_s4}")

    # -------------------------------------------------------------
    # Scenario 5: Stale signal event
    # -------------------------------------------------------------
    stale_iso = (datetime.now(timezone.utc) - timedelta(seconds=65)).isoformat()
    with get_db_context() as db:
        db.execute("INSERT INTO sensor_events (sensor_type, event_value, received_at) VALUES ('traffic_light', 'RED', ?);", (stale_iso,))
    sig_s5 = detector.get_traffic_signal_state()
    res_s5 = detector.check_vehicle_crossing(
        track_id=5,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
    )
    print(f"Scenario 5 (Stale signal 65s > 60s timeout): SignalState={sig_s5['state']}, Result={res_s5}")

    # -------------------------------------------------------------
    # Scenario 6: Multiple signal changes during a video
    # -------------------------------------------------------------
    # Events in DB: GREEN -> YELLOW -> RED -> GREEN
    # Check if get_traffic_signal_state retrieves strictly the latest
    t_base = datetime.now(timezone.utc)
    for offset, val in [(30, 'GREEN'), (20, 'YELLOW'), (10, 'RED'), (2, 'GREEN')]:
        rec_time = (t_base - timedelta(seconds=offset)).isoformat()
        with get_db_context() as db:
            db.execute("INSERT INTO sensor_events (sensor_type, event_value, received_at) VALUES ('traffic_light', ?, ?);", (val, rec_time))
    sig_s6 = detector.get_traffic_signal_state()
    print(f"Scenario 6 (Multiple signal changes): Latest queried state={sig_s6['state']}")

    # -------------------------------------------------------------
    # Scenario 7: Same vehicle crossing in two separate signal phases
    # -------------------------------------------------------------
    # Vehicle track_id=99 crosses in Phase 1 (RED) at t=100.
    # Then in Phase 2 (another RED) at t=200 (100 seconds later).
    sig_red = {"state": "RED", "is_active_red": True, "age_seconds": 1.0}
    v_phase1 = detector.check_vehicle_crossing(
        track_id=99,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
        signal_info=sig_red,
        current_time=100.0,
    )
    v_phase2 = detector.check_vehicle_crossing(
        track_id=99,
        prev_centroid=(400, 250),
        curr_centroid=(400, 350),
        frame_shape=frame_shape,
        signal_info=sig_red,
        current_time=200.0,
    )
    print(f"Scenario 7 (Same track crossing in separate phases): Phase1={v_phase1 is not None}, Phase2={v_phase2 is not None}")

if __name__ == "__main__":
    test_signal_timing_scenarios()
