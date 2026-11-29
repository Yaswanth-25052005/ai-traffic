"""
AI module initialization for Smart Traffic Violation Detection System.

Exports vehicle detection, tracking, counting, ANPR (Automatic Number Plate Recognition),
and video streaming components.
"""

from ai.vehicle_detector import VehicleDetector
from ai.vehicle_counter import VehicleCounter
from ai.annotator import FrameAnnotator
from ai.video_source import VideoSource
from ai.video_pipeline import VideoPipeline, get_pipeline, pipeline
from ai.license_plate_detector import LicensePlateDetector
from ai.plate_preprocessor import PlatePreprocessor
from ai.plate_ocr import PlateOCR, get_ocr_reader
from ai.plate_validator import PlateValidator
from ai.anpr_pipeline import ANPRPipeline
from ai.red_light_detector import RedLightDetector
from ai.helmet_detector import HelmetDetector
from ai.violation_evidence import save_violation_evidence
from ai.violation_manager import ViolationManager

__all__ = [
    "VehicleDetector",
    "VehicleCounter",
    "FrameAnnotator",
    "VideoSource",
    "VideoPipeline",
    "get_pipeline",
    "pipeline",
    "LicensePlateDetector",
    "PlatePreprocessor",
    "PlateOCR",
    "get_ocr_reader",
    "PlateValidator",
    "ANPRPipeline",
    "RedLightDetector",
    "HelmetDetector",
    "save_violation_evidence",
    "ViolationManager",
]
