# AI-Based Smart Traffic Violation Detection System

A modular, local AI-powered traffic monitoring, vehicle tracking, and automatic number plate recognition (ANPR) platform designed for smart city infrastructure and final-year B.Tech CSE project implementation.

---

## 1. Project Overview

The **AI-Based Smart Traffic Violation Detection System** is an intelligent automated monitoring system that processes video streams from road junctions and highways to identify vehicles, extract license plate registrations, match them against a local demonstration database, capture timestamped visual evidence, and interact with external road safety hardware (ESP32 controllers) via standard IoT protocols (MQTT).

The system runs entirely locally on edge hardware (local AI server / laptop) without dependencies on paid third-party APIs or cloud subscriptions, ensuring high privacy, low latency, and deterministic offline functionality.

---

## 2. Project Objectives

- **Vehicle Detection & Tracking:** Real-time object detection and trajectory tracking using YOLO and OpenCV *(Completed in Phase 4)*.
- **Directional Counting:** Configurable virtual counting line with duplicate suppression and per-class breakdown *(Completed in Phase 4)*.
- **Number Plate Recognition (ANPR):** Automatic License Plate localization using a dedicated YOLO model, preprocessing, EasyOCR extraction, Indian registration format validation, and SQLite demonstration lookup *(Completed in Phase 5)*.
- **Violation Engine:** Automated detection of traffic rule violations (red light running and motorcycle helmet compliance) with 2D stop line crossing math, signal freshness verification, YOLOv8n helmet inference, and manual review workflow *(Completed in Phase 6)*.
- **Evidence Management:** Automated capture, hashing, visual annotation, and storage of violation proof frames and license plate crops *(Completed in Phases 2, 3, 5, & 6)*.
- **Database Storage:** Local SQLite persistence for vehicle registry lookup, violation records with tracking IDs, sensor events, and license plate recognition history *(Completed in Phases 2, 5, & 6)*.
- **Admin Dashboard:** Centralized modern web dashboard with live analytics, vehicle CRUD, violation reviews, evidence vault, sensor telemetry, and system diagnostics *(Completed in Phase 3, Enhanced in Phase 6)*.
- **Live Junction Monitoring:** Real-time AI stream viewing, start/stop controls, source switching, sensor telemetry, ANPR recognitions, and live violation alerts *(Completed in Phase 4, Enhanced in Phases 5 & 6)*.
- **IoT & Hardware Integration:** Bi-directional MQTT communication with ESP32 controllers and ESP32-CAM devices for physical actuation, dual IR speed estimation, and sensor ingestion *(Completed in Phase 7)*.

---

## 3. Technology Stack

| Domain | Technology / Library | Purpose |
| :--- | :--- | :--- |
| **Language** | Python 3.12+ | Core programming language |
| **Database** | SQLite3 (`sqlite3` standard library) | Relational database with foreign key enforcement and indexed queries |
| **Backend Framework** | Flask (Python) | Central REST API, routing, application factory |
| **Architecture** | Blueprint & Service/Repository Layer | Separation of database access, domain validation, and HTTP routing |
| **Frontend** | HTML5, CSS3, JavaScript, Jinja2 Templates | Responsive administrative dashboard with dark navy sidebar & light content |
| **Charts & Visualizations** | Local Canvas Charting Engine (`chart-local.js`) | 100% offline bar and doughnut charts with zero CDN dependencies |
| **Vehicle AI & Tracking** | Ultralytics YOLO11n, PyTorch (CPU), OpenCV, ByteTrack | Local vehicle detection, persistent tracking, directional counting *(Phase 4)* |
| **Plate Detection (ANPR)** | YOLOv8n License Plate Detector (`license_plate_detector.pt`, 5.95 MB, MIT) | Dedicated bounding-box localization of license plates |
| **Character Recognition (OCR)** | EasyOCR (CPU inference mode) | Offline character extraction with variant consensus |
| **Plate Preprocessing** | OpenCV (`cv2`) | Aspect-ratio resizing, CLAHE contrast enhancement, bilateral denoising, adaptive thresholding |
| **Helmet Detection (Phase 6)** | YOLOv8n Helmet Detector (`models/helmet_detector.pt`, 5.96 MB) | Local safety helmet vs without-helmet rider classification |
| **Violation Engine (Phase 6)** | RedLightDetector, HelmetDetector, ViolationManager | 2D stop line geometry, signal freshness sync, evidence capture |
| **Video Streaming** | Flask multipart MJPEG stream | Browser-compatible real-time video feed with zero external media servers |
| **IoT & Messaging (Phase 7)** | MQTT, Eclipse Mosquitto, Paho MQTT 2.2.0 | Asynchronous bi-directional messaging with ESP32 edge devices *(Phase 7)* |
| **Embedded Edge (Phase 7)** | ESP32, ESP32-CAM, Python ESP32 Simulator | Dual IR speed calculation, traffic light, LEDs, LCD, and servo barrier *(Phase 7)* |
| **Testing** | pytest | Automated unit and integration testing suite (165 passing tests across Phases 1-9) |
| **System Integration (Phase 8)** | HardwareAutomationController, Integrated Health Bar | Coordinated AI-to-IoT event bridge, rate-limiting cooldowns, strict barrier safety policy |
| **Performance & Reliability (Phase 9)** | Downscaling (1280 max dim), ANPR Throttling, UTC Sync, Condition-Waited MJPEG | +119% FPS speedup, 54% latency cut, CPU spin elimination, format filtering |

