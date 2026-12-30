"""Visual validator comparing source score regions against MuseScore-rendered pages at system/measure level."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .staff_detector import StaffDetector
from .system_detector import SystemDetector


def _extract_measure_boxes(gray: np.ndarray, page_id: str) -> tuple[list[dict[str, Any]], int, int]:
    """Detect systems, staves, and measure boxes on a score image."""
    staff_det = StaffDetector()
    sys_det = SystemDetector()
    staves = staff_det.detect(gray, page_id)
    systems = sys_det.detect(gray, staves, page_id)
    boxes: list[dict[str, Any]] = []
    m_counter = 0
    for sys_info in systems:
        top_staff = sys_info.staves[0]
        bars = sorted(set([sys_info.x_start] + top_staff.barline_xs + [sys_info.x_end]))
        # Merge nearly identical x positions
        merged_bars: list[int] = []
        min_w = max(18, int(sys_info.mean_staff_space * 2.0))
        for bx in bars:
            if not merged_bars or bx - merged_bars[-1] >= min_w:
                merged_bars.append(bx)
        for i in range(len(merged_bars) - 1):
            m_counter += 1
            boxes.append(
                {
                    "measure_index": m_counter,
                    "system_index": sys_info.system_index + 1,
                    "staff_count": sys_info.staff_count,
                    "bbox": [merged_bars[i], sys_info.y_top, merged_bars[i + 1], sys_info.y_bottom],
                }
            )
    return boxes, len(systems), len(staves)


def _measure_ink_signature(gray: np.ndarray, bbox: list[int]) -> tuple[float, np.ndarray]:
    """Compute normalized ink density and coarse vertical/horizontal profile for a measure crop."""
    h, w = gray.shape[:2]
    x1, y1, x2, y2 = max(0, bbox[0]), max(0, bbox[1]), min(w, bbox[2]), min(h, bbox[3])
    if x2 - x1 < 8 or y2 - y1 < 8:
        return 0.0, np.zeros(16, dtype=np.float32)
    roi = gray[y1:y2, x1:x2]
    inv = (roi < 180).astype(np.float32)
    density = float(inv.mean())
    resized = cv2.resize(inv, (16, 8), interpolation=cv2.INTER_AREA)
    profile = resized.mean(axis=0)
    norm = float(np.linalg.norm(profile))
    if norm > 1e-6:
        profile = profile / norm
    return density, profile


class VisualValidator:
    """Aligns original score crops with rendered PNGs by system/staff/measure and flags visual discrepancies."""

    def validate(
        self,
        source_crop_paths: list[str | Path],
        rendered_png_paths: list[str | Path],
        score_validation: dict[str, Any],
    ) -> dict[str, Any]:
        src_boxes_all: list[dict[str, Any]] = []
        src_systems_total = 0
        src_staves_total = 0
        for idx, sp in enumerate(source_crop_paths):
            g = cv2.imread(str(sp), cv2.IMREAD_GRAYSCALE)
            if g is None:
                continue
            boxes, n_sys, n_st = _extract_measure_boxes(g, f"src_{idx + 1}")
            for b in boxes:
                b["source_image"] = str(sp)
            src_boxes_all.extend(boxes)
            src_systems_total += n_sys
            src_staves_total += n_st

        ren_boxes_all: list[dict[str, Any]] = []
        ren_systems_total = 0
        ren_staves_total = 0
        for idx, rp in enumerate(rendered_png_paths):
            g = cv2.imread(str(rp), cv2.IMREAD_GRAYSCALE)
            if g is None:
                continue
            boxes, n_sys, n_st = _extract_measure_boxes(g, f"ren_{idx + 1}")
            for b in boxes:
                b["rendered_image"] = str(rp)
            ren_boxes_all.extend(boxes)
            ren_systems_total += n_sys
            ren_staves_total += n_st

        xml_measures = int(score_validation.get("summary", {}).get("measure_count", 0))
        duration_issue_measures = {
            str(iss.get("measure"))
            for iss in score_validation.get("issues", {}).get("duration_issues", [])
        }
        pitch_issue_measures = {
            str(iss.get("measure"))
            for iss in score_validation.get("issues", {}).get("pitch_issues", [])
        }

        if not rendered_png_paths or not ren_boxes_all:
            # Never mark unverified measures as green
            measure_statuses = [
                {
                    "measure_number": str(i + 1),
                    "status": "unverified",  # gray
                    "color": "gray",
                    "reason": "Rendered score PNG unavailable for visual verification.",
                }
                for i in range(max(xml_measures, len(src_boxes_all)))
            ]
            return {
                "executed": False,
                "visual_coverage_ratio": 0.0,
                "source_systems": src_systems_total,
                "rendered_systems": ren_systems_total,
                "source_staves": src_staves_total,
                "rendered_staves": ren_staves_total,
                "source_estimated_measures": len(src_boxes_all),
                "rendered_estimated_measures": len(ren_boxes_all),
                "xml_measures": xml_measures,
                "measure_statuses": measure_statuses,
                "discrepancies": ["Rendered PNG not available; visual verification skipped."],
            }

        # Cache loaded grayscale images
        img_cache: dict[str, np.ndarray] = {}

        def _get_img(p: str) -> np.ndarray:
            if p not in img_cache:
                img_cache[p] = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
            return img_cache[p]

        n_aligned = min(len(src_boxes_all), len(ren_boxes_all))
        n_total = max(xml_measures, len(src_boxes_all), len(ren_boxes_all))
        measure_statuses: list[dict[str, Any]] = []
        discrepancies: list[str] = []
        verified_count = 0

        for i in range(n_total):
            m_num = str(i + 1)
            if i < n_aligned:
                sb = src_boxes_all[i]
                rb = ren_boxes_all[i]
                sd, sp_prof = _measure_ink_signature(_get_img(sb["source_image"]), sb["bbox"])
                rd, rp_prof = _measure_ink_signature(_get_img(rb["rendered_image"]), rb["bbox"])
                cosine_sim = float(np.dot(sp_prof, rp_prof))
                density_diff = abs(sd - rd)
                verified_count += 1

                if m_num in duration_issue_measures or (cosine_sim < 0.45 and density_diff > 0.08):
                    status = "conflict"
                    color = "red"
                    reason = (
                        f"Measure {m_num}: structural/visual conflict "
                        f"(profile_sim={cosine_sim:.2f}, density_diff={density_diff:.3f})."
                    )
                    discrepancies.append(reason)
                elif m_num in pitch_issue_measures or cosine_sim < 0.68:
                    status = "uncertain"
                    color = "yellow"
                    reason = (
                        f"Measure {m_num}: visual/pitch check requires human review "
                        f"(profile_sim={cosine_sim:.2f})."
                    )
                else:
                    status = "consistent"
                    color = "green"
                    reason = f"Measure {m_num}: aligned visual profile consistent (sim={cosine_sim:.2f})."

                measure_statuses.append(
                    {
                        "measure_number": m_num,
                        "status": status,
                        "color": color,
                        "profile_similarity": round(cosine_sim, 3),
                        "source_bbox": sb["bbox"],
                        "source_image": sb["source_image"],
                        "rendered_bbox": rb["bbox"],
                        "rendered_image": rb["rendered_image"],
                        "reason": reason,
                    }
                )
            else:
                measure_statuses.append(
                    {
                        "measure_number": m_num,
                        "status": "unverified",
                        "color": "gray",
                        "reason": "Measure count mismatch between source layout and rendered output.",
                    }
                )

        if src_staves_total != ren_staves_total and src_staves_total > 0 and ren_staves_total > 0:
            discrepancies.append(
                f"Detected staff count differs: source={src_staves_total}, rendered={ren_staves_total}."
            )

        coverage = (verified_count / n_total) if n_total > 0 else 0.0
        return {
            "executed": True,
            "visual_coverage_ratio": round(coverage, 4),
            "source_systems": src_systems_total,
            "rendered_systems": ren_systems_total,
            "source_staves": src_staves_total,
            "rendered_staves": ren_staves_total,
            "source_estimated_measures": len(src_boxes_all),
            "rendered_estimated_measures": len(ren_boxes_all),
            "xml_measures": xml_measures,
            "consistent_count": sum(1 for m in measure_statuses if m["color"] == "green"),
            "uncertain_count": sum(1 for m in measure_statuses if m["color"] == "yellow"),
            "conflict_count": sum(1 for m in measure_statuses if m["color"] == "red"),
            "unverified_count": sum(1 for m in measure_statuses if m["color"] == "gray"),
            "measure_statuses": measure_statuses,
            "discrepancies": discrepancies,
        }
