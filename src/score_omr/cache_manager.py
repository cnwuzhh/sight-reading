"""Content-addressed cache manager for incremental processing and resume."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import __version__


class CacheManager:
    """Computes deterministic cache keys incorporating input hashes, boundaries, tool versions, and config."""

    def __init__(self, work_dir: str | Path, enabled: bool = True):
        self.cache_dir = Path(work_dir) / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.enabled = enabled

    def make_key(
        self,
        page_hashes: list[str],
        piece_boundary: dict[str, Any],
        audiveris_version: str,
        musescore_version: str,
        config_snapshot: dict[str, Any],
    ) -> str:
        payload = {
            "program_version": __version__,
            "audiveris_version": audiveris_version,
            "musescore_version": musescore_version,
            "page_hashes": page_hashes,
            "piece_boundary": piece_boundary,
            "preprocessing": config_snapshot.get("preprocessing"),
            "recognition": config_snapshot.get("recognition"),
            "validation": config_snapshot.get("validation"),
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:24]

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        p = self.cache_dir / f"{key}.json"
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            # Verify referenced final MusicXML still exists
            final_xml = data.get("final_musicxml_path")
            if final_xml and not Path(final_xml).exists():
                return None
            return data
        except Exception:
            return None

    def put(self, key: str, value: dict[str, Any]) -> None:
        if not self.enabled:
            return
        p = self.cache_dir / f"{key}.json"
        tmp = p.with_suffix(".tmp.json")
        tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
