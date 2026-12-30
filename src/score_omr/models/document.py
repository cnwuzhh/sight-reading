"""Document and InputSource models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .page import Page


@dataclass
class InputSource:
    path: str
    source_type: str  # "image", "pdf", "directory"
    sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "source_type": self.source_type,
            "sha256": self.sha256,
        }


@dataclass
class Document:
    document_id: str
    sources: list[InputSource] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    sort_conflicts: list[dict[str, Any]] = field(default_factory=list)
    duplicate_warnings: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "sources": [s.to_dict() for s in self.sources],
            "page_count": len(self.pages),
            "pages": [p.to_dict() for p in self.pages],
            "sort_conflicts": self.sort_conflicts,
            "duplicate_warnings": self.duplicate_warnings,
        }
