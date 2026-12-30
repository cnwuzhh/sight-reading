"""Staff and System layout models detected on a score page."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class StaffInfo:
    staff_id: str
    page_id: str
    y_lines: list[float]  # 5 staff line y-coordinates in preprocessed image space
    x_start: int
    x_end: int
    staff_space: float
    line_thickness: float = 1.5
    barline_xs: list[int] = field(default_factory=list)
    has_final_barline: bool = False
    is_short_example: bool = False
    indent_ratio: float = 0.0

    @property
    def y_top(self) -> float:
        return min(self.y_lines) if self.y_lines else 0.0

    @property
    def y_bottom(self) -> float:
        return max(self.y_lines) if self.y_lines else 0.0

    @property
    def height(self) -> float:
        return self.y_bottom - self.y_top

    @property
    def width(self) -> int:
        return max(0, self.x_end - self.x_start)

    def to_dict(self) -> dict[str, Any]:
        return {
            "staff_id": self.staff_id,
            "page_id": self.page_id,
            "y_lines": [round(v, 2) for v in self.y_lines],
            "y_top": round(self.y_top, 2),
            "y_bottom": round(self.y_bottom, 2),
            "x_start": self.x_start,
            "x_end": self.x_end,
            "staff_space": round(self.staff_space, 2),
            "line_thickness": round(self.line_thickness, 2),
            "barline_xs": self.barline_xs,
            "has_final_barline": self.has_final_barline,
            "is_short_example": self.is_short_example,
            "indent_ratio": round(self.indent_ratio, 4),
        }


@dataclass
class SystemInfo:
    system_id: str
    page_id: str
    system_index: int  # 0-based on page
    staves: list[StaffInfo]
    x_start: int
    x_end: int
    y_top: int
    y_bottom: int
    has_left_brace_or_bracket: bool = False
    has_spanning_barlines: bool = False
    has_final_barline: bool = False
    indent_ratio: float = 0.0
    gap_above_px: float = 0.0
    gap_above_ratio: float = 0.0  # relative to median system gap
    estimated_measure_count: int = 0
    is_example_candidate: bool = False
    header_text: str = ""
    header_bbox: tuple[int, int, int, int] | None = None
    region_type: str = "main_score"  # main_score, example, variation, exercise

    @property
    def staff_count(self) -> int:
        return len(self.staves)

    @property
    def mean_staff_space(self) -> float:
        if not self.staves:
            return 0.0
        return sum(s.staff_space for s in self.staves) / len(self.staves)

    def to_dict(self) -> dict[str, Any]:
        return {
            "system_id": self.system_id,
            "page_id": self.page_id,
            "system_index": self.system_index,
            "staff_count": self.staff_count,
            "staves": [s.to_dict() for s in self.staves],
            "bbox": [self.x_start, self.y_top, self.x_end, self.y_bottom],
            "has_left_brace_or_bracket": self.has_left_brace_or_bracket,
            "has_spanning_barlines": self.has_spanning_barlines,
            "has_final_barline": self.has_final_barline,
            "indent_ratio": round(self.indent_ratio, 4),
            "gap_above_px": round(self.gap_above_px, 2),
            "gap_above_ratio": round(self.gap_above_ratio, 3),
            "estimated_measure_count": self.estimated_measure_count,
            "is_example_candidate": self.is_example_candidate,
            "header_text": self.header_text,
            "header_bbox": list(self.header_bbox) if self.header_bbox else None,
            "region_type": self.region_type,
        }
