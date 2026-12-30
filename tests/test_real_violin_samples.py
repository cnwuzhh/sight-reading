"""Real-sample regression test using the 3 provided violin textbook pages (No.2, No.3, No.4, No.5 + examples).

Does NOT hardcode any notes into the OMR engine; runs the real Audiveris + MuseScore pipeline
and validates recognized results against the user-provided reference for No.5 Moderato and structural checks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from score_omr.config import Config
from score_omr.environment import discover_audiveris, discover_musescore
from score_omr.musicxml_parser import MusicXMLParser
from score_omr.pipeline import OMRPipeline

REAL_BOOK_DIR = Path(__file__).resolve().parents[1] / "input" / "real_violin_book"
NO5_IMAGE = REAL_BOOK_DIR / "page_03_no5.jpg"
NO2_NO3_IMAGE = REAL_BOOK_DIR / "page_01_no2_no3.jpg"
NO4_IMAGE = REAL_BOOK_DIR / "page_02_no4.jpg"


@pytest.mark.skipif(
    not (
        NO5_IMAGE.exists()
        and discover_audiveris(Config.load()).found
        and discover_musescore(Config.load()).found
    ),
    reason="Requires real_violin_book sample images, Audiveris, and MuseScore 4",
)
def test_real_page_03_no5_moderato_auto_split_and_reference_checks(tmp_path: Path):
    """[REAL SAMPLE TEST] Page 3 (5.jpg): separates top bowing examples from No.5 Moderato and verifies key properties."""
    cfg = Config.load(cli_overrides={"recognition": {"candidate_count": 2}})
    pipe = OMRPipeline(cfg, work_dir=tmp_path / "work")
    res = pipe.run(NO5_IMAGE, tmp_path / "out")

    # Expect 1 main piece (No.5 Moderato) + 1 separated example block (top 10 bowing examples)
    results = res["results"]
    main_results = [r for r in results if r["piece"]["category"] == "main"]
    ex_results = [r for r in results if r["piece"]["category"] == "example"]
    assert len(main_results) == 1
    assert len(ex_results) == 1

    no5 = main_results[0]
    assert no5["status"] in ("PASS", "REVIEW")
    final_xml = no5["final_musicxml_path"]
    assert final_xml and Path(final_xml).exists()

    # Verify against Section 26 reference criteria for No.5 Moderato
    parsed = MusicXMLParser().parse(final_xml)
    # 1. Key signature: 1 flat (F major), NOT 2 flats
    assert parsed.key_signatures and parsed.key_signatures[0]["fifths"] == -1
    # 2. Time signature: 3/4
    assert parsed.time_signatures and parsed.time_signatures[0]["beats"] == 3
    assert parsed.time_signatures[0]["beat_type"] == 4
    # 3. 32 measures total
    assert parsed.measure_count == 32
    # 4. No violin notes below G3 (MIDI 55)
    assert parsed.min_midi_pitch is not None and parsed.min_midi_pitch >= 55
    # 5. First measure pitches match C5, Bb4, A4, Bb4, C5, D5
    m1_pitches = [ev.pitch_name for ev in parsed.parts[0].measures[0].events if ev.pitch_name]
    assert m1_pitches == ["C5", "Bb4", "A4", "Bb4", "C5", "D5"]
    # 6. First 3 measures share identical melody pitches
    m2_pitches = [ev.pitch_name for ev in parsed.parts[0].measures[1].events if ev.pitch_name]
    m3_pitches = [ev.pitch_name for ev in parsed.parts[0].measures[2].events if ev.pitch_name]
    assert m2_pitches == m1_pitches
    assert m3_pitches == m1_pitches
    # 7. Final measure ends on F4 followed by two quarter rests
    last_events = [(ev.pitch_name or "REST", ev.notated_type) for ev in parsed.parts[0].measures[-1].events]
    assert last_events == [("F4", "quarter"), ("REST", "quarter"), ("REST", "quarter")]
    # 8. Comparison image and MuseScore renders exist
    assert Path(no5["exported_files"]["pdf"]).exists()
    assert Path(no5["exported_files"]["mscz"]).exists()
    assert Path(no5["exported_files"]["comparison"]["side_by_side"]).exists()


@pytest.mark.skipif(
    not (NO2_NO3_IMAGE.exists() and NO4_IMAGE.exists() and NO5_IMAGE.exists()),
    reason="Requires 3 real_violin_book sample images",
)
def test_real_3page_layout_analysis_detects_systems_and_examples(tmp_path: Path):
    """[REAL SAMPLE TEST] Layout analysis across all 3 real pages detects systems and separates top examples."""
    cfg = Config.load()
    pipe = OMRPipeline(cfg, work_dir=tmp_path / "work")
    res = pipe.analyze_only(REAL_BOOK_DIR, tmp_path / "analysis")
    pages = res["document"]["pages"]
    assert len(pages) == 3
    # Page 1 has 10+ systems (No.2 + No.3); Page 2 has 7+ systems; Page 3 has 8 systems (2 example + 6 main)
    assert len(pages[0]["systems"]) >= 9
    assert len(pages[1]["systems"]) >= 7
    assert len(pages[2]["systems"]) == 8
    # Page 3 top 2 systems must be classified as examples
    assert pages[2]["systems"][0]["region_type"] == "example"
    assert pages[2]["systems"][1]["region_type"] == "example"
    assert pages[2]["systems"][2]["region_type"] == "main_score"
