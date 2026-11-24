"""
OpenCV frame annotation module for vehicle detections, tracking IDs, and counting HUD.
"""

from typing import Any
import cv2
import numpy as np

# Class specific bounding box color palette (BGR)
CLASS_COLORS = {
    "car": (246, 130, 37),         # Blue/Cyan
    "motorcycle": (37, 165, 246),  # Orange
    "bus": (147, 51, 234),         # Purple
    "truck": (234, 179, 8),        # Amber
}
DEFAULT_COLOR = (16, 185, 129)     # Green


class FrameAnnotator:
    """
    Renders visual detections, tracking trails, virtual lines, and telemetry HUD on video frames.
    """

    def __init__(self, line_color: tuple[int, int, int] = (0, 255, 255)):
        self.line_color = line_color

    def annotate(
        self,
        frame: np.ndarray,
        detections: list[dict[str, Any]],
        counting_line: tuple[tuple[int, int], tuple[int, int]] | None = None,
        stop_line: tuple[tuple[int, int], tuple[int, int]] | None = None,
        signal_state: str | None = None,
        counts: dict[str, int] | None = None,
        violations: dict[str, int] | None = None,
        fps: float = 0.0,
    ) -> np.ndarray:
        """
        Draw bounding boxes, labels, virtual counting line, stop line, and statistics overlay on frame.

        :param frame: Original BGR numpy image
        :param detections: List of detection dictionaries
        :param counting_line: ((x1, y1), (x2, y2)) pixel coordinates
        :param stop_line: ((x1, y1), (x2, y2)) pixel coordinates for red-light stop line
        :param signal_state: Active traffic light state ('RED', 'GREEN', 'YELLOW', 'UNKNOWN')
        :param counts: Categorized and total vehicle counts dict
        :param violations: Violation counts dict ('red_light', 'no_helmet', 'total')
        :param fps: Current processing frames per second
        :return: Annotated BGR frame
        """
        if frame is None or not isinstance(frame, np.ndarray):
            return frame

        out = frame.copy()
        height, width = out.shape[:2]

        # 1. Draw Virtual Counting Line
        if counting_line:
            p1, p2 = counting_line
            cv2.line(out, p1, p2, self.line_color, 2, cv2.LINE_AA)
            cv2.putText(
                out,
                "COUNTING LINE",
                (p1[0] + 10, max(20, p1[1] - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                self.line_color,
                1,
                cv2.LINE_AA,
            )

        # 1b. Draw Stop Line (Phase 6: Red-Light Violation)
        if stop_line:
            sp1, sp2 = stop_line
            norm_sig = (signal_state or "UNKNOWN").upper()
            if norm_sig == "RED":
                sl_color = (0, 0, 255)       # Red
                sl_label = "STOP LINE [RED]"
            elif norm_sig == "GREEN":
                sl_color = (16, 185, 129)    # Green
                sl_label = "STOP LINE [GREEN]"
            elif norm_sig == "YELLOW":
                sl_color = (0, 215, 255)     # Amber/Yellow
                sl_label = "STOP LINE [YELLOW]"
            else:
                sl_color = (150, 150, 150)   # Grey for Unknown/Stale
                sl_label = f"STOP LINE [{norm_sig}]"

            cv2.line(out, sp1, sp2, sl_color, 2, cv2.LINE_AA)
            cv2.putText(
                out,
                sl_label,
                (sp1[0] + 10, max(20, sp1[1] - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                sl_color,
                1,
                cv2.LINE_AA,
            )

        # 2. Draw Bounding Boxes and Labels
        for det in detections:
            bbox = det.get("bounding_box") or det.get("bbox")
            if not bbox:
                continue
            x1, y1, x2, y2 = bbox
            cls_name = det.get("class_name", "vehicle")
            conf = det.get("confidence", 0.0)
            track_id = det.get("track_id")
            centroid = det.get("centroid") or det.get("center") or ((x1 + x2) // 2, (y1 + y2) // 2)
            cx, cy = centroid

            color = CLASS_COLORS.get(cls_name, DEFAULT_COLOR)

            # Bounding box
            cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)

            # Centroid point
            cv2.circle(out, (cx, cy), 4, color, -1)

            # Label text
            id_str = f"#{track_id} " if track_id is not None else ""
            label = f"{id_str}{cls_name.upper()} {conf:.2f}"

            # Text background badge
            (t_w, t_h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            cv2.rectangle(out, (x1, max(0, y1 - 20)), (x1 + t_w + 6, y1), color, -1)
            cv2.putText(
                out,
                label,
                (x1 + 3, y1 - 5),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

            # 2b. Draw License Plate if detected/recognized (Phase 5: ANPR)
            plate_info = det.get("license_plate")
            if plate_info:
                p_bbox = plate_info.get("plate_bbox")
                if p_bbox:
                    px1, py1, px2, py2 = p_bbox
                    cv2.rectangle(out, (px1, py1), (px2, py2), (0, 255, 255), 2)

                plate_str = plate_info.get("plate", "")
                p_conf = plate_info.get("confidence", 0.0)
                p_status = str(plate_info.get("recognition_status", "recognized")).upper()

                if plate_str:
                    plate_label = f"[{plate_str}] {p_conf:.2f} ({p_status})"
                    p_bg = (16, 185, 129) if p_status == "MATCHED" else ((246, 130, 37) if p_status == "UNKNOWN" else (37, 165, 246))

                    (pt_w, pt_h), _ = cv2.getTextSize(plate_label, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)
                    py_pos = min(height - 5, y2 + pt_h + 6)
                    cv2.rectangle(out, (x1, y2), (x1 + pt_w + 6, py_pos + 4), p_bg, -1)
                    cv2.putText(
                        out,
                        plate_label,
                        (x1 + 3, py_pos),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.42,
                        (255, 255, 255),
                        1,
                        cv2.LINE_AA,
                    )

        # 3. Draw Top Telemetry HUD Overlay
        counts = counts or {}
        total = counts.get("total_count", 0)
        cars = counts.get("car_count", 0)
        bikes = counts.get("motorcycle_count", 0)
        buses = counts.get("bus_count", 0)
        trucks = counts.get("truck_count", 0)

        # Semi-transparent top bar
        hud_h = 36
        overlay = out.copy()
        cv2.rectangle(overlay, (0, 0), (width, hud_h), (15, 23, 42), -1)
        cv2.addWeighted(overlay, 0.75, out, 0.25, 0, out)

        hud_text = f"VEHICLES: {total} (C:{cars} M:{bikes} B:{buses} T:{trucks})"
        if violations:
            rl_v = violations.get("red_light", 0)
            nh_v = violations.get("no_helmet", 0)
            hud_text += f" | VIOLATIONS: [RL:{rl_v} NH:{nh_v}]"
        if signal_state:
            hud_text += f" | SIG: {signal_state}"
        hud_text += f" | FPS: {fps:.1f}"

        cv2.putText(
            out,
            hud_text,
            (12, 23),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.46,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

        return out
