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
- **IoT & Hardware Integration:** Bi-directional MQTT communication with ESP32 controllers and ESP32-CAM devices for physical actuation and sensor ingestion *(Phase 7)*.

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
| **IoT & Messaging** | MQTT, Eclipse Mosquitto, Paho MQTT | Asynchronous messaging with ESP32 microcontrollers *(Phase 7)* |
| **Embedded Hardware** | ESP32, ESP32-CAM | Edge sensor monitoring and hardware triggers *(Phase 7)* |
| **Testing** | pytest | Automated unit and integration testing suite (105 passing tests) |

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
|-- backend/                      # Backend application code
|   |-- __init__.py
|   |-- routes/                   # Flask REST API & Web Blueprints
|   |   |-- __init__.py           # Parent API blueprint (/api) & error handling
|   |   |-- ai_routes.py          # AI control endpoints (/api/ai/*)
|   |   |-- anpr_routes.py        # ANPR endpoints (/api/anpr/*)
|   |   |-- vehicle_routes.py     # Vehicle endpoints (/api/vehicles)
|   |   |-- violation_routes.py   # Violation endpoints (/api/violations)
|   |   |-- sensor_routes.py      # Sensor telemetry endpoints (/api/sensors)
|   |   |-- evidence_routes.py    # Evidence metadata endpoints (/api/evidence)
|   |   |-- dashboard_routes.py   # Web UI routes (/, /vehicles, /monitoring, etc.)
|   |-- services/                 # Domain business logic & database queries
|       |-- __init__.py
|       |-- exceptions.py         # Domain exceptions (ValidationError, 404, 409)
|       |-- anpr_service.py       # Plate persistence, vehicle lookups, crop evidence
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
|-- tests/                        # Automated test suite (105 passing tests)
|   |-- __init__.py
|   |-- conftest.py               # Isolated SQLite fixtures for tests
|   |-- test_ai_detection.py      # Phase 4 AI detector, counter, pipeline, & API tests
|   |-- test_anpr.py              # Phase 5 ANPR detector, OCR, validator, service & API tests
|   |-- test_violations_phase6.py # Phase 6 red-light, helmet, evidence, & API tests
|   |-- test_app.py               # Phase 1 initialization & health check tests
|   |-- test_database.py          # Schema, foreign keys, uniqueness, and rollback tests
|   |-- test_api_vehicles.py      # Vehicle REST API tests
|   |-- test_api_violations.py    # Violation REST API tests
|   |-- test_api_sensors_evidence.py # Sensor & Evidence REST API tests
|   |-- test_seed.py              # Seed script idempotency tests
|   |-- test_dashboard.py         # Dashboard web views, stats API, and safe evidence tests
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

Execute the full suite of **105 automated unit and integration tests**:

```powershell
pytest -v
```

All 105 tests pass with 100% success rate across all project modules:
- Phase 1 Architecture: 6 tests
- Phase 2 Database & Backend: 28 tests
- Phase 3 Dashboard & Views: 9 tests
- Phase 4 AI Detection & Tracking: 24 tests
- Phase 5 ANPR & OCR: 21 tests
- Phase 6 Traffic Violations & Evidence: 17 tests

### 10.3 Start Flask Application

```powershell
python app.py
```

Access the dashboard at **`http://127.0.0.1:5000`** and the live monitoring interface at **`http://127.0.0.1:5000/monitoring`**.

---

## 11. Performance, Safety Policies & Audit Corrections

### 11.1 Signal Timing & Telemetry Synchronization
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

### 11.2 Evidence Integrity & Foreign Key Relationship
- **Canonical Timestamping:** A single canonical UTC timestamp is established at frame acquisition and shared consistently across the violation DB record, evidence table, image overlay, and filename slug.
- **Relational Integrity Flow:**
  1. Insert candidate violation record first with `evidence_path = NULL` to obtain auto-generated `violation_id`.
  2. Write annotated evidence snapshot to disk using canonical timestamp and `violation_id`.
  3. Insert evidence metadata into the `evidence` table with valid `violation_id` foreign key.
  4. Update `violations.evidence_path` via `update_violation_evidence_path()`.
  5. **Rollback & Cleanup:** If DB persistence fails, any newly created evidence file is immediately unlinked (`unlink(missing_ok=True)`) to prevent orphaned disk files; the candidate violation is retained without evidence.

### 11.3 Helmet Detection Model (Experimental Status)
- **Model Details:** YOLOv8n Head / Helmet Detector (`models/helmet_detector.pt`, 5.96 MB, Apache 2.0 License).
- **Experimental Classification:** Trained primarily on industrial safety helmets. Labeled as **Phase 6 (Experimental)** in the UI and documentation pending real-world motorcycle CCTV validation.
- **Fail-Safe Policy:** Detections always initialize in `pending` review status. Ambiguous or low-confidence detections are flagged `uncertain` to ensure zero automated wrongful fines.

### 11.4 Performance & Optimization
1. **Lightweight Nano Models:**
   - Vehicle Detection: Ultralytics YOLO11n (5.35 MB)
   - License Plate Detection: YOLOv8n (5.95 MB)
   - Safety Helmet Detection: YOLOv8n (5.96 MB)
2. **Selective Inference Intervals:**
   - ANPR plate detection and OCR run every **5th frame** (`OCR_INTERVAL_FRAMES = 5`).
   - Motorcycle helmet detection runs every **5th frame** on two-wheelers (`HELMET_INTERVAL_FRAMES = 5`).
   - Per-track duplicate suppression window: **10.0 seconds** (`VIOLATION_DUPLICATE_SUPPRESSION_SEC = 10.0`).
3. **Local Offline Weights:**
   - All weights (YOLO, EasyOCR CRAFT and English recognition models) are saved locally under `models/`, ensuring zero external network dependency during runtime.
4. **Observed Performance:**
   - Inference throughput: **8 – 14 FPS** on modern multi-core CPU.
   - Low memory footprint: Under 500 MB RAM during continuous live video streaming.

---

## 12. Development Roadmap

- **Phase 1 (Completed):** Base architecture, application factory, centralized logging, `/` and `/health` endpoints.
- **Phase 2 (Completed):** Relational SQLite schema, foreign key enforcement, database health monitoring, backend service layer, and REST API endpoints.
- **Phase 3 (Completed):** Admin web dashboard, responsive UI, local canvas charting, vehicle CRUD, violation review workflow, evidence preview, and system diagnostics.
- **Phase 4 (Completed):** Local AI vehicle detection and tracking engine using Ultralytics YOLO, ByteTrack multi-object tracking, virtual line counting, background video pipeline, live MJPEG stream, and `/monitoring` UI controls.
- **Phase 5 (Completed):** Automatic Number Plate Recognition (ANPR), dedicated plate detector model, CLAHE/bilateral preprocessing, EasyOCR integration, Indian registration validation, SQLite demonstration vehicle lookup, evidence crop archiving, REST APIs, and monitoring UI integration.
- **Phase 6 (Completed):** Traffic Violation Detection Engine: 2D stop line red-light violation detection, signal state freshness synchronization, local YOLOv8n motorcycle helmet compliance detection, annotated violation evidence generator, database migration (`tracking_id`), REST APIs, and monitoring/violations UI integration.
- **Phase 7 (Upcoming):** IoT & Hardware Integration: Bi-directional MQTT communication with ESP32 microcontrollers, ESP32-CAM physical camera ingestion, and hardware buzzers/signal relays.
