"""End-to-end OMR pipeline orchestrating input, preprocessing, layout, segmentation, Audiveris, validation, and MuseScore."""

from __future__ import annotations

import json
import logging
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import cv2

from .audiveris_engine import AudiverisEngine
from .cache_manager import CacheManager
from .candidate_selector import CandidateEvaluation, CandidateSelector
from .comparison_generator import ComparisonGenerator
from .config import Config
from .environment import inspect_environment
from .exporter import (
    build_batch_zip,
    copy_originals_to_piece,
    export_individual_parts,
    write_mxl_archive,
)
from .image_preprocessor import ImagePreprocessor
from .input_manager import InputManager
from .models.document import Document
from .models.page import Page
from .models.piece import BoundaryDecision, PieceCandidate, PieceResult, PieceStatus
from .musescore_renderer import MuseScoreRenderer
from .musicxml_merger import merge_musicxml_files
from .page_analyzer import PageAnalyzer
from .pdf_processor import images_to_pdf
from .piece_segmenter import PieceSegmenter, export_editable_manifest
from .report_generator import ReportGenerator
from .score_corrector import ScoreCorrector
from .score_validator import ScoreValidator
from .visual_validator import VisualValidator

logger = logging.getLogger(__name__)


def _safe_folder_name(piece: PieceCandidate) -> str:
    clean_title = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", piece.title).strip(" _.")
    clean_title = re.sub(r"\s+", "_", clean_title)
    if piece.category == "example":
        return f"{piece.piece_id}_{clean_title}" if clean_title else piece.piece_id
    if clean_title.startswith(f"{piece.piece_id}_"):
        return clean_title
    return f"{piece.piece_id}_{clean_title}" if clean_title else f"Piece_{piece.piece_id}"


