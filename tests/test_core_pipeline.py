"""Core automated tests covering sorting, preprocessing, layout/segmentation, polyphony, validation, merging, and web API."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from score_omr.config import Config
from score_omr.exporter import export_individual_parts, write_mxl_archive
from score_omr.image_preprocessor import ImagePreprocessor
from score_omr.input_manager import InputManager, natural_sort_key
from score_omr.musicxml_merger import merge_musicxml_files
from score_omr.musicxml_parser import MusicXMLParser
from score_omr.page_analyzer import PageAnalyzer
from score_omr.piece_segmenter import PieceSegmenter
from score_omr.score_corrector import ScoreCorrector
from score_omr.score_validator import ScoreValidator
from score_omr.staff_detector import StaffDetector
from score_omr.system_detector import SystemDetector
from score_omr.web_app import create_app

from synthetic_fixtures import (
    build_piano_grand_staff_xml,
    build_pickup_and_tuplet_xml,
    build_string_quartet_xml,
    build_two_voices_same_staff_xml,
    build_violin_etude_xml,
    write_fixture,
)


def _draw_synthetic_staff_page(
    width: int = 1400,
    height: int = 1800,
    systems_spec: list[dict] | None = None,
    yellow_bg: bool = False,
    skew_deg: float = 0.0,
) -> np.ndarray:
    """Draw a clean synthetic raster page with 5-line staves, barlines, braces, and final double barlines."""
    bg_color = (200, 232, 245) if yellow_bg else (255, 255, 255)  # BGR yellow-tinted paper
    img = np.full((height, width, 3), bg_color, dtype=np.uint8)
    specs = systems_spec or [
        {"y": 240, "staves": 1, "x1": 140, "x2": 1260, "bars": 5, "final": False},
        {"y": 480, "staves": 1, "x1": 140, "x2": 1260, "bars": 5, "final": True},
    ]
    ss = 16
    for sp in specs:
        n_staves = sp.get("staves", 1)
        x1 = sp.get("x1", 140)
        x2 = sp.get("x2", 1260)
        n_bars = sp.get("bars", 4)
        is_final = sp.get("final", False)
        y0 = sp["y"]
        staff_tops = [y0 + k * (4 * ss + 80) for k in range(n_staves)]
        for st_y in staff_tops:
            for ln in range(5):
                y = st_y + ln * ss
                cv2.line(img, (x1, y), (x2, y), (20, 20, 20), 2)
        # Left system connector for multi-staff or single-staff
        sys_top = staff_tops[0]
        sys_bot = staff_tops[-1] + 4 * ss
        cv2.line(img, (x1, sys_top), (x1, sys_bot), (20, 20, 20), 3)
        if n_staves > 1:
            # Extra bracket/brace bar to the left
            cv2.line(img, (x1 - 14, sys_top), (x1 - 14, sys_bot), (20, 20, 20), 4)
        # Internal barlines
        for b in range(1, n_bars):
            bx = int(x1 + (x2 - x1) * (b / n_bars))
            if n_staves > 1:
                cv2.line(img, (bx, sys_top), (bx, sys_bot), (20, 20, 20), 2)
            else:
                cv2.line(img, (bx, sys_top), (bx, sys_bot), (20, 20, 20), 2)
        # Right barline (single or final thin+thick)
        if is_final:
            cv2.line(img, (x2 - 12, sys_top), (x2 - 12, sys_bot), (20, 20, 20), 2)
            cv2.rectangle(img, (x2 - 5, sys_top), (x2, sys_bot), (20, 20, 20), -1)
        else:
            cv2.line(img, (x2, sys_top), (x2, sys_bot), (20, 20, 20), 2)

    if abs(skew_deg) > 0.05:
        mat = cv2.getRotationMatrix2D((width / 2, height / 2), skew_deg, 1.0)
        img = cv2.warpAffine(img, mat, (width, height), borderValue=bg_color)
    return img


def test_natural_sort_order():
    names = ["page10.jpg", "page2.jpg", "page1.jpg", "page11.jpg", "page3.jpg"]
    assert sorted(names, key=natural_sort_key) == [
        "page1.jpg",
        "page2.jpg",
        "page3.jpg",
        "page10.jpg",
        "page11.jpg",
    ]


def test_preprocessing_yellow_and_skewed_page(tmp_path: Path):
    cfg = Config.load()
    img = _draw_synthetic_staff_page(yellow_bg=True, skew_deg=2.8)
    in_p = tmp_path / "old_scan.png"
    cv2.imwrite(str(in_p), img)

    doc, _ = InputManager(cfg).load(in_p, tmp_path / "work")
    page = ImagePreprocessor(cfg).process_page(doc.pages[0], tmp_path / "work")

    assert page.quality is not None
    assert page.quality.yellow_cast_score > 0.2
    assert abs(page.transform.deskew_angle_deg) > 1.5
    assert Path(page.candidate_images["enhanced"]).exists()
    assert Path(page.candidate_images["binary"]).exists()


def test_staff_and_system_detection_grand_staff_not_split(tmp_path: Path):
    """Piano grand staff (2 connected staves per system) must remain 1 system, never split into 2 pieces."""
    img = _draw_synthetic_staff_page(
        systems_spec=[
            {"y": 220, "staves": 2, "x1": 140, "x2": 1260, "bars": 4, "final": False},
            {"y": 640, "staves": 2, "x1": 140, "x2": 1260, "bars": 4, "final": True},
        ]
    )
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    staves = StaffDetector().detect(gray, "p1")
    assert len(staves) == 4
    systems = SystemDetector().detect(gray, staves, "p1")
    assert len(systems) == 2
    assert all(s.staff_count == 2 for s in systems)
    assert systems[1].has_final_barline is True


def test_auto_segmentation_single_page_multiple_pieces(tmp_path: Path):
    """Single page containing 2 distinct pieces separated by final barline + indentation + gap."""
    cfg = Config.load()
    img = _draw_synthetic_staff_page(
        height=2000,
        systems_spec=[
            {"y": 160, "staves": 1, "x1": 210, "x2": 1260, "bars": 4, "final": False},
            {"y": 360, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": True},
            # Large gap + new piece indent
            {"y": 760, "staves": 1, "x1": 220, "x2": 1260, "bars": 4, "final": False},
            {"y": 960, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": True},
        ],
    )
    in_p = tmp_path / "two_pieces.png"
    cv2.imwrite(str(in_p), img)
    doc, _ = InputManager(cfg).load(in_p, tmp_path / "work")
    ImagePreprocessor(cfg).process_page(doc.pages[0], tmp_path / "work")
    PageAnalyzer(cfg).analyze_page(doc.pages[0])
    pieces, decisions = PieceSegmenter(cfg).segment(doc)
    main_pieces = [p for p in pieces if p.category == "main"]
    assert len(main_pieces) == 2
    assert main_pieces[0].total_systems == 2
    assert main_pieces[1].total_systems == 2


def test_cross_page_continuation_not_split(tmp_path: Path):
    """A 2-page piece without final barline on page 1 stays merged into 1 piece."""
    cfg = Config.load()
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    p1 = _draw_synthetic_staff_page(
        systems_spec=[
            {"y": 200, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": False},
            {"y": 420, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": False},
        ]
    )
    p2 = _draw_synthetic_staff_page(
        systems_spec=[
            {"y": 200, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": False},
            {"y": 420, "staves": 1, "x1": 140, "x2": 1260, "bars": 4, "final": True},
        ]
    )
    cv2.imwrite(str(in_dir / "page1.png"), p1)
    cv2.imwrite(str(in_dir / "page2.png"), p2)

    doc, _ = InputManager(cfg).load(in_dir, tmp_path / "work")
    for p in doc.pages:
        ImagePreprocessor(cfg).process_page(p, tmp_path / "work")
        PageAnalyzer(cfg).analyze_page(p)
    pieces, _ = PieceSegmenter(cfg).segment(doc)
    main_pieces = [p for p in pieces if p.category == "main"]
    assert len(main_pieces) == 1
    assert main_pieces[0].source_pages == [0, 1]
    assert main_pieces[0].total_systems == 4


def test_musicxml_validator_piano_polyphony_pickup_tuplet_quartet(tmp_path: Path):
    cfg = Config.load()
    val = ScoreValidator(cfg)

    # 1. Piano grand staff: 4/4 with two staves must NOT sum to 8 and fail
    piano_p = write_fixture(tmp_path / "piano.musicxml", build_piano_grand_staff_xml())
    r_piano = val.validate(piano_p)
    assert r_piano["xml_valid"] is True
    assert r_piano["metrics"]["measure_duration_pass_ratio"] == 1.0
    assert r_piano["summary"]["total_staves"] == 2
    assert r_piano["summary"]["chord_count"] == 1

    # 2. Pickup + dotted + triplet
    tup_p = write_fixture(tmp_path / "tuplet.musicxml", build_pickup_and_tuplet_xml())
    r_tup = val.validate(tup_p)
    assert r_tup["xml_valid"] is True
    assert r_tup["metrics"]["measure_duration_pass_ratio"] == 1.0
    assert r_tup["metrics"]["pickup_measures"] >= 1

    # 3. Two independent voices on same staff
    two_v = write_fixture(tmp_path / "two_voices.musicxml", build_two_voices_same_staff_xml())
    r_2v = val.validate(two_v)
    assert r_2v["metrics"]["measure_duration_pass_ratio"] == 1.0
    assert r_2v["summary"]["total_voices"] == 2
    assert r_2v["voice_analysis"]["total_overlaps"] == 0

    # 4. String quartet + individual parts extraction + MXL packaging
    sq_p = write_fixture(tmp_path / "quartet.musicxml", build_string_quartet_xml())
    r_sq = val.validate(sq_p)
    assert r_sq["summary"]["part_count"] == 4
    parts = export_individual_parts(sq_p, tmp_path / "parts")
    assert len(parts) == 4
    mxl_p = write_mxl_archive(sq_p, tmp_path / "quartet.mxl")
    assert mxl_p.exists() and mxl_p.stat().st_size > 100


def test_negative_sample_violin_pitch_range_and_duration_overflow(tmp_path: Path):
    """Negative test: violin note below G3 (e.g. C3) and overfull measure must be flagged, never auto-altered."""
    bad_xml = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Violin</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>1</divisions>
        <key><fifths>-2</fifths></key>
        <time><beats>3</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
    </measure>
  </part>
</score-partwise>
"""
    p = write_fixture(tmp_path / "bad_violin.musicxml", bad_xml)
    cfg = Config.load()
    res = ScoreValidator(cfg).validate(p)
    assert len(res["issues"]["pitch_issues"]) == 1
    assert res["issues"]["pitch_issues"][0]["pitch"] == "C3"
    assert len(res["issues"]["duration_issues"]) == 1
    assert res["issues"]["duration_issues"][0]["type"] == "measure_overfull"

    # Safe Class-A corrector must NOT modify pitch or duration
    fixed_p = tmp_path / "fixed.musicxml"
    ScoreCorrector(cfg).apply_safe_fixes(p, fixed_p, "neg_001")
    parsed_after = MusicXMLParser().parse(fixed_p)
    ev = parsed_after.parts[0].measures[0].events[0]
    assert ev.pitch_name == "C3"
    assert ev.duration == Fraction(4)


def test_cross_page_musicxml_merger(tmp_path: Path):
    p1 = write_fixture(tmp_path / "p1.musicxml", build_violin_etude_xml(measures=4))
    p2 = write_fixture(tmp_path / "p2.musicxml", build_violin_etude_xml(measures=4))
    merged = tmp_path / "merged.musicxml"
    info = merge_musicxml_files([p1, p2], merged)
    assert info["merged_count"] == 2
    parsed = MusicXMLParser().parse(merged)
    assert parsed.measure_count == 8
    # Page-join measure 4 must no longer carry a premature final barline
    assert parsed.parts[0].measures[3].has_final_barline is False
    assert parsed.parts[0].measures[7].has_final_barline is True


def test_web_review_interface_endpoints(tmp_path: Path):
    app = create_app(project_dir=tmp_path)
    client = TestClient(app)
    r = client.get("/")
    assert r.status_code == 200
    assert "Score OMR" in r.text
    h = client.get("/api/health")
    assert h.status_code == 200
    assert "tools" in h.json()
