"""Automatic piece boundary detection, cross-page linking, and editable manifest support."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .config import Config
from .models.document import Document
from .models.page import Page
from .models.piece import BoundaryDecision, PieceCandidate, PieceSlice
from .models.system import SystemInfo
from .text_recognizer import TextRecognizer


def _sanitize_title(text: str) -> str:
    clean = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", text).strip()
    clean = re.sub(r"\s+", " ", clean)
    return clean[:64] if clean else ""


def _compute_crop_bbox(
    page: Page,
    sys_indices: list[int],
    pad_spaces: float = 2.5,
) -> tuple[int, int, int, int]:
    """Compute a safe crop bounding box around a contiguous range of systems on a page."""
    systems = page.systems
    first_i = min(sys_indices)
    last_i = max(sys_indices)
    first_sys = systems[first_i]
    last_sys = systems[last_i]
    ss = max(6.0, first_sys.mean_staff_space)

    # Include header band above first system if present, without overlapping previous system
    prev_bottom = systems[first_i - 1].y_bottom if first_i > 0 else 0
    if first_sys.header_bbox is not None:
        y1 = max(prev_bottom + 2, first_sys.header_bbox[1] - int(ss * 0.8))
    else:
        y1 = max(prev_bottom + 2, first_sys.y_top - int(ss * (pad_spaces + 2.0)))

    next_top = systems[last_i + 1].y_top if last_i + 1 < len(systems) else page.height
    # Split gap cleanly with next system so no symbols are clipped
    if last_i + 1 < len(systems):
        mid = (last_sys.y_bottom + next_top) // 2
        y2 = min(page.height, max(last_sys.y_bottom + int(ss * 1.5), mid))
    else:
        y2 = min(page.height, last_sys.y_bottom + int(ss * (pad_spaces + 2.0)))

    # Keep generous horizontal margins for clefs, braces, instrument names, barlines
    x1 = max(0, min(systems[i].x_start for i in sys_indices) - int(ss * 6.0))
    x2 = min(page.width, max(systems[i].x_end for i in sys_indices) + int(ss * 4.0))
    return (int(x1), int(y1), int(x2), int(y2))


class PieceSegmenter:
    """Multi-feature piece boundary detector with heuristic scoring and manual manifest overrides."""

    def __init__(self, config: Config):
        self.config = config
        self.high_thr = float(config.get("segmentation.high_confidence_threshold", 0.72))
        self.med_thr = float(config.get("segmentation.medium_confidence_threshold", 0.42))
        self.pad_spaces = float(config.get("segmentation.system_padding_staff_spaces", 2.5))

    def segment(
        self,
        doc: Document,
        manifest: dict[str, Any] | None = None,
    ) -> tuple[list[PieceCandidate], list[BoundaryDecision]]:
        # If user supplied explicit pieces in manifest, honor them directly
        if manifest and isinstance(manifest.get("pieces"), list) and manifest["pieces"]:
            return self._build_from_manifest(doc, manifest["pieces"]), []

        auto_split = bool(self.config.get("segmentation.auto_split", True))
        merge_cross_page = bool(self.config.get("segmentation.merge_cross_page", True))
        examples_mode = str(self.config.get("segmentation.examples_mode", "separate"))

        score_pages = [p for p in doc.pages if p.page_classification == "score" and p.systems]
        if not score_pages:
            return [], []

        # Flatten all systems across score pages in document order
        flat: list[tuple[Page, SystemInfo]] = []
        for page in score_pages:
            for sys_info in page.systems:
                flat.append((page, sys_info))

        # Separate pedagogical example systems if configured
        example_pieces: list[PieceCandidate] = []
        main_flat: list[tuple[Page, SystemInfo]] = []
        if self.config.get("segmentation.detect_examples", True) and examples_mode != "merge_into_main":
            cur_ex: list[tuple[Page, SystemInfo]] = []
            for item in flat:
                page, sys_info = item
                if sys_info.is_example_candidate or sys_info.region_type == "example":
                    cur_ex.append(item)
                else:
                    if cur_ex:
                        example_pieces.append(self._make_example_piece(cur_ex, len(example_pieces) + 1, examples_mode))
                        cur_ex = []
                    main_flat.append(item)
            if cur_ex:
                example_pieces.append(self._make_example_piece(cur_ex, len(example_pieces) + 1, examples_mode))
        else:
            main_flat = flat

        if not main_flat:
            return example_pieces, []

        decisions: list[BoundaryDecision] = []
        groups: list[list[tuple[Page, SystemInfo]]] = [[main_flat[0]]]
        group_review_flags: list[bool] = [False]
        group_scores: list[float] = [1.0]

        for idx in range(len(main_flat) - 1):
            p_prev, s_prev = main_flat[idx]
            p_next, s_next = main_flat[idx + 1]
            is_cross = p_prev.page_id != p_next.page_id

            if not auto_split:
                if is_cross and not merge_cross_page:
                    groups.append([(p_next, s_next)])
                    group_review_flags.append(False)
                    group_scores.append(1.0)
                else:
                    groups[-1].append((p_next, s_next))
                continue

            dec = self._evaluate_boundary(
                boundary_idx=idx + 1,
                p_prev=p_prev,
                s_prev=s_prev,
                p_next=p_next,
                s_next=s_next,
                is_cross=is_cross,
                merge_cross_page=merge_cross_page,
            )
            decisions.append(dec)

            if dec.decision in ("split", "review_split"):
                groups.append([(p_next, s_next)])
                group_review_flags.append(dec.needs_human_confirmation)
                group_scores.append(dec.heuristic_score)
            else:
                groups[-1].append((p_next, s_next))
                if dec.needs_human_confirmation:
                    group_review_flags[-1] = True

        pieces: list[PieceCandidate] = []
        for g_idx, grp in enumerate(groups):
            piece = self._group_to_piece(
                grp,
                order_index=g_idx + 1,
                boundary_score=group_scores[g_idx],
                needs_review=group_review_flags[g_idx],
            )
            pieces.append(piece)

        return pieces + example_pieces, decisions

    def _evaluate_boundary(
        self,
        boundary_idx: int,
        p_prev: Page,
        s_prev: SystemInfo,
        p_next: Page,
        s_next: SystemInfo,
        is_cross: bool,
        merge_cross_page: bool,
    ) -> BoundaryDecision:
        split_ev: list[str] = []
        cont_ev: list[str] = []
        score = 0.0

        # 1. Final double barline on previous system
        if s_prev.has_final_barline:
            split_ev.append("previous_system_has_final_barline")
            score += 0.45
        else:
            cont_ev.append("previous_system_no_final_barline")
            score -= 0.12

        # 2. Header text / piece number / tempo above next system
        hdr = TextRecognizer.classify_header_text(s_next.header_text)
        if hdr["has_piece_number"]:
            split_ev.append(f"new_piece_number:{hdr['piece_number']}")
            score += 0.50
        if hdr["has_tempo"]:
            split_ev.append(f"tempo_heading:{hdr['tempo']}")
            score += 0.28
        if hdr["title_candidate"] and not hdr["has_piece_number"] and not hdr["has_tempo"]:
            split_ev.append(f"header_text:{hdr['title_candidate']}")
            score += 0.25
        if not s_next.header_bbox:
            cont_ev.append("no_header_region_above_next_system")
            score -= 0.10

        # 3. Left indentation of next system (classic new-piece indentation)
        if s_next.indent_ratio >= 0.045:
            split_ev.append(f"new_piece_indent:{s_next.indent_ratio:.3f}")
            score += 0.26

        # 4. Staff count / ensemble change
        if s_prev.staff_count != s_next.staff_count:
            split_ev.append(f"staff_count_change:{s_prev.staff_count}->{s_next.staff_count}")
            score += 0.22
        else:
            cont_ev.append(f"consistent_staff_count:{s_next.staff_count}")
            score -= 0.08

        # 5. Same-page vertical spacing gap
        if not is_cross:
            if s_next.gap_above_ratio >= 1.55:
                split_ev.append(f"large_vertical_gap_ratio:{s_next.gap_above_ratio:.2f}")
                score += 0.24
            elif s_next.gap_above_ratio <= 1.25:
                cont_ev.append(f"uniform_system_spacing:{s_next.gap_above_ratio:.2f}")
                score -= 0.12
        else:
            if not merge_cross_page:
                split_ev.append("merge_cross_page_disabled")
                score = 1.0
            else:
                cont_ev.append("cross_page_transition_default_continuous_unless_evidenced")
                score -= 0.08

        # Clamp heuristic score to [0, 1]
        norm_score = max(0.0, min(1.0, score))

        if norm_score >= self.high_thr:
            decision = "split"
            needs_review = False
        elif norm_score >= self.med_thr:
            # Ambiguous boundary: do not force split without marking review
            decision = "review_continue" if is_cross and not s_prev.has_final_barline else "review_split"
            needs_review = bool(self.config.get("segmentation.review_ambiguous_boundaries", True))
        else:
            decision = "continue"
            needs_review = False

        return BoundaryDecision(
            boundary_id=f"bnd_{boundary_idx:04d}",
            before_page_id=p_prev.page_id,
            before_system_id=s_prev.system_id,
            after_page_id=p_next.page_id,
            after_system_id=s_next.system_id,
            is_cross_page=is_cross,
            split_evidence=split_ev,
            continue_evidence=cont_ev,
            heuristic_score=norm_score,
            decision=decision,
            needs_human_confirmation=needs_review,
        )

    def _group_to_piece(
        self,
        grp: list[tuple[Page, SystemInfo]],
        order_index: int,
        boundary_score: float,
        needs_review: bool,
    ) -> PieceCandidate:
        first_page, first_sys = grp[0]
        hdr = TextRecognizer.classify_header_text(first_sys.header_text)
        raw_title = hdr.get("title_candidate") or ""
        title = _sanitize_title(raw_title) if raw_title else f"Piece_{order_index:03d}"

        # Group contiguous systems by page
        by_page: list[tuple[Page, list[int]]] = []
        for p, s in grp:
            if by_page and by_page[-1][0].page_id == p.page_id:
                by_page[-1][1].append(s.system_index)
            else:
                by_page.append((p, [s.system_index]))

        slices: list[PieceSlice] = []
        for p, s_idxs in by_page:
            bbox = _compute_crop_bbox(p, s_idxs, self.pad_spaces)
            slices.append(
                PieceSlice(
                    page_id=p.page_id,
                    page_index=p.page_index,
                    system_indices=s_idxs,
                    crop_bbox=bbox,
                )
            )

        return PieceCandidate(
            piece_id=f"{order_index:03d}",
            order_index=order_index,
            title=title,
            piece_number=hdr.get("piece_number"),
            tempo_text=hdr.get("tempo"),
            category="main",
            slices=slices,
            boundary_score=boundary_score,
            needs_boundary_review=needs_review,
        )

    def _make_example_piece(
        self,
        grp: list[tuple[Page, SystemInfo]],
        ex_idx: int,
        examples_mode: str,
    ) -> PieceCandidate:
        by_page: list[tuple[Page, list[int]]] = []
        for p, s in grp:
            if by_page and by_page[-1][0].page_id == p.page_id:
                by_page[-1][1].append(s.system_index)
            else:
                by_page.append((p, [s.system_index]))

        slices = [
            PieceSlice(
                page_id=p.page_id,
                page_index=p.page_index,
                system_indices=s_idxs,
                crop_bbox=_compute_crop_bbox(p, s_idxs, self.pad_spaces),
            )
            for p, s_idxs in by_page
        ]
        return PieceCandidate(
            piece_id=f"ex_{ex_idx:03d}",
            order_index=1000 + ex_idx,
            title=f"Example_{ex_idx:02d}",
            category="example",
            slices=slices,
            boundary_score=0.8,
            needs_boundary_review=(examples_mode == "review"),
            ignored=(examples_mode == "ignore"),
            notes=[f"Pedagogical example region (examples_mode={examples_mode})."],
        )

    def _build_from_manifest(
        self, doc: Document, manifest_pieces: list[dict[str, Any]]
    ) -> list[PieceCandidate]:
        page_by_index = {p.page_index: p for p in doc.pages}
        pieces: list[PieceCandidate] = []
        for idx, mp in enumerate(manifest_pieces, start=1):
            if mp.get("ignore", False):
                continue
            start_page = int(mp.get("start_page", 1)) - 1
            end_page = int(mp.get("end_page", start_page + 1)) - 1
            start_sys = int(mp.get("start_system", 1)) - 1
            end_sys = mp.get("end_system")
            end_sys_idx = int(end_sys) - 1 if end_sys is not None else None

            slices: list[PieceSlice] = []
            for p_idx in range(start_page, end_page + 1):
                page = page_by_index.get(p_idx)
                if not page or not page.systems:
                    continue
                s_from = start_sys if p_idx == start_page else 0
                s_to = (
                    min(end_sys_idx, len(page.systems) - 1)
                    if (p_idx == end_page and end_sys_idx is not None)
                    else len(page.systems) - 1
                )
                s_idxs = list(range(max(0, s_from), max(0, s_to) + 1))
                if not s_idxs:
                    continue
                slices.append(
                    PieceSlice(
                        page_id=page.page_id,
                        page_index=page.page_index,
                        system_indices=s_idxs,
                        crop_bbox=_compute_crop_bbox(page, s_idxs, self.pad_spaces),
                    )
                )

            title = _sanitize_title(str(mp.get("title") or "")) or f"Piece_{idx:03d}"
            pieces.append(
                PieceCandidate(
                    piece_id=str(mp.get("piece_id") or f"{idx:03d}"),
                    order_index=idx,
                    title=title,
                    piece_number=mp.get("piece_number"),
                    tempo_text=mp.get("tempo"),
                    composer=mp.get("composer"),
                    category="example" if mp.get("is_example") else str(mp.get("category", "main")),
                    slices=slices,
                    boundary_score=1.0,
                    needs_boundary_review=False,
                    ignored=bool(mp.get("ignore", False)),
                    notes=["Defined via user manifest."],
                )
            )
        return pieces


def export_editable_manifest(
    doc: Document,
    pieces: list[PieceCandidate],
    decisions: list[BoundaryDecision],
    output_path: str | Path,
) -> Path:
    """Save an editable JSON manifest allowing users to adjust page order and piece boundaries."""
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "document_id": doc.document_id,
        "pages": [
            {
                "page_number": p.page_index + 1,
                "page_id": p.page_id,
                "file": p.original_path,
                "filename": p.original_filename,
                "classification": p.page_classification,
                "system_count": len(p.systems),
            }
            for p in doc.pages
        ],
        "pieces": [
            {
                "piece_id": pc.piece_id,
                "title": pc.title,
                "piece_number": pc.piece_number,
                "tempo": pc.tempo_text,
                "category": pc.category,
                "is_example": pc.category == "example",
                "ignore": pc.ignored,
                "start_page": (pc.slices[0].page_index + 1) if pc.slices else 1,
                "end_page": (pc.slices[-1].page_index + 1) if pc.slices else 1,
                "start_system": (pc.slices[0].system_indices[0] + 1) if pc.slices else 1,
                "end_system": (pc.slices[-1].system_indices[-1] + 1) if pc.slices else 1,
                "needs_boundary_review": pc.needs_boundary_review,
                "boundary_score": round(pc.boundary_score, 4),
            }
            for pc in pieces
        ],
        "boundary_decisions": [d.to_dict() for d in decisions],
    }
    tmp = out_p.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out_p)
    return out_p
