"""Piece exporter: MXL packaging, individual part extraction, atomic writes, and batch ZIP archive."""

from __future__ import annotations

import shutil
import zipfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from lxml import etree


def write_mxl_archive(musicxml_path: str | Path, mxl_path: str | Path) -> Path:
    """Package a .musicxml file into a valid compressed .mxl archive with META-INF/container.xml."""
    xml_p = Path(musicxml_path)
    out_p = Path(mxl_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    inner_name = f"{out_p.stem}.musicxml"
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<container>\n"
        "  <rootfiles>\n"
        f'    <rootfile full-path="{inner_name}"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )
    tmp = out_p.with_suffix(".tmp.mxl")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"))
        zf.write(xml_p, arcname=inner_name)
    tmp.replace(out_p)
    return out_p


def export_individual_parts(musicxml_path: str | Path, parts_dir: str | Path) -> list[str]:
    """Extract each <part> from a multi-part full score into its own MusicXML file (optional supplement)."""
    xml_p = Path(musicxml_path)
    parser = etree.XMLParser(recover=False, resolve_entities=False, no_network=True)
    tree = etree.parse(str(xml_p), parser)
    root = tree.getroot()
    parts = root.findall("part")
    if len(parts) <= 1:
        return []

    out_dir = Path(parts_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[str] = []

    for idx, part in enumerate(parts, start=1):
        pid = part.attrib.get("id", f"P{idx}")
        new_root = deepcopy(root)
        # Keep only matching score-part in part-list
        pl = new_root.find("part-list")
        part_name = pid
        if pl is not None:
            for child in list(pl):
                tag = etree.QName(child).localname
                if tag == "score-part":
                    if child.attrib.get("id") != pid:
                        pl.remove(child)
                    else:
                        pn = child.find("part-name")
                        if pn is not None and pn.text and pn.text.strip():
                            part_name = pn.text.strip()
                elif tag == "part-group":
                    pl.remove(child)
        for p in list(new_root.findall("part")):
            if p.attrib.get("id") != pid:
                new_root.remove(p)

        safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in part_name).strip("_")
        out_file = out_dir / f"part_{idx:02d}_{safe_name or pid}.musicxml"
        tmp = out_file.with_suffix(".tmp.musicxml")
        etree.ElementTree(new_root).write(
            str(tmp), encoding="utf-8", xml_declaration=True, pretty_print=True
        )
        tmp.replace(out_file)
        created.append(str(out_file.resolve()))
    return created


def build_batch_zip(output_root: str | Path, zip_name: str = "all_scores.zip") -> Path:
    """Create a ZIP archive of all generated piece outputs and summary reports."""
    root = Path(output_root).resolve()
    zip_path = root / zip_name
    tmp_zip = root / f".{zip_name}.tmp"
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.name not in (zip_name, f".{zip_name}.tmp"):
                zf.write(p, arcname=p.relative_to(root).as_posix())
    tmp_zip.replace(zip_path)
    return zip_path


def copy_originals_to_piece(crop_paths: list[str | Path], target_dir: str | Path) -> list[str]:
    out = Path(target_dir)
    out.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for idx, src in enumerate(crop_paths, start=1):
        sp = Path(src)
        if sp.exists():
            dst = out / f"source_region_{idx:02d}{sp.suffix}"
            shutil.copy2(sp, dst)
            copied.append(str(dst.resolve()))
    return copied
