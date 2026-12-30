"""Page-level layout analysis: classifies pages, detects systems, headers, and example regions."""

from __future__ import annotations

import cv2
import numpy as np

from .config import Config
from .models.page import Page, Region
from .staff_detector import StaffDetector
from .system_detector import SystemDetector
from .text_recognizer import TextRecognizer


def _has_text_like_ink(gray: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    h, w = gray.shape[:2]
    x1, y1, x2, y2 = max(0, bbox[0]), max(0, bbox[1]), min(w, bbox[2]), min(h, bbox[3])
    if x2 - x1 < 20 or y2 - y1 < 10:
        return False
    roi = gray[y1:y2, x1:x2]
    dark_ratio = float(np.mean(roi < 180))
    return 0.005 <= dark_ratio <= 0.35


class PageAnalyzer:
    """Builds the Page -> Region -> System -> Staff hierarchy."""

    def __init__(self, config: Config):
        self.config = config
        self.staff_detector = StaffDetector()
        self.system_detector = SystemDetector()
        self.text_recognizer = TextRecognizer(config)

    def analyze_page(self, page: Page) -> Page:
        img_path = (
            page.candidate_images.get("grayscale")
            or page.candidate_images.get("enhanced")
            or page.candidate_images["original"]
        )
        gray = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            page.page_classification = "blank"
            return page

        h, w = gray.shape[:2]
        dark_ratio = float(np.mean(gray < 200))
        if dark_ratio < 0.003:
            page.page_classification = "blank"
            page.regions = [
                Region(
                    region_id=f"{page.page_id}_reg_01",
                    page_id=page.page_id,
                    region_type="blank",
                    bbox=(0, 0, w, h),
                    confidence=0.95,
                )
            ]
            return page

        staves = self.staff_detector.detect(gray, page.page_id)
        if not staves:
            page.page_classification = "text_only"
            page.regions = [
                Region(
                    region_id=f"{page.page_id}_reg_01",
                    page_id=page.page_id,
                    region_type="text",
                    bbox=(0, 0, w, h),
                    confidence=0.75,
                )
            ]
            return page

        systems = self.system_detector.detect(gray, staves, page.page_id)
        page.systems = systems
        page.page_classification = "score"

        # Detect header regions above each system and identify top pedagogical example blocks
        regions: list[Region] = []
        reg_idx = 0
        for i, sys_info in enumerate(systems):
            prev_bottom = systems[i - 1].y_bottom if i > 0 else 0
            ss = max(6.0, sys_info.mean_staff_space)
            band_top = max(prev_bottom + 2, sys_info.y_top - int(ss * 7.0))
            band_bottom = max(band_top, sys_info.y_top - int(ss * 0.8))
            header_bbox = (sys_info.x_start, band_top, sys_info.x_end, band_bottom)

            if band_bottom - band_top >= int(ss * 1.2) and _has_text_like_ink(gray, header_bbox):
                sys_info.header_bbox = header_bbox
                if self.config.get("segmentation.detect_titles", True) and self.text_recognizer.available:
                    sys_info.header_text = self.text_recognizer.recognize_crop(gray, header_bbox)
                reg_idx += 1
                regions.append(
                    Region(
                        region_id=f"{page.page_id}_reg_{reg_idx:02d}",
                        page_id=page.page_id,
                        region_type="title" if sys_info.header_text else "text",
                        bbox=header_bbox,
                        text=sys_info.header_text,
                        confidence=0.6,
                    )
                )

        # Detect pedagogical example systems (e.g., bowing/rhythm exercises at top of page)
        if self.config.get("segmentation.detect_examples", True) and len(systems) >= 3:
            self._mark_example_systems(systems)

        for sys_info in systems:
            reg_idx += 1
            regions.append(
                Region(
                    region_id=f"{page.page_id}_reg_{reg_idx:02d}",
                    page_id=page.page_id,
                    region_type=sys_info.region_type,
                    bbox=(sys_info.x_start, sys_info.y_top, sys_info.x_end, sys_info.y_bottom),
                    system_ids=[sys_info.system_id],
                    confidence=0.8,
                )
            )

        page.regions = regions
        return page

    def _mark_example_systems(self, systems: list) -> None:
        """Identify short/sparse or circled-number pedagogical examples separated from main score."""
        # Check median staff space and width of the lower systems (typically main piece)
        med_ss = float(np.median([s.mean_staff_space for s in systems]))
        med_width = float(np.median([s.x_end - s.x_start for s in systems]))

        for idx, sys_info in enumerate(systems):
            # Only consider top-of-page or clearly separated smaller/fragmented systems
            header_meta = TextRecognizer.classify_header_text(sys_info.header_text)
            if header_meta["has_circled_example_numbers"]:
                sys_info.is_example_candidate = True
                sys_info.region_type = "example"
                continue
            width = sys_info.x_end - sys_info.x_start
            if sys_info.mean_staff_space < med_ss * 0.80 and idx < len(systems) // 2:
                sys_info.is_example_candidate = True
                sys_info.region_type = "example"
            elif width < med_width * 0.62 and idx < len(systems) - 1:
                sys_info.is_example_candidate = True
                sys_info.region_type = "example"
