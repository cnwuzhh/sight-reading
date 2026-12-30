"""Audiveris OMR engine wrapper with headless execution, safe subprocess handling, and artifact extraction."""

from __future__ import annotations

import logging
import os
import subprocess
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config
from .environment import PROJECT_ROOT, discover_audiveris

logger = logging.getLogger(__name__)


@dataclass
class AudiverisRunResult:
    success: bool
    input_path: str
    output_dir: str
    return_code: int
    duration_sec: float
    command: list[str]
    musicxml_files: list[str] = field(default_factory=list)
    mxl_files: list[str] = field(default_factory=list)
    omr_files: list[str] = field(default_factory=list)
    stdout_log: str = ""
    stderr_log: str = ""
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "input_path": self.input_path,
            "output_dir": self.output_dir,
            "return_code": self.return_code,
            "duration_sec": round(self.duration_sec, 2),
            "command": self.command,
            "musicxml_files": self.musicxml_files,
            "mxl_files": self.mxl_files,
            "omr_files": self.omr_files,
            "warnings": self.warnings,
            "error": self.error,
        }


def extract_mxl_to_musicxml(mxl_path: Path, out_xml_path: Path) -> Path:
    """Extract the root MusicXML document from a compressed .mxl archive."""
    with zipfile.ZipFile(mxl_path, "r") as zf:
        rootfile = None
        if "META-INF/container.xml" in zf.namelist():
            import xml.etree.ElementTree as ET

            container = ET.fromstring(zf.read("META-INF/container.xml"))
            for elem in container.iter():
                if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                    rootfile = elem.attrib["full-path"]
                    break
        if rootfile is None:
            for name in zf.namelist():
                if (name.endswith(".xml") or name.endswith(".musicxml")) and not name.startswith(
                    "META-INF/"
                ):
                    rootfile = name
                    break
        if rootfile is None:
            raise ValueError(f"No MusicXML entry found inside {mxl_path}")
        data = zf.read(rootfile)
        out_xml_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_xml_path.with_suffix(".tmp.musicxml")
        tmp.write_bytes(data)
        tmp.replace(out_xml_path)
    return out_xml_path


