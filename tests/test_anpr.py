"""
Phase 5 Test Suite: Automatic Number Plate Recognition (ANPR).

Tests cover:
1. Plate text cleaning, character confusion resolution, and Indian plate format validation.
2. Plate image preprocessing (CLAHE, aspect-ratio resizing, adaptive thresholding).
3. Plate detector and fallback handling.
4. OCR consensus extraction.
5. ANPR pipeline track state, throttling, and confidence improvement.
6. Database operations (lookup, persistence, evidence saving).
7. ANPR REST API routes (/status, /recognitions, /recognitions/<id>, /lookup/<plate>).
8. Monitoring UI template integration and backward compatibility.
"""

import numpy as np
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from ai.plate_validator import PlateValidator
from ai.plate_preprocessor import PlatePreprocessor
from ai.license_plate_detector import LicensePlateDetector
from ai.plate_ocr import PlateOCR
from ai.anpr_pipeline import ANPRPipeline
from backend.services.anpr_service import ANPRService
from backend.services.exceptions import ResourceNotFoundError
from database.seed import seed_database


# =====================================================================
# 1. PlateValidator Unit Tests
# =====================================================================

class TestPlateValidator:
    """Tests for plate cleaning, confusion correction, and standard format regex."""

    def test_normalize_plate_string(self):
        """Verify removal of spaces, hyphens, and symbols, and conversion to uppercase."""
        assert PlateValidator.normalize("ts-09-ea-3456") == "TS09EA3456"
        assert PlateValidator.normalize("  DL 01 AB 1234  ") == "DL01AB1234"
        assert PlateValidator.normalize("KA.05.MJ.5678") == "KA05MJ5678"
        assert PlateValidator.normalize("") == ""
        assert PlateValidator.normalize(None) == ""

    def test_confusion_resolution_digits(self):
        """Verify position-aware correction of letters to digits in numeric positions."""
        # 'O' in digit position 2 (index 2-3) should become '0'
        corrected = PlateValidator.resolve_confusions("TSO9EA3456")
        assert corrected == "TS09EA3456"

        # 'I' in last 4 digits should become '1'
        corrected2 = PlateValidator.resolve_confusions("DL01ABI234")
        assert corrected2 == "DL01AB1234"

        # 'S' in last 4 digits should become '5'
        corrected3 = PlateValidator.resolve_confusions("MH12DES012")
        assert corrected3 == "MH12DE5012"

    def test_confusion_resolution_letters(self):
        """Verify position-aware correction of digits to letters in alphabetic positions."""
        # '0' in state code prefix (index 0-1) should become 'O' (or preserved if already letter)
        # '8H' in Bharat series prefix should resolve to 'BH'
        corrected = PlateValidator.resolve_confusions("228H1234AA")
        assert corrected == "22BH1234AA"

    def test_validate_standard_indian_format(self):
        """Verify regex validation for standard Indian state formats."""
        assert PlateValidator.is_valid_format("TS09EA3456") is True
        assert PlateValidator.is_valid_format("DL01AB1234") is True
        assert PlateValidator.is_valid_format("KA05MJ5678") is True
        assert PlateValidator.is_valid_format("MH12DE9012") is True
        assert PlateValidator.is_valid_format("TN07BZ7890") is True
        assert PlateValidator.is_valid_format("AP39CD5678") is True

    def test_validate_bharat_series_format(self):
        """Verify regex validation for Bharat series registration format."""
        assert PlateValidator.is_valid_format("22BH1234AA") is True
        assert PlateValidator.is_valid_format("21BH9999A") is True

    def test_invalid_plate_format(self):
        """Verify non-conforming plate strings are rejected."""
        assert PlateValidator.is_valid_format("12345") is False
        assert PlateValidator.is_valid_format("HELLO") is False
        assert PlateValidator.is_valid_format("TOOLONGPLATENUMBER12345") is False
        assert PlateValidator.is_valid_format("") is False

    def test_classify_recognition_statuses(self):
        """Verify correct status classification based on match, confidence, and format."""
        # Valid format + matched in DB
        st1 = PlateValidator.classify_status(is_valid_format=True, is_matched=True, ocr_conf=0.85)
        assert st1 == "matched"

        # Valid format + not in DB
        st2 = PlateValidator.classify_status(is_valid_format=True, is_matched=False, ocr_conf=0.85)
        assert st2 == "unknown"

        # Low confidence
        st3 = PlateValidator.classify_status(is_valid_format=True, is_matched=False, ocr_conf=0.25)
        assert st3 == "low_confidence"

        # Invalid format
        st4 = PlateValidator.classify_status(is_valid_format=False, is_matched=False, ocr_conf=0.85)
        assert st4 == "invalid_format"


