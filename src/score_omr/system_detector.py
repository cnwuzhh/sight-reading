"""System grouping: clusters staves into musical systems using left connectors, spanning barlines, and spacing."""

from __future__ import annotations

import cv2
import numpy as np

from .models.system import StaffInfo, SystemInfo


def _has_vertical_connector(
    bw_inv: np.ndarray, upper: StaffInfo, lower: StaffInfo
) -> tuple[bool, bool]:
    """Check if upper and lower staves share a left system line/brace/bracket or spanning barlines."""
    h, w = bw_inv.shape[:2]
    y1 = max(0, int(round(upper.y_bottom)))
    y2 = min(h, int(round(lower.y_top)))
    if y2 <= y1 + 2:
        return True, True

    gap_h = y2 - y1
    # 1. Left connector (system barline / brace / bracket) near x_start
    x_ref = min(upper.x_start, lower.x_start)
    lx1 = max(0, x_ref - max(25, int(upper.staff_space * 3.0)))
    lx2 = min(w, x_ref + max(12, int(upper.staff_space * 1.5)))
    left_roi = bw_inv[y1:y2, lx1:lx2]
    left_col_fill = (left_roi > 0).mean(axis=0) if left_roi.size else np.array([0.0])
    has_left_conn = bool(left_col_fill.max() >= 0.72)

    # 2. Spanning internal barlines between upper and lower staves
    spanning_hits = 0
    tol = max(6, int(round(upper.staff_space * 0.7)))
    for bx in upper.barline_xs:
        # Check if lower staff has aligned barline
        if any(abs(bx - lbx) <= tol for lbx in lower.barline_xs):
            rx1 = max(0, bx - 3)
            rx2 = min(w, bx + 4)
            mid_roi = bw_inv[y1:y2, rx1:rx2]
            if mid_roi.size and (mid_roi > 0).any(axis=1).mean() >= 0.65:
                spanning_hits += 1

    has_spanning = spanning_hits >= 1
    _ = gap_h
    return has_left_conn, has_spanning


class SystemDetector:
    """Groups detected staves into systems without splitting piano grand staves or ensemble scores."""

    def detect(self, gray: np.ndarray, staves: list[StaffInfo], page_id: str) -> list[SystemInfo]:
        if not staves:
            return []

        inv = 255 - gray
        _, bw_inv = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # Group adjacent staves that belong to the same system
        groups: list[list[StaffInfo]] = [[staves[0]]]
        group_flags: list[tuple[bool, bool]] = [(False, False)]

        for prev_s, cur_s in zip(staves[:-1], staves[1:]):
            # Different horizontal bands (e.g., side-by-side short examples)
            overlap_x = min(prev_s.x_end, cur_s.x_end) - max(prev_s.x_start, cur_s.x_start)
            min_w = max(1, min(prev_s.width, cur_s.width))
            if overlap_x < 0.5 * min_w:
                groups.append([cur_s])
                group_flags.append((False, False))
                continue

            gap = cur_s.y_top - prev_s.y_bottom
            ss = max(4.0, (prev_s.staff_space + cur_s.staff_space) * 0.5)
            has_left, has_span = _has_vertical_connector(bw_inv, prev_s, cur_s)

            # Belongs to same system if connected by left brace/bracket/barline or spanning barlines
            # and gap is within plausible inter-staff distance (< 14 staff spaces)
            if (has_left or has_span) and gap < ss * 14.0:
                groups[-1].append(cur_s)
                prev_l, prev_sp = group_flags[-1]
                group_flags[-1] = (prev_l or has_left, prev_sp or has_span)
            else:
                groups.append([cur_s])
                group_flags.append((False, False))

        systems: list[SystemInfo] = []
        for idx, (grp, (has_l, has_sp)) in enumerate(zip(groups, group_flags)):
            x_start = min(s.x_start for s in grp)
            x_end = max(s.x_end for s in grp)
            y_top = int(round(min(s.y_top for s in grp)))
            y_bottom = int(round(max(s.y_bottom for s in grp)))
            has_final = any(s.has_final_barline for s in grp)
            indent_ratio = grp[0].indent_ratio
            # Estimate measure count from barlines on top staff
            bar_count = len(grp[0].barline_xs)
            est_measures = max(1, bar_count - 1) if bar_count >= 2 else max(1, bar_count)
            is_ex = all(s.is_short_example for s in grp)

            systems.append(
                SystemInfo(
                    system_id=f"{page_id}_sys_{idx + 1:02d}",
                    page_id=page_id,
                    system_index=idx,
                    staves=grp,
                    x_start=x_start,
                    x_end=x_end,
                    y_top=y_top,
                    y_bottom=y_bottom,
                    has_left_brace_or_bracket=has_l,
                    has_spanning_barlines=has_sp,
                    has_final_barline=has_final,
                    indent_ratio=indent_ratio,
                    estimated_measure_count=est_measures,
                    is_example_candidate=is_ex,
                    region_type="example" if is_ex else "main_score",
                )
            )

        # Compute vertical gaps above each system
        gaps: list[float] = []
        for i in range(1, len(systems)):
            g = float(max(0, systems[i].y_top - systems[i - 1].y_bottom))
            systems[i].gap_above_px = g
            gaps.append(g)
        if systems:
            systems[0].gap_above_px = float(systems[0].y_top)
        med_gap = float(np.median(gaps)) if gaps else max(1.0, systems[0].mean_staff_space * 6.0)
        for i, sys_info in enumerate(systems):
            if i == 0:
                sys_info.gap_above_ratio = 1.0
            else:
                sys_info.gap_above_ratio = sys_info.gap_above_px / max(1.0, med_gap)

        return systems