class AudiverisEngine:
    """Invokes local Audiveris 5.x CLI in headless batch mode."""

    def __init__(self, config: Config, work_dir: str | Path | None = None):
        self.config = config
        self.status = discover_audiveris(config)
        self.executable = self.status.path if self.status.found else None
        self.version = self.status.version or "unknown"
        self.timeout = int(config.get("engine.timeout_seconds", 600))
        self.jvm_heap_mb = int(config.get("engine.jvm_max_heap_mb", 2048))
        base_work = Path(work_dir) if work_dir else (PROJECT_ROOT / "work")
        self.aud_home = (base_work / ".audiveris_home").resolve()
        (self.aud_home / "cache").mkdir(parents=True, exist_ok=True)
        (self.aud_home / "config").mkdir(parents=True, exist_ok=True)
        (self.aud_home / "data").mkdir(parents=True, exist_ok=True)

    @property
    def available(self) -> bool:
        return self.executable is not None

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["XDG_CACHE_HOME"] = str(self.aud_home / "cache")
        env["XDG_CONFIG_HOME"] = str(self.aud_home / "config")
        env["XDG_DATA_HOME"] = str(self.aud_home / "data")
        env["GDK_SCALE"] = "1"
        env["JAVA_TOOL_OPTIONS"] = (
            f"-Djava.awt.headless=true "
            f"-Dsun.java2d.uiScale=1 "
            f"-Xmx{self.jvm_heap_mb}m "
            f"-Duser.home={self.aud_home}"
        )
        # Support portable fontconfig/freetype libraries when container lacks /etc/fonts
        portable_lib = PROJECT_ROOT / ".tools" / "syslibs" / "usr" / "lib" / "x86_64-linux-gnu"
        if portable_lib.exists():
            cur_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = f"{portable_lib}:{cur_ld}" if cur_ld else str(portable_lib)
        portable_fc = PROJECT_ROOT / ".tools" / "fonts_cfg" / "fonts.conf"
        if portable_fc.exists() and not env.get("FONTCONFIG_FILE"):
            env["FONTCONFIG_FILE"] = str(portable_fc)
        return env

    def transcribe(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        save_omr: bool = True,
        force: bool = False,
        constants: dict[str, str] | None = None,
    ) -> AudiverisRunResult:
        in_p = Path(input_path).resolve()
        out_p = Path(output_dir).resolve()
        out_p.mkdir(parents=True, exist_ok=True)

        # In Audiveris 5.11.0, -force on a brand-new image causes an NPE in SheetStub.reachStep.
        # Ensure clean transcription by removing stale .omr files for this input stem when not forcing an .omr input.
        if in_p.suffix.lower() != ".omr":
            stale_omr = out_p / f"{in_p.stem}.omr"
            if stale_omr.exists():
                stale_omr.unlink()

        if not self.executable:
            return AudiverisRunResult(
                success=False,
                input_path=str(in_p),
                output_dir=str(out_p),
                return_code=-1,
                duration_sec=0.0,
                command=[],
                error="Audiveris executable not found.",
            )

        cmd = [self.executable, "-batch", "-transcribe", "-export"]
        if save_omr:
            cmd.append("-save")
        if force and in_p.suffix.lower() == ".omr":
            cmd.append("-force")
        if constants:
            for k, v in constants.items():
                cmd.extend(["-constant", f"{k}={v}"])
        cmd.extend(["-output", str(out_p), "--", str(in_p)])

        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=self._build_env(),
            )
            dt = time.monotonic() - t0
            stdout_log = proc.stdout or ""
            stderr_log = proc.stderr or ""
            rc = proc.returncode
        except subprocess.TimeoutExpired as exc:
            dt = time.monotonic() - t0
            return AudiverisRunResult(
                success=False,
                input_path=str(in_p),
                output_dir=str(out_p),
                return_code=-2,
                duration_sec=dt,
                command=cmd,
                error=f"Audiveris timed out after {self.timeout}s: {exc}",
            )
        except Exception as exc:
            dt = time.monotonic() - t0
            return AudiverisRunResult(
                success=False,
                input_path=str(in_p),
                output_dir=str(out_p),
                return_code=-1,
                duration_sec=dt,
                command=cmd,
                error=str(exc),
            )

        # Save run logs next to output
        (out_p / "audiveris_stdout.log").write_text(stdout_log, encoding="utf-8")
        (out_p / "audiveris_stderr.log").write_text(stderr_log, encoding="utf-8")

        # Collect generated .mxl, .musicxml, .xml, .omr files (Audiveris may output multiple movements!)
        mxl_files = sorted(str(p.resolve()) for p in out_p.rglob("*.mxl"))
        xml_files = sorted(
            str(p.resolve())
            for p in list(out_p.rglob("*.musicxml")) + list(out_p.rglob("*.xml"))
            if p.name != "container.xml"
        )
        omr_files = sorted(str(p.resolve()) for p in out_p.rglob("*.omr"))

        # Unpack every .mxl into an uncompressed .musicxml alongside it for lossless XML inspection
        unpacked_xml: list[str] = list(xml_files)
        for mxl_str in mxl_files:
            mxl_p = Path(mxl_str)
            target_xml = mxl_p.with_suffix(".musicxml")
            try:
                extract_mxl_to_musicxml(mxl_p, target_xml)
                if str(target_xml.resolve()) not in unpacked_xml:
                    unpacked_xml.append(str(target_xml.resolve()))
            except Exception as exc:
                logger.warning("Failed to extract %s: %s", mxl_p, exc)

        warnings: list[str] = []
        for line in (stdout_log + "\n" + stderr_log).splitlines():
            if "WARN" in line or "ERROR" in line:
                warnings.append(line.strip())
                if len(warnings) >= 50:
                    break

        success = rc == 0 and len(unpacked_xml) > 0
        error_msg = None
        if not success:
            if rc != 0:
                error_msg = f"Audiveris exited with code {rc}"
            else:
                error_msg = "Audiveris completed with exit code 0 but produced no MusicXML/MXL files."

        return AudiverisRunResult(
            success=success,
            input_path=str(in_p),
            output_dir=str(out_p),
            return_code=rc,
            duration_sec=dt,
            command=cmd,
            musicxml_files=sorted(unpacked_xml),
            mxl_files=mxl_files,
            omr_files=omr_files,
            stdout_log=str(out_p / "audiveris_stdout.log"),
            stderr_log=str(out_p / "audiveris_stderr.log"),
            warnings=warnings,
            error=error_msg,
        )
