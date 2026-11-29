"""
Centralized Configuration Module for Smart Traffic Violation Detection System.

Handles environment-based configuration management, directory path resolution,
and secret isolation following 12-factor application design principles.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env file if it exists
ENV_PATH = BASE_DIR / ".env"
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH)


class Config:
    """Base configuration class with common settings."""

    # Project Information
    APP_NAME = "Smart Traffic Violation Detection System"
    VERSION = "1.0.0"
    PHASE = "Phase 10 - Physical ESP32 Hardware Integration"

    # Security: Secret key should be overridden by .env in production
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-traffic-violation-system-change-in-prod")

    # Networking
    HOST = os.getenv("APP_HOST", "127.0.0.1")
    PORT = int(os.getenv("APP_PORT", 5000))

    # Core Directories
    BASE_DIR = BASE_DIR
    DATABASE_PATH = Path(os.getenv("DATABASE_PATH", BASE_DIR / "database" / "traffic_system.db"))
    EVIDENCE_DIR = Path(os.getenv("EVIDENCE_DIR", BASE_DIR / "evidence" / "violations"))
    PLATE_EVIDENCE_DIR = Path(os.getenv("PLATE_EVIDENCE_DIR", BASE_DIR / "evidence" / "plates"))
    LOG_DIR = Path(os.getenv("LOG_DIR", BASE_DIR / "logs"))
    LOG_FILE = LOG_DIR / "traffic_system.log"
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

    # AI & Computer Vision Settings
    YOLO_MODEL_PATH = Path(os.getenv("YOLO_MODEL_PATH", BASE_DIR / "models" / "yolo11n.pt"))
    YOLO_CONFIDENCE_THRESHOLD = float(os.getenv("YOLO_CONFIDENCE_THRESHOLD", 0.35))
    YOLO_IMAGE_SIZE = int(os.getenv("YOLO_IMAGE_SIZE", 640))
    YOLO_TRACKER = os.getenv("YOLO_TRACKER", "bytetrack.yaml")
    SAMPLE_VIDEO_PATH = Path(os.getenv("SAMPLE_VIDEO_PATH", BASE_DIR / "sample_videos" / "traffic_sample.mp4"))
    DEFAULT_WEBCAM_INDEX = int(os.getenv("DEFAULT_WEBCAM_INDEX", 0))
    COUNTING_LINE_START = (0.05, 0.75)  # Defaulting to 75% for road visibility
    COUNTING_LINE_END = (0.95, 0.75)
    SAVE_ANNOTATED_VIDEO = os.getenv("SAVE_ANNOTATED_VIDEO", "false").lower() == "true"

    # Phase 5: ANPR & OCR Settings
    ANPR_ENABLED = os.getenv("ANPR_ENABLED", "true").lower() == "true"
    YOLO_PLATE_MODEL_PATH = Path(os.getenv("YOLO_PLATE_MODEL_PATH", BASE_DIR / "models" / "license_plate_detector.pt"))
    PLATE_CONFIDENCE_THRESHOLD = float(os.getenv("PLATE_CONFIDENCE_THRESHOLD", 0.30))
    OCR_INTERVAL_FRAMES = int(os.getenv("OCR_INTERVAL_FRAMES", 5))
    OCR_CONFIDENCE_THRESHOLD = float(os.getenv("OCR_CONFIDENCE_THRESHOLD", 0.40))
    OCR_MAX_ATTEMPTS_PER_TRACK = int(os.getenv("OCR_MAX_ATTEMPTS_PER_TRACK", 5))

    # Phase 6: Traffic Violation Detection Settings
    RED_LIGHT_DETECTION_ENABLED = os.getenv("RED_LIGHT_DETECTION_ENABLED", "true").lower() == "true"
    RED_LIGHT_STOP_LINE_START = (0.05, 0.65)  # Virtual stop line across road
    RED_LIGHT_STOP_LINE_END = (0.95, 0.65)
    RED_LIGHT_DIRECTION = os.getenv("RED_LIGHT_DIRECTION", "both")  # 'both', 'down', 'up'
    SIGNAL_FRESHNESS_TIMEOUT_SEC = float(os.getenv("SIGNAL_FRESHNESS_TIMEOUT_SEC", 60.0))

    HELMET_DETECTION_ENABLED = os.getenv("HELMET_DETECTION_ENABLED", "true").lower() == "true"
    YOLO_HELMET_MODEL_PATH = Path(os.getenv("YOLO_HELMET_MODEL_PATH", BASE_DIR / "models" / "helmet_detector.pt"))
    HELMET_CONFIDENCE_THRESHOLD = float(os.getenv("HELMET_CONFIDENCE_THRESHOLD", 0.35))
    HELMET_INTERVAL_FRAMES = int(os.getenv("HELMET_INTERVAL_FRAMES", 5))
    VIOLATION_DUPLICATE_SUPPRESSION_SEC = float(os.getenv("VIOLATION_DUPLICATE_SUPPRESSION_SEC", 10.0))

    # Phase 7 & 10: Hardware, IoT & MQTT Settings
    MQTT_BROKER = os.getenv("MQTT_BROKER", "127.0.0.1")
    MQTT_PORT = int(os.getenv("MQTT_PORT", 1883))
    MQTT_CLIENT_ID = os.getenv("MQTT_CLIENT_ID", "traffic_backend_server")
    MQTT_USERNAME = os.getenv("MQTT_USERNAME", None)
    MQTT_PASSWORD = os.getenv("MQTT_PASSWORD", None)
    MQTT_KEEPALIVE = int(os.getenv("MQTT_KEEPALIVE", 60))
    MQTT_RECONNECT_DELAY_SEC = float(os.getenv("MQTT_RECONNECT_DELAY_SEC", 5.0))
    MQTT_BASE_TOPIC = os.getenv("MQTT_BASE_TOPIC", "traffic")
    MQTT_IR_SEPARATION_METERS = float(os.getenv("MQTT_IR_SEPARATION_METERS", 5.0))
    MQTT_AUTO_CONNECT = os.getenv("MQTT_AUTO_CONNECT", "true").lower() == "true"
    PHYSICAL_DEVICE_ID = os.getenv("PHYSICAL_DEVICE_ID", "ESP32_TRAFFIC_01")
    SIMULATOR_DEVICE_ID = os.getenv("SIMULATOR_DEVICE_ID", "SIMULATOR_ESP32_01")
    MQTT_TOPIC_VIOLATIONS = os.getenv("MQTT_TOPIC_VIOLATIONS", "traffic/violations")

    # Phase 8: System Integration & Hardware Automation Settings
    HARDWARE_AUTOMATION_ENABLED = os.getenv("HARDWARE_AUTOMATION_ENABLED", "true").lower() == "true"
    HARDWARE_AUTOMATION_COOLDOWN_SEC = float(os.getenv("HARDWARE_AUTOMATION_COOLDOWN_SEC", 5.0))
    HARDWARE_AUTOMATION_ALERT_LCD = os.getenv("HARDWARE_AUTOMATION_ALERT_LCD", "true").lower() == "true"
    HARDWARE_AUTOMATION_ALERT_LED = os.getenv("HARDWARE_AUTOMATION_ALERT_LED", "true").lower() == "true"
    ALLOW_AUTO_BARRIER = False  # Strict safety rule: Barrier MUST NOT be automatically triggered by raw AI

    # Phase 9: Performance Optimization & Reliability Settings
    AI_MAX_PROCESSING_DIMENSION = int(os.getenv("AI_MAX_PROCESSING_DIMENSION", 1280))  # Max frame dimension for inference, 0 to disable
    ANPR_MAX_OCR_PER_FRAME = int(os.getenv("ANPR_MAX_OCR_PER_FRAME", 1))  # Limit concurrent OCR attempts per frame
    ANPR_MIN_VEHICLE_BBOX_WIDTH = int(os.getenv("ANPR_MIN_VEHICLE_BBOX_WIDTH", 80))
    ANPR_MIN_VEHICLE_BBOX_HEIGHT = int(os.getenv("ANPR_MIN_VEHICLE_BBOX_HEIGHT", 50))
    ANPR_MIN_PLATE_BBOX_WIDTH = int(os.getenv("ANPR_MIN_PLATE_BBOX_WIDTH", 45))
    ANPR_MIN_PLATE_BBOX_HEIGHT = int(os.getenv("ANPR_MIN_PLATE_BBOX_HEIGHT", 15))
    ANPR_MIN_PLATE_BBOX_AREA = int(os.getenv("ANPR_MIN_PLATE_BBOX_AREA", 800))
    MJPEG_STREAM_TARGET_FPS = int(os.getenv("MJPEG_STREAM_TARGET_FPS", 25))

    # Flask Settings
    DEBUG = False
    TESTING = False

    @classmethod
    def ensure_directories(cls):
        """Ensure necessary runtime directories exist on the filesystem."""
        cls.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        cls.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        cls.PLATE_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        cls.LOG_DIR.mkdir(parents=True, exist_ok=True)
        cls.YOLO_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        cls.SAMPLE_VIDEO_PATH.parent.mkdir(parents=True, exist_ok=True)


class DevelopmentConfig(Config):
    """Development environment configuration."""
    DEBUG = True


class TestingConfig(Config):
    """Testing environment configuration."""
    TESTING = True
    DEBUG = True
    DATABASE_PATH = Config.BASE_DIR / "database" / "test_traffic_system.db"
    EVIDENCE_DIR = Config.BASE_DIR / "evidence" / "test_violations"
    PLATE_EVIDENCE_DIR = Config.BASE_DIR / "evidence" / "test_plates"
    LOG_FILE = Config.BASE_DIR / "logs" / "test_traffic_system.log"


class ProductionConfig(Config):
    """Production environment configuration."""
    DEBUG = False


# Configuration dictionary lookup
CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


def get_config(config_name=None):
    """
    Retrieve configuration class based on environment or explicit name.
    
    :param config_name: Optional string identifier ('development', 'testing', 'production')
    :return: Configuration class
    """
    if config_name is None:
        config_name = os.getenv("FLASK_ENV", "development").lower()
    return CONFIG_MAP.get(config_name, DevelopmentConfig)