---

## 4. System Architecture

```text
Camera / Sample Video / Webcam
             |
             v
   AI VideoPipeline (Background Worker Thread)
   [OpenCV VideoSource Capture Loop]
             |
             v
   VehicleDetector (Ultralytics YOLO11n)
   - Filter classes: Car (2), Motorcycle (3), Bus (5), Truck (7)
   - ByteTrack multi-object tracking (persistent track_id)
             |
             +-----------------------+
             |                       |
             v                       v
      VehicleCounter           ANPRPipeline (Phase 5)
      - Virtual line 2D       - Filter: run every N frames (interval=5)
        intersection math     - Max attempts per track (max=5)
      - Duplicate suppression  - Plate Detection (license_plate_detector.pt)
      - Directional counters   - Preprocessor: CLAHE, Bilateral, Threshold
                               - EasyOCR character extraction
                               - PlateValidator (Indian format & confusion resolution)
                               - SQLite Demo Vehicle Registry Lookup
                               - Evidence Crop Saver (evidence/plates/*.jpg)
                               - Persistence in plate_recognitions table
             |                       |
             +-----------+-----------+
                         |
                         v
                  FrameAnnotator
                  - Vehicle bounding boxes & class badges
                  - License plate bounding boxes & text badges
                  - Virtual counting line & trajectory reticles
                  - Telemetry HUD (FPS & vehicle statistics)
                         |
                         v
                  JPEG Encoding & MJPEG Generator
                         |
                         +---> /api/ai/video_feed (Live Multipart HTTP Stream)
                         +---> /api/ai/stats & /api/ai/status (JSON Telemetry)
                         +---> /api/anpr/status & /api/anpr/recognitions (ANPR APIs)
                         |
                         v
                Flask Backend Services & SQLite DB
                         |
                         v
                Admin Web Dashboard (Jinja2 / JS / CSS)
                - Live Monitoring (/monitoring)
                  * Live Camera Stream & Standby View
                  * Latest Recognized Plate & Thumbnail
                  * ANPR Telemetry HUD & Status Badges
                  * Recent License Plate Recognitions Table
                  * IoT Sensor Telemetry & Traffic Light States
                - Dashboard Overview (/ or /dashboard)
                - Vehicle Registry (/vehicles)
                - Violation Review (/violations)
                - Evidence Vault (/evidence)
                - Sensor Telemetry (/sensors)
                - System Diagnostics (/system)
```

---

## 5. Folder Structure

