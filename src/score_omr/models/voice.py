"""Voice model for polyphonic timeline analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from .event import MusicEvent


@dataclass
class VoiceInfo:
    part_id: str
    voice_id: str
    staves: set[int] = field(default_factory=set)
    events: list[MusicEvent] = field(default_factory=list)
    total_duration: Fraction = Fraction(0)
    overlaps: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "voice_id": self.voice_id,
            "staves": sorted(self.staves),
            "event_count": len(self.events),
            "total_duration": str(self.total_duration),
            "overlaps": self.overlaps,
            "gaps": self.gaps,
        }
