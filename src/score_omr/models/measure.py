"""Measure model for MusicXML structure and duration validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from .event import MusicEvent


@dataclass
class MeasureInfo:
    part_id: str
    number: str
    index: int
    divisions: int = 1
    time_beats: int | None = None
    time_beat_type: int | None = None
    key_fifths: int | None = None
    key_mode: str | None = None
    clefs: dict[int, tuple[str, int]] = field(default_factory=dict)
    staves_count: int = 1
    implicit: bool = False
    has_final_barline: bool = False
    has_repeat_start: bool = False
    has_repeat_end: bool = False
    ending_numbers: list[str] = field(default_factory=list)
    events: list[MusicEvent] = field(default_factory=list)
    expected_quarter_duration: Fraction | None = None
    voice_durations: dict[str, Fraction] = field(default_factory=dict)
    duration_status: str = "unchecked"  # ok, pickup, incomplete, overflow, unchecked
    issues: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "number": self.number,
            "index": self.index,
            "divisions": self.divisions,
            "time_signature": (
                f"{self.time_beats}/{self.time_beat_type}"
                if self.time_beats and self.time_beat_type
                else None
            ),
            "key_fifths": self.key_fifths,
            "staves_count": self.staves_count,
            "implicit": self.implicit,
            "has_final_barline": self.has_final_barline,
            "has_repeat_start": self.has_repeat_start,
            "has_repeat_end": self.has_repeat_end,
            "ending_numbers": self.ending_numbers,
            "event_count": len(self.events),
            "expected_quarter_duration": (
                str(self.expected_quarter_duration)
                if self.expected_quarter_duration is not None
                else None
            ),
            "voice_durations": {k: str(v) for k, v in self.voice_durations.items()},
            "duration_status": self.duration_status,
            "issues": self.issues,
        }
