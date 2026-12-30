"""MuseScore Studio 4 headless renderer and import cross-validator using batch -j JSON jobs."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config
from .environment import PROJECT_ROOT, discover_musescore
from .musicxml_parser import MusicXMLParser


@dataclass
class MuseScoreRenderReport:
    available: bool
    success: bool
    executable: str | None = None
    version: str | None = None
    generated_files: dict[str, Any] = field(default_factory=dict)
    cross_validation: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_sec: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "success": self.success,
            "executable": self.executable,
            "version": self.version,
            "generated_files": self.generated_files,
            "cross_validation": self.cross_validation,
            "warnings": self.warnings,
            "errors": self.errors,
            "duration_sec": round(self.duration_sec, 2),
        }


class MuseScoreRenderer:
    """Renders MusicXML to MSCZ, PDF, PNG, MIDI (and optional audio) via local MuseScore 4 CLI."""

    def __init__(self, config: Config):
        self.config = config
        self.status = discover_musescore(config)
        self.executable = self.status.path if self.status.found else None
        self.version = self.status.version
        self.timeout = int(config.get("engine.timeout_seconds", 600))
        self.parser = MusicXMLParser()

    @property
    def available(self) -> bool:
        return self.executable is not None

    def _build_env(self, home_dir: Path) -> dict[str, str]:
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["LC_ALL"] = "C.UTF-8"
        env["XDG_CONFIG_HOME"] = str(home_dir / "config")
        env["XDG_DATA_HOME"] = str(home_dir / "data")
        env["XDG_CACHE_HOME"] = str(home_dir / "cache")
        env["HOME"] = str(home_dir)
        (home_dir / "config").mkdir(parents=True, exist_ok=True)
        (home_dir / "data").mkdir(parents=True, exist_ok=True)
        (home_dir / "cache").mkdir(parents=True, exist_ok=True)
        portable_lib1 = PROJECT_ROOT / ".tools" / "syslibs" / "usr" / "lib" / "x86_64-linux-gnu"
        portable_lib2 = PROJECT_ROOT / ".tools" / "syslibs" / "lib" / "x86_64-linux-gnu"
        extra_libs = [str(p) for p in (portable_lib1, portable_lib2) if p.exists()]
        if extra_libs:
            cur_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = ":".join(extra_libs + ([cur_ld] if cur_ld else []))
        portable_fc = PROJECT_ROOT / ".tools" / "fonts_cfg" / "fonts.conf"
        if portable_fc.exists() and not env.get("FONTCONFIG_FILE"):
            env["FONTCONFIG_FILE"] = str(portable_fc)
        return env

    def _run_batch_job(
        self, input_xml: Path, outputs: list[Path], home_dir: Path
    ) -> tuple[bool, int, str, str]:
        assert self.executable is not None
        job_file = home_dir / "ms_job.json"
        job_payload = [{"in": str(input_xml), "out": [str(p) for p in outputs]}]
        job_file.write_text(json.dumps(job_payload, indent=2), encoding="utf-8")
        cmd = [self.executable, "-r", "300", "-j", str(job_file), "-platform", "offscreen"]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=self._build_env(home_dir),
            )
            return proc.returncode == 0, proc.returncode, proc.stdout or "", proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            return False, -2, "", f"MuseScore timed out after {self.timeout}s: {exc}"
        except Exception as exc:
            return False, -1, "", str(exc)

    def render_piece(
        self,
        input_xml: str | Path,
        output_dir: str | Path,
        stem: str,
        cross_validate: bool = True,
    ) -> MuseScoreRenderReport:
        in_p = Path(input_xml).resolve()
        out_p = Path(output_dir).resolve()
        out_p.mkdir(parents=True, exist_ok=True)

        if not self.executable:
            return MuseScoreRenderReport(
                available=False,
                success=False,
                errors=["MuseScore Studio 4 executable is not available in this environment."],
            )

        t0 = time.monotonic()
        generated: dict[str, Any] = {}
        warnings: list[str] = []
        errors: list[str] = []

        with tempfile.TemporaryDirectory(prefix="score_omr_mscore_") as tmp_home_str:
            tmp_home = Path(tmp_home_str)
            planned_outputs: list[Path] = []

            mscz_p = out_p / f"{stem}.mscz"
            pdf_p = out_p / f"{stem}.pdf"
            img_dir = out_p / "images"
            png_target = img_dir / f"{stem}.png"
            mid_p = out_p / f"{stem}.mid"
            audio_dir = out_p / "audio"
            wav_p = audio_dir / f"{stem}.wav"
            re_xml = tmp_home / "reexported.musicxml"

            if self.config.get("export.mscz", True):
                planned_outputs.append(mscz_p)
            if self.config.get("export.pdf", True):
                planned_outputs.append(pdf_p)
            if self.config.get("export.png", True):
                img_dir.mkdir(parents=True, exist_ok=True)
                planned_outputs.append(png_target)
            if self.config.get("export.midi", True):
                planned_outputs.append(mid_p)
            if self.config.get("export.audio", False):
                audio_dir.mkdir(parents=True, exist_ok=True)
                planned_outputs.append(wav_p)
            if cross_validate:
                planned_outputs.append(re_xml)

            ok, rc, out, err = self._run_batch_job(in_p, planned_outputs, tmp_home)
            self._collect_warnings(out + "\n" + err, warnings)

            if not ok:
                errors.append(f"MuseScore batch job exited with code {rc}: {err[-300:]}")

            if self.config.get("export.mscz", True):
                if mscz_p.exists() and mscz_p.stat().st_size > 0:
                    generated["mscz"] = str(mscz_p)
                else:
                    errors.append("MSCZ file was not generated.")
            if self.config.get("export.pdf", True):
                if pdf_p.exists() and pdf_p.stat().st_size > 0:
                    generated["pdf"] = str(pdf_p)
                else:
                    errors.append("PDF file was not generated.")
            if self.config.get("export.png", True):
                pngs = sorted(str(p.resolve()) for p in img_dir.glob(f"{stem}*.png"))
                if pngs:
                    generated["png"] = pngs
                else:
                    errors.append("PNG page images were not generated.")
            if self.config.get("export.midi", True):
                if mid_p.exists() and mid_p.stat().st_size > 0:
                    generated["midi"] = str(mid_p)
                else:
                    errors.append("MIDI file was not generated.")
            if self.config.get("export.audio", False):
                if wav_p.exists() and wav_p.stat().st_size > 0:
                    generated["audio"] = str(wav_p)
                else:
                    warnings.append("Optional WAV audio was not generated.")

            # Cross-validation: compare re-exported MusicXML structure against input without overwriting original
            cross_val: dict[str, Any] = {}
            if cross_validate:
                if re_xml.exists() and re_xml.stat().st_size > 0:
                    before = self.parser.parse(in_p)
                    after = self.parser.parse(re_xml)
                    adjustments: list[str] = []
                    if len(before.parts) != len(after.parts):
                        adjustments.append(
                            f"Part count changed on import: {len(before.parts)} -> {len(after.parts)}"
                        )
                    if before.total_staves != after.total_staves:
                        adjustments.append(
                            f"Staff count changed on import: {before.total_staves} -> {after.total_staves}"
                        )
                    if before.total_voices != after.total_voices:
                        adjustments.append(
                            f"Voice count changed on import: {before.total_voices} -> {after.total_voices}"
                        )
                    if before.measure_count != after.measure_count:
                        adjustments.append(
                            f"Measure count changed on import: {before.measure_count} -> {after.measure_count}"
                        )
                    if before.note_count != after.note_count:
                        adjustments.append(
                            f"Note count changed on import: {before.note_count} -> {after.note_count}"
                        )
                    cross_val = {
                        "reexport_ok": True,
                        "before": {
                            "parts": len(before.parts),
                            "staves": before.total_staves,
                            "voices": before.total_voices,
                            "measures": before.measure_count,
                            "notes": before.note_count,
                        },
                        "after": {
                            "parts": len(after.parts),
                            "staves": after.total_staves,
                            "voices": after.total_voices,
                            "measures": after.measure_count,
                            "notes": after.note_count,
                        },
                        "adjustments": adjustments,
                    }
                else:
                    cross_val = {"reexport_ok": False, "error": "Re-exported MusicXML missing"}

        dt = time.monotonic() - t0
        success = len(errors) == 0 and len(generated) > 0
        return MuseScoreRenderReport(
            available=True,
            success=success,
            executable=self.executable,
            version=self.version,
            generated_files=generated,
            cross_validation=cross_val,
            warnings=warnings[:30],
            errors=errors,
            duration_sec=dt,
        )

    @staticmethod
    def _collect_warnings(log_text: str, target: list[str]) -> None:
        for line in log_text.splitlines():
            low = line.lower()
            if (
                ("warn" in low or "error" in low)
                and "using fallback" not in low
                and "findlib:" not in low
                and line.strip() not in target
            ):
                target.append(line.strip())
                if len(target) >= 30:
                    return
