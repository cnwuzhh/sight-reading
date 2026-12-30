"""Input document management: natural sorting, SHA256, perceptual duplicate detection, manifest support."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import Config
from .models.document import Document, InputSource
from .models.page import Page
from .pdf_processor import render_pdf_to_images

_NATURAL_RE = re.compile(r"(\d+)")


def natural_sort_key(text: str) -> list[int | str]:
    """Natural sort key ensuring page2 precedes page10."""
    parts = _NATURAL_RE.split(text)
    key: list[int | str] = []
    for part in parts:
        if part.isdigit():
            key.append(int(part))
        else:
            key.append(part.lower())
    return key


def compute_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_dhash(image_path: str | Path, hash_size: int = 8) -> str:
    """Compute 64-bit difference hash for duplicate scan detection."""
    img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        with Image.open(image_path) as pil_img:
            img = np.array(pil_img.convert("L"))
    resized = cv2.resize(img, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    bits = "".join("1" if v else "0" for v in diff.flatten())
    return f"{int(bits, 2):0{hash_size * hash_size // 4}x}"


def hamming_distance_hex(h1: str, h2: str) -> int:
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def _detect_exif_rotation(image_path: Path) -> int:
    try:
        with Image.open(image_path) as im:
            exif = im.getexif()
            orientation = exif.get(274, 1) if exif else 1
            return {3: 180, 6: 90, 8: 270}.get(orientation, 0)
    except Exception:
        return 0


def _read_image_meta(image_path: Path) -> tuple[int, int, str, int]:
    with Image.open(image_path) as im:
        fmt = (im.format or image_path.suffix.lstrip(".")).upper()
        rot = _detect_exif_rotation(image_path)
        im_t = ImageOps.exif_transpose(im)
        w, h = im_t.size
    return w, h, fmt, rot


class InputManager:
    """Loads single images, directories, multi-page PDFs, and optional manifests into a Document."""

    def __init__(self, config: Config):
        self.config = config
        self.supported_exts = {
            ext.lower()
            for ext in config.get(
                "input.supported_extensions",
                [".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".pdf"],
            )
        }

    def load(
        self,
        input_path: str | Path,
        work_dir: str | Path,
        manifest_path: str | Path | None = None,
    ) -> tuple[Document, dict[str, Any] | None]:
        in_p = Path(input_path).resolve()
        if not in_p.exists():
            raise FileNotFoundError(f"Input path does not exist: {in_p}")

        work_p = Path(work_dir).resolve()
        originals_dir = work_p / "originals"
        originals_dir.mkdir(parents=True, exist_ok=True)

        manifest: dict[str, Any] | None = None
        if manifest_path:
            mp = Path(manifest_path)
            if not mp.exists():
                raise FileNotFoundError(f"Manifest not found: {mp}")
            with mp.open("r", encoding="utf-8") as f:
                manifest = json.load(f)

        files = self._collect_files(in_p, manifest)
        doc_id = hashlib.sha256(
            "|".join(str(p) for p in files).encode("utf-8")
        ).hexdigest()[:12]
        doc = Document(document_id=f"doc_{doc_id}")

        if in_p.is_dir():
            doc.sources.append(InputSource(path=str(in_p), source_type="directory"))
        elif in_p.suffix.lower() == ".pdf":
            doc.sources.append(
                InputSource(path=str(in_p), source_type="pdf", sha256=compute_sha256(in_p))
            )
        else:
            doc.sources.append(
                InputSource(path=str(in_p), source_type="image", sha256=compute_sha256(in_p))
            )

        preserve_originals = bool(self.config.get("input.preserve_originals", True))
        pdf_dpi = int(self.config.get("input.pdf_dpi", 400))

        page_index = 0
        for file_path in files:
            ext = file_path.suffix.lower()
            if ext == ".pdf":
                pdf_sha = compute_sha256(file_path)
                rendered = render_pdf_to_images(
                    file_path,
                    originals_dir / f"pdf_{file_path.stem}_{pdf_sha[:8]}",
                    dpi=pdf_dpi,
                )
                for item in rendered:
                    img_p = Path(item["image_path"])
                    sha = compute_sha256(img_p)
                    w, h, fmt, rot = _read_image_meta(img_p)
                    p_id = f"page_{page_index + 1:04d}"
                    page = Page(
                        page_id=p_id,
                        document_id=doc.document_id,
                        page_index=page_index,
                        original_filename=f"{file_path.name}#p{item['pdf_page_number']}",
                        original_path=str(file_path),
                        sha256=sha,
                        image_format=fmt,
                        width=w,
                        height=h,
                        pdf_page_number=item["pdf_page_number"],
                        rotation_deg=rot,
                        candidate_images={"original": str(img_p)},
                    )
                    doc.pages.append(page)
                    page_index += 1
            else:
                sha = compute_sha256(file_path)
                if preserve_originals:
                    copied = originals_dir / f"page_{page_index + 1:04d}_{file_path.name}"
                    if not copied.exists():
                        shutil.copy2(file_path, copied)
                    working_orig = copied
                else:
                    working_orig = file_path
                w, h, fmt, rot = _read_image_meta(working_orig)
                p_id = f"page_{page_index + 1:04d}"
                page = Page(
                    page_id=p_id,
                    document_id=doc.document_id,
                    page_index=page_index,
                    original_filename=file_path.name,
                    original_path=str(file_path),
                    sha256=sha,
                    image_format=fmt,
                    width=w,
                    height=h,
                    rotation_deg=rot,
                    candidate_images={"original": str(working_orig.resolve())},
                )
                doc.pages.append(page)
                page_index += 1

        if self.config.get("input.detect_duplicates", True):
            self._detect_duplicates(doc)

        return doc, manifest

    def _collect_files(self, in_p: Path, manifest: dict[str, Any] | None) -> list[Path]:
        if manifest and isinstance(manifest.get("pages"), list) and manifest["pages"]:
            ordered: list[Path] = []
            base = in_p if in_p.is_dir() else in_p.parent
            for entry in manifest["pages"]:
                rel = entry["file"] if isinstance(entry, dict) else str(entry)
                cand = Path(rel)
                if not cand.is_absolute():
                    cand = (base / rel).resolve()
                if not cand.exists():
                    raise FileNotFoundError(f"Manifest page file not found: {cand}")
                ordered.append(cand)
            return ordered

        if in_p.is_file():
            if in_p.suffix.lower() not in self.supported_exts:
                raise ValueError(f"Unsupported input format: {in_p.suffix}")
            return [in_p]

        files = [
            p
            for p in in_p.iterdir()
            if p.is_file() and p.suffix.lower() in self.supported_exts
        ]
        if self.config.get("input.natural_sort", True):
            files.sort(key=lambda p: natural_sort_key(p.name))
        else:
            files.sort(key=lambda p: p.name)
        return files

    def _detect_duplicates(self, doc: Document) -> None:
        threshold = int(self.config.get("input.duplicate_hamming_threshold", 4))
        seen_sha: dict[str, str] = {}
        seen_dhash: list[tuple[str, str]] = []

        for page in doc.pages:
            orig_path = page.candidate_images["original"]
            dhash = compute_dhash(orig_path)
            page.perceptual_hash = dhash

            if page.sha256 in seen_sha:
                first_id = seen_sha[page.sha256]
                page.duplicate_of = first_id
                doc.duplicate_warnings.append(
                    {
                        "page_id": page.page_id,
                        "duplicate_of": first_id,
                        "type": "exact_sha256",
                        "note": "Exact duplicate file detected; preserved for review (never auto-deleted).",
                    }
                )
            else:
                seen_sha[page.sha256] = page.page_id
                for prev_id, prev_hash in seen_dhash:
                    dist = hamming_distance_hex(dhash, prev_hash)
                    if dist <= threshold:
                        doc.duplicate_warnings.append(
                            {
                                "page_id": page.page_id,
                                "duplicate_of": prev_id,
                                "type": "near_duplicate_visual",
                                "hamming_distance": dist,
                                "note": "Visually similar page detected; kept untouched because musical repeats may look similar.",
                            }
                        )
                        break
                seen_dhash.append((page.page_id, dhash))