class OMRPipeline:
    """Main orchestrator for single-image, multi-image, folder, and multi-page PDF recognition."""

    def __init__(self, config: Config, work_dir: str | Path | None = None):
        self.config = config
        self.work_dir = Path(work_dir).resolve() if work_dir else None
        self.input_manager = InputManager(config)
        self.preprocessor = ImagePreprocessor(config)
        self.page_analyzer = PageAnalyzer(config)
        self.segmenter = PieceSegmenter(config)
        self.validator = ScoreValidator(config)
        self.corrector = ScoreCorrector(config)
        self.selector = CandidateSelector()
        self.visual_validator = VisualValidator()
        self.comparison_gen = ComparisonGenerator()
        self.reporter = ReportGenerator()

    def analyze_only(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        manifest_path: str | Path | None = None,
    ) -> dict[str, Any]:
        out_root = Path(output_dir).resolve()
        work_root = self.work_dir or (out_root.parent / "work")
        work_root.mkdir(parents=True, exist_ok=True)
        out_root.mkdir(parents=True, exist_ok=True)

        doc, manifest = self.input_manager.load(input_path, work_root, manifest_path)
        for page in doc.pages:
            self.preprocessor.process_page(page, work_root)
            self.page_analyzer.analyze_page(page)

        pieces, decisions = self.segmenter.segment(doc, manifest)
        manifest_out = export_editable_manifest(doc, pieces, decisions, out_root / "manifest.json")
        doc_out = out_root / "layout_analysis.json"
        doc_out.write_text(json.dumps(doc.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

        return {
            "document": doc.to_dict(),
            "pieces": [p.to_dict() for p in pieces],
            "boundary_decisions": [d.to_dict() for d in decisions],
            "manifest_path": str(manifest_out.resolve()),
            "layout_path": str(doc_out.resolve()),
        }

    def run(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        manifest_path: str | Path | None = None,
        only_piece_id: str | None = None,
    ) -> dict[str, Any]:
        out_root = Path(output_dir).resolve()
        work_root = self.work_dir or (out_root.parent / "work")
        work_root.mkdir(parents=True, exist_ok=True)
        out_root.mkdir(parents=True, exist_ok=True)

        env_info = inspect_environment(self.config)
        audiveris = AudiverisEngine(self.config, work_dir=work_root)
        musescore = MuseScoreRenderer(self.config)
        cache = CacheManager(work_root, enabled=bool(self.config.get("performance.cache", True)))

        # Step 1: Load & sort inputs
        doc, manifest = self.input_manager.load(input_path, work_root, manifest_path)

        # Step 2: Preprocess & analyze layout
        for page in doc.pages:
            self.preprocessor.process_page(page, work_root)
            self.page_analyzer.analyze_page(page)

        # Step 3: Segment pieces (auto or manifest-driven)
        pieces, decisions = self.segmenter.segment(doc, manifest)
        manifest_out = export_editable_manifest(doc, pieces, decisions, out_root / "manifest.json")
        (work_root / "layout").mkdir(parents=True, exist_ok=True)
        (work_root / "layout" / "document.json").write_text(
            json.dumps(doc.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
        )

        # Save project state for resume / single-piece retry
        state_path = work_root / "project_state.json"
        state_path.write_text(
            json.dumps(
                {
                    "input_path": str(Path(input_path).resolve()),
                    "output_dir": str(out_root),
                    "manifest_path": str(manifest_out.resolve()),
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        target_pieces = [
            p
            for p in pieces
            if not p.ignored and (only_piece_id is None or p.piece_id == only_piece_id)
        ]

        page_map = {p.page_id: p for p in doc.pages}
        workers = max(1, int(self.config.get("performance.workers", 2)))
        # Limit JVM concurrency based on available memory (~1.8GB per Audiveris worker)
        avail_mb = env_info.get("memory_available_mb") or 4096
        max_safe_workers = max(1, min(workers, avail_mb // 1800))

        results: list[PieceResult] = []
        if max_safe_workers == 1 or len(target_pieces) <= 1:
            for piece in target_pieces:
                results.append(
                    self._process_single_piece(
                        piece, page_map, work_root, out_root, audiveris, musescore, cache
                    )
                )
        else:
            with ThreadPoolExecutor(max_workers=max_safe_workers) as pool:
                fut_map = {
                    pool.submit(
                        self._process_single_piece,
                        piece,
                        page_map,
                        work_root,
                        out_root,
                        audiveris,
                        musescore,
                        cache,
                    ): piece
                    for piece in target_pieces
                }
                for fut in as_completed(fut_map):
                    piece = fut_map[fut]
                    try:
                        results.append(fut.result())
                    except Exception as exc:
                        logger.exception("Piece %s failed unexpectedly", piece.piece_id)
                        results.append(
                            PieceResult(
                                piece=piece,
                                status=PieceStatus.FAIL,
                                output_dir=str(out_root / "failed" / _safe_folder_name(piece)),
                                errors=[f"Unhandled exception: {exc}"],
                            )
                        )

        results.sort(key=lambda r: r.piece.order_index)

        # Write batch summary reports & optional ZIP
        summary_files = self.reporter.write_batch_summary(out_root, results, env_info)
        zip_path = None
        if self.config.get("export.zip", True) and results:
            zip_path = str(build_batch_zip(out_root).resolve())

        return {
            "document_id": doc.document_id,
            "page_count": len(doc.pages),
            "piece_count": len(results),
            "manifest_path": str(manifest_out.resolve()),
            "summary_files": summary_files,
            "zip_path": zip_path,
            "results": [r.to_dict() for r in results],
        }

    def _crop_piece_slices(
        self,
        piece: PieceCandidate,
        page_map: dict[str, Page],
        work_root: Path,
        candidate_key: str,
    ) -> list[Path]:
        seg_dir = work_root / "segments" / piece.piece_id / candidate_key
        seg_dir.mkdir(parents=True, exist_ok=True)
        crop_paths: list[Path] = []
        for idx, sl in enumerate(piece.slices, start=1):
            page = page_map[sl.page_id]
            img_path = page.candidate_images.get(candidate_key) or page.candidate_images["original"]
            img = cv2.imread(img_path, cv2.IMREAD_COLOR)
            if img is None:
                continue
            h, w = img.shape[:2]
            x1, y1, x2, y2 = sl.crop_bbox
            # If single-piece full page, keep original page margins intact
            if len(sl.system_indices) == len(page.systems) and len(page.systems) > 0:
                crop = img
            else:
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(w, x2), min(h, y2)
                crop = img[y1:y2, x1:x2]
            # Audiveris enforces a hard 20,000,000 pixel cap per sheet; proportionally fit if oversized.
            ch, cw = crop.shape[:2]
            max_pixels = 18_000_000
            if ch * cw > max_pixels:
                scale = (max_pixels / float(ch * cw)) ** 0.5
                crop = cv2.resize(
                    crop,
                    (max(1, int(cw * scale)), max(1, int(ch * scale))),
                    interpolation=cv2.INTER_AREA,
                )
            out_p = seg_dir / f"slice_{idx:02d}_{sl.page_id}.png"
            cv2.imwrite(str(out_p), crop)
            crop_paths.append(out_p)
        return crop_paths

    def _process_single_piece(
        self,
        piece: PieceCandidate,
        page_map: dict[str, Page],
        work_root: Path,
        out_root: Path,
        audiveris: AudiverisEngine,
        musescore: MuseScoreRenderer,
        cache: CacheManager,
    ) -> PieceResult:
        folder_name = _safe_folder_name(piece)
        if piece.category == "example":
            piece_out_dir = out_root / "examples" / folder_name
        else:
            piece_out_dir = out_root / folder_name
        piece_out_dir.mkdir(parents=True, exist_ok=True)

        if not audiveris.available:
            res = PieceResult(
                piece=piece,
                status=PieceStatus.BLOCKED,
                output_dir=str(piece_out_dir),
                errors=["Audiveris executable not available in environment."],
            )
            self.reporter.write_piece_reports(res)
            return res

        # Check cache
        page_hashes = [page_map[sl.page_id].sha256 for sl in piece.slices if sl.page_id in page_map]
        cache_key = cache.make_key(
            page_hashes=page_hashes,
            piece_boundary=piece.to_dict(),
            audiveris_version=audiveris.version,
            musescore_version=musescore.version or "none",
            config_snapshot=self.config.to_dict(),
        )
        cached = cache.get(cache_key)
        if cached and self.config.get("performance.resume", True):
            logger.info("Cache hit for piece %s (%s)", piece.piece_id, cache_key)
            return PieceResult(
                piece=piece,
                status=PieceStatus(cached["status"]),
                output_dir=cached["output_dir"],
                selected_candidate=cached.get("selected_candidate"),
                candidate_selection_reason=cached.get("candidate_selection_reason", "Loaded from cache"),
                raw_musicxml_paths=cached.get("raw_musicxml_paths", []),
                final_musicxml_path=cached.get("final_musicxml_path"),
                exported_files=cached.get("exported_files", {}),
                validation=cached.get("validation", {}),
                corrections=cached.get("corrections", []),
                visual_validation=cached.get("visual_validation", {}),
                musescore_report=cached.get("musescore_report", {}),
                errors=cached.get("errors", []),
            )

        # Determine preprocessing candidates to evaluate
        cand_count = max(1, int(self.config.get("recognition.candidate_count", 3)))
        preferred_order = ["enhanced", "original", "binary"]
        candidates_to_try = preferred_order[:cand_count]

        # Estimate expected measure count from layout detection
        est_measures = sum(
            page_map[sl.page_id].systems[si].estimated_measure_count
            for sl in piece.slices
            if sl.page_id in page_map
            for si in sl.system_indices
            if si < len(page_map[sl.page_id].systems)
        )

        evaluations: list[CandidateEvaluation] = []
        raw_xml_archive: list[str] = []
        aud_errors: list[str] = []
        source_crops_for_visual: list[Path] = []

        for cand_name in candidates_to_try:
            crops = self._crop_piece_slices(piece, page_map, work_root, cand_name)
            if not crops:
                continue
            if cand_name == "enhanced" or not source_crops_for_visual:
                source_crops_for_visual = crops

            # Multi-page piece: assemble multi-page PDF so Audiveris processes as one continuous book
            if len(crops) > 1:
                aud_input: Path = images_to_pdf(
                    crops, work_root / "segments" / piece.piece_id / f"{cand_name}_book.pdf"
                )
            else:
                aud_input = crops[0]

            aud_out = work_root / "audiveris" / piece.piece_id / cand_name
            run_res = audiveris.transcribe(
                aud_input,
                aud_out,
                save_omr=bool(self.config.get("recognition.preserve_raw_omr", True)),
            )

            if not run_res.success or not run_res.musicxml_files:
                aud_errors.append(f"[{cand_name}] {run_res.error or 'No MusicXML generated'}")
                continue

            # Preserve raw Audiveris MusicXML untouched under work/raw_musicxml/
            raw_dir = work_root / "raw_musicxml" / piece.piece_id / cand_name
            raw_dir.mkdir(parents=True, exist_ok=True)
            cand_xml_paths: list[Path] = []
            for idx, xfile in enumerate(run_res.musicxml_files, start=1):
                dst = raw_dir / f"raw_{idx:02d}_{Path(xfile).name}"
                shutil.copy2(xfile, dst)
                cand_xml_paths.append(dst)
                raw_xml_archive.append(str(dst.resolve()))

            # If Audiveris produced multiple movement XMLs for one cross-page piece, merge cleanly
            if len(cand_xml_paths) > 1:
                merged_p = raw_dir / "merged_raw.musicxml"
                merge_musicxml_files(cand_xml_paths, merged_p)
                eval_xml = merged_p
            else:
                eval_xml = cand_xml_paths[0]

            val = self.validator.validate(eval_xml, expected_systems=piece.total_systems)
            ev = self.selector.evaluate(
                candidate_name=cand_name,
                musicxml_path=str(eval_xml.resolve()),
                validation=val,
                audiveris_warnings=len(run_res.warnings),
                expected_measures=est_measures,
            )
            evaluations.append(ev)

            # Fast path: if first candidate is already cleanly valid with 100% duration pass & no overlaps
            # and retry_low_quality is enabled, skip redundant slower candidates unless page quality is poor/fair
            first_page_grade = (
                page_map[piece.slices[0].page_id].quality.quality_grade
                if piece.slices and page_map[piece.slices[0].page_id].quality
                else "good"
            )
            if (
                cand_name == "enhanced"
                and val.get("xml_valid")
                and val.get("metrics", {}).get("measure_duration_pass_ratio", 0.0) >= 0.999
                and val.get("metrics", {}).get("voice_overlap_count", 0) == 0
                and first_page_grade == "good"
            ):
                break

        if not evaluations:
            failed_dir = out_root / "failed" / folder_name
            failed_dir.mkdir(parents=True, exist_ok=True)
            res = PieceResult(
                piece=piece,
                status=PieceStatus.FAIL,
                output_dir=str(failed_dir),
                raw_musicxml_paths=raw_xml_archive,
                errors=aud_errors or ["All OMR candidates failed to produce MusicXML."],
            )
            self.reporter.write_piece_reports(res)
            return res

        best_ev, sel_report = self.selector.select(evaluations)

        # Apply ONLY safe Class-A XML fixes (never invents notes/durations)
        stem = folder_name
        final_xml_path = piece_out_dir / f"{stem}.musicxml"
        corrections = self.corrector.apply_safe_fixes(
            best_ev.musicxml_path, final_xml_path, piece.piece_id
        )

        # Re-validate final MusicXML
        final_validation = self.validator.validate(
            final_xml_path, expected_systems=piece.total_systems
        )
        final_validation["candidate_selection"] = sel_report

        exported_files: dict[str, Any] = {"musicxml": str(final_xml_path.resolve())}

        # Copy original source crops into piece/original/
        exported_files["original"] = copy_originals_to_piece(
            source_crops_for_visual, piece_out_dir / "original"
        )

        # Package .mxl
        if self.config.get("export.mxl", True):
            mxl_p = write_mxl_archive(final_xml_path, piece_out_dir / f"{stem}.mxl")
            exported_files["mxl"] = str(mxl_p.resolve())

        # Optional individual parts for multi-part scores
        if self.config.get("export.individual_parts", True):
            parts_list = export_individual_parts(final_xml_path, piece_out_dir / "parts")
            if parts_list:
                exported_files["parts"] = parts_list

        # MuseScore Studio 4 rendering & cross-validation
        ms_report = musescore.render_piece(final_xml_path, piece_out_dir, stem=stem)
        exported_files.update(ms_report.generated_files)

        # Visual verification against original crops
        rendered_pngs = ms_report.generated_files.get("png", [])
        if self.config.get("validation.visual_comparison", True):
            visual_val = self.visual_validator.validate(
                source_crops_for_visual, rendered_pngs, final_validation
            )
        else:
            visual_val = {"executed": False, "visual_coverage_ratio": 0.0, "measure_statuses": []}

        if self.config.get("export.comparison_images", True):
            comp_artifacts = self.comparison_gen.generate(
                source_crops_for_visual,
                rendered_pngs,
                visual_val,
                piece_out_dir / "comparison",
                piece_label=piece.title,
            )
            exported_files["comparison"] = comp_artifacts

        # Determine truthful final status: PASS / REVIEW / FAIL
        status = self._determine_status(
            piece=piece,
            validation=final_validation,
            ms_report=ms_report.to_dict(),
            visual_val=visual_val,
        )

        res = PieceResult(
            piece=piece,
            status=status,
            output_dir=str(piece_out_dir),
            selected_candidate=best_ev.candidate_name,
            candidate_selection_reason=sel_report["selection_reason"],
            raw_musicxml_paths=raw_xml_archive,
            final_musicxml_path=str(final_xml_path.resolve()),
            exported_files=exported_files,
            validation=final_validation,
            corrections=corrections,
            visual_validation=visual_val,
            musescore_report=ms_report.to_dict(),
            errors=ms_report.errors,
        )

        report_paths = self.reporter.write_piece_reports(res)
        res.exported_files["reports"] = report_paths

        # Link/copy pointer in output/review/ if status == REVIEW
        if status == PieceStatus.REVIEW:
            rev_dir = out_root / "review"
            rev_dir.mkdir(parents=True, exist_ok=True)
            (rev_dir / f"{folder_name}_REVIEW.json").write_text(
                json.dumps(
                    {
                        "piece_id": piece.piece_id,
                        "title": piece.title,
                        "status": "REVIEW",
                        "output_dir": str(piece_out_dir),
                        "report_html": report_paths.get("html"),
                    },
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

        cache.put(
            cache_key,
            {
                "status": res.status.value,
                "output_dir": res.output_dir,
                "selected_candidate": res.selected_candidate,
                "candidate_selection_reason": res.candidate_selection_reason,
                "raw_musicxml_paths": res.raw_musicxml_paths,
                "final_musicxml_path": res.final_musicxml_path,
                "exported_files": res.exported_files,
                "validation": res.validation,
                "corrections": res.corrections,
                "visual_validation": res.visual_validation,
                "musescore_report": res.musescore_report,
                "errors": res.errors,
            },
        )
        return res

    def _determine_status(
        self,
        piece: PieceCandidate,
        validation: dict[str, Any],
        ms_report: dict[str, Any],
        visual_val: dict[str, Any],
    ) -> PieceStatus:
        if not validation.get("xml_valid"):
            return PieceStatus.FAIL
        if validation.get("issues", {}).get("structure_issues"):
            return PieceStatus.FAIL

        metrics = validation.get("metrics", {})
        dur_ratio = float(metrics.get("measure_duration_pass_ratio", 0.0))
        vis_cov = float(visual_val.get("visual_coverage_ratio", 0.0))
        min_dur = float(self.config.get("validation.pass_min_duration_ratio", 0.90))
        min_vis = float(self.config.get("validation.pass_min_visual_coverage", 0.70))

        # Must successfully render in MuseScore when MuseScore is available; if unavailable, cannot mark PASS
        if not ms_report.get("available") or not ms_report.get("success"):
            return PieceStatus.REVIEW

        if piece.needs_boundary_review:
            return PieceStatus.REVIEW
        if dur_ratio < min_dur:
            return PieceStatus.REVIEW
        if metrics.get("voice_overlap_count", 0) > 0:
            return PieceStatus.REVIEW
        if metrics.get("pitch_range_warnings", 0) > 0:
            return PieceStatus.REVIEW
        if visual_val.get("conflict_count", 0) > 0:
            return PieceStatus.REVIEW
        if vis_cov < min_vis:
            return PieceStatus.REVIEW
        if ms_report.get("cross_validation", {}).get("adjustments"):
            return PieceStatus.REVIEW

        return PieceStatus.PASS
