import cv2

CAMERA_IP = "192.168.29.150"  # Replace with actual camera IP

STREAM_URL = f"http://{CAMERA_IP}:81/stream"

cap = cv2.VideoCapture(STREAM_URL)

if not cap.isOpened():
    print("ERROR: Cannot connect to ESP32-CAM")
    raise SystemExit(1)

print("ESP32-CAM connected successfully")

while True:
    ret, frame = cap.read()

    if not ret:
        print("Frame reception failed")
        break

    cv2.imshow("ESP32-CAM Live Feed", frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()