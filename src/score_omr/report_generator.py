"""HTML, JSON, and CSV quality report generators for individual pieces and batch summaries."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

from .models.piece import PieceResult


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


class ReportGenerator:
    """Writes truthful, traceable per-piece and batch reports without fabricating ground-truth accuracy."""

    def write_piece_reports(self, result: PieceResult) -> dict[str, str]:
        out_dir = Path(result.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        meta_path = out_dir / "metadata.json"
        val_path = out_dir / "validation.json"
        corr_path = out_dir / "corrections.json"
        html_path = out_dir / "report.html"

        metadata = {
            "piece": result.piece.to_dict(),
            "status": result.status.value,
            "selected_candidate": result.selected_candidate,
            "candidate_selection_reason": result.candidate_selection_reason,
            "raw_musicxml_paths": result.raw_musicxml_paths,
            "final_musicxml_path": result.final_musicxml_path,
            "exported_files": result.exported_files,
            "musescore_report": result.musescore_report,
            "errors": result.errors,
        }
        _atomic_write_text(meta_path, json.dumps(metadata, indent=2, ensure_ascii=False))
        _atomic_write_text(
            val_path,
            json.dumps(
                {
                    "score_validation": result.validation,
                    "visual_validation": result.visual_validation,
                },
                indent=2,
                ensure_ascii=False,
            ),
        )
        _atomic_write_text(
            corr_path, json.dumps(result.corrections, indent=2, ensure_ascii=False)
        )

        # Render concise HTML report
        summary = result.validation.get("summary", {})
        metrics = result.validation.get("metrics", {})
        vis = result.visual_validation or {}
        sbs = result.exported_files.get("comparison", {}).get("side_by_side")
        sbs_rel = ""
        if sbs and Path(sbs).exists():
            try:
                sbs_rel = Path(sbs).relative_to(out_dir).as_posix()
            except ValueError:
                sbs_rel = str(sbs)

        status_color = {
            "PASS": "#2e7d32",
            "REVIEW": "#ed6c02",
            "FAIL": "#c62828",
            "BLOCKED": "#616161",
        }.get(result.status.value, "#333")

        issues_rows = []
        for cat, items in (result.validation.get("issues") or {}).items():
            for it in items[:50]:
                issues_rows.append(
                    f"<tr><td>{html.escape(cat)}</td><td>{html.escape(json.dumps(it, ensure_ascii=False))}</td></tr>"
                )
        issues_html = (
            "<table class='tbl'><tr><th>Category</th><th>Detail</th></tr>"
            + "".join(issues_rows)
            + "</table>"
            if issues_rows
            else "<p>No rule validation issues recorded.</p>"
        )

        img_html = (
            f"<h2>Original vs Rendered Comparison</h2><img src='{html.escape(sbs_rel)}' style='max-width:100%;border:1px solid #ccc;'/>"
            if sbs_rel
            else "<p>Comparison image not generated (MuseScore render unavailable or skipped).</p>"
        )

        page_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>{html.escape(result.piece.title)} - Score OMR Report</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #222; }}
.badge {{ display:inline-block; padding:4px 10px; border-radius:4px; color:#fff; font-weight:600; background:{status_color}; }}
.grid {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap:12px; margin:16px 0; }}
.card {{ border:1px solid #ddd; border-radius:6px; padding:12px; background:#fafafa; }}
.tbl {{ border-collapse:collapse; width:100%; margin-top:12px; font-size:13px; }}
.tbl th, .tbl td {{ border:1px solid #ddd; padding:6px 8px; text-align:left; }}
.tbl th {{ background:#f0f0f0; }}
.note {{ color:#555; font-size:13px; }}
</style>
</head>
<body>
<h1>{html.escape(result.piece.title)} <span class="badge">{html.escape(result.status.value)}</span></h1>
<p class="note">Piece ID: {html.escape(result.piece.piece_id)} | Category: {html.escape(result.piece.category)} | Source pages (1-based): {[p + 1 for p in result.piece.source_pages]}</p>
<p class="note">Note: PASS indicates defined automated checks passed; heuristic scores are NOT ground-truth note accuracy.</p>
<div class="grid">
  <div class="card"><b>Parts / Instruments</b><br/>{summary.get('part_count', 0)}</div>
  <div class="card"><b>Staves / Voices</b><br/>{summary.get('total_staves', 0)} / {summary.get('total_voices', 0)}</div>
  <div class="card"><b>Measures</b><br/>{summary.get('measure_count', 0)} (duration pass: {metrics.get('passed_measures', 0)}/{metrics.get('checked_measures', 0)})</div>
  <div class="card"><b>Notes / Chords / Rests</b><br/>{summary.get('note_count', 0)} / {summary.get('chord_count', 0)} / {summary.get('rest_count', 0)}</div>
  <div class="card"><b>Visual Check Coverage</b><br/>{vis.get('visual_coverage_ratio', 0.0):.1%}</div>
  <div class="card"><b>Auto Fixes (Class A)</b><br/>{len(result.corrections)}</div>
</div>
<h2>Candidate Selection</h2>
<p>{html.escape(result.candidate_selection_reason or 'Single candidate')}</p>
<h2>Validation &amp; Review Findings</h2>
{issues_html}
{img_html}
</body>
</html>
"""
        _atomic_write_text(html_path, page_html)
        return {
            "metadata": str(meta_path.resolve()),
            "validation": str(val_path.resolve()),
            "corrections": str(corr_path.resolve()),
            "html": str(html_path.resolve()),
        }

    def write_batch_summary(
        self,
        output_root: str | Path,
        results: list[PieceResult],
        env_info: dict[str, Any],
    ) -> dict[str, str]:
        root = Path(output_root)
        root.mkdir(parents=True, exist_ok=True)
        summary_json = root / "summary.json"
        summary_csv = root / "summary.csv"
        report_html = root / "report.html"

        counts = {"PASS": 0, "REVIEW": 0, "FAIL": 0, "BLOCKED": 0}
        rows: list[dict[str, Any]] = []
        for r in results:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
            s = r.validation.get("summary", {})
            m = r.validation.get("metrics", {})
            v = r.visual_validation or {}
            rows.append(
                {
                    "piece_id": r.piece.piece_id,
                    "title": r.piece.title,
                    "category": r.piece.category,
                    "status": r.status.value,
                    "pages": ",".join(str(p + 1) for p in r.piece.source_pages),
                    "parts": s.get("part_count", 0),
                    "staves": s.get("total_staves", 0),
                    "voices": s.get("total_voices", 0),
                    "measures": s.get("measure_count", 0),
                    "notes": s.get("note_count", 0),
                    "duration_pass_ratio": m.get("measure_duration_pass_ratio", 0.0),
                    "visual_coverage_ratio": v.get("visual_coverage_ratio", 0.0),
                    "auto_fixes": len(r.corrections),
                    "output_dir": r.output_dir,
                }
            )

        payload = {
            "total_pieces": len(results),
            "status_counts": counts,
            "environment": {
                "os": env_info.get("os"),
                "python_version": env_info.get("python_version"),
                "audiveris": env_info.get("tools", {}).get("audiveris"),
                "musescore": env_info.get("tools", {}).get("musescore"),
            },
            "pieces": rows,
        }
        _atomic_write_text(summary_json, json.dumps(payload, indent=2, ensure_ascii=False))

        # CSV summary
        fieldnames = [
            "piece_id",
            "title",
            "category",
            "status",
            "pages",
            "parts",
            "staves",
            "voices",
            "measures",
            "notes",
            "duration_pass_ratio",
            "visual_coverage_ratio",
            "auto_fixes",
            "output_dir",
        ]
        tmp_csv = summary_csv.with_suffix(".csv.tmp")
        with tmp_csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        tmp_csv.replace(summary_csv)

        # Batch HTML report
        tr_html = "".join(
            f"<tr><td>{html.escape(str(row['piece_id']))}</td>"
            f"<td>{html.escape(str(row['title']))}</td>"
            f"<td>{html.escape(str(row['category']))}</td>"
            f"<td><b>{html.escape(str(row['status']))}</b></td>"
            f"<td>{html.escape(str(row['pages']))}</td>"
            f"<td>{row['parts']}</td><td>{row['voices']}</td><td>{row['measures']}</td>"
            f"<td>{row['notes']}</td><td>{row['duration_pass_ratio']:.1%}</td>"
            f"<td>{row['visual_coverage_ratio']:.1%}</td></tr>"
            for row in rows
        )
        batch_html = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"/><title>Score OMR Batch Summary</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 14px; }}
th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
th {{ background: #f4f4f4; }}
</style></head>
<body>
<h1>Score OMR Batch Recognition Summary</h1>
<p>Total pieces: {len(results)} | PASS: {counts['PASS']} | REVIEW: {counts['REVIEW']} | FAIL: {counts['FAIL']} | BLOCKED: {counts['BLOCKED']}</p>
<table>
<tr><th>ID</th><th>Title</th><th>Category</th><th>Status</th><th>Pages</th><th>Parts</th><th>Voices</th><th>Measures</th><th>Notes</th><th>Duration Pass</th><th>Visual Coverage</th></tr>
{tr_html}
</table>
</body></html>
"""
        _atomic_write_text(report_html, batch_html)
        return {
            "summary_json": str(summary_json.resolve()),
            "summary_csv": str(summary_csv.resolve()),
            "report_html": str(report_html.resolve()),
        }