# =====================================================================
# 2. PlatePreprocessor Unit Tests
# =====================================================================

class TestPlatePreprocessor:
    """Tests for image aspect-ratio resizing, enhancement, and variant pipelines."""

    def test_preprocess_crop_standard(self):
        """Verify resizing to standard width/height preserving content."""
        # Create dummy plate-like image (60x180 BGR)
        dummy_img = np.zeros((60, 180, 3), dtype=np.uint8)
        dummy_img[20:40, 30:150] = 255  # white rectangle

        processed = PlatePreprocessor.preprocess(dummy_img, target_width=240, target_height=80)
        assert processed is not None
        assert processed.shape[0] == 80
        assert processed.shape[1] == 240
        assert processed.shape[2] == 3

    def test_generate_variants(self):
        """Verify creation of contrast-enhanced, sharpened, and thresholded variants."""
        dummy_img = np.ones((80, 240, 3), dtype=np.uint8) * 128
        variants = PlatePreprocessor.generate_variants(dummy_img)

        assert "original" in variants
        assert "contrast_enhanced" in variants
        assert "sharpened" in variants
        assert "adaptive_thresh" in variants
        assert len(variants) == 4

    def test_invalid_crop_handling(self):
        """Verify empty or None inputs return None safely without raising exceptions."""
        assert PlatePreprocessor.preprocess(None) is None
        assert PlatePreprocessor.preprocess(np.array([])) is None
        assert PlatePreprocessor.generate_variants(None) == {}


# =====================================================================
# 3. LicensePlateDetector Unit Tests
# =====================================================================

class TestLicensePlateDetector:
    """Tests for model loading and plate detection."""

    def test_detector_initialization(self):
        """Verify detector initializes with specified confidence and path."""
        detector = LicensePlateDetector(conf_threshold=0.30)
        assert detector.conf_threshold == 0.30
        assert detector.model_path is not None

    def test_detect_plates_blank_frame(self):
        """Verify plate detection on blank frame returns empty list."""
        detector = LicensePlateDetector(conf_threshold=0.50)
        blank_frame = np.zeros((480, 640, 3), dtype=np.uint8)
        plates = detector.detect_plates(blank_frame)
        assert isinstance(plates, list)
        assert len(plates) == 0

    def test_crop_roi_from_vehicle(self):
        """Verify cropping license plate ROI within vehicle bounding box."""
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        # Draw mock plate in frame at (100, 100) to (200, 150)
        frame[100:150, 100:200] = 200

        crop = LicensePlateDetector.crop_plate(frame, [100, 100, 200, 150])
        assert crop is not None
        assert crop.shape[0] == 50
        assert crop.shape[1] == 100


# =====================================================================
# 4. PlateOCR Consensus Unit Tests
# =====================================================================

class TestPlateOCR:
    """Tests for OCR execution and consensus selection."""

    def test_plate_ocr_initialization(self):
        """Verify PlateOCR config initialization."""
        ocr = PlateOCR(min_confidence=0.40)
        assert ocr.min_confidence == 0.40

    def test_select_best_candidate(self):
        """Verify selection of highest-confidence valid candidate from variant results."""
        candidates = [
            {"raw_text": "TSO9EA3456", "normalized": "TS09EA3456", "confidence": 0.88, "is_valid": True},
            {"raw_text": "TS09EA", "normalized": "TS09EA", "confidence": 0.92, "is_valid": False},
            {"raw_text": "TS09EA3456", "normalized": "TS09EA3456", "confidence": 0.82, "is_valid": True},
        ]
        best = PlateOCR.select_best_candidate(candidates)
        assert best is not None
        assert best["normalized"] == "TS09EA3456"
        assert best["confidence"] == 0.88


