"""Page, Region, ImageQualityMetrics, and PreprocessingTransform models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .system import SystemInfo


@dataclass
class ImageQualityMetrics:
    width: int
    height: int
    blur_laplacian_var: float
    contrast_std: float
    mean_brightness: float
    background_uniformity: float
    yellow_cast_score: float
    bleedthrough_score: float
    skew_angle_deg: float
    estimated_staff_space_px: float | None = None
    quality_grade: str = "unknown"  # good, fair, poor
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "blur_laplacian_var": round(self.blur_laplacian_var, 2),
            "contrast_std": round(self.contrast_std, 2),
            "mean_brightness": round(self.mean_brightness, 2),
            "background_uniformity": round(self.background_uniformity, 3),
            "yellow_cast_score": round(self.yellow_cast_score, 3),
            "bleedthrough_score": round(self.bleedthrough_score, 3),
            "skew_angle_deg": round(self.skew_angle_deg, 3),
            "estimated_staff_space_px": (
                round(self.estimated_staff_space_px, 2)
                if self.estimated_staff_space_px is not None
                else None
            ),
            "quality_grade": self.quality_grade,
            "warnings": self.warnings,
        }


@dataclass
class PreprocessingTransform:
    exif_rotation_deg: int = 0
    deskew_angle_deg: float = 0.0
    crop_box: tuple[int, int, int, int] | None = None  # (x1, y1, x2, y2)
    perspective_matrix: list[list[float]] | None = None
    original_size: tuple[int, int] = (0, 0)
    processed_size: tuple[int, int] = (0, 0)
    operations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "exif_rotation_deg": self.exif_rotation_deg,
            "deskew_angle_deg": round(self.deskew_angle_deg, 4),
            "crop_box": list(self.crop_box) if self.crop_box else None,
            "perspective_matrix": self.perspective_matrix,
            "original_size": list(self.original_size),
            "processed_size": list(self.processed_size),
            "operations": self.operations,
        }


@dataclass
class Region:
    region_id: str
    page_id: str
    region_type: str  # title, piece_number, tempo, composer, main_score, example, text, page_number, blank
    bbox: tuple[int, int, int, int]  # (x1, y1, x2, y2)
    text: str = ""
    confidence: float = 0.0
    system_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "region_id": self.region_id,
            "page_id": self.page_id,
            "region_type": self.region_type,
            "bbox": list(self.bbox),
            "text": self.text,
            "confidence": round(self.confidence, 3),
            "system_ids": self.system_ids,
        }


@dataclass
class Page:
    page_id: str
    document_id: str
    page_index: int  # 0-based order in document
    original_filename: str
    original_path: str
    sha256: str
    image_format: str
    width: int
    height: int
    pdf_page_number: int | None = None
    ocr_page_number: int | None = None
    perceptual_hash: str | None = None
    duplicate_of: str | None = None
    page_classification: str = "score"  # score, text_only, blank, cover_or_toc
    rotation_deg: int = 0
    quality: ImageQualityMetrics | None = None
    transform: PreprocessingTransform | None = None
    candidate_images: dict[str, str] = field(default_factory=dict)  # original, enhanced, grayscale, binary, dewarped
    regions: list[Region] = field(default_factory=list)
    systems: list[SystemInfo] = field(default_factory=list)
    ocr_blocks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_id": self.page_id,
            "document_id": self.document_id,
            "page_index": self.page_index,
            "original_filename": self.original_filename,
            "original_path": self.original_path,
            "sha256": self.sha256,
            "image_format": self.image_format,
            "width": self.width,
            "height": self.height,
            "pdf_page_number": self.pdf_page_number,
            "ocr_page_number": self.ocr_page_number,
            "perceptual_hash": self.perceptual_hash,
            "duplicate_of": self.duplicate_of,
            "page_classification": self.page_classification,
            "rotation_deg": self.rotation_deg,
            "quality": self.quality.to_dict() if self.quality else None,
            "transform": self.transform.to_dict() if self.transform else None,
            "candidate_images": self.candidate_images,
            "regions": [r.to_dict() for r in self.regions],
            "systems": [s.to_dict() for s in self.systems],
        }
