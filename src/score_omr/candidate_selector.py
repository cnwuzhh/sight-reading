"""Multi-candidate preprocessing OMR evaluation and principled selection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class CandidateEvaluation:
    candidate_name: str
    musicxml_path: str
    validation: dict[str, Any]
    audiveris_warnings: int
    expected_measures: int | None
    selection_score: float
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_name": self.candidate_name,
            "musicxml_path": self.musicxml_path,
            "selection_score": round(self.selection_score, 4),
            "rationale": self.rationale,
            "audiveris_warnings": self.audiveris_warnings,
            "xml_valid": self.validation.get("xml_valid", False),
            "measure_count": self.validation.get("summary", {}).get("measure_count", 0),
            "note_count": self.validation.get("summary", {}).get("note_count", 0),
            "duration_pass_ratio": self.validation.get("metrics", {}).get(
                "measure_duration_pass_ratio", 0.0
            ),
            "voice_overlaps": self.validation.get("metrics", {}).get("voice_overlap_count", 0),
        }


class CandidateSelector:
    """Selects the best OMR candidate using structural validity, duration consistency, and layout match.

    Never selects a candidate merely because it generated more notes.
    """

    def evaluate(
        self,
        candidate_name: str,
        musicxml_path: str,
        validation: dict[str, Any],
        audiveris_warnings: int = 0,
        expected_measures: int | None = None,
    ) -> CandidateEvaluation:
        xml_valid = bool(validation.get("xml_valid", False))
        metrics = validation.get("metrics", {})
        summary = validation.get("summary", {})
        issues = validation.get("issues", {})

        dur_ratio = float(metrics.get("measure_duration_pass_ratio", 0.0))
        overlaps = int(metrics.get("voice_overlap_count", 0))
        struct_errs = len(issues.get("structure_issues", []))
        pitch_warns = len(issues.get("pitch_issues", []))
        m_count = int(summary.get("measure_count", 0))

        score = 0.0
        reasons: list[str] = []

        if xml_valid:
            score += 0.30
            reasons.append("xml_valid")
        else:
            reasons.append("xml_invalid")

        if struct_errs == 0 and m_count > 0:
            score += 0.15
        else:
            reasons.append(f"structure_errors={struct_errs}")

        score += 0.35 * dur_ratio
        reasons.append(f"duration_pass={dur_ratio:.2%}")

        if overlaps == 0:
            score += 0.08
        else:
            score -= min(0.08, 0.02 * overlaps)
            reasons.append(f"voice_overlaps={overlaps}")

        if expected_measures and expected_measures > 0 and m_count > 0:
            rel_diff = abs(m_count - expected_measures) / max(1, expected_measures)
            match_bonus = max(0.0, 0.12 * (1.0 - min(1.0, rel_diff)))
            score += match_bonus
            reasons.append(f"measures={m_count}(est={expected_measures})")

        if pitch_warns > 0:
            score -= min(0.05, 0.01 * pitch_warns)
            reasons.append(f"pitch_warnings={pitch_warns}")

        if audiveris_warnings > 5:
            score -= min(0.04, 0.002 * (audiveris_warnings - 5))

        return CandidateEvaluation(
            candidate_name=candidate_name,
            musicxml_path=musicxml_path,
            validation=validation,
            audiveris_warnings=audiveris_warnings,
            expected_measures=expected_measures,
            selection_score=max(0.0, min(1.0, score)),
            rationale="; ".join(reasons),
        )

    def select(self, evaluations: list[CandidateEvaluation]) -> tuple[CandidateEvaluation, dict[str, Any]]:
        if not evaluations:
            raise ValueError("No candidate evaluations to select from.")

        ranked = sorted(evaluations, key=lambda e: e.selection_score, reverse=True)
        best = ranked[0]

        # Multi-candidate agreement (consistency evidence only, not ground-truth accuracy)
        agreement = 1.0
        if len(ranked) >= 2:
            m_counts = [e.validation.get("summary", {}).get("measure_count", 0) for e in ranked]
            n_counts = [e.validation.get("summary", {}).get("note_count", 0) for e in ranked]
            m_agree = 1.0 if len(set(m_counts)) == 1 else max(
                0.0, 1.0 - (max(m_counts) - min(m_counts)) / max(1, max(m_counts))
            )
            n_agree = 1.0 if max(n_counts) == 0 else max(
                0.0, 1.0 - (max(n_counts) - min(n_counts)) / max(1, max(n_counts))
            )
            agreement = round(0.5 * m_agree + 0.5 * n_agree, 4)

        report = {
            "selected": best.candidate_name,
            "selection_reason": (
                f"Selected '{best.candidate_name}' (score={best.selection_score:.3f}): {best.rationale}"
            ),
            "multi_candidate_agreement": agreement,
            "agreement_note": "Agreement across preprocessing candidates indicates consistency, not proven accuracy.",
            "candidates": [e.to_dict() for e in ranked],
        }
        return best, report