# =====================================================================
# 5. ANPRPipeline Tracking & Throttling Tests
# =====================================================================

class TestANPRPipeline:
    """Tests for multi-frame track management, throttling, and stats."""

    def test_pipeline_initialization(self):
        """Verify ANPRPipeline sets default throttling intervals."""
        pipeline = ANPRPipeline(ocr_interval_frames=5, max_attempts_per_track=5)
        assert pipeline.ocr_interval_frames == 5
        assert pipeline.max_attempts_per_track == 5
        status = pipeline.get_status()
        assert status["enabled"] is True
        assert status["metrics"]["total_tracks_processed"] == 0

    def test_pipeline_reset(self):
        """Verify reset clears internal tracking states."""
        pipeline = ANPRPipeline()
        pipeline.track_states[1] = {"attempts": 3, "best_conf": 0.8}
        pipeline.reset()
        assert len(pipeline.track_states) == 0


# =====================================================================
# 6. ANPRService Unit Tests
# =====================================================================

class TestANPRService:
    """Tests for database lookup, persistence, and evidence file management."""

    def test_vehicle_lookup_matched(self, isolated_app):
        """Verify lookup of demonstration vehicle seeded in database."""
        with isolated_app.app_context():
            seed_database()
            # Test exact and hyphenated lookup
            v1 = ANPRService.lookup_vehicle("TS09EA3456")
            assert v1 is not None
            assert v1["owner_name"] == "Sneha Reddy"
            assert v1["vehicle_type"] == "scooter"

            v2 = ANPRService.lookup_vehicle("DL-01-AB-1234")
            assert v2 is not None
            assert v2["owner_name"] == "Amit Sharma"

    def test_vehicle_lookup_unregistered(self, isolated_app):
        """Verify lookup returns None for vehicle not in database."""
        with isolated_app.app_context():
            seed_database()
            result = ANPRService.lookup_vehicle("AP99ZZ9999")
            assert result is None

    def test_save_plate_evidence(self, isolated_app, tmp_path):
        """Verify saving cropped plate image returns valid relative path."""
        dummy_crop = np.zeros((60, 180, 3), dtype=np.uint8)
        evidence_dir = tmp_path / "plates"

        rel_path = ANPRService.save_plate_evidence(
            crop=dummy_crop,
            tracking_id=5,
            plate_text="TS09EA3456",
            output_dir=evidence_dir,
        )
        assert rel_path is not None
        assert "plate_" in rel_path
        assert "TS09EA3456" in rel_path
        # Verify file exists on disk
        saved_files = list(evidence_dir.glob("*.jpg"))
        assert len(saved_files) == 1

    def test_record_recognition_lifecycle(self, isolated_app):
        """Verify inserting recognition record and querying it back."""
        with isolated_app.app_context():
            seed_database()
            vehicle = ANPRService.lookup_vehicle("TS09EA3456")

            rec = ANPRService.record_recognition(
                tracking_id=10,
                original_ocr_text="TSO9EA3456",
                normalized_plate="TS09EA3456",
                ocr_confidence=0.88,
                plate_detection_confidence=0.92,
                is_valid_format=True,
                vehicle_id=vehicle["id"],
                recognition_status="matched",
                evidence_path="evidence/plates/sample_plate.jpg",
            )
            assert rec["id"] is not None
            assert rec["normalized_plate"] == "TS09EA3456"
            assert rec["owner_name"] == "Sneha Reddy"
            assert rec["recognition_status"] == "matched"

            # Query by ID
            fetched = ANPRService.get_recognition_by_id(rec["id"])
            assert fetched["id"] == rec["id"]
            assert fetched["tracking_id"] == 10

            # Query recent list
            recent = ANPRService.get_recent_recognitions(limit=5)
            assert len(recent) >= 1
            assert recent[0]["normalized_plate"] == "TS09EA3456"

    def test_get_recognition_not_found(self, isolated_app):
        """Verify ResourceNotFoundError is raised for non-existent recognition ID."""
        with isolated_app.app_context():
            with pytest.raises(ResourceNotFoundError):
                ANPRService.get_recognition_by_id(999999)