```text
Smart-Traffic-Detection/
|
|-- ai/                           # AI models, YOLO pipelines, tracking, counting, ANPR, violations
|   |-- __init__.py               # Exports VehicleDetector, VehicleCounter, ANPRPipeline, ViolationManager, etc.
|   |-- vehicle_detector.py       # Ultralytics YOLO inference & vehicle class filtering
|   |-- vehicle_counter.py        # 2D segment intersection virtual line counting
|   |-- annotator.py              # Visual bounding boxes, plate tags, stop lines, HUD rendering
|   |-- video_source.py           # Robust video capture wrapper (video files & webcams)
|   |-- video_pipeline.py         # Thread-safe background pipeline and MJPEG generator
|   |-- license_plate_detector.py # Dedicated YOLO license plate localization model
|   |-- plate_preprocessor.py     # Aspect resizing, CLAHE, bilateral filter, adaptive threshold
|   |-- plate_ocr.py              # EasyOCR CPU reader singleton & variant consensus
|   |-- plate_validator.py        # Indian registration format regex & OCR confusion correction
|   |-- anpr_pipeline.py          # End-to-end ANPR coordinator with tracking association
|   |-- red_light_detector.py     # Stop line 2D intersection, signal freshness sync, direction filtering
|   |-- helmet_detector.py        # YOLOv8n rider safety-helmet detection with conservative safety policy
|   |-- violation_evidence.py     # Annotated evidence frame generator & safe disk persistence
|   |-- violation_manager.py      # Violation detection coordinator, plate linking, and DB persistence
|
|-- iot/                          # Phase 7 & 8: IoT, MQTT service, actuators, speed estimation, simulator, automation
|   |-- __init__.py               # Package exports (MQTTService, SpeedEstimator, HardwareAutomationController, etc.)
|   |-- mqtt_service.py           # Thread-safe Paho MQTT 2.x singleton client & topic router
|   |-- speed_estimator.py        # Dual IR beam transit speed calculation & timeout logic
|   |-- command_controller.py     # Hardware command validation, UUID generation, and MQTT publishing
|   |-- automation_controller.py  # Phase 8: AI-to-IoT hardware automation, cooldown, deduplication & safety policy
|   |-- esp32_simulator.py        # Standalone Python ESP32 simulator with dual IR transit & LWT
|   |-- simulator_manager.py      # Subprocess lifecycle controller for ESP32 simulator
|
|-- backend/                      # Backend application code
|   |-- __init__.py
|   |-- routes/                   # Flask REST API & Web Blueprints
|   |   |-- __init__.py           # Parent API blueprint (/api) & error handling
|   |   |-- ai_routes.py          # AI control endpoints (/api/ai/*)
|   |   |-- anpr_routes.py        # ANPR endpoints (/api/anpr/*)
|   |   |-- iot_routes.py         # Phase 7 IoT & MQTT endpoints (/api/iot/*)
|   |   |-- vehicle_routes.py     # Vehicle endpoints (/api/vehicles)
|   |   |-- violation_routes.py   # Violation endpoints (/api/violations)
|   |   |-- sensor_routes.py      # Sensor telemetry endpoints (/api/sensors)
|   |   |-- evidence_routes.py    # Evidence metadata endpoints (/api/evidence)
|   |   |-- dashboard_routes.py   # Web UI routes (/, /vehicles, /monitoring, etc.)
|   |-- services/                 # Domain business logic & database queries
|       |-- __init__.py
|       |-- exceptions.py         # Domain exceptions (ValidationError, 404, 409)
|       |-- anpr_service.py       # Plate persistence, vehicle lookups, crop evidence
|       |-- iot_service.py        # Phase 7 hardware commands, device heartbeats, and IoT sensor logs
|       |-- vehicle_service.py    # Vehicle business logic & validation
|       |-- violation_service.py  # Violation tracking, review status, and stats aggregation
|       |-- sensor_service.py     # Sensor telemetry logic & serialization
|       |-- evidence_service.py   # Evidence metadata registration logic
|       |-- dashboard_service.py  # High-level metrics aggregation
|
|-- frontend/                     # Dashboard templates and static assets
|   |-- templates/                # Jinja2 HTML templates
|   |   |-- base.html             # Persistent navy sidebar, topbar, live clock & status pill
|   |   |-- dashboard.html        # Summary metric cards, canvas charts, recent tables
|   |   |-- monitoring.html       # AI stream controls, MJPEG feed, ANPR widgets, violations HUD
|   |   |-- vehicles.html         # Vehicle registry table, search, and add/edit modal
|   |   |-- violations.html       # Infractions table, type/status filters, review workflow
|   |   |-- evidence.html         # Evidence vault table and safe preview modal
|   |   |-- sensors.html          # IoT telemetry event log and type filtering
|   |   |-- system.html           # Diagnostics, server health, and API latency check
|   |-- static/                   # Static UI assets
|       |-- css/
|       |   |-- style.css         # Modern, responsive theme matching Bootstrap principles
|       |-- js/
|       |   |-- app-common.js     # Safe HTML escaping, clock, status badge, toasts, modals
|       |   |-- chart-local.js    # Local lightweight canvas charting engine
|       |   |-- dashboard.js      # Dashboard metrics & chart population
|       |   |-- monitoring.js     # AI pipeline, ANPR & violation live controller
|       |   |-- vehicles.js       # Vehicle search, CRUD, and modal handlers
|       |   |-- violations.js     # Violation filtering and review verification
|       |   |-- evidence.js       # Evidence metadata inspection & preview
|       |   |-- sensors.js        # Telemetry stream controller
|       |   |-- system.js         # Edge node diagnostics controller
|
|-- database/                     # SQLite database storage & management
|   |-- __init__.py
|   |-- db.py                     # SQLite connection manager, transactions, health check & migrations
|   |-- schema.sql                # Relational DDL tables (includes tracking_id in violations)
|   |-- seed.py                   # Demonstration vehicle seeding script
|   |-- traffic_system.db         # Local SQLite database file
|
|-- evidence/                     # Captured evidence records
|   |-- plates/                   # Cropped license plate images
|   |-- violations/               # Snapshot images of recorded violations
|
|-- models/                       # YOLO model weights (.pt files)
|   |-- yolo11n.pt                # Compact YOLO11 nano model weights (5.4 MB)
|   |-- license_plate_detector.pt # Dedicated YOLOv8n license plate detector (5.95 MB)
|   |-- helmet_detector.pt        # Dedicated YOLOv8n safety helmet detector (5.96 MB)
|
|-- tests/                        # Automated test suite (155 passing tests across Phases 1-8)
|   |-- __init__.py
|   |-- conftest.py               # Isolated SQLite fixtures for tests
|   |-- test_system_integration_phase8.py # Phase 8: End-to-end coordinated system integration tests (21 tests)
|   |-- test_iot_mqtt_phase7.py   # Phase 7: IoT, MQTT, dual IR speed estimation, command tests (24 tests)
|   |-- test_violations_phase6.py # Phase 6: Red-light, helmet, evidence, & API tests (22 tests)
|   |-- test_anpr.py              # Phase 5: ANPR detector, OCR, validator, service & API tests (21 tests)
|   |-- test_ai_detection.py      # Phase 4: AI detector, counter, pipeline, & API tests (24 tests)
|   |-- test_dashboard.py         # Phase 3: Dashboard web views, stats API, and safe evidence tests (9 tests)
|   |-- test_database.py          # Phase 2: Schema, foreign keys, uniqueness, and rollback tests (10 tests)
|   |-- test_api_vehicles.py      # Phase 2: Vehicle REST API tests (7 tests)
|   |-- test_api_violations.py    # Phase 2: Violation REST API tests (5 tests)
|   |-- test_api_sensors_evidence.py # Phase 2: Sensor & Evidence REST API tests (5 tests)
|   |-- test_seed.py              # Phase 2: Seed script idempotency tests (1 test)
|   |-- test_app.py               # Phase 1: Initialization & health check tests (6 tests)
|
|-- config/                       # Centralized environment configuration
|   |-- config.py                 # Multi-environment configuration classes
|
|-- logs/                         # Application runtime logs
|   |-- traffic_system.log
|
|-- app.py                        # Flask application entry point & factory
|-- requirements.txt              # Project dependencies (includes easyocr)
|-- README.md                     # Project documentation
```

