"""
Indian Vehicle License Plate Normalization and Validation Engine.

Handles character cleanup, standard OCR confusion resolution (e.g. O/0, I/1, B/8, S/5),
and validates against Indian vehicle registration standards (state code series and Bharat Series).
"""

import re
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Valid 2-letter Indian state and union territory prefixes
INDIAN_STATE_CODES = {
    "AP", "AR", "AS", "BR", "CG", "CH", "DD", "DL", "DN", "GA", "GJ", "HP",
    "HR", "JH", "JK", "KA", "KL", "LA", "LD", "MH", "ML", "MN", "MP", "MZ",
    "NL", "OD", "PB", "PY", "RJ", "SK", "TN", "TR", "TS", "UK", "UP", "WB",
}

# Regex patterns
# 1. Standard Indian Registration: 2 letters (State) + 1-2 digits (RTO) + 1-3 letters (Series) + 4 digits
RE_STANDARD_INDIAN = re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{1,3}[0-9]{4}$")

# 2. Bharat Series (BH): 2 digits (Year) + "BH" + 4 digits + 1-2 letters
RE_BHARAT_SERIES = re.compile(r"^[0-9]{2}BH[0-9]{4}[A-Z]{1,2}$")

# 3. Flexible General Plate: 2 letters + 6-10 alphanumeric characters (covers non-standard demonstration plates)
RE_FLEXIBLE_PLATE = re.compile(r"^[A-Z]{2}[0-9A-Z]{6,10}$")

# OCR character confusion maps
DIGIT_TO_LETTER = {"0": "O", "1": "I", "8": "B", "5": "S", "2": "Z", "6": "G"}
LETTER_TO_DIGIT = {"O": "0", "I": "1", "B": "8", "S": "5", "Z": "2", "G": "6", "Q": "0", "D": "0"}


