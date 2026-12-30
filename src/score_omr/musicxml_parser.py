"""Lossless lxml-based MusicXML parser with exact rational (Fraction) voice timeline reconstruction."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from lxml import etree

from .models.event import MusicEvent
from .models.measure import MeasureInfo

_STEP_TO_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NOTATED_TYPE_QUARTERS: dict[str, Fraction] = {
    "maxima": Fraction(32),
    "long": Fraction(16),
    "breve": Fraction(8),
    "whole": Fraction(4),
    "half": Fraction(2),
    "quarter": Fraction(1),
    "eighth": Fraction(1, 2),
    "16th": Fraction(1, 4),
    "32nd": Fraction(1, 8),
    "64th": Fraction(1, 16),
    "128th": Fraction(1, 32),
    "256th": Fraction(1, 64),
}


def compute_midi_pitch(step: str | None, alter: int, octave: int | None) -> int | None:
    if step is None or octave is None or step not in _STEP_TO_SEMITONE:
        return None
    return (octave + 1) * 12 + _STEP_TO_SEMITONE[step] + alter


def expected_notated_quarters(
    notated_type: str | None,
    dots: int = 0,
    actual_notes: int | None = None,
    normal_notes: int | None = None,
) -> Fraction | None:
    if not notated_type or notated_type not in _NOTATED_TYPE_QUARTERS:
        return None
    base = _NOTATED_TYPE_QUARTERS[notated_type]
    dur = base
    add = base
    for _ in range(dots):
        add = add / 2
        dur += add
    if actual_notes and normal_notes and actual_notes > 0 and normal_notes > 0:
        dur = dur * Fraction(normal_notes, actual_notes)
    return dur


@dataclass
class PartSummary:
    part_id: str
    part_name: str
    instrument_name: str | None = None
    staves_count: int = 1
    transpose_chromatic: int = 0
    transpose_diatonic: int = 0
    measures: list[MeasureInfo] = field(default_factory=list)
    voices: set[str] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "part_name": self.part_name,
            "instrument_name": self.instrument_name,
            "staves_count": self.staves_count,
            "transpose_chromatic": self.transpose_chromatic,
            "transpose_diatonic": self.transpose_diatonic,
            "measure_count": len(self.measures),
            "voices": sorted(self.voices),
        }


@dataclass
class ParsedScore:
    source_path: str
    root_tag: str
    musicxml_version: str | None
    title: str | None
    parts: list[PartSummary] = field(default_factory=list)
    part_groups: list[dict[str, Any]] = field(default_factory=list)
    key_signatures: list[dict[str, Any]] = field(default_factory=list)
    time_signatures: list[dict[str, Any]] = field(default_factory=list)
    note_count: int = 0
    chord_count: int = 0
    rest_count: int = 0
    min_midi_pitch: int | None = None
    max_midi_pitch: int | None = None
    parse_errors: list[str] = field(default_factory=list)

    @property
    def total_staves(self) -> int:
        return sum(p.staves_count for p in self.parts)

    @property
    def total_voices(self) -> int:
        return sum(max(1, len(p.voices)) for p in self.parts)

    @property
    def measure_count(self) -> int:
        return max((len(p.measures) for p in self.parts), default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "root_tag": self.root_tag,
            "musicxml_version": self.musicxml_version,
            "title": self.title,
            "part_count": len(self.parts),
            "total_staves": self.total_staves,
            "total_voices": self.total_voices,
            "measure_count": self.measure_count,
            "note_count": self.note_count,
            "chord_count": self.chord_count,
            "rest_count": self.rest_count,
            "min_midi_pitch": self.min_midi_pitch,
            "max_midi_pitch": self.max_midi_pitch,
            "key_signatures": self.key_signatures,
            "time_signatures": self.time_signatures,
            "part_groups": self.part_groups,
            "parts": [p.to_dict() for p in self.parts],
            "parse_errors": self.parse_errors,
        }


def _text(elem: etree._Element | None) -> str | None:
    if elem is None or elem.text is None:
        return None
    s = elem.text.strip()
    return s if s else None


def _int(elem: etree._Element | None, default: int | None = None) -> int | None:
    t = _text(elem)
    if t is None:
        return default
    try:
        return int(t)
    except ValueError:
        try:
            return int(float(t))
        except ValueError:
            return default


class MusicXMLParser:
    """Parses score-partwise MusicXML into structured PartSummary/MeasureInfo/MusicEvent trees."""

    def parse(self, xml_path: str | Path) -> ParsedScore:
        path = Path(xml_path)
        parser = etree.XMLParser(recover=False, resolve_entities=False, no_network=True)
        try:
            tree = etree.parse(str(path), parser)
        except Exception as exc:
            return ParsedScore(
                source_path=str(path),
                root_tag="invalid",
                musicxml_version=None,
                title=None,
                parse_errors=[f"XML parse error: {exc}"],
            )

        root = tree.getroot()
        root_tag = etree.QName(root).localname
        version = root.attrib.get("version")

        title = (
            _text(root.find("work/work-title"))
            or _text(root.find("movement-title"))
            or None
        )

        score = ParsedScore(
            source_path=str(path),
            root_tag=root_tag,
            musicxml_version=version,
            title=title,
        )

        if root_tag != "score-partwise":
            score.parse_errors.append(
                f"Expected score-partwise root tag, got '{root_tag}'."
            )
            return score

        # Parse part-list metadata
        part_meta: dict[str, dict[str, Any]] = {}
        part_list = root.find("part-list")
        if part_list is not None:
            for child in part_list:
                tag = etree.QName(child).localname
                if tag == "score-part":
                    pid = child.attrib.get("id", "")
                    pname = _text(child.find("part-name")) or pid or "Unnamed Part"
                    iname = _text(child.find("score-instrument/instrument-name"))
                    part_meta[pid] = {"name": pname, "instrument": iname}
                elif tag == "part-group":
                    score.part_groups.append(
                        {
                            "type": child.attrib.get("type"),
                            "number": child.attrib.get("number", "1"),
                            "symbol": _text(child.find("group-symbol")),
                            "barline": _text(child.find("group-barline")),
                        }
                    )

        seen_keys: set[tuple[int, str | None]] = set()
        seen_times: set[tuple[int, int]] = set()

        for part_elem in root.findall("part"):
            pid = part_elem.attrib.get("id", "")
            meta = part_meta.get(pid, {"name": pid or "Part", "instrument": None})
            part_sum = PartSummary(
                part_id=pid,
                part_name=meta["name"],
                instrument_name=meta["instrument"],
            )

            cur_divisions = 1
            cur_beats: int | None = None
            cur_beat_type: int | None = None
            cur_fifths: int | None = None
            cur_mode: str | None = None
            cur_staves = 1
            cur_clefs: dict[int, tuple[str, int]] = {}

            for m_idx, m_elem in enumerate(part_elem.findall("measure")):
                m_num = m_elem.attrib.get("number", str(m_idx + 1))
                implicit = m_elem.attrib.get("implicit", "no").lower() == "yes"
                m_info = MeasureInfo(
                    part_id=pid,
                    number=m_num,
                    index=m_idx,
                    implicit=implicit,
                )

                cursor = Fraction(0)
                last_onset = Fraction(0)
                chord_counter = 0
                cur_chord_id: str | None = None
                xml_ev_idx = 0

                for child in m_elem:
                    tag = etree.QName(child).localname
                    if tag == "attributes":
                        div = _int(child.find("divisions"))
                        if div is not None and div > 0:
                            cur_divisions = div
                        st = _int(child.find("staves"))
                        if st is not None and st > 0:
                            cur_staves = max(cur_staves, st)
                            part_sum.staves_count = max(part_sum.staves_count, cur_staves)
                        key_el = child.find("key")
                        if key_el is not None:
                            fifths = _int(key_el.find("fifths"))
                            mode = _text(key_el.find("mode"))
                            if fifths is not None:
                                cur_fifths = fifths
                                cur_mode = mode
                                if (fifths, mode) not in seen_keys:
                                    seen_keys.add((fifths, mode))
                                    score.key_signatures.append(
                                        {"fifths": fifths, "mode": mode, "measure": m_num, "part": pid}
                                    )
                        time_el = child.find("time")
                        if time_el is not None:
                            beats = _int(time_el.find("beats"))
                            btype = _int(time_el.find("beat-type"))
                            if beats and btype:
                                cur_beats = beats
                                cur_beat_type = btype
                                if (beats, btype) not in seen_times:
                                    seen_times.add((beats, btype))
                                    score.time_signatures.append(
                                        {"beats": beats, "beat_type": btype, "measure": m_num, "part": pid}
                                    )
                        for clef_el in child.findall("clef"):
                            st_num = int(clef_el.attrib.get("number", "1"))
                            sign = _text(clef_el.find("sign")) or "G"
                            line = _int(clef_el.find("line"), 2) or 2
                            cur_clefs[st_num] = (sign, line)
                        tr_el = child.find("transpose")
                        if tr_el is not None:
                            part_sum.transpose_chromatic = _int(tr_el.find("chromatic"), 0) or 0
                            part_sum.transpose_diatonic = _int(tr_el.find("diatonic"), 0) or 0

                    elif tag == "backup":
                        dur_div = _int(child.find("duration"), 0) or 0
                        cursor = max(Fraction(0), cursor - Fraction(dur_div, cur_divisions))
                        cur_chord_id = None

                    elif tag == "forward":
                        dur_div = _int(child.find("duration"), 0) or 0
                        cursor += Fraction(dur_div, cur_divisions)
                        cur_chord_id = None

                    elif tag == "barline":
                        bar_style = _text(child.find("bar-style"))
                        if bar_style in ("light-heavy", "heavy-heavy"):
                            m_info.has_final_barline = True
                        rep = child.find("repeat")
                        if rep is not None:
                            direction = rep.attrib.get("direction")
                            if direction == "forward":
                                m_info.has_repeat_start = True
                            elif direction == "backward":
                                m_info.has_repeat_end = True
                        end_el = child.find("ending")
                        if end_el is not None and end_el.attrib.get("number"):
                            m_info.ending_numbers.append(end_el.attrib["number"])

                    elif tag == "note":
                        is_grace = child.find("grace") is not None
                        is_chord = child.find("chord") is not None
                        is_rest = child.find("rest") is not None
                        dur_div = _int(child.find("duration"), 0) or 0
                        dur_q = Fraction(0) if is_grace else Fraction(dur_div, cur_divisions)
                        voice = _text(child.find("voice")) or "1"
                        staff = _int(child.find("staff"), 1) or 1
                        part_sum.voices.add(voice)
                        part_sum.staves_count = max(part_sum.staves_count, staff)

                        if is_chord:
                            onset = last_onset
                            if cur_chord_id is None:
                                chord_counter += 1
                                cur_chord_id = f"{pid}_m{m_num}_ch{chord_counter}"
                                score.chord_count += 1
                                # Retroactively tag anchor note with chord_id
                                if m_info.events:
                                    m_info.events[-1].chord_id = cur_chord_id
                        else:
                            onset = cursor
                            last_onset = cursor
                            cur_chord_id = None
                            if not is_grace:
                                cursor += dur_q

                        pitch_el = child.find("pitch")
                        step = _text(pitch_el.find("step")) if pitch_el is not None else None
                        alter = _int(pitch_el.find("alter"), 0) if pitch_el is not None else 0
                        octave = _int(pitch_el.find("octave")) if pitch_el is not None else None
                        midi = compute_midi_pitch(step, alter or 0, octave)

                        if midi is not None:
                            if score.min_midi_pitch is None or midi < score.min_midi_pitch:
                                score.min_midi_pitch = midi
                            if score.max_midi_pitch is None or midi > score.max_midi_pitch:
                                score.max_midi_pitch = midi

                        notated_type = _text(child.find("type"))
                        dots = len(child.findall("dot"))
                        tm = child.find("time-modification")
                        act_n = _int(tm.find("actual-notes")) if tm is not None else None
                        norm_n = _int(tm.find("normal-notes")) if tm is not None else None

                        tie_start = any(t.attrib.get("type") == "start" for t in child.findall("tie"))
                        tie_stop = any(t.attrib.get("type") == "stop" for t in child.findall("tie"))
                        accidental = _text(child.find("accidental"))
                        stem = _text(child.find("stem"))
                        beams = [_text(b) or "" for b in child.findall("beam")]

                        articulations: list[str] = []
                        technical: list[str] = []
                        ornaments: list[str] = []
                        slur_starts = 0
                        slur_stops = 0
                        for notations in child.findall("notations"):
                            for sl in notations.findall("slur"):
                                stype = sl.attrib.get("type")
                                if stype == "start":
                                    slur_starts += 1
                                elif stype == "stop":
                                    slur_stops += 1
                            for art_box in notations.findall("articulations"):
                                for a in art_box:
                                    articulations.append(etree.QName(a).localname)
                            for tech_box in notations.findall("technical"):
                                for t in tech_box:
                                    technical.append(etree.QName(t).localname)
                            for orn_box in notations.findall("ornaments"):
                                for o in orn_box:
                                    ornaments.append(etree.QName(o).localname)

                        ev_type = (
                            "grace"
                            if is_grace
                            else ("rest" if is_rest else ("chord_note" if is_chord else "note"))
                        )
                        if is_rest:
                            score.rest_count += 1
                        else:
                            score.note_count += 1

                        m_info.events.append(
                            MusicEvent(
                                event_type=ev_type,
                                part_id=pid,
                                staff=staff,
                                voice=voice,
                                measure_number=m_num,
                                onset=onset,
                                duration=dur_q,
                                pitch_step=step,
                                pitch_alter=alter or 0,
                                pitch_octave=octave,
                                midi_pitch=midi,
                                chord_id=cur_chord_id,
                                notated_type=notated_type,
                                dots=dots,
                                actual_notes=act_n,
                                normal_notes=norm_n,
                                is_grace=is_grace,
                                is_chord_member=is_chord,
                                tie_start=tie_start,
                                tie_stop=tie_stop,
                                slur_starts=slur_starts,
                                slur_stops=slur_stops,
                                accidental=accidental,
                                stem=stem,
                                beams=beams,
                                articulations=articulations,
                                technical=technical,
                                ornaments=ornaments,
                                xml_index=xml_ev_idx,
                            )
                        )
                        xml_ev_idx += 1

                m_info.divisions = cur_divisions
                m_info.time_beats = cur_beats
                m_info.time_beat_type = cur_beat_type
                m_info.key_fifths = cur_fifths
                m_info.key_mode = cur_mode
                m_info.clefs = dict(cur_clefs)
                m_info.staves_count = cur_staves
                if cur_beats and cur_beat_type:
                    m_info.expected_quarter_duration = Fraction(cur_beats * 4, cur_beat_type)
                part_sum.measures.append(m_info)

            score.parts.append(part_sum)

        return score
