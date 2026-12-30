"""Safe Class-A MusicXML corrector with full before/after audit logging. Never invents notes or durations."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lxml import etree

from .config import Config


class ScoreCorrector:
    """Performs ONLY deterministic, lossless Class-A XML fixes via targeted lxml edits.

    Class-B (image-evidence fixes) and Class-C (ambiguous/missing music) are NEVER guessed;
    they are routed to human review.
    """

    def __init__(self, config: Config):
        self.config = config

    def apply_safe_fixes(
        self,
        input_xml: str | Path,
        output_xml: str | Path,
        piece_id: str,
    ) -> list[dict[str, Any]]:
        in_p = Path(input_xml)
        out_p = Path(output_xml)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        mode = str(self.config.get("validation.auto_fix", "safe_only"))
        corrections: list[dict[str, Any]] = []

        parser = etree.XMLParser(recover=False, resolve_entities=False, no_network=True)
        tree = etree.parse(str(in_p), parser)
        root = tree.getroot()

        if mode in ("none", "false", "False"):
            tmp = out_p.with_suffix(".tmp.musicxml")
            tree.write(str(tmp), encoding="utf-8", xml_declaration=True, pretty_print=True)
            tmp.replace(out_p)
            return corrections

        now = datetime.now(timezone.utc).isoformat()

        # Class-A Fix 1: Ensure every <part id="..."> has a matching <score-part id="..."> in <part-list>
        part_list = root.find("part-list")
        if part_list is None:
            part_list = etree.Element("part-list")
            root.insert(0, part_list)
            corrections.append(
                {
                    "class": "A",
                    "piece_id": piece_id,
                    "field": "part-list",
                    "original": None,
                    "modified": "inserted <part-list>",
                    "reason": "Missing required <part-list> container in score-partwise.",
                    "method": "xml_local_patch",
                    "timestamp": now,
                }
            )

        existing_sp_ids = {
            sp.attrib.get("id") for sp in part_list.findall("score-part") if sp.attrib.get("id")
        }
        seen_part_ids: set[str] = set()
        for idx, part in enumerate(root.findall("part"), start=1):
            pid = part.attrib.get("id", "").strip()
            if not pid or pid in seen_part_ids:
                new_pid = f"P{idx}"
                while new_pid in seen_part_ids or new_pid in existing_sp_ids:
                    idx += 1
                    new_pid = f"P{idx}"
                corrections.append(
                    {
                        "class": "A",
                        "piece_id": piece_id,
                        "part_id": new_pid,
                        "field": "part@id",
                        "original": pid or None,
                        "modified": new_pid,
                        "reason": "Missing or duplicate part ID resolved deterministically.",
                        "method": "xml_local_patch",
                        "timestamp": now,
                    }
                )
                part.attrib["id"] = new_pid
                pid = new_pid
            seen_part_ids.add(pid)

            if pid not in existing_sp_ids:
                sp = etree.SubElement(part_list, "score-part", id=pid)
                pn = etree.SubElement(sp, "part-name")
                pn.text = f"Part {pid}"
                existing_sp_ids.add(pid)
                corrections.append(
                    {
                        "class": "A",
                        "piece_id": piece_id,
                        "part_id": pid,
                        "field": "part-list/score-part",
                        "original": None,
                        "modified": f"<score-part id='{pid}'>",
                        "reason": "Added missing score-part reference for existing <part>.",
                        "method": "xml_local_patch",
                        "timestamp": now,
                    }
                )

            # Class-A Fix 2: Ensure every <measure> has a non-empty number attribute
            for m_idx, m in enumerate(part.findall("measure"), start=1):
                if not m.attrib.get("number"):
                    m.attrib["number"] = str(m_idx)
                    corrections.append(
                        {
                            "class": "A",
                            "piece_id": piece_id,
                            "part_id": pid,
                            "measure": str(m_idx),
                            "field": "measure@number",
                            "original": None,
                            "modified": str(m_idx),
                            "reason": "Added missing measure number attribute.",
                            "method": "xml_local_patch",
                            "timestamp": now,
                        }
                    )

        # Class-A Fix 3: Ensure version attribute exists on score-partwise root
        if root.tag.endswith("score-partwise") and not root.attrib.get("version"):
            root.attrib["version"] = "4.0"
            corrections.append(
                {
                    "class": "A",
                    "piece_id": piece_id,
                    "field": "score-partwise@version",
                    "original": None,
                    "modified": "4.0",
                    "reason": "Added explicit MusicXML version attribute.",
                    "method": "xml_local_patch",
                    "timestamp": now,
                }
            )

        tmp = out_p.with_suffix(".tmp.musicxml")
        tree.write(str(tmp), encoding="utf-8", xml_declaration=True, pretty_print=True)
        tmp.replace(out_p)
        return corrections