class PlateValidator:
    """
    Validates, normalizes, and corrects Indian license plate strings.
    """

    @classmethod
    def clean_raw_text(cls, text: str) -> str:
        """Strip non-alphanumeric characters and convert to uppercase."""
        if not text:
            return ""
        # Remove spaces, hyphens, periods, colons
        return re.sub(r"[^A-Za-z0-9]", "", text).upper()

    @classmethod
    def normalize(cls, text: str) -> str:
        """Alias for clean_raw_text."""
        return cls.clean_raw_text(text)

    @classmethod
    def resolve_confusions(cls, raw: str) -> str:
        """Convenience method returning resolved string directly."""
        cleaned = cls.clean_raw_text(raw)
        normalized, _ = cls.normalize_ocr_confusions(cleaned)
        return normalized

    @classmethod
    def is_valid_format(cls, text: str) -> bool:
        """Check if plate string matches any recognized Indian registration format."""
        if not text:
            return False
        return cls.validate(text)["is_valid"]

    @classmethod
    def classify_status(
        cls,
        is_valid_format: bool,
        is_matched: bool,
        ocr_conf: float,
        min_conf: float = 0.35,
    ) -> str:
        """
        Classify plate recognition status into:
        - 'matched': Valid format and matched registered demonstration vehicle
        - 'unknown': Valid format but not in demonstration database
        - 'low_confidence': OCR confidence below operational threshold
        - 'invalid_format': Character sequence violates registration standard
        """
        if not is_valid_format:
            return "invalid_format"
        if ocr_conf < min_conf:
            return "low_confidence"
        if is_matched:
            return "matched"
        return "unknown"

    @classmethod
    def normalize_ocr_confusions(cls, raw: str) -> tuple[str, list[str]]:
        """
        Carefully apply position-aware character substitution to fix common OCR confusions.

        For standard Indian plates (e.g. TS 09 AB 1234, length 9 or 10):
        - Index 0..1: State code letters (e.g. 'TS')
        - Index 2..3: District/RTO digits (e.g. '09')
        - Next 1..3 chars: Alphabet series (e.g. 'AB')
        - Last 4 chars: Number digits (e.g. '1234')

        :param raw: Cleaned alphanumeric string
        :return: (normalized_text, list_of_corrections_made)
        """
        corrections = []
        if len(raw) < 8 or len(raw) > 12:
            return raw, corrections

        # If string contains no digits at all, do not force arbitrary letter-to-digit conversions
        if not any(c.isdigit() for c in raw):
            return raw, []

        chars = list(raw)

        # Check if this is a Bharat Series plate: starts with 2 digits followed by 'BH' or '8H'
        is_bharat = (
            len(chars) in (9, 10)
            and chars[0].isdigit()
            and chars[1].isdigit()
            and (
                chars[2:4] == ["B", "H"]
                or chars[2:4] == ["8", "H"]
                or chars[2:4] == ["B", "1"]
                or chars[2:4] == ["8", "1"]
            )
        )

        if is_bharat:
            if chars[2] != "B":
                old = chars[2]
                chars[2] = "B"
                corrections.append(f"Pos 2: '{old}' -> 'B'")
            if chars[3] != "H":
                old = chars[3]
                chars[3] = "H"
                corrections.append(f"Pos 3: '{old}' -> 'H'")
            # Chars 4..7 should be 4 digits
            for i in range(4, 8):
                if chars[i].isalpha() and chars[i] in LETTER_TO_DIGIT:
                    old = chars[i]
                    chars[i] = LETTER_TO_DIGIT[old]
                    corrections.append(f"Pos {i}: '{old}' -> '{chars[i]}'")
            # Last 1 or 2 chars should be letters
            for i in range(8, len(chars)):
                if chars[i].isdigit() and chars[i] in DIGIT_TO_LETTER:
                    old = chars[i]
                    chars[i] = DIGIT_TO_LETTER[old]
                    corrections.append(f"Pos {i}: '{old}' -> '{chars[i]}'")
            normalized = "".join(chars)
            return normalized, corrections

        # Standard Indian plates
        # 1. State Code positions (0 and 1) should be letters
        for i in (0, 1):
            if chars[i].isdigit() and chars[i] in DIGIT_TO_LETTER:
                old = chars[i]
                chars[i] = DIGIT_TO_LETTER[old]
                corrections.append(f"Pos {i}: '{old}' -> '{chars[i]}'")

        # 2. Last 4 positions should be digits
        for i in range(len(chars) - 4, len(chars)):
            if chars[i].isalpha() and chars[i] in LETTER_TO_DIGIT:
                old = chars[i]
                chars[i] = LETTER_TO_DIGIT[old]
                corrections.append(f"Pos {i}: '{old}' -> '{chars[i]}'")

        # 3. RTO positions (chars 2 and 3) should usually be digits if length >= 9
        if len(chars) in (9, 10):
            for i in (2, 3):
                if chars[i].isalpha() and chars[i] in LETTER_TO_DIGIT:
                    old = chars[i]
                    chars[i] = LETTER_TO_DIGIT[old]
                    corrections.append(f"Pos {i}: '{old}' -> '{chars[i]}'")

        normalized = "".join(chars)
        return normalized, corrections

    @classmethod
    def validate(cls, text: str) -> dict[str, Any]:
        """
        Full validation pipeline: cleaning, confusion correction, and pattern matching.

        :param text: Raw OCR recognized string
        :return: Dict with validation status, format type, and normalization records
        """
        cleaned = cls.clean_raw_text(text)
        normalized, corrections = cls.normalize_ocr_confusions(cleaned)

        format_type = "unknown"
        is_valid = False
        is_known_state = False

        if RE_STANDARD_INDIAN.match(normalized):
            is_known_state = normalized[:2] in INDIAN_STATE_CODES
            if is_known_state:
                format_type = "standard_indian"
                is_valid = True
            else:
                format_type = "invalid_state_code"
                is_valid = False
        elif RE_BHARAT_SERIES.match(normalized):
            format_type = "bharat_series"
            is_valid = True
            is_known_state = True
        elif RE_FLEXIBLE_PLATE.match(normalized):
            is_known_state = normalized[:2] in INDIAN_STATE_CODES
            # Must contain both state prefix and at least 2 numeric digits
            has_digits = sum(1 for c in normalized[2:] if c.isdigit()) >= 2
            if is_known_state and has_digits:
                format_type = "general_plate"
                is_valid = True
            else:
                format_type = "invalid_format"
                is_valid = False
        elif RE_STANDARD_INDIAN.match(cleaned):
            # If original cleaned was already valid, revert to cleaned
            is_known_state = cleaned[:2] in INDIAN_STATE_CODES
            if is_known_state:
                format_type = "standard_indian"
                normalized = cleaned
                is_valid = True
            else:
                format_type = "invalid_state_code"
                is_valid = False

        return {
            "original": text,
            "cleaned": cleaned,
            "normalized": normalized,
            "is_valid": is_valid,
            "format_type": format_type,
            "is_known_state": is_known_state,
            "state_code": normalized[:2] if len(normalized) >= 2 else "",
            "corrections_applied": corrections,
        }
