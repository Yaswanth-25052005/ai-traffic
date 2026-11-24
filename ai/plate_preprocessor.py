"""
Image Cropping and Preprocessing Module for License Plate Recognition.

Prepares detected license plate bounding boxes for high-accuracy character recognition
by applying aspect-ratio resizing, adaptive contrast enhancement (CLAHE), bilateral denoising,
and edge sharpening.
"""

import logging
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class PlatePreprocessor:
    """
    Image preprocessing engine for cropped number plate regions.
    """

    def __init__(self, target_height: int = 64, margin_ratio: float = 0.05):
        """
        :param target_height: Standardized vertical pixel height for OCR input
        :param margin_ratio: Fractional padding added around plate boundary (e.g. 5%)
        """
        self.target_height = target_height
        self.margin_ratio = margin_ratio

    @classmethod
    def preprocess(
        cls,
        image: np.ndarray | None,
        target_width: int | None = None,
        target_height: int = 80,
    ) -> np.ndarray | None:
        """
        Resize and standardize plate image.
        """
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            return None
        th = target_height or 80
        if target_width:
            return cv2.resize(image, (target_width, th), interpolation=cv2.INTER_CUBIC)
        # Preserve aspect ratio
        h, w = image.shape[:2]
        aspect = w / float(max(1, h))
        tw = max(int(round(th * aspect)), 64)
        return cv2.resize(image, (tw, th), interpolation=cv2.INTER_CUBIC)

    @classmethod
    def generate_variants(cls, crop: np.ndarray | None) -> dict[str, np.ndarray]:
        """
        Generate image variants dictionary for OCR consensus.
        """
        if crop is None or not isinstance(crop, np.ndarray) or crop.size == 0:
            return {}

        resized = cls.preprocess(crop)
        if resized is None:
            return {}

        if len(resized.shape) == 3:
            gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        else:
            gray = resized.copy()

        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        contrast = clahe.apply(gray)
        denoised = cv2.bilateralFilter(contrast, d=9, sigmaColor=75, sigmaSpace=75)

        gaussian = cv2.GaussianBlur(denoised, (0, 0), 2.0)
        sharpened = cv2.addWeighted(denoised, 1.5, gaussian, -0.5, 0)

        thresh = cv2.adaptiveThreshold(
            denoised,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=19,
            C=9,
        )

        return {
            "original": resized,
            "contrast_enhanced": denoised,
            "sharpened": sharpened,
            "adaptive_thresh": thresh,
        }

    def crop_plate(
        self,
        frame: np.ndarray,
        bbox: tuple[int, int, int, int],
        margin: float | None = None,
    ) -> np.ndarray | None:
        """
        Crop number plate region with optional margin padding without exceeding image boundaries.

        :param frame: Original full image / frame (BGR)
        :param bbox: (x1, y1, x2, y2) pixel coordinates
        :param margin: Custom margin ratio override (optional)
        :return: Cropped BGR plate image or None if coordinates are invalid
        """
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return None

        m = self.margin_ratio if margin is None else margin
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = bbox

        # Compute margin padding in pixels
        bw = max(0, x2 - x1)
        bh = max(0, y2 - y1)
        pad_x = int(bw * m)
        pad_y = int(bh * m)

        cx1 = max(0, x1 - pad_x)
        cy1 = max(0, y1 - pad_y)
        cx2 = min(w, x2 + pad_x)
        cy2 = min(h, y2 + pad_y)

        if cx2 <= cx1 or cy2 <= cy1 or (cx2 - cx1) < 10 or (cy2 - cy1) < 8:
            return None

        crop = frame[cy1:cy2, cx1:cx2].copy()
        return crop

    def resize_plate(self, crop: np.ndarray) -> np.ndarray:
        """
        Resize plate image to standardized height while strictly maintaining aspect ratio.
        """
        ch, cw = crop.shape[:2]
        if ch <= 0 or cw <= 0:
            return crop

        aspect = cw / float(ch)
        target_w = max(int(round(self.target_height * aspect)), 64)
        resized = cv2.resize(crop, (target_w, self.target_height), interpolation=cv2.INTER_CUBIC)
        return resized

    def preprocess_variants(self, crop: np.ndarray) -> list[tuple[str, np.ndarray]]:
        """
        Generate multiple image processing variants to give EasyOCR the best character recognition.

        Variants:
        1. 'contrast_enhanced': Grayscale with CLAHE (Contrast Limited Adaptive Histogram Equalization)
           and bilateral filter (smooths backgrounds without blurring character edges).
        2. 'sharpened': High-pass edge sharpening filter.
        3. 'adaptive_thresh': Gaussian adaptive binarization for high-contrast character edges.

        :param crop: Cropped BGR plate image
        :return: List of (variant_name, processed_image)
        """
        if crop is None or crop.size == 0:
            return []

        resized = self.resize_plate(crop)

        # 1. Grayscale conversion
        if len(resized.shape) == 3:
            gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        else:
            gray = resized.copy()

        # Variant 1: CLAHE Contrast Enhancement + Bilateral Filter
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        contrast = clahe.apply(gray)
        denoised = cv2.bilateralFilter(contrast, d=9, sigmaColor=75, sigmaSpace=75)

        # Variant 2: Unsharp Mask Sharpening
        gaussian = cv2.GaussianBlur(denoised, (0, 0), 2.0)
        sharpened = cv2.addWeighted(denoised, 1.5, gaussian, -0.5, 0)

        # Variant 3: Adaptive Gaussian Thresholding
        thresh = cv2.adaptiveThreshold(
            denoised,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=19,
            C=9,
        )

        return [
            ("contrast_enhanced", denoised),
            ("sharpened", sharpened),
            ("adaptive_thresh", thresh),
        ]
