"""Generates side-by-side comparison images and color-coded source issue overlays."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

# BGR colors for OpenCV overlays
_COLOR_MAP = {
    "green": (60, 180, 60),
    "yellow": (0, 200, 240),
    "red": (40, 40, 230),
    "gray": (150, 150, 150),
}


def _stack_vertical(images: list[np.ndarray], target_width: int) -> np.ndarray:
    resized: list[np.ndarray] = []
    for img in images:
        h, w = img.shape[:2]
        scale = target_width / max(1, w)
        nh = max(1, int(round(h * scale)))
        resized.append(cv2.resize(img, (target_width, nh), interpolation=cv2.INTER_AREA))
    sep = np.full((12, target_width, 3), 235, dtype=np.uint8)
    out = resized[0]
    for r in resized[1:]:
        out = np.vstack([out, sep, r])
    return out


class ComparisonGenerator:
    """Produces original region copies, annotated issue overlays, and side-by-side comparison PNGs."""

    def generate(
        self,
        source_crop_paths: list[str | Path],
        rendered_png_paths: list[str | Path],
        visual_validation: dict[str, Any],
        comparison_dir: str | Path,
        piece_label: str,
    ) -> dict[str, Any]:
        out_dir = Path(comparison_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        artifacts: dict[str, Any] = {
            "annotated_sources": [],
            "side_by_side": None,
            "suspect_measures": [],
        }

        src_imgs: list[tuple[str, np.ndarray]] = []
        for idx, sp in enumerate(source_crop_paths):
            img = cv2.imread(str(sp), cv2.IMREAD_COLOR)
            if img is not None:
                src_imgs.append((str(sp), img))

        # 1. Color-coded annotated source images (green / yellow / red / gray)
        by_src: dict[str, list[dict[str, Any]]] = {}
        for ms in visual_validation.get("measure_statuses", []):
            s_img = ms.get("source_image")
            if s_img and ms.get("source_bbox"):
                by_src.setdefault(s_img, []).append(ms)

        annotated_list: list[np.ndarray] = []
        for idx, (sp, img) in enumerate(src_imgs):
            overlay = img.copy()
            for ms in by_src.get(sp, []):
                x1, y1, x2, y2 = ms["source_bbox"]
                color = _COLOR_MAP.get(ms.get("color", "gray"), _COLOR_MAP["gray"])
                cv2.rectangle(overlay, (x1, y1), (x2, y2), color, 3)
                cv2.putText(
                    overlay,
                    f"M{ms['measure_number']}",
                    (x1 + 4, max(18, y1 + 18)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    color,
                    2,
                    cv2.LINE_AA,
                )
            blended = cv2.addWeighted(img, 0.72, overlay, 0.28, 0)
            ann_path = out_dir / f"annotated_source_{idx + 1:02d}.png"
            cv2.imwrite(str(ann_path), blended)
            artifacts["annotated_sources"].append(str(ann_path.resolve()))
            annotated_list.append(blended)

        # 2. Side-by-side comparison (left: annotated source, right: MuseScore render)
        ren_imgs = [
            cv2.imread(str(rp), cv2.IMREAD_COLOR)
            for rp in rendered_png_paths
        ]
        ren_imgs = [im for im in ren_imgs if im is not None]

        if annotated_list and ren_imgs:
            panel_w = 1100
            left = _stack_vertical(annotated_list, panel_w)
            right = _stack_vertical(ren_imgs, panel_w)
            max_h = max(left.shape[0], right.shape[0])
            if left.shape[0] < max_h:
                pad = np.full((max_h - left.shape[0], panel_w, 3), 255, dtype=np.uint8)
                left = np.vstack([left, pad])
            if right.shape[0] < max_h:
                pad = np.full((max_h - right.shape[0], panel_w, 3), 255, dtype=np.uint8)
                right = np.vstack([right, pad])
            divider = np.full((max_h, 16, 3), 210, dtype=np.uint8)
            header = np.full((48, panel_w * 2 + 16, 3), 245, dtype=np.uint8)
            cv2.putText(
                header,
                f"ORIGINAL ({piece_label})  [Green=Consistent Yellow=Review Red=Conflict Gray=Unverified]",
                (16, 32),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.62,
                (30, 30, 30),
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                header,
                "MUSESCORE RENDERED SCORE",
                (panel_w + 32, 32),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (30, 30, 30),
                2,
                cv2.LINE_AA,
            )
            combined = np.vstack([header, np.hstack([left, divider, right])])
            sbs_path = out_dir / "side_by_side.png"
            cv2.imwrite(str(sbs_path), combined)
            artifacts["side_by_side"] = str(sbs_path.resolve())

        # 3. Local suspect measure crops (for red/yellow measures)
        suspect_count = 0
        for ms in visual_validation.get("measure_statuses", []):
            if ms.get("color") not in ("red", "yellow"):
                continue
            if suspect_count >= 12:
                break
            sb = ms.get("source_bbox")
            rb = ms.get("rendered_bbox")
            s_path = ms.get("source_image")
            r_path = ms.get("rendered_image")
            if not (sb and rb and s_path and r_path):
                continue
            s_im = cv2.imread(s_path, cv2.IMREAD_COLOR)
            r_im = cv2.imread(r_path, cv2.IMREAD_COLOR)
            if s_im is None or r_im is None:
                continue
            sc = s_im[max(0, sb[1] - 20) : sb[3] + 20, max(0, sb[0] - 10) : sb[2] + 10]
            rc = r_im[max(0, rb[1] - 20) : rb[3] + 20, max(0, rb[0] - 10) : rb[2] + 10]
            if sc.size == 0 or rc.size == 0:
                continue
            tw = 420
            sc_r = cv2.resize(sc, (tw, max(1, int(sc.shape[0] * tw / max(1, sc.shape[1])))))
            rc_r = cv2.resize(rc, (tw, max(1, int(rc.shape[0] * tw / max(1, rc.shape[1])))))
            mh = max(sc_r.shape[0], rc_r.shape[0])
            if sc_r.shape[0] < mh:
                sc_r = np.vstack([sc_r, np.full((mh - sc_r.shape[0], tw, 3), 255, dtype=np.uint8)])
            if rc_r.shape[0] < mh:
                rc_r = np.vstack([rc_r, np.full((mh - rc_r.shape[0], tw, 3), 255, dtype=np.uint8)])
            pair = np.hstack([sc_r, np.full((mh, 12, 3), 200, dtype=np.uint8), rc_r])
            out_m = out_dir / f"suspect_measure_{ms['measure_number']}.png"
            cv2.imwrite(str(out_m), pair)
            artifacts["suspect_measures"].append(str(out_m.resolve()))
            suspect_count += 1

        return artifacts
