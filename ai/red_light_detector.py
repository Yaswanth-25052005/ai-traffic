"""
Red-light violation detection engine.

Detects vehicles crossing a configurable virtual stop line while the active
traffic signal state is RED. Enforces signal freshness timeouts, directional
filtering, and per-track duplicate suppression.
"""

from collections import deque
from datetime import datetime, timezone
import logging
import math
from typing import Any
import sqlite3

from config.config import get_config
from database.db import get_db

logger = logging.getLogger(__name__)


def parse_to_utc_datetime(ts: str | datetime | None) -> datetime | None:
    """
    Parse any timestamp (ISO string, trailing Z, naive, or timezone-aware datetime)
    into a timezone-aware UTC datetime object.
    """
    if ts is None:
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    try:
        s = str(ts).strip()
        if s.endswith("Z") or s.endswith("z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                dt = datetime.strptime(str(ts).strip(), fmt)
                return dt.replace(tzinfo=timezone.utc)
            except Exception:
                pass
        return None


class RedLightDetector:
    """
    Monitors tracked vehicle trajectories against a virtual stop line.
    Cross-checks crossings against real-time traffic signal telemetry.
    """

    @staticmethod
    def check_line_crossing(
        p1: tuple[float, float],
        p2: tuple[float, float],
        line_p1: tuple[float, float],
        line_p2: tuple[float, float],
        margin: float = 0.05,
    ) -> tuple[bool, float, float]:
        """
        2D parametric segment intersection calculation.
        Determines if movement from p1 to p2 crosses line_p1 to line_p2.

        :param p1: Previous point (x, y)
        :param p2: Current point (x, y)
        :param line_p1: Stop line start (x, y)
        :param line_p2: Stop line end (x, y)
        :param margin: Fractional tolerance along stop line bounds
        :return: (crossed: bool, t_line: float, u_trajectory: float)
        """
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
        xA, yA = float(line_p1[0]), float(line_p1[1])
        xB, yB = float(line_p2[0]), float(line_p2[1])

        dx_L = xB - xA
        dy_L = yB - yA
        dx_T = x2 - x1
        dy_T = y2 - y1

        # Reject stationary vehicles
        if abs(dx_T) < 1e-6 and abs(dy_T) < 1e-6:
            return False, 0.0, 0.0

        denom = dx_L * dy_T - dy_L * dx_T
        if abs(denom) < 1e-9:
            # Parallel or collinear
            return False, 0.0, 0.0

        t = ((x1 - xA) * dy_T - (y1 - yA) * dx_T) / denom
        u = ((x1 - xA) * dy_L - (y1 - yA) * dx_L) / denom

        crossed = (0.0 <= u <= 1.0) and (-margin <= t <= 1.0 + margin)
        return crossed, t, u

    def __init__(
        self,
        stop_line_start: tuple[float, float] | None = None,
        stop_line_end: tuple[float, float] | None = None,
        direction: str | None = None,
        freshness_timeout_sec: float | None = None,
        duplicate_suppression_sec: float | None = None,
        enabled: bool = True,
    ):
        config = get_config()
        self.stop_line_start = stop_line_start or getattr(config, "RED_LIGHT_STOP_LINE_START", (0.05, 0.65))
        self.stop_line_end = stop_line_end or getattr(config, "RED_LIGHT_STOP_LINE_END", (0.95, 0.65))
        self.direction = (direction or getattr(config, "RED_LIGHT_DIRECTION", "both")).lower()
        self.freshness_timeout_sec = (
            freshness_timeout_sec
            if freshness_timeout_sec is not None
            else getattr(config, "SIGNAL_FRESHNESS_TIMEOUT_SEC", 60.0)
        )
        self.duplicate_suppression_sec = (
            duplicate_suppression_sec
            if duplicate_suppression_sec is not None
            else getattr(config, "VIOLATION_DUPLICATE_SUPPRESSION_SEC", 10.0)
        )
        self.enabled = enabled if enabled is not None else getattr(config, "RED_LIGHT_DETECTION_ENABLED", True)

        # Track trajectory history: track_id -> deque of (timestamp, (cx, cy))
        self._trajectories: dict[int, deque[tuple[float, tuple[float, float]]]] = {}

        # Violation suppression: track_id -> timestamp of last violation
        self._suppression_history: dict[int, float] = {}

        # Crossing stats
        self.total_crossings = 0
        self.red_light_violations = 0
        self.compliant_crossings = 0

    def get_stop_line_pixels(self, frame_width: int, frame_height: int) -> tuple[tuple[int, int], tuple[int, int]]:
        """Compute absolute pixel coordinates for stop line."""
        p1 = (
            int(self.stop_line_start[0] * frame_width),
            int(self.stop_line_start[1] * frame_height),
        )
        p2 = (
            int(self.stop_line_end[0] * frame_width),
            int(self.stop_line_end[1] * frame_height),
        )
        return p1, p2

    def get_traffic_signal_state(
        self,
        db_path: str | None = None,
        crossing_timestamp: str | datetime | None = None,
        is_live_stream: bool = True,
        has_aligned_timeline: bool = True,
    ) -> dict[str, Any]:
        """
        Query traffic light sensor event from the database.

        If not a live stream and timeline is unaligned (e.g. offline video playback
        without synchronized sensor telemetry), returns state 'UNKNOWN' to prevent
        spurious violations.

        If crossing_timestamp is provided, performs a historical point-in-time lookup
        (WHERE sensor_type = 'traffic_light' AND received_at <= ? ORDER BY received_at DESC, id DESC LIMIT 1).

        Validates signal freshness against freshness_timeout_sec.
        Rejects future events if received_at > crossing_timestamp.

        Returns:
            {
                "state": "RED" | "GREEN" | "YELLOW" | "UNKNOWN" | "STALE",
                "is_active_red": bool,
                "received_at": str | None,
                "age_seconds": float,
                "source": str,
                "raw_value": str | None,
            }
        """
        if not is_live_stream and not has_aligned_timeline:
            return {
                "state": "UNKNOWN",
                "is_active_red": False,
                "received_at": None,
                "age_seconds": float("inf"),
                "source": "unaligned_video",
                "raw_value": None,
            }

        try:
            # Determine reference crossing timestamp (cross_dt) as UTC aware datetime
            cross_dt = parse_to_utc_datetime(crossing_timestamp) or datetime.now(timezone.utc)
            cross_iso = cross_dt.isoformat()

            db = get_db(db_path)
            cursor = db.cursor()

            # Retrieve recent traffic light events to evaluate with normalized UTC datetimes in Python
            cursor.execute(
                """
                SELECT event_value, received_at, device_timestamp, source
                FROM sensor_events
                WHERE sensor_type = 'traffic_light'
                ORDER BY id DESC
                LIMIT 20;
                """
            )
            rows = cursor.fetchall()

            # Find the most recent event where event_dt <= cross_dt (exact UTC comparison)
            best_row = None
            best_event_dt = None
            for row in rows:
                event_ts_str = row["device_timestamp"] or row["received_at"]
                ev_dt = parse_to_utc_datetime(event_ts_str)
                if ev_dt is not None and ev_dt <= cross_dt:
                    best_row = row
                    best_event_dt = ev_dt
                    break

            # Fallback to lexical SQL if not found in top 20
            if not best_row:
                cursor.execute(
                    """
                    SELECT event_value, received_at, device_timestamp, source
                    FROM sensor_events
                    WHERE sensor_type = 'traffic_light' AND COALESCE(device_timestamp, received_at) <= ?
                    ORDER BY COALESCE(device_timestamp, received_at) DESC, id DESC
                    LIMIT 1;
                    """,
                    (cross_iso,),
                )
                best_row = cursor.fetchone()
                if best_row:
                    best_event_dt = parse_to_utc_datetime(best_row["device_timestamp"] or best_row["received_at"])

            if not best_row:
                return {
                    "state": "UNKNOWN",
                    "is_active_red": False,
                    "received_at": None,
                    "age_seconds": float("inf"),
                    "source": "none",
                    "raw_value": None,
                }

            raw_val = (best_row["event_value"] or "").strip().upper()
            source = best_row["source"] or "simulation"
            event_ts_str = best_row["device_timestamp"] or best_row["received_at"]

            # Compute age relative to crossing timestamp using exact UTC timestamps
            if best_event_dt is not None:
                age_seconds = (cross_dt - best_event_dt).total_seconds()
            else:
                age_seconds = 0.0

            # Reject future signal records relative to crossing timestamp
            if age_seconds < 0:
                return {
                    "state": "UNKNOWN",
                    "is_active_red": False,
                    "received_at": event_ts_str,
                    "age_seconds": round(age_seconds, 2),
                    "source": source,
                    "raw_value": raw_val,
                }

            # Freshness evaluation against crossing time
            if age_seconds > self.freshness_timeout_sec:
                return {
                    "state": "STALE",
                    "is_active_red": False,
                    "received_at": event_ts_str,
                    "age_seconds": round(age_seconds, 2),
                    "source": source,
                    "raw_value": raw_val,
                }

            normalized_state = raw_val if raw_val in {"RED", "GREEN", "YELLOW"} else "UNKNOWN"
            is_active_red = (normalized_state == "RED")

            return {
                "state": normalized_state,
                "is_active_red": is_active_red,
                "received_at": event_ts_str,
                "age_seconds": round(age_seconds, 2),
                "source": source,
                "raw_value": raw_val,
            }

        except Exception as exc:
            logger.error("Error reading traffic signal state: %s", exc)
            return {
                "state": "UNKNOWN",
                "is_active_red": False,
                "received_at": None,
                "age_seconds": float("inf"),
                "source": "error",
                "raw_value": None,
            }

    def check_vehicle_crossing(
        self,
        track_id: int,
        prev_centroid: tuple[float, float],
        curr_centroid: tuple[float, float],
        frame_shape: tuple[int, int, ...],
        class_name: str = "vehicle",
        bbox: list[float] | None = None,
        signal_info: dict[str, Any] | None = None,
        db_path: str | None = None,
        current_time: float | None = None,
        crossing_timestamp: str | datetime | None = None,
        is_live_stream: bool = True,
        has_aligned_timeline: bool = True,
    ) -> dict[str, Any] | None:
        """
        Evaluate if a tracked vehicle crossed the stop line while RED signal was active.

        :param track_id: ByteTrack tracking ID
        :param prev_centroid: Previous centroid (x, y) in pixel coordinates
        :param curr_centroid: Current centroid (x, y) in pixel coordinates
        :param frame_shape: (height, width, ...) of current frame
        :param class_name: Detected vehicle class (car, motorcycle, bus, truck)
        :param bbox: Bounding box [x1, y1, x2, y2]
        :param signal_info: Optional pre-fetched signal state dictionary
        :param db_path: Optional database path for signal lookup
        :param current_time: Optional simulation timestamp for deterministic unit testing
        :param crossing_timestamp: Canonical timestamp of the crossing event
        :param is_live_stream: Whether video source is a live webcam/RTSP stream
        :param has_aligned_timeline: Whether video timeline is synchronized with sensor telemetry
        :return: Violation candidate dict if red-light violation occurred, else None
        """
        if not self.enabled:
            return None

        h, w = frame_shape[0], frame_shape[1]
        line_p1, line_p2 = self.get_stop_line_pixels(w, h)

        # 1. 2D segment crossing check
        crossed, _, _ = self.check_line_crossing(prev_centroid, curr_centroid, line_p1, line_p2)
        if not crossed:
            return None

        # 2. Direction check
        dy = curr_centroid[1] - prev_centroid[1]
        if self.direction == "down" and dy <= 0:
            return None
        if self.direction == "up" and dy >= 0:
            return None

        self.total_crossings += 1

        # Determine canonical crossing timestamp string
        if crossing_timestamp is not None:
            if isinstance(crossing_timestamp, datetime):
                canonical_ts = crossing_timestamp.isoformat()
            else:
                canonical_ts = str(crossing_timestamp)
        else:
            canonical_ts = datetime.now(timezone.utc).isoformat()

        # 3. Duplicate suppression per track ID
        import time
        now_ts = current_time if current_time is not None else time.time()
        last_viol_ts = self._suppression_history.get(track_id)
        if last_viol_ts is not None and (now_ts - last_viol_ts) < self.duplicate_suppression_sec:
            logger.debug("Suppressed duplicate violation for track %d (within %.1fs)", track_id, self.duplicate_suppression_sec)
            return None

        # 4. Signal state validation
        sig = signal_info if signal_info is not None else self.get_traffic_signal_state(
            db_path=db_path,
            crossing_timestamp=canonical_ts,
            is_live_stream=is_live_stream,
            has_aligned_timeline=has_aligned_timeline,
        )
        if not sig.get("is_active_red"):
            self.compliant_crossings += 1
            logger.debug(
                "Track %d crossed stop line under non-red signal (%s); compliant.",
                track_id,
                sig.get("state"),
            )
            return None

        # Confirmed Red-Light Violation Candidate!
        self.red_light_violations += 1
        self._suppression_history[track_id] = now_ts

        # Confidence: High since geometric crossing and active RED were verified
        confidence = 0.95

        violation_candidate = {
            "violation_type": "red_light",
            "track_id": track_id,
            "confidence": confidence,
            "timestamp": canonical_ts,
            "signal_state": sig.get("state", "RED"),
            "signal_age_sec": sig.get("age_seconds", 0.0),
            "signal_source": sig.get("source", "sensor"),
            "vehicle_class": class_name,
            "bbox": [int(b) for b in bbox] if bbox is not None else None,
            "centroid": (int(curr_centroid[0]), int(curr_centroid[1])),
            "prev_centroid": (int(prev_centroid[0]), int(prev_centroid[1])),
            "stop_line": (line_p1, line_p2),
            "review_status": "pending",
        }

        logger.info(
            "RED LIGHT VIOLATION DETECTED: track %d (%s) crossed line at %s with signal %s",
            track_id,
            class_name,
            violation_candidate["centroid"],
            sig.get("state"),
        )
        return violation_candidate

        logger.info(
            "RED LIGHT VIOLATION DETECTED: track %d (%s) crossed line at %s with signal %s",
            track_id,
            class_name,
            violation_candidate["centroid"],
            sig.get("state"),
        )
        return violation_candidate

    def reset(self) -> None:
        """Reset internal trajectory histories, suppression caches, and stats."""
        self._trajectories.clear()
        self._suppression_history.clear()
        self.total_crossings = 0
        self.red_light_violations = 0
        self.compliant_crossings = 0