---

## 6. ANPR REST API Endpoints

The ANPR engine exposes REST endpoints under `/api/anpr/*`:

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/anpr/status` | `GET` | Retrieve ANPR engine runtime status, model availability, thresholds, and performance metrics |
| `/api/anpr/recognitions` | `GET` | Retrieve paginated list of recent license plate recognition events joined with registered vehicle metadata |
| `/api/anpr/recognitions/<id>` | `GET` | Retrieve detailed metadata for a specific plate recognition record (returns 404 if not found) |
| `/api/anpr/lookup/<plate>` | `GET` | Query demonstration vehicle database for registration details (returns `matched: true/false` and vehicle object) |

---

## 7. IoT & MQTT Communication (Phase 7)

Phase 7 implements local bi-directional IoT communication bridging physical or simulated roadside microcontrollers (ESP32) with the Flask backend, SQLite database, and AI monitoring dashboard.

### 7.1 Architecture & Role Topology

```text
+-----------------------------------------------------------------------------------+
|                            LOCAL LAPTOP / AI SERVER                               |
|                                                                                   |
|   +-----------------------+     +-------------------+     +-------------------+   |
|   | Flask Server & Web UI |<--->|  SQLite Database  |<--->| AI Video Pipeline |   |
|   |   (/monitoring, APIs) |     |  (sensor_events,  |     | (RedLightDetector |   |
|   +-----------^-----------+     |hardware_commands, |     |  ViolationManager)|   |
|               |                 |   mqtt_devices)   |     +-------------------+   |
|               v                 +---------^---------+                             |
|   +-----------------------+               |                                       |
|   |   MQTTService (IoT)   |---------------+                                       |
|   |  - Paho MQTT 2.2.0    |                                                       |
|   |  - Non-blocking loop  |                                                       |
|   |  - Command Controller |                                                       |
|   |  - Speed Estimator    |                                                       |
|   +-----------^-----------+                                                       |
|               | (TCP 1883)                                                        |
|               v                                                                   |
|   +-----------------------+                                                       |
|   | Eclipse Mosquitto     |                                                       |
|   | Local Broker (1883)   |                                                       |
+-------^---------------+-----------------------------------------------------------+
        |               | (Local Wi-Fi / Localhost)
        v               v
