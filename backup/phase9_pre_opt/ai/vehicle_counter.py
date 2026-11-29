"""
Virtual line vehicle counter.

Calculates directional line-crossing events using trajectory history,
ensuring each unique tracking ID is counted exactly once per vehicle class.
Features robust orientation geometry, parametric segment intersection,
and detailed diagnostics telemetry.
"""

import math
import logging
from collections import deque
from typing import Any

logger = logging.getLogger(__name__)


def _ccw(A: tuple[float, float], B: tuple[float, float], C: tuple[float, float]) -> bool:
    """Check if three points are listed in counter-clockwise order."""
    return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])


def _segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    """
    Return True if line segment p1-p2 intersects line segment q1-q2.
    Preserved for backward-compatibility; uses robust parametric geometry internally.
    """
    crossed, _, _ = VehicleCounter.check_line_crossing(p1, p2, q1, q2)
    return crossed


class VehicleCounter:
    """
    Counts tracked vehicles as their centroids cross a configurable virtual line.
    """

    @staticmethod
    def _segments_intersect(
        p1: tuple[float, float],
        p2: tuple[float, float],
        q1: tuple[float, float],
        q2: tuple[float, float],
    ) -> bool:
        """Exposed staticmethod for testing and backward compatibility."""
        return _segments_intersect(p1, p2, q1, q2)

    @staticmethod
    def compute_side(
        point: tuple[float, float],
        line_p1: tuple[float, float],
        line_p2: tuple[float, float],
    ) -> int:
        """
        Compute the signed orientation of a point relative to directed line segment line_p1 -> line_p2.
        Returns:
            +1 if point is on the left/positive side,
            -1 if point is on the right/negative side,
             0 if point is collinear with the line.
        """
        cross = (line_p2[0] - line_p1[0]) * (point[1] - line_p1[1]) - (line_p2[1] - line_p1[1]) * (point[0] - line_p1[0])
        if cross > 1e-6:
            return 1
        elif cross < -1e-6:
            return -1
        return 0

    @staticmethod
    def compute_distance_to_line(
        point: tuple[float, float],
        line_p1: tuple[float, float],
        line_p2: tuple[float, float],
    ) -> float:
        """Compute the perpendicular pixel distance from point to the infinite line line_p1-line_p2."""
        dx = line_p2[0] - line_p1[0]
        dy = line_p2[1] - line_p1[1]
        line_len = math.hypot(dx, dy)
        if line_len < 1e-9:
            return math.hypot(point[0] - line_p1[0], point[1] - line_p1[1])
        # Perpendicular distance formula |Ax + By + C| / sqrt(A^2 + B^2)
        return abs(dx * (point[1] - line_p1[1]) - dy * (point[0] - line_p1[0])) / line_len

    @staticmethod
    def check_line_crossing(
        p1: tuple[float, float],
        p2: tuple[float, float],
        line_p1: tuple[float, float],
        line_p2: tuple[float, float],
        margin: float = 0.05,
    ) -> tuple[bool, float, float]:
        """
        Robust 2D parametric segment intersection calculation.

        Determines if movement from p1 to p2 crosses the line segment line_p1 to line_p2.
        Supports horizontal, vertical, and diagonal movement, and handles edge landings.

        :param p1: Previous centroid (x, y)
        :param p2: Current centroid (x, y)
        :param line_p1: Counting line start (x, y)
        :param line_p2: Counting line end (x, y)
        :param margin: Fractional extension tolerance along line segment ends (default: 5%)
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

        # Reject stationary vehicles (no movement)
        if abs(dx_T) < 1e-6 and abs(dy_T) < 1e-6:
            return False, 0.0, 0.0

        # Denominator represents 2D cross product of direction vectors
        denom = dx_L * dy_T - dy_L * dx_T
        if abs(denom) < 1e-9:
            # Segments are parallel or collinear
            return False, 0.0, 0.0

        # Parameter t along line segment (line_p1 to line_p2)
        t = ((x1 - xA) * dy_T - (y1 - yA) * dx_T) / denom
        # Parameter u along trajectory segment (p1 to p2)
        u = ((x1 - xA) * dy_L - (y1 - yA) * dx_L) / denom

        # Trajectory must cross during the step (0 <= u <= 1)
        # Intersection point must lie on the line segment (within margin)
        crossed = (0.0 <= u <= 1.0) and (-margin <= t <= 1.0 + margin)
        return crossed, t, u

    def __init__(
        self,
        line_start: tuple[float, float] = (0.05, 0.65),
        line_end: tuple[float, float] = (0.95, 0.65),
        direction: str = "both",  # 'both', 'down', 'up', 'left', 'right'
    ):
        """
        :param line_start: (x, y) coordinates. If values <= 1.0, treated as frame ratios.
        :param line_end: (x, y) coordinates. If values <= 1.0, treated as frame ratios.
        :param direction: 'both', 'down' (dy > 0), 'up' (dy < 0), 'left' (dx < 0), 'right' (dx > 0).
        """
        self.raw_line_start = line_start
        self.raw_line_end = line_end
        self.direction = direction.lower()

        # Track history: {track_id: deque([(x, y), ...], maxlen=30)}
        self.track_history: dict[int, deque[tuple[int, int]]] = {}

        # Set of tracking IDs that have already been counted
        self.counted_ids: set[int] = set()

        # Categorized counts
        self.counts: dict[str, int] = {
            "car": 0,
            "motorcycle": 0,
            "bus": 0,
            "truck": 0,
        }
        self.total_count: int = 0

        # Cached absolute pixel line for current frame resolution
        self.last_absolute_line: tuple[tuple[int, int], tuple[int, int]] | None = None

        # Diagnostic records for each active vehicle track
        self.diagnostics_by_track: dict[int, dict[str, Any]] = {}

    def get_absolute_line(self, frame_shape: tuple[int, ...]) -> tuple[tuple[int, int], tuple[int, int]]:
        """Compute pixel coordinates for the counting line based on current frame dimensions."""
        height, width = frame_shape[:2]

        x1, y1 = self.raw_line_start
        x2, y2 = self.raw_line_end

        # Values <= 1.0 are treated as normalized ratio of width/height
        abs_x1 = int(round(x1 * width)) if (0.0 <= x1 <= 1.0 and isinstance(x1, (float, int)) and x1 <= 1.0) else int(round(x1))
        abs_y1 = int(round(y1 * height)) if (0.0 <= y1 <= 1.0 and isinstance(y1, (float, int)) and y1 <= 1.0) else int(round(y1))
        abs_x2 = int(round(x2 * width)) if (0.0 <= x2 <= 1.0 and isinstance(x2, (float, int)) and x2 <= 1.0) else int(round(x2))
        abs_y2 = int(round(y2 * height)) if (0.0 <= y2 <= 1.0 and isinstance(y2, (float, int)) and y2 <= 1.0) else int(round(y2))

        # Clamp to frame dimensions
        abs_x1 = max(0, min(width, abs_x1))
        abs_y1 = max(0, min(height, abs_y1))
        abs_x2 = max(0, min(width, abs_x2))
        abs_y2 = max(0, min(height, abs_y2))

        self.last_absolute_line = ((abs_x1, abs_y1), (abs_x2, abs_y2))
        return self.last_absolute_line

    def update(self, detections: list[dict[str, Any]], frame_shape: tuple[int, ...]) -> list[dict[str, Any]]:
        """
        Process detections, update tracking centroid history, and detect line crossings.

        :param detections: List of detection dictionaries from VehicleDetector
        :param frame_shape: Shape tuple of current frame (H, W, C)
        :return: List of newly counted vehicle detection objects in this frame
        """
        line_p1, line_p2 = self.get_absolute_line(frame_shape)
        newly_crossed = []
        active_track_ids = set()

        for det in detections:
            track_id = det.get("track_id")
            if track_id is None:
                continue

            active_track_ids.add(track_id)
            current_centroid = det.get("centroid") or det.get("center")
            if current_centroid is None:
                continue

            # Ensure centroid coordinates are rounded integers
            cx, cy = int(round(current_centroid[0])), int(round(current_centroid[1]))
            current_centroid = (cx, cy)

            already_counted = track_id in self.counted_ids
            prev_centroid = self.track_history[track_id][-1] if (track_id in self.track_history and len(self.track_history[track_id]) > 0) else None

            # Calculate diagnostics
            dist = self.compute_distance_to_line(current_centroid, line_p1, line_p2)
            side = self.compute_side(current_centroid, line_p1, line_p2)
            prev_side = self.compute_side(prev_centroid, line_p1, line_p2) if prev_centroid else side
            side_changed = (prev_side * side < 0) or (prev_side != side and (prev_side == 0 or side == 0))

            crossing_detected = False

            if not already_counted and prev_centroid is not None:
                # Check for line crossing between previous centroid and current centroid
                crossed, t_line, u_traj = self.check_line_crossing(prev_centroid, current_centroid, line_p1, line_p2)

                if crossed:
                    # Direction verification
                    dy = current_centroid[1] - prev_centroid[1]
                    dx = current_centroid[0] - prev_centroid[0]

                    dir_ok = True
                    if self.direction == "down" and dy <= 0:
                        dir_ok = False
                    elif self.direction == "up" and dy >= 0:
                        dir_ok = False
                    elif self.direction == "right" and dx <= 0:
                        dir_ok = False
                    elif self.direction == "left" and dx >= 0:
                        dir_ok = False

                    if dir_ok:
                        crossing_detected = True
                        cls_name = det.get("class_name", "vehicle")
                        if cls_name in self.counts:
                            self.counts[cls_name] += 1
                        else:
                            self.counts[cls_name] = 1

                        self.total_count += 1
                        self.counted_ids.add(track_id)
                        newly_crossed.append(det)

                        logger.info(
                            "Vehicle counted: ID #%d (%s) crossed line at (%d, %d). Total: %d",
                            track_id,
                            cls_name,
                            cx,
                            cy,
                            self.total_count,
                        )

            # Record per-track diagnostic data
            self.diagnostics_by_track[track_id] = {
                "track_id": track_id,
                "class_name": det.get("class_name", "unknown"),
                "prev_centroid": prev_centroid,
                "current_centroid": current_centroid,
                "distance_to_line": round(dist, 1),
                "side": side,
                "side_changed": side_changed,
                "crossing_detected": crossing_detected,
                "already_counted": already_counted or crossing_detected,
            }

            # Update trajectory history
            if track_id not in self.track_history:
                self.track_history[track_id] = deque(maxlen=30)
            self.track_history[track_id].append(current_centroid)

        # Cleanup stale tracks if history grows excessively (> 1000)
        if len(self.track_history) > 1000:
            stale_ids = set(self.track_history.keys()) - active_track_ids
            for sid in stale_ids:
                self.track_history.pop(sid, None)
                self.diagnostics_by_track.pop(sid, None)

        return newly_crossed

    def get_stats(self) -> dict[str, Any]:
        """Return snapshot of current vehicle category, total counts, and aggregate diagnostics."""
        tracks_with_history = len([t for t, pts in self.track_history.items() if len(pts) >= 2])
        crossing_candidates = len([
            d for d in self.diagnostics_by_track.values()
            if d.get("distance_to_line", 9999) < 250 and not d.get("already_counted", False)
        ])

        norm_line = {
            "start": list(self.raw_line_start),
            "end": list(self.raw_line_end),
        }
        abs_line = {
            "start": list(self.last_absolute_line[0]) if self.last_absolute_line else [],
            "end": list(self.last_absolute_line[1]) if self.last_absolute_line else [],
        }

        # Recent 10 diagnostics for inspecting active crossing candidates
        recent_diag = [
            self.diagnostics_by_track[tid]
            for tid in sorted(self.diagnostics_by_track.keys())[-10:]
        ]

        return {
            "total_count": self.total_count,
            "car_count": self.counts.get("car", 0),
            "motorcycle_count": self.counts.get("motorcycle", 0),
            "bus_count": self.counts.get("bus", 0),
            "truck_count": self.counts.get("truck", 0),
            "active_tracked": len(self.track_history),
            # Extended Diagnostics
            "tracks_with_history": tracks_with_history,
            "crossing_candidates": crossing_candidates,
            "successful_crossings": self.total_count,
            "counted_track_ids": sorted(list(self.counted_ids)),
            "counting_line_coordinates": {
                "normalized": norm_line,
                "absolute": abs_line,
            },
            "recent_diagnostics": recent_diag,
        }

    def reset(self) -> None:
        """Reset counting states, trajectory history, and diagnostics."""
        self.track_history.clear()
        self.counted_ids.clear()
        self.diagnostics_by_track.clear()
        self.counts = {"car": 0, "motorcycle": 0, "bus": 0, "truck": 0}
        self.total_count = 0
        logger.info("VehicleCounter state reset.")
