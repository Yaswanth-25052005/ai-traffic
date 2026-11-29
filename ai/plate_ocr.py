"""
License Plate Character Recognition (OCR) Engine using EasyOCR.

Extracts text characters from preprocessed license plate images using
local CPU-optimized deep learning inference. Implements reader singleton caching
and confidence aggregation across image variants.
"""

import logging
from typing import Any
import numpy as np

logger = logging.getLogger(__name__)

# Global singleton EasyOCR reader instance
_GLOBAL_READER = None


def get_ocr_reader(gpu: bool = False, model_dir=None):
    """
    Retrieve or initialize the singleton EasyOCR Reader.
    Ensures the deep learning weights are loaded exactly once into memory.
    """
    global _GLOBAL_READER
    if _GLOBAL_READER is not None:
        return _GLOBAL_READER

    try:
        from pathlib import Path
        from config.config import Config
        import easyocr

        storage_dir = Path(model_dir or (Config.BASE_DIR / "models" / "easyocr"))
        storage_dir.mkdir(parents=True, exist_ok=True)

        logger.info("Initializing EasyOCR reader (CPU mode, storage: %s)...", storage_dir)
        _GLOBAL_READER = easyocr.Reader(
            ["en"],
            gpu=gpu,
            model_storage_directory=str(storage_dir),
            user_network_directory=str(storage_dir),
            verbose=False,
            download_enabled=False,
        )
        logger.info("EasyOCR reader initialized successfully.")
        return _GLOBAL_READER
    except Exception as exc:
        logger.warning("EasyOCR initialization failed: %s. OCR will be disabled.", exc)
        return None


class PlateOCR:
    """
    High-level license plate text extractor with variant consensus.
    """

    def __init__(
        self,
        gpu: bool = False,
        min_conf: float = 0.35,
        min_confidence: float | None = None,
        lazy_init: bool = True,
    ):
        self.gpu = gpu
        self.min_conf = min_confidence if min_confidence is not None else min_conf
        self.min_confidence = self.min_conf
        self._reader = None
        self.is_available = False
        if not lazy_init:
            self._init_reader()

    @classmethod
    def select_best_candidate(cls, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        """
        Consensus selection: Pick candidate with highest confidence, prioritizing valid formats.
        """
        if not candidates:
            return None
        valid_candidates = [c for c in candidates if c.get("is_valid", False)]
        if valid_candidates:
            return max(valid_candidates, key=lambda c: c.get("confidence", 0.0))
        return max(candidates, key=lambda c: c.get("confidence", 0.0))

    def _init_reader(self) -> bool:
        """Attempt to connect to the singleton OCR reader."""
        self._reader = get_ocr_reader(gpu=self.gpu)
        self.is_available = self._reader is not None
        return self.is_available

    def recognize_single(self, image: np.ndarray) -> tuple[str, float, list[dict[str, Any]]]:
        """
        Run OCR on a single 2D/3D image array.

        :param image: BGR or grayscale numpy array
        :return: (combined_text, mean_confidence, raw_detections)
        """
        if not self.is_available:
            if not self._init_reader():
                return "", 0.0, []

        if image is None or image.size == 0:
            return "", 0.0, []

        try:
            # Allowlist English alphanumeric characters for license plates
            results = self._reader.readtext(
                image,
                allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
                batch_size=1,
                detail=1,
            )
        except Exception as exc:
            logger.warning("OCR readtext error: %s", exc)
            return "", 0.0, []

        if not results:
            return "", 0.0, []

        text_parts = []
        confidences = []
        raw_items = []

        for bbox, text, conf in results:
            cleaned = text.strip().upper()
            if cleaned and conf >= self.min_conf:
                text_parts.append(cleaned)
                confidences.append(float(conf))
                raw_items.append({"bbox": bbox, "text": cleaned, "confidence": round(float(conf), 3)})

        full_text = "".join(text_parts)
        mean_conf = float(np.mean(confidences)) if confidences else 0.0

        return full_text, round(mean_conf, 3), raw_items

    def recognize_best(self, variants: list[tuple[str, np.ndarray]]) -> tuple[str, float, str]:
        """
        Run OCR across preprocessed image variants, prioritizing valid Indian registration
        formats and exiting early on high-confidence valid detections for performance.

        :param variants: List of (variant_name, image_array)
        :return: (best_text, best_confidence, best_variant_name)
        """
        best_text = ""
        best_conf = 0.0
        best_variant = "none"
        best_is_valid = False

        from ai.plate_validator import PlateValidator

        for vname, vimg in variants:
            text, conf, _ = self.recognize_single(vimg)
            if not text or len(text) < 4:
                continue

            val = PlateValidator.validate(text)
            is_valid = val.get("is_valid", False)

            # 1. If valid Indian plate with high confidence (>= 0.75), exit early!
            if is_valid and conf >= 0.75:
                return val.get("normalized", text), conf, vname

            # 2. Prefer valid formats over invalid/fragmented OCR outputs
            if is_valid:
                if not best_is_valid or conf > best_conf:
                    best_text = val.get("normalized", text)
                    best_conf = conf
                    best_variant = vname
                    best_is_valid = True
            elif not best_is_valid:
                # Only accept non-valid text if at least length 7 and higher confidence
                if len(text) >= 7 and conf > best_conf:
                    best_text = val.get("normalized", text)
                    best_conf = conf
                    best_variant = vname
                elif not best_text and conf > best_conf:
                    best_text = text
                    best_conf = conf
                    best_variant = vname

        return best_text, best_conf, best_variant