+----------------+  +---------------------------------------------------------------+
| Physical ESP32 |  | Python ESP32 Simulator (iot/esp32_simulator.py)               |
| - IR1 (Entry)  |  | - Background process or standalone CLI                        |
| - IR2 (Exit)   |  | - Simulated dual-beam vehicle transits with realistic delay   |
| - Relays / LED |  | - LWT online/offline status, telemetry, & command ACKs        |
| - I2C LCD      |  +---------------------------------------------------------------+
| - Servo Barrier|
+----------------+
```

### 7.2 Non-Blocking Thread-Safe MQTT Client
- **Paho MQTT 2.x:** Utilizes `paho-mqtt>=2.0.0` with `CallbackAPIVersion.VERSION2`.
- **Fault-Tolerant Connection:** Uses `connect_async()` and `loop_start()`. If Mosquitto is offline, Flask boots normally without latency or crashes, reporting `broker_unavailable` / `disconnected` in `/health` and `/api/iot/status`.
- **Automatic Reloader Protection:** In Flask development mode, MQTT threads initialize only within the main Werkzeug reloader child process (`WERKZEUG_RUN_MAIN == "true"`), preventing duplicate network connections.

### 7.3 Dual IR Beam Vehicle Speed Estimation
Speed is calculated from the transit time elapsed between two physical or simulated optical IR beam sensors positioned across the road:

$$v = \frac{d}{\Delta t} \times 3.6 \quad (\text{km/h})$$

- **Distance ($d$):** Configurable road separation (`MQTT_IR_SEPARATION_METERS = 5.0`).
- **Transit Duration ($\Delta t$):** High-precision monotonic delta ($t_{\text{IR2}} - t_{\text{IR1}}$).
- **Physical Bounds Validation:** Transits with $\Delta t \le 0$ or exceeding timeout window (default: $10.0\text{ s}$) are flagged `invalid_timing` or `timed_out` without spurious calculation.
- **Orphan & Repeat Handling:** IR2 exit events without a matching IR1 entry are flagged `orphan_exit`. Repeated rapid triggers are safely debounced.
- **Persistence:** Calculated speeds are persisted into `sensor_events` with `sensor_type = 'speed_sensor'` and displayed on the monitoring HUD.

### 7.4 Complete MQTT Topic Hierarchy & Schemas

#### A. Edge to Laptop (Sensors, Heartbeats, Acknowledgements)
| Topic | Description | Example JSON Payload |
| :--- | :--- | :--- |
| `traffic/esp32/status` | Last Will & Testament (LWT) & device lifecycle | `{"device_id": "ESP32_01", "status": "ONLINE"}` |
| `traffic/esp32/sensor/ir1` | Entry IR sensor beam trigger | `{"device_id": "ESP32_01", "sensor": "ir1", "value": "ACTIVE", "timestamp": "2026-11-24T10:00:00Z"}` |
| `traffic/esp32/sensor/ir2` | Exit IR sensor beam trigger | `{"device_id": "ESP32_01", "sensor": "ir2", "value": "ACTIVE", "timestamp": "2026-11-24T10:00:00.360Z"}` |
| `traffic/esp32/sensor/traffic_light` | Junction traffic signal state report | `{"device_id": "ESP32_01", "value": "RED", "timestamp": "2026-11-24T10:00:00Z"}` |
| `traffic/esp32/telemetry` | Periodic device telemetry & diagnostic heartbeat | `{"device_id": "ESP32_01", "rssi": -65, "ip": "192.168.1.105", "uptime": 3600, "firmware": "1.0.0"}` |
| `traffic/esp32/ack` | Actuator command acknowledgement | `{"command_id": "cmd-uuid", "device_id": "ESP32_01", "status": "ACK", "message": "Barrier opened"}` |

#### B. Laptop to Edge (Actuator Control)
| Topic | Description | Example JSON Payload |
| :--- | :--- | :--- |
| `traffic/esp32/control/traffic_light` | Set junction signal color | `{"command_id": "cmd-uuid", "target_device": "ESP32_01", "action": "RED", "timestamp": "..."}` |
| `traffic/esp32/control/led` | Drive status indicator LEDs | `{"command_id": "cmd-uuid", "target_device": "ESP32_01", "color": "RED", "state": "ON"}` |
| `traffic/esp32/control/lcd` | Update roadside 16x2 / 20x4 I2C LCD | `{"command_id": "cmd-uuid", "target_device": "ESP32_01", "message": "SPEED: 52 KM/H"}` |
| `traffic/esp32/control/barrier` | Actuate servo toll / safety barrier | `{"command_id": "cmd-uuid", "target_device": "ESP32_01", "action": "OPEN"}` |

### 7.5 Hardware Command Controller & Audit Logging
- **Input Validation:** Actuator actions are validated against strict whitelists before MQTT dispatch. LCD messages are sanitized (printable ASCII only) and truncated to $\le 80$ characters.
- **UUID Audit Trail:** Every issued command is assigned an RFC 4122 UUID and recorded in the SQLite `hardware_commands` table with initial status `sent`.
- **Acknowledgement Tracking:** When the edge device publishes to `traffic/esp32/ack`, the command status updates to `acknowledged` or `failed` with edge execution timestamps.

### 7.6 Python ESP32 Simulator (`iot/esp32_simulator.py`)
Provides full hardware-free testing without physical microcontrollers:
```powershell
# Run standalone simulator CLI (publishes telemetry and simulates transits)
.\.venv\Scripts\python.exe iot/esp32_simulator.py --host 127.0.0.1 --port 1883 --device-id ESP32_SIMULATOR_01 --interval 5.0 --speed 45.0
```
- Publishes LWT `ONLINE` / `OFFLINE` on `traffic/esp32/status`.
- Automatically emits paired IR1 $\to$ IR2 pulses separated by $d / v$ seconds.
- Subscribes to `traffic/esp32/control/*`, logs received actuation commands, and emits corresponding `ACK` payloads.
- Supports lifecycle control directly via Flask REST APIs (`POST /api/iot/simulator/start` and `POST /api/iot/simulator/stop`) or the monitoring UI.

### 7.7 Mosquitto Broker Setup on Windows
1. **Installation:**
   ```powershell
   winget install EclipseFoundation.Mosquitto
   ```
2. **Configuration (`mosquitto.conf`):**
   ```conf
   listener 1883
   allow_anonymous true
   ```
3. **Start Service:**
   ```powershell
   net start mosquitto
   # Or run interactively in foreground:
   mosquitto -c "C:\Program Files\mosquitto\mosquitto.conf" -v
   ```

### 7.8 Future Physical ESP32 Hardware Transition
When transitioning from the simulator to physical microcontrollers:
1. **Network:** Connect ESP32 to the same local Wi-Fi router / mobile hotspot as the laptop.
2. **Firmware Libraries:** Use Arduino framework with `WiFi.h` and `PubSubClient.h`.
3. **Target IP:** Set broker IP in ESP32 code to the laptop's LAN IPv4 address (e.g. `192.168.1.100:1883`).
4. **Suggested Pinout:**
   - IR Beam 1 (Entry): GPIO 34 (Digital input with pullup)
   - IR Beam 2 (Exit): GPIO 35 (Digital input with pullup)
   - Traffic Red / Green / Yellow LEDs: GPIO 25, 26, 27
   - Roadside LCD: I2C SDA (GPIO 21), SCL (GPIO 22) address `0x27`
   - Servo Barrier: GPIO 18 (PWM 50 Hz, 0° = CLOSED, 90° = OPEN)

### 7.9 Local Security Boundary & Data Segregation
- **LAN Boundary:** MQTT runs exclusively on the local network (`127.0.0.1` or LAN subnet). No external cloud brokers or paid APIs are used.
- **Data Segregation:** Sensor events explicitly tag their origin (`source: "simulation"` vs `source: "mqtt_esp32"`), ensuring audit trails never confound simulated telemetry with physical hardware inputs.

### 7.10 IoT REST API Endpoints
| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/iot/status` | `GET` | Live MQTT connection state, broker details, registered devices, speed stats, and simulator process health |
| `/api/iot/events` | `GET` | History of incoming edge sensor telemetry events (`limit`, `sensor_type` filter) |
| `/api/iot/commands` | `GET` | History of issued hardware actuator commands and acknowledgement statuses |
| `/api/iot/traffic-light` | `POST` | Dispatch junction signal color command via MQTT (`{"state": "RED"|"GREEN"|"YELLOW"}`) |
| `/api/iot/command` | `POST` | General actuator command (`led`, `lcd`, `barrier`) with validation and audit persistence |
| `/api/iot/simulator/start` | `POST` | Launch background ESP32 simulator subprocess |
| `/api/iot/simulator/stop` | `POST` | Terminate background ESP32 simulator subprocess |

---

## 8. Traffic Violation REST API Endpoints (Phase 6)

The violation management and review engine is exposed via `/api/violations/*`:

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/violations` | `GET` | Retrieve paginated list of violations with filters (`violation_type`, `review_status`, `plate_number`, `limit`, `offset`) |
| `/api/violations/<id>` | `GET` | Retrieve detailed metadata for a single violation (includes tracking ID, evidence path, notes) |
| `/api/violations` | `POST` | Record a new violation with validation (`violation_type`, `confidence`, `tracking_id`, `plate_number`, `evidence_path`) |
| `/api/violations/<id>/status` | `PATCH` / `PUT` | Update review decision (`pending`, `approved`, `rejected`) and reviewer notes |
| `/api/violations/stats` | `GET` | Summary violation counts aggregated by infraction type and review status |
| `/api/violations/status` | `GET` | Diagnostic status of violation engines, active stop line configuration, and signal sync settings |

---

## 9. AI Video Pipeline Endpoints

The AI video pipeline is exposed via `/api/ai/*`:

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/ai/status` | `GET` | Retrieve pipeline state (`running`, `stopped`, `error`), source name, vehicle counts, ANPR, and violation engine status |
| `/api/ai/stats` | `GET` | Real-time vehicle counts (`total_count`, `car_count`, `motorcycle_count`, `bus_count`, `truck_count`), active tracks, FPS, and violation counts |
| `/api/ai/start` | `POST` | Start detection thread (`source_type`: `'sample'` or `'webcam'`, optional `video_path`, `webcam_index`, `conf_threshold`) |
| `/api/ai/stop` | `POST` | Stop pipeline thread and release video hardware / file resources |
| `/api/ai/video_feed` | `GET` | Multipart MJPEG video stream with bounding boxes, license plates, virtual lines, and HUD overlay |

---

## 10. Installation, Execution & Testing

### 10.1 Virtual Environment & Dependencies

```powershell
# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Install / verify requirements
pip install -r requirements.txt
```

### 10.2 Run Automated Tests

Execute the full suite of **155 automated unit and integration tests**:

```powershell
pytest -v
```

All 155 tests pass with 100% success rate across all project modules:
- Phase 1 Architecture: 6 tests
- Phase 2 Database & Backend: 28 tests
- Phase 3 Dashboard & Views: 9 tests
- Phase 4 AI Detection & Tracking: 24 tests
- Phase 5 ANPR & OCR: 21 tests
- Phase 6 Traffic Violations & Evidence: 22 tests
- Phase 7 IoT & MQTT Communication: 24 tests
- Phase 8 Complete System Integration: 21 tests

### 10.3 Start Mosquitto Broker (Optional for IoT)

```powershell
# In a dedicated terminal or as a Windows service:
net start mosquitto
# Or foreground interactive mode:
mosquitto -v
```

### 10.4 Start Flask Application

```powershell
python app.py
```

Access the dashboard at **`http://127.0.0.1:5000`** and the live monitoring interface at **`http://127.0.0.1:5000/monitoring`**.

### 10.5 Run ESP32 Hardware Simulator (Optional)

```powershell
# In a separate terminal:
python iot/esp32_simulator.py --interval 5.0 --speed 40.0
# Or toggle it directly via the Monitoring UI controls or POST /api/iot/simulator/start
```

---

## 11. Performance, Safety Policies & Audit Corrections

### 11.1 Hardware Automation & Strict Safety Policies (Phase 8)
- **AI-to-Hardware Coordinated Bridge:** Incoming vehicle detections and confirmed violation candidates trigger automated alerts via `HardwareAutomationController`.
- **Roadside LED & LCD Alerts:** On confirmed violation (e.g., verified red light crossing with active signal), an automated red LED alert and roadside LCD warning (`"RED LIGHT VIOL!"`) are dispatched to edge devices.
- **Rate-Limiting Cooldowns & Deduplication:** Automated edge commands enforce a configurable cooldown (`HARDWARE_AUTOMATION_COOLDOWN_SEC = 5.0`) to avoid flooding microcontrollers or LCDs.
- **CRITICAL SAFETY ISOLATION (Toll / Safety Barrier):** Under no circumstances is the servo boom barrier opened or closed automatically based on unverified or raw AI predictions (`ALLOW_AUTO_BARRIER = False`). Physical barrier actuation is strictly reserved for manual operator action through verified administrative endpoints (`POST /api/iot/command`). Any automated barrier request raises a `ValidationError`.

### 11.2 Signal Timing & Telemetry Synchronization
To ensure 100% legal correctness and prevent false infractions:
- **Historical Point-in-Time Query:** Signal state is evaluated against the vehicle's crossing timestamp using:
  ```sql
  SELECT event_value, received_at, source
  FROM sensor_events
  WHERE sensor_type = 'traffic_light' AND received_at <= ?
  ORDER BY received_at DESC, id DESC LIMIT 1;
  ```
- **Future Event Rejection:** Sensor events recorded after the vehicle crossed the stop line are strictly rejected.
- **Freshness Timeout:** Any telemetry older than `freshness_timeout_sec` (default: 60s) returns `STALE` and is discarded.
- **Offline Video Guard:** Offline prerecorded video files without synchronized telemetry stream are marked `unaligned_video` and return `UNKNOWN`, preventing false positives from mismatched simulation data.

### 11.3 Evidence Integrity & Foreign Key Relationship
- **Canonical Timestamping:** A single canonical UTC timestamp is established at frame acquisition and shared consistently across the violation DB record, evidence table, image overlay, and filename slug.
- **Relational Integrity Flow:**
  1. Insert candidate violation record first with `evidence_path = NULL` to obtain auto-generated `violation_id`.
  2. Write annotated evidence snapshot to disk using canonical timestamp and `violation_id`.
  3. Insert evidence metadata into the `evidence` table with valid `violation_id` foreign key.
  4. Update `violations.evidence_path` via `update_violation_evidence_path()`.
  5. **Rollback & Cleanup:** If DB persistence fails, any newly created evidence file is immediately unlinked (`unlink(missing_ok=True)`) to prevent orphaned disk files; the candidate violation is retained without evidence.

### 11.4 Helmet Detection Model (Experimental Status)
- **Model Details:** YOLOv8n Head / Helmet Detector (`models/helmet_detector.pt`, 5.96 MB, Apache 2.0 License).
- **Experimental Classification:** Trained primarily on industrial safety helmets. Labeled as **Phase 6 (Experimental)** in the UI and documentation pending real-world motorcycle CCTV validation.
- **Fail-Safe Policy:** Detections always initialize in `pending` review status. Ambiguous or low-confidence detections are flagged `uncertain` to ensure zero automated wrongful fines.

### 11.5 Performance & Optimization (Phase 9 Hardened)
1. **Lightweight Nano Models:**
   - Vehicle Detection: Ultralytics YOLO11n (5.35 MB)
   - License Plate Detection: YOLOv8n (5.95 MB)
   - Safety Helmet Detection: YOLOv8n (5.96 MB)
2. **Selective Inference Intervals & Throttling:**
   - High-resolution frame downscaling: `AI_MAX_PROCESSING_DIMENSION = 1280` preserving native aspect ratio.
   - Candidate OCR throttling: `ANPR_MAX_OCR_PER_FRAME = 1`, prioritized by vehicle bounding-box area descending.
   - Dimension gating: `ANPR_MIN_VEHICLE_BBOX_WIDTH = 80`, `ANPR_MIN_VEHICLE_BBOX_HEIGHT = 50`, `ANPR_MIN_PLATE_BBOX_AREA = 800`.
   - Valid plate early exit: vehicles with validated Indian plate formats permanently bypass subsequent OCR.
   - Per-track duplicate suppression window: **10.0 seconds** (`VIOLATION_DUPLICATE_SUPPRESSION_SEC = 10.0`).
3. **Local Offline Weights:**
   - All weights (YOLO, EasyOCR CRAFT and English recognition models) are saved locally under `models/`, ensuring zero external network dependency during runtime.
4. **Observed Performance Benchmarks:**
   - Pre-optimization baseline (raw 4K portrait 2160x3840): **2.15 FPS** (465.2 ms/frame latency).
   - Post-optimization throughput (1280 max dimension): **4.71 FPS average / 6.52 FPS median** (212.1 ms/frame latency, **+119% FPS throughput speedup** and **54% latency cut**).
   - MJPEG multipart streaming rate-limited to 25 FPS with condition variable wait, eliminating busy-loop CPU pegging.

---

## 12. Development Roadmap

- **Phase 1 (Completed):** Base architecture, application factory, centralized logging, `/` and `/health` endpoints.
- **Phase 2 (Completed):** Relational SQLite schema, foreign key enforcement, database health monitoring, backend service layer, and REST API endpoints.
- **Phase 3 (Completed):** Admin web dashboard, responsive UI, local canvas charting, vehicle CRUD, violation review workflow, evidence preview, and system diagnostics.
- **Phase 4 (Completed):** Local AI vehicle detection and tracking engine using Ultralytics YOLO, ByteTrack multi-object tracking, virtual line counting, background video pipeline, live MJPEG stream, and `/monitoring` UI controls.
- **Phase 5 (Completed):** Automatic Number Plate Recognition (ANPR), dedicated plate detector model, CLAHE/bilateral preprocessing, EasyOCR integration, Indian registration validation, SQLite demonstration vehicle lookup, evidence crop archiving, REST APIs, and monitoring UI integration.
- **Phase 6 (Completed):** Traffic Violation Detection Engine: 2D stop line red-light violation detection, signal state freshness synchronization, local YOLOv8n motorcycle helmet compliance detection, annotated violation evidence generator, database migration (`tracking_id`), REST APIs, and monitoring/violations UI integration.
- **Phase 7 (Completed):** IoT & Hardware Integration: Bi-directional MQTT communication with ESP32 microcontrollers, dual IR beam speed estimation ($v = d / \Delta t \times 3.6$), Python ESP32 hardware simulator, actuator command controller (traffic light, LEDs, LCD, servo barrier), non-blocking Paho MQTT client, and `/monitoring` live IoT telemetry controls.
- **Phase 8 (Completed):** Complete System Integration: Coordinated AI-to-IoT hardware automation bridge, rate-limiting cooldowns, strict barrier safety policy, integrated subsystem health bar on `/monitoring` and `/health`, graceful server shutdown, end-to-end integration test suite (21 tests, 155/155 total passing).
- **Phase 9 (Completed):** Complete System Testing, Performance Optimization & Reliability: Video pipeline profiling, aspect-preserving 1280 downscaling, ANPR candidate area prioritization, format validation filtering (suppression of invalid 4-digit fragments like `"2835"`), UTC timezone timestamp normalization, rate-limited MJPEG condition-waiting, frontend signal telemetry sync, 10-test reliability suite, and full regression pass (165/165 passing).
- **Phase 10 (Upcoming):** Physical Hardware Integration: ESP32 NodeMCU, ESP32-CAM, physical IR beam sensors, SG90 servo boom barrier, I2C 16x2 LCD, LEDs, and physical junction deployment.
