"""Piece segmentation, boundary decision, and recognition result models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PieceStatus(str, Enum):
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


@dataclass
class BoundaryDecision:
    boundary_id: str
    before_page_id: str
    before_system_id: str
    after_page_id: str
    after_system_id: str
    is_cross_page: bool
    split_evidence: list[str] = field(default_factory=list)
    continue_evidence: list[str] = field(default_factory=list)
    heuristic_score: float = 0.0  # Heuristic decision score (NOT calibrated probability)
    decision: str = "continue"  # split, continue, review_split, review_continue
    needs_human_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "boundary_id": self.boundary_id,
            "before_page_id": self.before_page_id,
            "before_system_id": self.before_system_id,
            "after_page_id": self.after_page_id,
            "after_system_id": self.after_system_id,
            "is_cross_page": self.is_cross_page,
            "split_evidence": self.split_evidence,
            "continue_evidence": self.continue_evidence,
            "heuristic_score": round(self.heuristic_score, 4),
            "decision": self.decision,
            "needs_human_confirmation": self.needs_human_confirmation,
        }


@dataclass
class PieceSlice:
    page_id: str
    page_index: int
    system_indices: list[int]
    crop_bbox: tuple[int, int, int, int]  # (x1, y1, x2, y2) in preprocessed page coordinates

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_id": self.page_id,
            "page_index": self.page_index,
            "system_indices": self.system_indices,
            "crop_bbox": list(self.crop_bbox),
        }


@dataclass
class PieceCandidate:
    piece_id: str
    order_index: int
    title: str
    piece_number: str | None = None
    tempo_text: str | None = None
    composer: str | None = None
    category: str = "main"  # main, example, movement, variation, exercise
    slices: list[PieceSlice] = field(default_factory=list)
    boundary_score: float = 1.0
    needs_boundary_review: bool = False
    ignored: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def source_pages(self) -> list[int]:
        return sorted({s.page_index for s in self.slices})

    @property
    def total_systems(self) -> int:
        return sum(len(s.system_indices) for s in self.slices)

    def to_dict(self) -> dict[str, Any]:
        return {
            "piece_id": self.piece_id,
            "order_index": self.order_index,
            "title": self.title,
            "piece_number": self.piece_number,
            "tempo_text": self.tempo_text,
            "composer": self.composer,
            "category": self.category,
            "source_pages": self.source_pages,
            "total_systems": self.total_systems,
            "slices": [s.to_dict() for s in self.slices],
            "boundary_score": round(self.boundary_score, 4),
            "needs_boundary_review": self.needs_boundary_review,
            "ignored": self.ignored,
            "notes": self.notes,
        }


@dataclass
class PieceResult:
    piece: PieceCandidate
    status: PieceStatus
    output_dir: str
    selected_candidate: str | None = None
    candidate_selection_reason: str = ""
    raw_musicxml_paths: list[str] = field(default_factory=list)
    final_musicxml_path: str | None = None
    exported_files: dict[str, Any] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)
    corrections: list[dict[str, Any]] = field(default_factory=list)
    visual_validation: dict[str, Any] = field(default_factory=dict)
    musescore_report: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "piece": self.piece.to_dict(),
            "status": self.status.value,
            "output_dir": self.output_dir,
            "selected_candidate": self.selected_candidate,
            "candidate_selection_reason": self.candidate_selection_reason,
            "raw_musicxml_paths": self.raw_musicxml_paths,
            "final_musicxml_path": self.final_musicxml_path,
            "exported_files": self.exported_files,
            "validation": self.validation,
            "corrections_count": len(self.corrections),
            "visual_validation": self.visual_validation,
            "musescore_report": self.musescore_report,
            "errors": self.errors,
        }
