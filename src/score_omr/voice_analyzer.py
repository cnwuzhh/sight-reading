"""Polyphonic voice timeline analyzer: validates per-voice onsets, durations, overlaps, gaps, and chords."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from .models.voice import VoiceInfo
from .musicxml_parser import ParsedScore


class VoiceAnalyzer:
    """Builds exact rational timelines per (part, voice) and detects voice conflicts."""

    def analyze(self, score: ParsedScore) -> dict[str, Any]:
        part_reports: list[dict[str, Any]] = []
        total_overlaps = 0
        total_gaps = 0
        cross_staff_voices: list[dict[str, Any]] = []

        for part in score.parts:
            voices_map: dict[str, VoiceInfo] = {}
            for measure in part.measures:
                # Group non-grace, non-chord-member events by voice within this measure
                per_voice: dict[str, list] = {}
                for ev in measure.events:
                    vinfo = voices_map.setdefault(
                        ev.voice, VoiceInfo(part_id=part.part_id, voice_id=ev.voice)
                    )
                    vinfo.staves.add(ev.staff)
                    vinfo.events.append(ev)
                    if not ev.is_grace and not ev.is_chord_member:
                        per_voice.setdefault(ev.voice, []).append(ev)

                for vid, evs in per_voice.items():
                    evs_sorted = sorted(evs, key=lambda e: (e.onset, e.xml_index))
                    vinfo = voices_map[vid]
                    cur_end = Fraction(0)
                    max_end = Fraction(0)
                    for idx, ev in enumerate(evs_sorted):
                        if idx > 0 and ev.onset < cur_end:
                            vinfo.overlaps.append(
                                {
                                    "measure": measure.number,
                                    "onset": str(ev.onset),
                                    "previous_end": str(cur_end),
                                    "note_index": ev.xml_index,
                                }
                            )
                            total_overlaps += 1
                        elif idx > 0 and ev.onset > cur_end:
                            vinfo.gaps.append(
                                {
                                    "measure": measure.number,
                                    "gap_start": str(cur_end),
                                    "gap_end": str(ev.onset),
                                }
                            )
                            total_gaps += 1
                        cur_end = max(cur_end, ev.end)
                        max_end = max(max_end, ev.end)
                    measure.voice_durations[vid] = max_end
                    vinfo.total_duration += max_end

            for vinfo in voices_map.values():
                if len(vinfo.staves) > 1:
                    cross_staff_voices.append(
                        {
                            "part_id": part.part_id,
                            "voice_id": vinfo.voice_id,
                            "staves": sorted(vinfo.staves),
                        }
                    )

            part_reports.append(
                {
                    "part_id": part.part_id,
                    "part_name": part.part_name,
                    "staves_count": part.staves_count,
                    "voice_count": len(voices_map),
                    "voices": [v.to_dict() for v in sorted(voices_map.values(), key=lambda x: x.voice_id)],
                }
            )

        return {
            "parts": part_reports,
            "total_overlaps": total_overlaps,
            "total_gaps": total_gaps,
            "cross_staff_voices": cross_staff_voices,
            "is_polyphonic": any(p["voice_count"] > 1 or p["staves_count"] > 1 for p in part_reports)
            or len(score.parts) > 1,
        }
