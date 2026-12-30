"""Staff line, barline, and final barline detection on preprocessed sheet music pages."""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

from .models.system import StaffInfo


def _cluster_peaks(indices: np.ndarray, values: np.ndarray, min_gap: int = 3) -> list[tuple[float, float]]:
    if indices.size == 0:
        return []
    clusters: list[list[int]] = [[int(indices[0])]]
    for idx in indices[1:]:
        idx_i = int(idx)
        if idx_i - clusters[-1][-1] <= min_gap:
            clusters[-1].append(idx_i)
        else:
            clusters.append([idx_i])
    peaks: list[tuple[float, float]] = []
    for cl in clusters:
        w = values[cl].astype(np.float64)
        center = float(np.sum(np.array(cl) * w) / max(1e-6, np.sum(w)))
        peaks.append((center, float(np.max(w))))
    return peaks


def _detect_barlines_for_staff(
    bw_inv: np.ndarray, y_top: float, y_bottom: float, x_start: int, x_end: int, staff_space: float
) -> tuple[list[int], bool]:
    """Detect vertical barlines and potential final double barline (thin + thick) on a staff."""
    h, w = bw_inv.shape[:2]
    yt = max(0, int(round(y_top)))
    yb = min(h, int(round(y_bottom)) + 1)
    xs = max(0, x_start)
    xe = min(w, x_end)
    if yb - yt < 8 or xe - xs < 20:
        return [], False

    roi = bw_inv[yt:yb, xs:xe]
    staff_h = yb - yt
    # A barline fills nearly the full vertical span of the 5-line staff
    col_fill = (roi > 0).mean(axis=0)
    bar_cols = np.where(col_fill >= 0.78)[0]
    if bar_cols.size == 0:
        return [], False

    # Group contiguous columns into barline runs
    runs: list[tuple[int, int]] = []
    start = int(bar_cols[0])
    prev = start
    for c in bar_cols[1:]:
        ci = int(c)
        if ci == prev + 1:
            prev = ci
        else:
            runs.append((start, prev))
            start = ci
            prev = ci
    runs.append((start, prev))

    # Filter out overly wide blobs (e.g., filled clusters) and keep barline candidates
    max_bar_w = max(8, int(round(staff_space * 0.9)))
    bar_runs = [(s, e) for (s, e) in runs if (e - s + 1) <= max_bar_w]
    bar_xs = [xs + (s + e) // 2 for (s, e) in bar_runs]

    # Check for final double barline near right end of staff: thin line followed closely by thicker line
    has_final = False
    if len(bar_runs) >= 2:
        (s1, e1), (s2, e2) = bar_runs[-2], bar_runs[-1]
        w1 = e1 - s1 + 1
        w2 = e2 - s2 + 1
        gap = s2 - e1
        right_dist = (xe - xs) - e2
        if right_dist <= max(25, int(staff_space * 3.0)):
            if 1 <= gap <= max(18, int(staff_space * 1.8)) and w2 >= max(w1 + 1, int(staff_space * 0.28)):
                has_final = True

    return bar_xs, has_final


class StaffDetector:
    """Detects 5-line staves using horizontal morphological filtering and geometric validation."""

    def detect(self, gray: np.ndarray, page_id: str) -> list[StaffInfo]:
        h, w = gray.shape[:2]
        if h < 100 or w < 100:
            return []

        inv = 255 - gray
        _, bw_inv = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # Horizontal morphological opening isolates staff lines even if notes cross them
        k_w = max(25, int(w * 0.045))
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_w, 1))
        horiz = cv2.morphologyEx(bw_inv, cv2.MORPH_OPEN, horiz_kernel)

        row_proj = (horiz > 0).mean(axis=1)
        # Candidate rows where at least 15% of page width contains long horizontal strokes
        cand_rows = np.where(row_proj >= 0.14)[0]
        peaks = _cluster_peaks(cand_rows, row_proj, min_gap=2)
        if len(peaks) < 5:
            return []

        ys = [p[0] for p in peaks]
        # Group peaks into 5-line staves with consistent inter-line spacing
        staves: list[StaffInfo] = []
        used = [False] * len(ys)
        i = 0
        staff_idx = 0
        while i <= len(ys) - 5:
            if used[i]:
                i += 1
                continue
            group = [i]
            # Try to greedily extend 4 steps with consistent spacing
            base_d = ys[i + 1] - ys[i]
            if base_d < 4.0 or base_d > max(45.0, h * 0.035):
                i += 1
                continue
            cur = i + 1
            group.append(cur)
            for _ in range(3):
                target = ys[group[-1]] + base_d
                best_j = None
                best_err = base_d * 0.32
                for j in range(group[-1] + 1, min(len(ys), group[-1] + 6)):
                    if used[j]:
                        continue
                    err = abs(ys[j] - target)
                    if err < best_err:
                        best_err = err
                        best_j = j
                if best_j is None:
                    break
                group.append(best_j)
                # Refine base_d incrementally
                diffs = [ys[group[k + 1]] - ys[group[k]] for k in range(len(group) - 1)]
                base_d = float(np.median(diffs))

            if len(group) == 5:
                y_lines = [ys[idx] for idx in group]
                diffs = [y_lines[k + 1] - y_lines[k] for k in range(4)]
                ss = float(np.median(diffs))
                if max(abs(d - ss) for d in diffs) <= max(2.0, ss * 0.25):
                    for idx in group:
                        used[idx] = True
                    # Find horizontal extent of this staff on horiz mask
                    yt = max(0, int(round(y_lines[0])) - 2)
                    yb = min(h, int(round(y_lines[-1])) + 3)
                    col_active = (horiz[yt:yb, :] > 0).sum(axis=0) >= 2
                    xs_arr = np.where(col_active)[0]
                    if xs_arr.size >= max(40, int(w * 0.12)):
                        x_start = int(xs_arr[0])
                        x_end = int(xs_arr[-1])
                        bar_xs, has_final = _detect_barlines_for_staff(
                            bw_inv, y_lines[0], y_lines[-1], x_start, x_end, ss
                        )
                        staves.append(
                            StaffInfo(
                                staff_id=f"{page_id}_staff_{staff_idx + 1:02d}",
                                page_id=page_id,
                                y_lines=y_lines,
                                x_start=x_start,
                                x_end=x_end,
                                staff_space=ss,
                                barline_xs=bar_xs,
                                has_final_barline=has_final,
                            )
                        )
                        staff_idx += 1
                        i = group[-1] + 1
                        continue
            i += 1

        if not staves:
            return []

        # Compute indentation ratio relative to median left margin of full-width staves
        widths = [s.width for s in staves]
        max_w = max(widths)
        full_staves = [s for s in staves if s.width >= 0.72 * max_w]
        ref_left = float(np.median([s.x_start for s in full_staves])) if full_staves else float(
            min(s.x_start for s in staves)
        )
        for s in staves:
            s.indent_ratio = max(0.0, (s.x_start - ref_left) / max(1.0, float(max_w)))
            s.is_short_example = s.width < 0.55 * max_w

        return staves
