"""Comprehensive MusicXML rule validator (XML structure, exact rational duration, pitch range, symbols, structure)."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

from .config import Config
from .musicxml_parser import MusicXMLParser, ParsedScore, expected_notated_quarters
from .voice_analyzer import VoiceAnalyzer

# Standard conventional instrument ranges (MIDI pitch) used ONLY for review warnings, NEVER auto-transposed.
INSTRUMENT_RANGES: dict[str, tuple[int, int]] = {
    "violin": (55, 103),      # G3 .. G7
    "viola": (48, 93),        # C3 .. A6
    "cello": (36, 81),        # C2 .. A5
    "flute": (60, 96),        # C4 .. C7
    "piano": (21, 108),       # A0 .. C8
    "guitar": (40, 88),       # E2 .. E6
    "soprano": (60, 84),      # C4 .. C6
    "alto": (53, 77),         # F3 .. F5
    "tenor": (48, 72),        # C3 .. C5
    "bass": (40, 64),         # E2 .. E4
}


def _infer_instrument_range(part_name: str, instrument_name: str | None) -> tuple[str, tuple[int, int]] | None:
    combined = f"{part_name} {instrument_name or ''}".lower()
    for key, rng in INSTRUMENT_RANGES.items():
        if key in combined:
            return key, rng
    return None


class ScoreValidator:
    """Validates MusicXML structure, per-voice rational measure durations, pitch ranges, and musical notation."""

    def __init__(self, config: Config):
        self.config = config
        self.parser = MusicXMLParser()
        self.voice_analyzer = VoiceAnalyzer()

    def validate(self, xml_path: str | Path, expected_systems: int | None = None) -> dict[str, Any]:
        score = self.parser.parse(xml_path)
        xml_valid = len(score.parse_errors) == 0 and score.root_tag == "score-partwise"

        voice_report = self.voice_analyzer.analyze(score) if xml_valid else {
            "parts": [],
            "total_overlaps": 0,
            "total_gaps": 0,
            "cross_staff_voices": [],
            "is_polyphonic": False,
        }

        duration_issues: list[dict[str, Any]] = []
        notated_mismatch_issues: list[dict[str, Any]] = []
        pitch_issues: list[dict[str, Any]] = []
        symbol_notes: list[dict[str, Any]] = []
        structure_issues: list[dict[str, Any]] = []

        total_checked_measures = 0
        passed_measures = 0
        pickup_measures = 0

        if xml_valid:
            # 1. Measure duration & notation consistency check
            if self.config.get("validation.measure_duration", True):
                for part in score.parts:
                    m_count = len(part.measures)
                    for m_idx, m in enumerate(part.measures):
                        exp = m.expected_quarter_duration
                        if exp is None or not m.voice_durations:
                            m.duration_status = "unchecked"
                            continue

                        total_checked_measures += 1
                        max_v = max(m.voice_durations.values())
                        is_first = m_idx == 0
                        is_last = m_idx == m_count - 1

                        if max_v == exp:
                            m.duration_status = "ok"
                            passed_measures += 1
                        elif max_v < exp and (is_first or is_last or m.implicit):
                            # Legal pickup (anacrusis) or closing complementary incomplete measure
                            m.duration_status = "pickup"
                            pickup_measures += 1
                            passed_measures += 1
                        elif max_v < exp:
                            m.duration_status = "incomplete"
                            issue = {
                                "type": "measure_underfull",
                                "severity": "warning",
                                "part_id": part.part_id,
                                "measure": m.number,
                                "expected_quarters": str(exp),
                                "actual_quarters": str(max_v),
                                "voice_durations": {k: str(v) for k, v in m.voice_durations.items()},
                            }
                            m.issues.append(issue)
                            duration_issues.append(issue)
                        else:
                            m.duration_status = "overflow"
                            issue = {
                                "type": "measure_overfull",
                                "severity": "error",
                                "part_id": part.part_id,
                                "measure": m.number,
                                "expected_quarters": str(exp),
                                "actual_quarters": str(max_v),
                                "voice_durations": {k: str(v) for k, v in m.voice_durations.items()},
                            }
                            m.issues.append(issue)
                            duration_issues.append(issue)

                        # Check individual note duration vs notated type/dots/tuplet
                        for ev in m.events:
                            if ev.is_grace or ev.event_type == "rest":
                                continue
                            exp_q = expected_notated_quarters(
                                ev.notated_type, ev.dots, ev.actual_notes, ev.normal_notes
                            )
                            if exp_q is not None and ev.duration != exp_q:
                                notated_mismatch_issues.append(
                                    {
                                        "type": "notated_vs_duration_mismatch",
                                        "severity": "warning",
                                        "part_id": part.part_id,
                                        "measure": m.number,
                                        "voice": ev.voice,
                                        "xml_index": ev.xml_index,
                                        "notated_quarters": str(exp_q),
                                        "xml_duration_quarters": str(ev.duration),
                                    }
                                )

            # 2. Pitch range check (advisory review only, never auto-modified)
            if self.config.get("validation.pitch_range", True):
                for part in score.parts:
                    inferred = _infer_instrument_range(part.part_name, part.instrument_name)
                    if not inferred:
                        continue
                    inst_key, (low_midi, high_midi) = inferred
                    for m in part.measures:
                        for ev in m.events:
                            if ev.midi_pitch is None:
                                continue
                            if ev.midi_pitch < low_midi or ev.midi_pitch > high_midi:
                                pitch_issues.append(
                                    {
                                        "type": "pitch_out_of_conventional_range",
                                        "severity": "warning",
                                        "instrument": inst_key,
                                        "part_id": part.part_id,
                                        "measure": m.number,
                                        "voice": ev.voice,
                                        "pitch": ev.pitch_name,
                                        "midi_pitch": ev.midi_pitch,
                                        "conventional_range": [low_midi, high_midi],
                                        "note": "Flagged for human verification; never auto-transposed.",
                                    }
                                )

            # 3. Structural & notation presence checks
            if not score.parts:
                structure_issues.append({"type": "no_parts", "severity": "error"})
            if score.measure_count == 0:
                structure_issues.append({"type": "no_measures", "severity": "error"})
            if score.note_count == 0 and score.rest_count == 0:
                structure_issues.append({"type": "no_musical_events", "severity": "error"})

            # Check cross-part measure count synchronization
            part_m_counts = {p.part_id: len(p.measures) for p in score.parts}
            if len(set(part_m_counts.values())) > 1:
                structure_issues.append(
                    {
                        "type": "part_measure_count_mismatch",
                        "severity": "error",
                        "counts": part_m_counts,
                    }
                )

            # Notation audit: explicitly note unverified performance markings
            has_articulations = any(
                ev.articulations or ev.technical or ev.ornaments
                for p in score.parts
                for m in p.measures
                for ev in m.events
            )
            if not has_articulations and score.note_count > 0:
                symbol_notes.append(
                    {
                        "type": "performance_markings_unconfirmed",
                        "severity": "info",
                        "message": "No fingering/bowing/articulation tags detected in MusicXML; "
                        "verify against source image if the original contains them.",
                    }
                )

            # Optional music21 parse sanity check (read-only)
            m21_ok = True
            m21_err = None
            try:
                import music21

                music21.converter.parse(str(xml_path))
            except Exception as exc:
                m21_ok = False
                m21_err = str(exc)
        else:
            m21_ok = False
            m21_err = "Skipped due to XML parse failure"

        duration_pass_ratio = (
            (passed_measures / total_checked_measures) if total_checked_measures > 0 else 0.0
        )

        # Heuristic quality score (explicitly NOT ground-truth accuracy)
        heuristic_score = 0.0
        if xml_valid:
            heuristic_score += 0.35
            heuristic_score += 0.40 * duration_pass_ratio
            if voice_report["total_overlaps"] == 0:
                heuristic_score += 0.10
            if not pitch_issues:
                heuristic_score += 0.08
            if not structure_issues:
                heuristic_score += 0.07

        return {
            "xml_valid": xml_valid,
            "music21_parse_ok": m21_ok,
            "music21_error": m21_err,
            "summary": score.to_dict(),
            "metrics": {
                "structure_valid": xml_valid and len(structure_issues) == 0,
                "checked_measures": total_checked_measures,
                "passed_measures": passed_measures,
                "pickup_measures": pickup_measures,
                "measure_duration_pass_ratio": round(duration_pass_ratio, 4),
                "voice_overlap_count": voice_report["total_overlaps"],
                "voice_gap_count": voice_report["total_gaps"],
                "pitch_range_warnings": len(pitch_issues),
                "notated_duration_mismatches": len(notated_mismatch_issues),
                "heuristic_quality_score": round(heuristic_score, 4),
                "note_on_metrics": "Heuristic quality score is NOT ground-truth note accuracy.",
            },
            "voice_analysis": voice_report,
            "issues": {
                "parse_errors": score.parse_errors,
                "structure_issues": structure_issues,
                "duration_issues": duration_issues,
                "notated_mismatch_issues": notated_mismatch_issues,
                "pitch_issues": pitch_issues,
                "symbol_notes": symbol_notes,
            },
        }
