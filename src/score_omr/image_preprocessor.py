"""Adaptive image preprocessing and quality assessment for sheet music scans and photos."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import Config
from .models.page import ImageQualityMetrics, Page, PreprocessingTransform


def _load_bgr_with_exif(image_path: str | Path) -> tuple[np.ndarray, int]:
    with Image.open(image_path) as im:
        exif = im.getexif()
        orientation = exif.get(274, 1) if exif else 1
        rot = {3: 180, 6: 90, 8: 270}.get(orientation, 0)
        im_t = ImageOps.exif_transpose(im).convert("RGB")
        rgb = np.array(im_t)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return bgr, rot


def estimate_staff_space_px(gray: np.ndarray) -> float | None:
    """Estimate vertical staff line spacing (in pixels) via autocorrelation of horizontal projection."""
    h, w = gray.shape[:2]
    if h < 100 or w < 100:
        return None
    inv = 255 - gray
    _, bw = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Isolate horizontal strokes (staff lines)
    k_w = max(25, w // 20)
    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_w, 1))
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, horiz_kernel)
    proj = horiz.mean(axis=1).astype(np.float64)
    if proj.max() < 2.0:
        return None
    proj = proj - proj.mean()
    corr = np.correlate(proj, proj, mode="full")[len(proj) - 1 :]
    min_lag = max(4, int(h * 0.0025))
    max_lag = min(len(corr) - 1, max(40, int(h * 0.03)))
    if max_lag <= min_lag:
        return None
    window = corr[min_lag:max_lag]
    if window.size == 0 or window.max() <= 0:
        return None
    best_lag = int(np.argmax(window)) + min_lag
    return float(best_lag)


def estimate_skew_angle(gray: np.ndarray, max_angle: float = 12.0) -> float:
    """Estimate page skew angle (degrees) using Hough lines on dark strokes."""
    h, w = gray.shape[:2]
    inv = 255 - gray
    _, bw = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    lines = cv2.HoughLinesP(
        bw,
        rho=1,
        theta=np.pi / 720.0,
        threshold=max(40, w // 12),
        minLineLength=max(50, w // 7),
        maxLineGap=15,
    )
    if lines is None:
        return 0.0
    lines_2d = np.asarray(lines).reshape(-1, 4)
    angles: list[float] = []
    weights: list[float] = []
    for line in lines_2d:
        x1, y1, x2, y2 = line
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0:
            continue
        ang = math.degrees(math.atan2(dy, dx))
        if abs(ang) <= max_angle:
            angles.append(ang)
            weights.append(math.hypot(dx, dy))
    if not angles:
        return 0.0
    # Weighted median
    order = np.argsort(angles)
    s_ang = np.array(angles)[order]
    s_w = np.array(weights)[order]
    cum = np.cumsum(s_w)
    idx = int(np.searchsorted(cum, cum[-1] * 0.5))
    return float(s_ang[min(idx, len(s_ang) - 1)])


def assess_image_quality(bgr: np.ndarray, config: Config) -> ImageQualityMetrics:
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_std = float(gray.std())
    mean_brightness = float(gray.mean())

    # Background uniformity via coarse downsampled blocks
    small = cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA)
    bg_uniformity = float(1.0 - min(1.0, small.std() / 128.0))

    # Yellow paper cast: positive b* channel in CIE LAB
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    b_chan = lab[:, :, 2].astype(np.float32) - 128.0
    yellow_cast = float(max(0.0, np.percentile(b_chan, 75)) / 40.0)

    # Bleedthrough heuristic: fraction of mid-gray pixels between ink and paper
    p90 = np.percentile(gray, 90)
    p10 = np.percentile(gray, 10)
    mid_low = p10 + 0.25 * max(1.0, p90 - p10)
    mid_high = p10 + 0.72 * max(1.0, p90 - p10)
    bleed_score = float(np.mean((gray >= mid_low) & (gray <= mid_high)))

    skew = estimate_skew_angle(gray, float(config.get("preprocessing.deskew_max_angle", 12.0)))
    staff_space = estimate_staff_space_px(gray)

    warnings: list[str] = []
    min_ss = float(config.get("preprocessing.min_recommended_staff_space_px", 8.0))
    if w < 800 or h < 800:
        warnings.append(f"Low pixel dimensions ({w}x{h}); small musical symbols may be unreliable.")
    if blur_var < 60.0:
        warnings.append(f"Image appears blurry (Laplacian variance={blur_var:.1f}).")
    if contrast_std < 22.0:
        warnings.append(f"Low contrast (std={contrast_std:.1f}).")
    if yellow_cast > 0.25:
        warnings.append("Yellowed paper background detected.")
    if abs(skew) > 1.0:
        warnings.append(f"Page skew detected ({skew:.2f} deg).")
    if staff_space is not None and staff_space < min_ss:
        warnings.append(
            f"Estimated staff space ({staff_space:.1f}px) is below recommended {min_ss:.1f}px."
        )

    if (w < 600 or h < 600) or blur_var < 30.0 or contrast_std < 12.0:
        grade = "poor"
    elif warnings:
        grade = "fair"
    else:
        grade = "good"

    return ImageQualityMetrics(
        width=w,
        height=h,
        blur_laplacian_var=blur_var,
        contrast_std=contrast_std,
        mean_brightness=mean_brightness,
        background_uniformity=bg_uniformity,
        yellow_cast_score=yellow_cast,
        bleedthrough_score=bleed_score,
        skew_angle_deg=skew,
        estimated_staff_space_px=staff_space,
        quality_grade=grade,
        warnings=warnings,
    )


def _rotate_bound_white(image: np.ndarray, angle_deg: float) -> np.ndarray:
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    border = (255, 255, 255) if image.ndim == 3 else 255
    return cv2.warpAffine(
        image,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border,
    )


def _detect_perspective_quad(bgr: np.ndarray) -> np.ndarray | None:
    """Detect outer page quad for camera photos with dark borders."""
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Only trigger perspective correction if image borders are significantly darker than center
    border_vals = np.concatenate(
        [gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]]
    )
    center_val = np.median(gray[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4])
    if np.median(border_vals) > center_val - 45:
        return None

    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contours = sorted(contours, key=cv2.contourArea, reverse=True)
    img_area = h * w
    for cnt in contours[:5]:
        area = cv2.contourArea(cnt)
        if area < 0.45 * img_area or area > 0.98 * img_area:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) == 4:
            pts = approx.reshape(4, 2).astype(np.float32)
            return pts
    return None


def _order_quad(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _warp_perspective(bgr: np.ndarray, quad: np.ndarray) -> tuple[np.ndarray, list[list[float]]]:
    rect = _order_quad(quad)
    (tl, tr, br, bl) = rect
    width_a = np.linalg.norm(br - bl)
    width_b = np.linalg.norm(tr - tl)
    max_w = max(1, int(max(width_a, width_b)))
    height_a = np.linalg.norm(tr - br)
    height_b = np.linalg.norm(tl - bl)
    max_h = max(1, int(max(height_a, height_b)))
    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype=np.float32,
    )
    m = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(
        bgr,
        m,
        (max_w, max_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )
    return warped, m.tolist()


def _normalize_background_gray(
    bgr: np.ndarray,
    remove_yellow: bool = True,
    suppress_bleed: bool = False,
    staff_space_px: float | None = None,
) -> np.ndarray:
    """Remove yellow cast, uneven illumination, and optional bleedthrough while keeping fine symbols."""
    if remove_yellow:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        gray = lab[:, :, 0]
    else:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # Scale background estimation kernel to staff space (never blindly erode/dilate ink)
    ss = staff_space_px or 12.0
    bg_k = int(max(31, min(151, round(ss * 4.5))))
    if bg_k % 2 == 0:
        bg_k += 1

    # Estimate smooth paper illumination via large median/Gaussian blur on dilated bright envelope
    bg = cv2.GaussianBlur(gray, (bg_k, bg_k), 0)
    bg = np.maximum(bg, 1)
    normalized = np.clip((gray.astype(np.float32) / bg.astype(np.float32)) * 255.0, 0, 255).astype(
        np.uint8
    )

    if suppress_bleed:
        # Gentle white-point stretch to lift faint reverse-side bleedthrough to white
        p85 = float(np.percentile(normalized, 85))
        p5 = float(np.percentile(normalized, 5))
        if p85 > p5 + 15:
            stretched = (normalized.astype(np.float32) - p5) / (p85 - p5) * 255.0
            normalized = np.clip(stretched, 0, 255).astype(np.uint8)

    return normalized


class ImagePreprocessor:
    """Generates multi-candidate preprocessed images while preserving original inputs."""

    def __init__(self, config: Config):
        self.config = config

    def process_page(self, page: Page, work_dir: str | Path) -> Page:
        orig_path = Path(page.candidate_images["original"])
        out_dir = Path(work_dir) / "preprocessed" / page.page_id
        out_dir.mkdir(parents=True, exist_ok=True)

        bgr, exif_rot = _load_bgr_with_exif(orig_path)
        orig_h, orig_w = bgr.shape[:2]
        quality = assess_image_quality(bgr, self.config)
        page.quality = quality

        transform = PreprocessingTransform(
            exif_rotation_deg=exif_rot,
            original_size=(orig_w, orig_h),
        )
        if exif_rot:
            transform.operations.append(f"exif_rotate_{exif_rot}")

        if not self.config.get("preprocessing.enabled", True):
            transform.processed_size = (orig_w, orig_h)
            page.transform = transform
            page.candidate_images["enhanced"] = str(orig_path)
            return page

        working = bgr.copy()

        # 1. Perspective correction (auto)
        persp_mode = str(self.config.get("preprocessing.perspective_correction", "auto"))
        if persp_mode in ("auto", "true", "True"):
            quad = _detect_perspective_quad(working)
            if quad is not None:
                working, pmat = _warp_perspective(working, quad)
                transform.perspective_matrix = pmat
                transform.operations.append("perspective_correction")

        # 2. Deskew
        if self.config.get("preprocessing.deskew", True):
            gray_tmp = cv2.cvtColor(working, cv2.COLOR_BGR2GRAY)
            skew = estimate_skew_angle(
                gray_tmp, float(self.config.get("preprocessing.deskew_max_angle", 12.0))
            )
            if abs(skew) >= 0.15:
                working = _rotate_bound_white(working, skew)
                transform.deskew_angle_deg = skew
                transform.operations.append(f"deskew_{skew:.2f}deg")

        # 3. Grayscale & background equalization
        remove_yellow = bool(self.config.get("preprocessing.remove_yellow_background", True))
        bleed_mode = str(self.config.get("preprocessing.suppress_bleedthrough", "auto"))
        suppress_bleed = (
            bleed_mode in ("true", "True")
            or (bleed_mode == "auto" and quality.bleedthrough_score > 0.14)
        )
        gray_norm = _normalize_background_gray(
            working,
            remove_yellow=remove_yellow,
            suppress_bleed=suppress_bleed,
            staff_space_px=quality.estimated_staff_space_px,
        )
        if remove_yellow:
            transform.operations.append("remove_yellow_lab_L")
        transform.operations.append("background_illumination_equalization")
        if suppress_bleed:
            transform.operations.append("bleedthrough_suppression")

        # 4. Gentle contrast-enhanced grayscale (preserves fine dots, stems, ledger lines)
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        enhanced_gray = clahe.apply(gray_norm)
        # Blend 70% normalized + 30% CLAHE to avoid amplifying paper grain
        enhanced_gray = cv2.addWeighted(gray_norm, 0.7, enhanced_gray, 0.3, 0)

        # 5. Adaptive binarization candidate (block size scaled to staff space)
        ss = quality.estimated_staff_space_px or 12.0
        block_size = int(max(15, min(61, round(ss * 2.5))))
        if block_size % 2 == 0:
            block_size += 1
        binary = cv2.adaptiveThreshold(
            gray_norm,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block_size,
            10,
        )

        # Save candidates atomically
        gray_path = out_dir / "grayscale.png"
        enh_path = out_dir / "enhanced.png"
        bin_path = out_dir / "binary.png"

        cv2.imwrite(str(gray_path), gray_norm)
        cv2.imwrite(str(enh_path), enhanced_gray)
        cv2.imwrite(str(bin_path), binary)

        proc_h, proc_w = enhanced_gray.shape[:2]
        transform.processed_size = (proc_w, proc_h)
        page.transform = transform
        page.width = proc_w
        page.height = proc_h

        # Re-estimate staff space on deskewed grayscale
        ss_after = estimate_staff_space_px(gray_norm)
        if ss_after is not None:
            quality.estimated_staff_space_px = ss_after

        page.candidate_images["grayscale"] = str(gray_path.resolve())
        page.candidate_images["enhanced"] = str(enh_path.resolve())
        page.candidate_images["binary"] = str(bin_path.resolve())
        return page
