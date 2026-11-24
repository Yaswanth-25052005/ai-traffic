"""
Utility to generate a lightweight demonstration video for offline evaluation.
Creates a clean 640x480 video with moving vehicles crossing a roadway.
"""

from pathlib import Path
import cv2
import numpy as np


def generate_sample_video(output_path: Path | str | None = None, duration_sec: int = 5, fps: int = 25) -> Path:
    if output_path is None:
        output_path = Path(__file__).resolve().parent / "traffic_sample.mp4"
    else:
        output_path = Path(output_path)

    output_path.parent.mkdir(parents=True, exist_ok=True)

    width, height = 640, 480
    total_frames = duration_sec * fps

    # Try mp4v or avc1 fourcc
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(str(output_path), fourcc, fps, (width, height))

    road_color = (60, 64, 72)
    lane_color = (200, 200, 200)

    for i in range(total_frames):
        frame = np.ones((height, width, 3), dtype=np.uint8) * 110

        # Draw road
        cv2.rectangle(frame, (80, 0), (560, height), road_color, -1)

        # Draw dashed center lane divider
        for y in range(0, height, 40):
            cv2.line(frame, (320, y), (320, y + 20), lane_color, 3)

        # Vehicle 1: Car moving downward (left lane)
        v1_y = int((i * 6) % (height + 100)) - 60
        v1_x = 180
        if -50 <= v1_y <= height + 50:
            cv2.rectangle(frame, (v1_x, v1_y), (v1_x + 70, v1_y + 110), (180, 100, 40), -1)
            cv2.rectangle(frame, (v1_x + 10, v1_y + 20), (v1_x + 60, v1_y + 80), (220, 220, 220), -1)

        # Vehicle 2: Truck moving downward (right lane)
        v2_y = int(((i + 20) * 4) % (height + 150)) - 100
        v2_x = 380
        if -80 <= v2_y <= height + 80:
            cv2.rectangle(frame, (v2_x, v2_y), (v2_x + 90, v2_y + 160), (40, 60, 180), -1)
            cv2.rectangle(frame, (v2_x + 15, v2_y + 10), (v2_x + 75, v2_y + 50), (100, 120, 240), -1)

        out.write(frame)

    out.release()
    print(f"Sample video created at: {output_path} ({total_frames} frames, {output_path.stat().st_size} bytes)")
    return output_path


if __name__ == "__main__":
    generate_sample_video()
