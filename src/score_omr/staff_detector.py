"""Staff line, barline, and final barline detection on preprocessed sheet music pages."""

from __future__ import annotations

import cv2
import numpy as np

from .models.system import StaffInfo


def _cluster_peaks(
    indices: np.ndarray, values: np.ndarray, min_gap: int = 3
) -> list[tuple[float, float]]:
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
    bw_inv: np.ndarray,
    y_top: float,
    y_bottom: float,
    x_start: int,
    x_end: int,
    staff_space: float,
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
    col_fill = (roi > 0).mean(axis=0)
    bar_cols = np.where(col_fill >= 0.72)[0]
    if bar_cols.size == 0:
        return [], False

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

    max_bar_w = max(10, int(round(staff_space * 1.1)))
    bar_runs = [(s, e) for (s, e) in runs if (e - s + 1) <= max_bar_w]
    bar_xs = [xs + (s + e) // 2 for (s, e) in bar_runs]

    # Check for final double barline near right end of staff (thin line + thick line)
    has_final = False
    if len(bar_runs) >= 2:
        (s1, e1), (s2, e2) = bar_runs[-2], bar_runs[-1]
        w1 = e1 - s1 + 1
        w2 = e2 - s2 + 1
        gap = s2 - e1
        right_dist = (xe - xs) - e2
        if right_dist <= max(30, int(staff_space * 3.5)):
            if 1 <= gap <= max(20, int(staff_space * 2.0)) and (
                w2 >= max(w1 + 1, int(staff_space * 0.25)) or w2 >= 5
            ):
                has_final = True

    return bar_xs, has_final


def _extract_5line_staves_from_peaks(
    peaks: list[tuple[float, float]],
    horiz_mask: np.ndarray,
    bw_inv: np.ndarray,
    page_id: str,
    x_offset: int,
    y_offset: int,
    min_width_px: int,
) -> list[StaffInfo]:
    """Group y-peaks into 5-line staves within a vertical/horizontal band."""
    if len(peaks) < 5:
        return []
    h_band, w_band = horiz_mask.shape[:2]
    ys = [p[0] for p in peaks]
    staves: list[StaffInfo] = []
    used = [False] * len(ys)
    i = 0
    while i <= len(ys) - 5:
        if used[i]:
            i += 1
            continue
        base_d = ys[i + 1] - ys[i]
        if base_d < 4.0 or base_d > max(45.0, h_band * 0.04):
            i += 1
            continue
        group = [i, i + 1]
        for _ in range(3):
            target = ys[group[-1]] + base_d
            best_j = None
            best_err = max(2.2, base_d * 0.34)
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
            diffs = [ys[group[k + 1]] - ys[group[k]] for k in range(len(group) - 1)]
            base_d = float(np.median(diffs))

        if len(group) == 5:
            y_lines_local = [ys[idx] for idx in group]
            diffs = [y_lines_local[k + 1] - y_lines_local[k] for k in range(4)]
            ss = float(np.median(diffs))
            if max(abs(d - ss) for d in diffs) <= max(2.5, ss * 0.28):
                for idx in group:
                    used[idx] = True
                yt = max(0, int(round(y_lines_local[0])) - 2)
                yb = min(h_band, int(round(y_lines_local[-1])) + 3)
                col_active = (horiz_mask[yt:yb, :] > 0).sum(axis=0) >= 2
                xs_arr = np.where(col_active)[0]
                if xs_arr.size >= min_width_px:
                    x_start = int(xs_arr[0]) + x_offset
                    x_end = int(xs_arr[-1]) + x_offset
                    y_lines = [y + y_offset for y in y_lines_local]
                    bar_xs, has_final = _detect_barlines_for_staff(
                        bw_inv, y_lines[0], y_lines[-1], x_start, x_end, ss
                    )
                    staves.append(
                        StaffInfo(
                            staff_id="",
                            page_id=page_id,
                            y_lines=y_lines,
                            x_start=x_start,
                            x_end=x_end,
                            staff_space=ss,
                            barline_xs=bar_xs,
                            has_final_barline=has_final,
                        )
                    )
                    i = group[-1] + 1
                    continue
        i += 1
    return staves


class StaffDetector:
    """Detects 5-line staves robustly across flat scans and slightly curved book photographs.

    Uses multi-strip horizontal projection (3 overlapping vertical strips) so gently curved
    or perspective-tilted staves from camera photos are never missed by a single full-width projection.
    """

    def detect(self, gray: np.ndarray, page_id: str) -> list[StaffInfo]:
        h, w = gray.shape[:2]
        if h < 100 or w < 100:
            return []

        # Adaptive threshold handles uneven lighting / yellowed paper better than global Otsu
        block = max(21, (min(h, w) // 40) | 1)
        bw_inv = cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            block,
            10,
        )

        # Short horizontal opening kernel tolerates ~2-3 deg local curvature while removing noteheads
        k_w = max(18, int(w * 0.022))
        horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_w, 1))
        horiz = cv2.morphologyEx(bw_inv, cv2.MORPH_OPEN, horiz_kernel)

        # Detect staves in narrow vertical strips (5 overlapping strips) so curved book photos
        # stay locally nearly horizontal within each strip (~18% page width).
        strips = [
            (0, w, 0.14, max(40, int(w * 0.12))),
            (int(w * 0.06), int(w * 0.28), 0.26, max(24, int(w * 0.06))),
            (int(w * 0.24), int(w * 0.46), 0.26, max(24, int(w * 0.06))),
            (int(w * 0.42), int(w * 0.64), 0.26, max(24, int(w * 0.06))),
            (int(w * 0.60), int(w * 0.82), 0.26, max(24, int(w * 0.06))),
            (int(w * 0.74), int(w * 0.96), 0.26, max(24, int(w * 0.06))),
        ]

        candidates: list[StaffInfo] = []
        for sx1, sx2, thr, min_w in strips:
            sub_h = horiz[:, sx1:sx2]
            row_proj = (sub_h > 0).mean(axis=1)
            cand_rows = np.where(row_proj >= thr)[0]
            peaks = _cluster_peaks(cand_rows, row_proj, min_gap=2)
            found = _extract_5line_staves_from_peaks(
                peaks, sub_h, bw_inv, page_id, x_offset=sx1, y_offset=0, min_width_px=min_w
            )
            candidates.extend(found)

        if not candidates:
            return []

        # Deduplicate overlapping staff detections from different strips and compute full horizontal extent
        candidates.sort(key=lambda s: s.y_top)
        merged: list[StaffInfo] = []
        for cand in candidates:
            matched = False
            for existing in merged:
                ov = min(existing.y_bottom, cand.y_bottom) - max(existing.y_top, cand.y_top)
                min_h = max(1.0, min(existing.height, cand.height))
                if ov >= 0.45 * min_h:
                    # Merge horizontal span and keep full-page y_lines from wider strip
                    if cand.width > existing.width:
                        existing.y_lines = cand.y_lines
                        existing.staff_space = cand.staff_space
                    existing.x_start = min(existing.x_start, cand.x_start)
                    existing.x_end = max(existing.x_end, cand.x_end)
                    matched = True
                    break
            if not matched:
                merged.append(cand)

        # Refine full x_start / x_end and barlines on the complete horiz mask for each merged staff
        refined: list[StaffInfo] = []
        for idx, s in enumerate(merged):
            # Allow larger vertical tolerance for slightly tilted/curved staves when finding horizontal extent
            pad_y = max(8, int(round(s.staff_space * 2.2)))
            yt = max(0, int(round(s.y_top)) - pad_y)
            yb = min(h, int(round(s.y_bottom)) + pad_y)
            col_active = (horiz[yt:yb, :] > 0).sum(axis=0) >= 2
            xs_arr = np.where(col_active)[0]
            if xs_arr.size < max(40, int(w * 0.14)):
                continue
            # Trim isolated noise specks on left/right using 1D closing
            mask_1d = col_active.astype(np.uint8).reshape(1, -1)
            closed_1d = cv2.morphologyEx(
                mask_1d, cv2.MORPH_CLOSE, np.ones((1, max(15, int(s.staff_space * 3.0))), np.uint8)
            )[0]
            best_run = (int(xs_arr[0]), int(xs_arr[-1]))
            best_len = 0
            cur_s = None
            for col_i, val in enumerate(closed_1d):
                if val and cur_s is None:
                    cur_s = col_i
                elif not val and cur_s is not None:
                    if col_i - cur_s > best_len:
                        best_len = col_i - cur_s
                        best_run = (cur_s, col_i - 1)
                    cur_s = None
            if cur_s is not None and (w - cur_s) > best_len:
                best_run = (cur_s, w - 1)

            x_start, x_end = best_run
            if x_end - x_start < max(60, int(w * 0.18)):
                continue

            # For final barline detection on curved staves, use local y-band at the right end of the staff
            right_band_x1 = max(x_start, x_end - max(80, int(s.staff_space * 8.0)))
            right_sub = horiz[yt:yb, right_band_x1 : x_end + 1]
            r_proj = (right_sub > 0).mean(axis=1)
            r_rows = np.where(r_proj >= 0.25)[0]
            if r_rows.size >= 5:
                local_yt = float(yt + r_rows[0])
                local_yb = float(yt + r_rows[-1])
                if 2.5 * s.staff_space <= (local_yb - local_yt) <= 6.5 * s.staff_space:
                    bar_xs, _ = _detect_barlines_for_staff(
                        bw_inv, s.y_top, s.y_bottom, x_start, x_end, s.staff_space
                    )
                    _, has_final = _detect_barlines_for_staff(
                        bw_inv, local_yt, local_yb, right_band_x1, x_end, s.staff_space
                    )
                else:
                    bar_xs, has_final = _detect_barlines_for_staff(
                        bw_inv, s.y_top, s.y_bottom, x_start, x_end, s.staff_space
                    )
            else:
                bar_xs, has_final = _detect_barlines_for_staff(
                    bw_inv, s.y_top, s.y_bottom, x_start, x_end, s.staff_space
                )
            refined.append(
                StaffInfo(
                    staff_id=f"{page_id}_staff_{len(refined) + 1:02d}",
                    page_id=page_id,
                    y_lines=s.y_lines,
                    x_start=x_start,
                    x_end=x_end,
                    staff_space=s.staff_space,
                    barline_xs=bar_xs,
                    has_final_barline=has_final,
                )
            )

        if not refined:
            return []

        widths = [s.width for s in refined]
        max_w = max(widths)
        full_staves = [s for s in refined if s.width >= 0.72 * max_w]
        ref_left = (
            float(np.median([s.x_start for s in full_staves]))
            if full_staves
            else float(min(s.x_start for s in refined))
        )
        for s in refined:
            s.indent_ratio = max(0.0, (s.x_start - ref_left) / max(1.0, float(max_w)))
            s.is_short_example = s.width < 0.65 * max_w

        return refined
