
import cv2
import time

CAMERA_URL = "http://192.168.29.89:81/stream"

print("Connecting to ESP32-CAM...")
print("Stream:", CAMERA_URL)

cap = cv2.VideoCapture(CAMERA_URL)

if not cap.isOpened():
    print("ERROR: Could not open camera stream.")
    print("Check camera IP, Wi-Fi and port 81.")
    raise SystemExit(1)

print("Camera stream connected!")
print("Waiting for video frames...")

frame_count = 0

try:
    while True:
        success, frame = cap.read()

        if not success:
            print("Frame read failed. Retrying...")
            time.sleep(0.5)
            continue

        frame_count += 1

        if frame_count == 1:
            height, width = frame.shape[:2]
            print(f"First frame received: {width} x {height}")

        cv2.imshow("ESP32-CAM - Live Traffic Feed", frame)

        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
    print("Camera test stopped.")
