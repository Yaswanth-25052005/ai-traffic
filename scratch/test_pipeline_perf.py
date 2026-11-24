import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai.video_pipeline import get_pipeline

pipe = get_pipeline()
print("Starting pipeline on sample_videos/traffic_sample.mp4...")
success = pipe.start(source_type="sample", video_path="sample_videos/traffic_sample.mp4")
print("Pipeline start success:", success)

time.sleep(2.0) # warm up
fps_readings = []
for _ in range(10):
    time.sleep(0.5)
    stats = pipe.get_stats()
    fps_readings.append(stats.get("fps", 0.0))
    print(f"Stats at t+{_ * 0.5 + 2.5:.1f}s: FPS={stats.get('fps')}, ActiveTracked={stats.get('active_tracked')}, TotalVehicles={stats.get('total_count')}, Violations={stats.get('total_violations')}")

print(f"Average measured FPS: {sum(fps_readings)/len(fps_readings):.2f}")
pipe.stop()
print("Pipeline stopped successfully. Final state:", pipe.state)
