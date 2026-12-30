"""End-to-end integration tests using real Audiveris 5.11.0 and MuseScore Studio 4.7.8.

Synthetic round-trip tests are explicitly marked as synthetic and never disguised as scanned originals.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from score_omr.config import Config
from score_omr.environment import discover_audiveris, discover_musescore
from score_omr.musescore_renderer import MuseScoreRenderer
from score_omr.musicxml_parser import MusicXMLParser
from score_omr.pipeline import OMRPipeline

from synthetic_fixtures import build_violin_etude_xml, write_fixture


@pytest.mark.skipif(
    not (discover_audiveris(Config.load()).found and discover_musescore(Config.load()).found),
    reason="Requires local Audiveris and MuseScore Studio 4",
)
def test_synthetic_roundtrip_violin_3_4_f_major(tmp_path: Path):
    """[SYNTHETIC TEST] Render ground-truth Violin 3/4 F-major XML with MuseScore, recognize with Audiveris, verify."""
    cfg = Config.load(cli_overrides={"recognition": {"candidate_count": 1}})
    gt_xml = write_fixture(tmp_path / "gt_violin.musicxml", build_violin_etude_xml(measures=8))

    # 1. Render ground-truth MusicXML to PNG via MuseScore
    renderer = MuseScoreRenderer(cfg)
    render_rep = renderer.render_piece(gt_xml, tmp_path / "gt_render", stem="gt_violin", cross_validate=False)
    assert render_rep.success is True
    gt_pngs = render_rep.generated_files.get("png", [])
    assert len(gt_pngs) >= 1

    # 2. Run full OMR pipeline on rendered PNG
    pipe = OMRPipeline(cfg, work_dir=tmp_path / "work")
    res = pipe.run(gt_pngs[0], tmp_path / "out")
    assert res["piece_count"] == 1
    piece_res = res["results"][0]
    assert piece_res["status"] in ("PASS", "REVIEW")
    final_xml = piece_res["final_musicxml_path"]
    assert final_xml and Path(final_xml).exists()

    # 3. Compare key musical properties against ground truth
    parsed = MusicXMLParser().parse(final_xml)
    assert parsed.measure_count == 8
    assert parsed.key_signatures and parsed.key_signatures[0]["fifths"] == -1
    assert parsed.time_signatures and parsed.time_signatures[0]["beats"] == 3
    assert parsed.time_signatures[0]["beat_type"] == 4
    # First measure notes: C5, Bb4, A4, Bb4, C5, D5
    m1_pitches = [ev.pitch_name for ev in parsed.parts[0].measures[0].events if ev.pitch_name]
    assert m1_pitches == ["C5", "Bb4", "A4", "Bb4", "C5", "D5"]
    # Final note: F4
    last_pitches = [ev.pitch_name for ev in parsed.parts[0].measures[-1].events if ev.pitch_name]
    assert last_pitches[-1] == "F4"


def test_low_quality_noise_image_graceful_handling(tmp_path: Path):
    """Low-quality noise/blank image must not crash or fabricate notes."""
    rng = np.random.default_rng(42)
    noise = rng.integers(180, 255, size=(400, 400, 3), dtype=np.uint8)
    img_p = tmp_path / "noise.png"
    cv2.imwrite(str(img_p), noise)

    cfg = Config.load()
    pipe = OMRPipeline(cfg, work_dir=tmp_path / "work")
    res = pipe.run(img_p, tmp_path / "out")
    assert res["piece_count"] == 0


def test_cli_doctor_and_validate(tmp_path: Path):
    """Verify CLI subcommands `doctor` and `validate` run cleanly via `python -m score_omr`."""
    proc = subprocess.run(
        [sys.executable, "-m", "score_omr", "doctor"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert "tools" in data

    xml_p = write_fixture(tmp_path / "sample.musicxml", build_violin_etude_xml(measures=4))
    proc2 = subprocess.run(
        [sys.executable, "-m", "score_omr", "validate", "--score", str(xml_p)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc2.returncode == 0
    vdata = json.loads(proc2.stdout)
    assert vdata["xml_valid"] is True
    assert vdata["metrics"]["measure_duration_pass_ratio"] == 1.0