# =====================================================================
# 7. ANPR REST API Endpoints Tests
# =====================================================================

class TestANPRRoutes:
    """Tests for /api/anpr/* REST API routes."""

    def test_get_anpr_status(self, api_client):
        """Verify GET /api/anpr/status returns HTTP 200 and schema."""
        res = api_client.get("/api/anpr/status")
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert "data" in data
        assert "enabled" in data["data"]
        assert "metrics" in data["data"]
        assert "ocr_interval_frames" in data["data"]

    def test_get_anpr_recognitions_empty(self, api_client):
        """Verify GET /api/anpr/recognitions returns HTTP 200 and empty list initially."""
        res = api_client.get("/api/anpr/recognitions")
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert isinstance(data["data"], list)
        assert data["count"] == 0

    def test_anpr_lookup_endpoint_matched(self, api_client, isolated_app):
        """Verify GET /api/anpr/lookup/<plate> returns vehicle details when matched."""
        with isolated_app.app_context():
            seed_database()

        res = api_client.get("/api/anpr/lookup/TS09EA3456")
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert data["matched"] is True
        assert data["vehicle"]["owner_name"] == "Sneha Reddy"

    def test_anpr_lookup_endpoint_unmatched(self, api_client, isolated_app):
        """Verify GET /api/anpr/lookup/<plate> returns matched: False for unregistered plate."""
        with isolated_app.app_context():
            seed_database()

        res = api_client.get("/api/anpr/lookup/AP99ZZ9999")
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert data["matched"] is False
        assert data["vehicle"] is None

    def test_get_recognition_detail_and_404(self, api_client, isolated_app):
        """Verify GET /api/anpr/recognitions/<id> returns record, and 404 when missing."""
        with isolated_app.app_context():
            rec = ANPRService.record_recognition(
                tracking_id=1,
                original_ocr_text="KA05MJ5678",
                normalized_plate="KA05MJ5678",
                ocr_confidence=0.91,
                is_valid_format=True,
                recognition_status="recognized",
            )
            rec_id = rec["id"]

        # Valid ID -> 200
        res = api_client.get(f"/api/anpr/recognitions/{rec_id}")
        assert res.status_code == 200
        data = res.get_json()
        assert data["success"] is True
        assert data["data"]["normalized_plate"] == "KA05MJ5678"

        # Missing ID -> 404
        res_404 = api_client.get("/api/anpr/recognitions/888888")
        assert res_404.status_code == 404


# =====================================================================
# 8. Monitoring UI ANPR Integration Tests
# =====================================================================

class TestMonitoringANPRUI:
    """Tests verifying ANPR UI widgets in the monitoring template."""

    def test_monitoring_page_renders_anpr_elements(self, api_client):
        """Verify monitoring page includes all required Phase 5 ANPR elements."""
        res = api_client.get("/monitoring")
        assert res.status_code == 200
        html = res.get_data(as_text=True)

        # ANPR Status & Latest Plate Card DOM elements
        assert "anpr-status-badge" in html
        assert "anpr-plate-display-box" in html
        assert "anpr-latest-plate-text" in html
        assert "anpr-latest-crop" in html
        assert "anpr-latest-track-id" in html
        assert "anpr-latest-ocr-conf" in html
        assert "anpr-latest-match-badge" in html

        # ANPR Telemetry HUD elements
        assert "anpr-stat-detected" in html
        assert "anpr-stat-recognized" in html
        assert "anpr-stat-validated" in html
        assert "anpr-stat-matches" in html

        # Recent Recognitions Table elements
        assert "anpr-recognitions-table-body" in html
        assert "anpr-history-count-badge" in html

    def test_monitoring_page_preserves_previous_phases(self, api_client):
        """Verify monitoring page preserves exact assertions required by Phase 3 & 4 tests."""
        res = api_client.get("/monitoring")
        assert res.status_code == 200
        html = res.get_data(as_text=True)

        assert "Camera integration will be available in Phase 4." in html
        assert "Not connected – hardware integration pending" in html
        assert "signal-state-text" in html
        assert "live-vehicle-detection-count" in html
        assert ">0<" in html
        assert "monitoring-sensors-table-body" in html
        assert "sensor-health-list" in html
