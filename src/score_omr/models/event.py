"""Music event model representing notes, chords, rests, and notation events."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any


@dataclass
class MusicEvent:
    event_type: str  # "note", "rest", "chord_note", "grace"
    part_id: str
    staff: int
    voice: str
    measure_number: str
    onset: Fraction
    duration: Fraction
    pitch_step: str | None = None
    pitch_alter: int = 0
    pitch_octave: int | None = None
    midi_pitch: int | None = None
    chord_id: str | None = None
    notated_type: str | None = None
    dots: int = 0
    actual_notes: int | None = None
    normal_notes: int | None = None
    is_grace: bool = False
    is_chord_member: bool = False
    tie_start: bool = False
    tie_stop: bool = False
    slur_starts: int = 0
    slur_stops: int = 0
    accidental: str | None = None
    stem: str | None = None
    beams: list[str] = field(default_factory=list)
    articulations: list[str] = field(default_factory=list)
    technical: list[str] = field(default_factory=list)
    ornaments: list[str] = field(default_factory=list)
    xml_index: int = 0

    @property
    def end(self) -> Fraction:
        return self.onset + self.duration

    @property
    def pitch_name(self) -> str | None:
        if self.pitch_step is None or self.pitch_octave is None:
            return None
        alter_map = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}
        alter_str = alter_map.get(self.pitch_alter, f"{self.pitch_alter:+d}")
        return f"{self.pitch_step}{alter_str}{self.pitch_octave}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "part_id": self.part_id,
            "staff": self.staff,
            "voice": self.voice,
            "measure_number": self.measure_number,
            "onset": str(self.onset),
            "duration": str(self.duration),
            "end": str(self.end),
            "pitch": self.pitch_name,
            "midi_pitch": self.midi_pitch,
            "chord_id": self.chord_id,
            "notated_type": self.notated_type,
            "dots": self.dots,
            "is_grace": self.is_grace,
            "is_chord_member": self.is_chord_member,
            "tie_start": self.tie_start,
            "tie_stop": self.tie_stop,
            "accidental": self.accidental,
            "stem": self.stem,
            "articulations": self.articulations,
            "technical": self.technical,
            "ornaments": self.ornaments,
            "xml_index": self.xml_index,
        }
