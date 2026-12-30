"""Optional OCR text recognition (Tesseract) for titles, piece numbers, tempo terms, and page numbers."""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import Config
from .environment import discover_tesseract

_TEMPO_TERMS = {
    "allegro",
    "moderato",
    "andante",
    "adagio",
    "largo",
    "lento",
    "presto",
    "vivace",
    "allegretto",
    "andantino",
    "maestoso",
    "grazioso",
    "cantabile",
    "marcato",
    "scherzando",
    "tempo",
}

_PIECE_NUM_RE = re.compile(
    r"(?:^|\s)(?:No\.?\s*\d+|Op\.?\s*\d+|Etude\s*\d+|第\s*[一二三四五六七八九十百\d]+\s*[首课曲章]|\d{1,3}\s*[\.\、])",
    re.IGNORECASE,
)

_CIRCLED_NUM_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳]")


class TextRecognizer:
    """Runs optional local Tesseract OCR on text regions above/around systems. Never replaces OMR."""

    def __init__(self, config: Config):
        self.config = config
        status = discover_tesseract(config)
        self.tesseract_path = status.path if status.found else None

    @property
    def available(self) -> bool:
        return self.tesseract_path is not None

    def recognize_crop(self, gray: np.ndarray, bbox: tuple[int, int, int, int]) -> str:
        if not self.tesseract_path:
            return ""
        h, w = gray.shape[:2]
        x1, y1, x2, y2 = bbox
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 - x1 < 15 or y2 - y1 < 10:
            return ""
        crop = gray[y1:y2, x1:x2]
        with tempfile.TemporaryDirectory(prefix="score_omr_ocr_") as tmp:
            img_p = Path(tmp) / "crop.png"
            cv2.imwrite(str(img_p), crop)
            cmd = [self.tesseract_path, str(img_p), "stdout", "--psm", "6"]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
                if proc.returncode == 0:
                    return " ".join(proc.stdout.strip().split())
            except Exception:
                return ""
        return ""

    @staticmethod
    def classify_header_text(text: str) -> dict[str, Any]:
        """Classify header text into piece number, tempo term, title, or example indicator."""
        clean = " ".join(text.strip().split())
        if not clean:
            return {
                "has_piece_number": False,
                "piece_number": None,
                "has_tempo": False,
                "tempo": None,
                "has_circled_example_numbers": False,
                "title_candidate": None,
            }
        has_circled = bool(_CIRCLED_NUM_RE.search(clean))
        m_num = _PIECE_NUM_RE.search(clean)
        piece_num = m_num.group(0).strip() if m_num else None

        words = re.findall(r"[A-Za-z]+", clean)
        tempo = None
        for w in words:
            if w.lower() in _TEMPO_TERMS:
                tempo = w
                break

        # Never treat bare fingering digits (e.g., "0 1 2 3 4") as piece numbers
        if re.fullmatch(r"[\d\s\-]+", clean):
            piece_num = None

        return {
            "has_piece_number": piece_num is not None,
            "piece_number": piece_num,
            "has_tempo": tempo is not None,
            "tempo": tempo,
            "has_circled_example_numbers": has_circled,
            "title_candidate": clean if (piece_num or tempo or len(clean) >= 4) and not has_circled else None,
        }
