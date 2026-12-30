"""PDF rendering and multi-page PDF assembly using PyMuPDF (fitz)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pymupdf as fitz  # PyMuPDF


def render_pdf_to_images(
    pdf_path: str | Path,
    output_dir: str | Path,
    dpi: int = 400,
    prefix: str | None = None,
) -> list[dict]:
    """Render each page of a PDF to PNG without altering the original PDF."""
    pdf_p = Path(pdf_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = prefix or pdf_p.stem

    pages_info: list[dict] = []
    doc = fitz.open(str(pdf_p))
    try:
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        for idx in range(len(doc)):
            page = doc.load_page(idx)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            out_file = out_dir / f"{stem}_page_{idx + 1:04d}.png"
            pix.save(str(out_file))
            pages_info.append(
                {
                    "pdf_page_number": idx + 1,
                    "image_path": str(out_file.resolve()),
                    "width": pix.width,
                    "height": pix.height,
                }
            )
    finally:
        doc.close()
    return pages_info


def images_to_pdf(
    image_paths: Iterable[str | Path],
    output_pdf: str | Path,
    target_dpi: float = 300.0,
) -> Path:
    """Combine one or more raster images into a single multi-page PDF at exact physical page size.

    Sizes each PDF page in points using `target_dpi` (width_pt = px * 72 / target_dpi) so that
    Audiveris (which rasterizes PDFs at 300 DPI by default) loads the exact pixel dimensions
    without blowing up past its 20M pixel sheet limit.
    """
    out_p = Path(output_pdf)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    try:
        for img_path in image_paths:
            p = Path(img_path)
            img_doc = fitz.open(str(p))
            try:
                rect = img_doc[0].rect
                w_pt = rect.width * 72.0 / target_dpi
                h_pt = rect.height * 72.0 / target_dpi
            finally:
                img_doc.close()
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), filename=str(p))
        tmp_out = out_p.with_suffix(".tmp.pdf")
        doc.save(str(tmp_out))
        tmp_out.replace(out_p)
    finally:
        doc.close()
    return out_p
