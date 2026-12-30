"""Environment inspection and executable discovery for Audiveris, MuseScore, Java, and OCR."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class ToolStatus:
    name: str
    found: bool
    path: str | None = None
    version: str | None = None
    help_snippet: str | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "found": self.found,
            "path": self.path,
            "version": self.version,
            "notes": self.notes,
        }


def _run_probe(cmd: list[str], timeout: int = 20, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return -1, "", str(exc)


def _find_candidate(configured: str, system_names: list[str], local_paths: list[Path]) -> str | None:
    if configured and configured != "auto":
        p = Path(configured).expanduser()
        if p.exists():
            return str(p.resolve())
        resolved = shutil.which(configured)
        if resolved:
            return resolved
        return None

    for lp in local_paths:
        if lp.exists() and os.access(lp, os.X_OK):
            return str(lp.resolve())

    for name in system_names:
        resolved = shutil.which(name)
        if resolved:
            return resolved
    return None


def discover_audiveris(config: Config) -> ToolStatus:
    local_candidates = [
        PROJECT_ROOT / ".tools" / "audiveris" / "opt" / "audiveris" / "bin" / "Audiveris",
        PROJECT_ROOT / ".tools" / "audiveris" / "usr" / "bin" / "audiveris",
        PROJECT_ROOT / ".tools" / "audiveris" / "bin" / "Audiveris",
        Path("/opt/audiveris/bin/Audiveris"),
    ]
    path = _find_candidate(
        str(config.get("engine.audiveris_path", "auto")),
        ["Audiveris", "audiveris"],
        local_candidates,
    )
    if not path:
        return ToolStatus(
            name="audiveris",
            found=False,
            notes=["Audiveris not found in PATH or .tools/audiveris"],
        )

    aud_home = PROJECT_ROOT / "work" / ".audiveris_home"
    (aud_home / "cache").mkdir(parents=True, exist_ok=True)
    (aud_home / "config").mkdir(parents=True, exist_ok=True)
    (aud_home / "data").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["XDG_CACHE_HOME"] = str(aud_home / "cache")
    env["XDG_CONFIG_HOME"] = str(aud_home / "config")
    env["XDG_DATA_HOME"] = str(aud_home / "data")
    env["GDK_SCALE"] = "1"
    env["JAVA_TOOL_OPTIONS"] = (
        f"-Djava.awt.headless=true -Dsun.java2d.uiScale=1 -Duser.home={aud_home}"
    )
    rc, out, err = _run_probe([path, "-batch", "-version"], timeout=30, env=env)
    combined = (out + "\n" + err).strip()
    version = None
    for line in combined.splitlines():
        if "version:" in line.lower():
            version = line.split(":", 1)[1].strip()
            break
    notes: list[str] = []
    if rc != 0:
        notes.append(f"Audiveris -batch -version exited with code {rc}")
    return ToolStatus(
        name="audiveris",
        found=(rc == 0),
        path=path,
        version=version or "detected",
        help_snippet="\n".join(combined.splitlines()[:25]),
        notes=notes,
    )


def discover_musescore(config: Config) -> ToolStatus:
    local_candidates = [
        PROJECT_ROOT / ".tools" / "musescore" / "squashfs-root" / "AppRun",
        PROJECT_ROOT / ".tools" / "musescore" / "squashfs-root" / "bin" / "mscore4portable",
        PROJECT_ROOT / ".tools" / "musescore" / "mscore",
    ]
    path = _find_candidate(
        str(config.get("engine.musescore_path", "auto")),
        ["mscore4", "musescore4", "mscore", "musescore", "mscore4portable"],
        local_candidates,
    )
    if not path:
        return ToolStatus(
            name="musescore",
            found=False,
            notes=["MuseScore 4 not found in PATH or .tools/musescore"],
        )

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    portable_lib1 = PROJECT_ROOT / ".tools" / "syslibs" / "usr" / "lib" / "x86_64-linux-gnu"
    portable_lib2 = PROJECT_ROOT / ".tools" / "syslibs" / "lib" / "x86_64-linux-gnu"
    extra_libs = [str(p) for p in (portable_lib1, portable_lib2) if p.exists()]
    if extra_libs:
        cur_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = ":".join(extra_libs + ([cur_ld] if cur_ld else []))
    portable_fc = PROJECT_ROOT / ".tools" / "fonts_cfg" / "fonts.conf"
    if portable_fc.exists() and not env.get("FONTCONFIG_FILE"):
        env["FONTCONFIG_FILE"] = str(portable_fc)

    rc, out, err = _run_probe([path, "-platform", "offscreen", "--version"], timeout=30, env=env)
    combined = (out + "\n" + err).strip()
    version = None
    for line in reversed(combined.splitlines()):
        stripped = line.strip()
        if stripped.lower().startswith("musescore"):
            version = stripped
            break
    notes: list[str] = []
    if rc != 0:
        notes.append(f"MuseScore --version exited with code {rc}: {err[:200]}")
    return ToolStatus(
        name="musescore",
        found=(rc == 0),
        path=path,
        version=version or "detected",
        notes=notes,
    )


def discover_java(config: Config) -> ToolStatus:
    local_candidates = [
        PROJECT_ROOT / ".tools" / "audiveris" / "opt" / "audiveris" / "lib" / "runtime" / "bin" / "java",
        PROJECT_ROOT / ".tools" / "jdk" / "bin" / "java",
    ]
    path = _find_candidate(
        str(config.get("engine.java_path", "auto")),
        ["java"],
        local_candidates,
    )
    if not path:
        return ToolStatus(name="java", found=False, notes=["Java runtime not found"])
    rc, out, err = _run_probe([path, "-version"], timeout=15)
    combined = (out + "\n" + err).strip()
    first = combined.splitlines()[0] if combined else "unknown"
    return ToolStatus(name="java", found=(rc == 0), path=path, version=first)


def discover_tesseract(config: Config) -> ToolStatus:
    path = _find_candidate(
        str(config.get("engine.tesseract_path", "auto")),
        ["tesseract"],
        [],
    )
    if not path:
        return ToolStatus(
            name="tesseract",
            found=False,
            notes=["Optional OCR engine tesseract not installed; layout-only fallback active"],
        )
    rc, out, err = _run_probe([path, "--version"], timeout=15)
    first = (out or err).splitlines()[0] if (out or err) else "unknown"
    return ToolStatus(name="tesseract", found=(rc == 0), path=path, version=first)


def check_unicode_path_support() -> bool:
    try:
        with tempfile.TemporaryDirectory(prefix="score_omr_中文路径_") as tmp:
            p = Path(tmp) / "测试乐谱.txt"
            p.write_text("ok", encoding="utf-8")
            return p.read_text(encoding="utf-8") == "ok"
    except Exception:
        return False


def check_python_packages() -> dict[str, str | None]:
    packages = [
        "cv2",
        "PIL",
        "numpy",
        "scipy",
        "lxml",
        "pymupdf",
        "yaml",
        "music21",
        "fastapi",
        "uvicorn",
    ]
    result: dict[str, str | None] = {}
    for pkg in packages:
        try:
            mod = __import__(pkg)
            result[pkg] = getattr(mod, "__version__", "installed")
        except Exception:
            result[pkg] = None
    return result


def inspect_environment(config: Config | None = None) -> dict[str, Any]:
    cfg = config or Config.load()
    disk = shutil.disk_usage(PROJECT_ROOT)
    mem_total_mb = None
    mem_avail_mb = None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    mem_total_mb = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail_mb = int(line.split()[1]) // 1024
    except Exception:
        pass

    audiveris = discover_audiveris(cfg)
    musescore = discover_musescore(cfg)
    java = discover_java(cfg)
    tesseract = discover_tesseract(cfg)
    py_pkgs = check_python_packages()

    return {
        "os": platform.platform(),
        "system": platform.system(),
        "architecture": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "memory_total_mb": mem_total_mb,
        "memory_available_mb": mem_avail_mb,
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "headless_display": os.environ.get("DISPLAY") is None,
        "xvfb_available": shutil.which("xvfb-run") is not None,
        "unicode_path_supported": check_unicode_path_support(),
        "tools": {
            "audiveris": audiveris.to_dict(),
            "musescore": musescore.to_dict(),
            "java": java.to_dict(),
            "tesseract": tesseract.to_dict(),
        },
        "python_packages": py_pkgs,
        "ready_for_omr": audiveris.found and all(
            py_pkgs.get(k) is not None for k in ["cv2", "PIL", "numpy", "lxml", "music21", "yaml"]
        ),
        "ready_for_render": musescore.found,
    }
