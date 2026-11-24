-- =============================================================================
-- AI-Based Smart Traffic Violation Detection System - SQLite Database Schema
-- Phase 2: Core relational tables, constraints, foreign keys, and indexes
-- =============================================================================

PRAGMA foreign_keys = ON;

-- -----------------------------------------------------------------------------
-- 1. VEHICLES TABLE
-- Stores registered vehicle details for owner and plate lookup.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate_number TEXT UNIQUE NOT NULL,
    vehicle_type TEXT,
    owner_name TEXT,
    vehicle_model TEXT,
    color TEXT,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- -----------------------------------------------------------------------------
-- 2. VIOLATIONS TABLE
-- Stores traffic infraction logs and review state.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS violations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER,
    plate_number TEXT,
    violation_type TEXT NOT NULL,
    confidence REAL,
    timestamp DATETIME NOT NULL,
    evidence_path TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending',
    notes TEXT,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    tracking_id INTEGER,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
    CHECK (violation_type IN ('red_light', 'no_helmet', 'triple_riding', 'overspeeding')),
    CHECK (review_status IN ('pending', 'approved', 'rejected')),
    CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0))
);

-- -----------------------------------------------------------------------------
-- 3. SENSOR_EVENTS TABLE
-- Stores telemetry and event triggers from IoT/ESP32 devices or simulators.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sensor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sensor_id TEXT,
    sensor_type TEXT NOT NULL,
    event_value TEXT,
    source TEXT NOT NULL DEFAULT 'simulation',
    received_at DATETIME NOT NULL,
    raw_payload TEXT,
    CHECK (sensor_type IN ('ir_vehicle', 'traffic_light', 'speed_sensor', 'barrier', 'system'))
);

-- -----------------------------------------------------------------------------
-- 4. EVIDENCE TABLE
-- Stores metadata references to captured visual evidence.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    violation_id INTEGER,
    file_path TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'image',
    captured_at DATETIME NOT NULL,
    metadata TEXT,
    FOREIGN KEY (violation_id) REFERENCES violations(id) ON DELETE SET NULL
);

-- -----------------------------------------------------------------------------
-- 5. PLATE_RECOGNITIONS TABLE (Phase 5: ANPR)
-- Stores automatic number plate recognition history and database lookup matches.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS plate_recognitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tracking_id INTEGER,
    original_ocr_text TEXT,
    normalized_plate TEXT NOT NULL,
    ocr_confidence REAL,
    plate_detection_confidence REAL,
    is_valid_format INTEGER NOT NULL DEFAULT 1,
    vehicle_id INTEGER,
    recognition_status TEXT NOT NULL DEFAULT 'recognized',
    evidence_path TEXT,
    timestamp DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL,
    CHECK (recognition_status IN ('matched', 'unknown', 'low_confidence', 'invalid_format', 'recognized'))
);

-- -----------------------------------------------------------------------------
-- INDEXES FOR PERFORMANCE OPTIMIZATION
-- -----------------------------------------------------------------------------
CREATE UNIQUE INDEX IF NOT EXISTS idx_vehicles_plate_number ON vehicles(plate_number);
CREATE INDEX IF NOT EXISTS idx_violations_timestamp ON violations(timestamp);
CREATE INDEX IF NOT EXISTS idx_violations_violation_type ON violations(violation_type);
CREATE INDEX IF NOT EXISTS idx_violations_plate_number ON violations(plate_number);
CREATE INDEX IF NOT EXISTS idx_violations_review_status ON violations(review_status);
CREATE INDEX IF NOT EXISTS idx_violations_tracking_id ON violations(tracking_id);
CREATE INDEX IF NOT EXISTS idx_sensor_events_received_at ON sensor_events(received_at);
CREATE INDEX IF NOT EXISTS idx_sensor_events_type ON sensor_events(sensor_type);
CREATE INDEX IF NOT EXISTS idx_evidence_violation_id ON evidence(violation_id);
CREATE INDEX IF NOT EXISTS idx_plate_recognitions_plate ON plate_recognitions(normalized_plate);
CREATE INDEX IF NOT EXISTS idx_plate_recognitions_tracking_id ON plate_recognitions(tracking_id);
CREATE INDEX IF NOT EXISTS idx_plate_recognitions_timestamp ON plate_recognitions(timestamp);
CREATE INDEX IF NOT EXISTS idx_plate_recognitions_status ON plate_recognitions(recognition_status);
