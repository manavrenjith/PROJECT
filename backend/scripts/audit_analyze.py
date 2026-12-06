"""Analyze single or dual-labeller human audit CSVs (with --dry-run simulation mode).

Usage:
    cd backend
    python -m scripts.audit_analyze --csv ../evaluation/audit/labeller1.csv
    python -m scripts.audit_analyze --csv l1.csv --second-csv l2.csv
    python -m scripts.audit_analyze --dry-run --n 100 --seed 42
"""

import argparse
import csv
from pathlib import Path
import sys
from typing import Dict, List, Optional

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.audit import (  # noqa: E402
    AuditInputError,
    AuditRow,
    ConceptAuditSummary,
    GradingAuditSummary,
    InterRaterSummary,
    analyze_concept_mapping,
    analyze_grading,
    analyze_inter_rater,
    generate_simulated_audit_pair,
    parse_audit_dicts,
)


def load_audit_csv(path: Path) -> List[AuditRow]:
    if not path.exists():
        raise AuditInputError(f"Audit CSV not found: {path}")
    with path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return parse_audit_dicts(rows, fieldnames=reader.fieldnames or [])


def format_audit_report(
    *,
    concept_summary: ConceptAuditSummary,
    grading_summary: GradingAuditSummary,
    inter_rater: Optional[InterRaterSummary] = None,
    simulated: bool = False,
) -> str:
    lines: List[str] = []
    if simulated:
        lines.append("=== [SIMULATED] PADAM AUDIT REPORT (synthetic --dry-run labels, NOT human data) ===")
    else:
        lines.append("=== PADAM HUMAN AUDIT REPORT ===")

    lines.append(
        f"Concept mapping (n={concept_summary.n}): "
        f"accuracy={concept_summary.accuracy:.3f} ({concept_summary.correct}/{concept_summary.n}), "
        f"95% Wilson CI=[{concept_summary.ci_low:.3f}, {concept_summary.ci_high:.3f}]"
    )
    if concept_summary.confusion_pairs:
        top_pairs = ", ".join(
            f"{a} -> {c} ({cnt})" for a, c, cnt in concept_summary.confusion_pairs[:5]
        )
        lines.append(f"  Confusion pairs: {top_pairs}")
    else:
        lines.append("  Confusion pairs: none")

    fa_str = (
        f"{grading_summary.false_accept_rate:.3f} ({grading_summary.false_accept_count}/{grading_summary.human_no_count})"
        if grading_summary.false_accept_rate is not None
        else "n/a (0 human_no)"
    )
    fr_str = (
        f"{grading_summary.false_reject_rate:.3f} ({grading_summary.false_reject_count}/{grading_summary.human_yes_count})"
        if grading_summary.false_reject_rate is not None
        else "n/a (0 human_yes)"
    )
    lines.append(
        f"Grading vs human (n={grading_summary.n}, partially={grading_summary.partially_count}): "
        f"binary_acc(lenient)={grading_summary.binary_accuracy_lenient:.3f}, "
        f"binary_acc(strict)={grading_summary.binary_accuracy_strict:.3f}"
    )
    lines.append(f"  False-accept rate={fa_str}; False-reject rate={fr_str}")
    lines.append(
        f"  Cohen's kappa (3-class yes/no/partially): "
        f"kappa={grading_summary.kappa_3class.kappa:.3f} "
        f"(raw={grading_summary.kappa_3class.raw_agreement:.3f}, "
        f"95% boot CI=[{grading_summary.kappa_3class.ci_low:.3f}, {grading_summary.kappa_3class.ci_high:.3f}])"
    )
    lines.append(
        f"  Cohen's kappa (collapsed binary, partial->yes): "
        f"kappa={grading_summary.kappa_collapsed_lenient.kappa:.3f} "
        f"(raw={grading_summary.kappa_collapsed_lenient.raw_agreement:.3f}, "
        f"95% boot CI=[{grading_summary.kappa_collapsed_lenient.ci_low:.3f}, {grading_summary.kappa_collapsed_lenient.ci_high:.3f}])"
    )
    for qt, stats in sorted(grading_summary.by_question_type.items()):
        lines.append(
            f"  [{qt}] n={int(stats['n'])}, acc_lenient={stats['binary_accuracy_lenient']:.3f}, "
            f"kappa_collapsed={stats['kappa_collapsed']:.3f}"
        )

    if inter_rater is not None:
        lines.append(
            f"Inter-rater reliability (matched n={inter_rater.n_matched}, disagreed={len(inter_rater.disagreed_event_ids)}):"
        )
        lines.append(
            f"  Concept kappa={inter_rater.concept_kappa.kappa:.3f} "
            f"(95% CI=[{inter_rater.concept_kappa.ci_low:.3f}, {inter_rater.concept_kappa.ci_high:.3f}])"
        )
        lines.append(
            f"  Grading 3-class kappa={inter_rater.grading_kappa_3class.kappa:.3f} "
            f"(95% CI=[{inter_rater.grading_kappa_3class.ci_low:.3f}, {inter_rater.grading_kappa_3class.ci_high:.3f}]); "
            f"collapsed kappa={inter_rater.grading_kappa_collapsed.kappa:.3f} "
            f"(95% CI=[{inter_rater.grading_kappa_collapsed.ci_low:.3f}, {inter_rater.grading_kappa_collapsed.ci_high:.3f}])"
        )

    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze human audit CSVs or run simulated --dry-run.")
    parser.add_argument("--csv", default=None, help="Path to primary labelled audit CSV.")
    parser.add_argument("--second-csv", default=None, help="Optional second labeller CSV for inter-rater kappa.")
    parser.add_argument("--dry-run", action="store_true", help="Run on synthetic [SIMULATED] two-labeller sample.")
    parser.add_argument("--n", type=int, default=100, help="Simulated sample count for --dry-run (default: 100).")
    parser.add_argument("--seed", type=int, default=42, help="Bootstrap / simulation seed (default: 42).")
    parser.add_argument("--boot", type=int, default=1000, help="Bootstrap iterations (default: 1000).")
    args = parser.parse_args(argv)

    try:
        if args.dry_run:
            rows_a, rows_b = generate_simulated_audit_pair(n=args.n, seed=args.seed)
            concept_summary = analyze_concept_mapping(rows_a)
            grading_summary = analyze_grading(rows_a, n_boot=args.boot, seed=args.seed)
            inter_rater = analyze_inter_rater(rows_a, rows_b, n_boot=args.boot, seed=args.seed)
            print(
                format_audit_report(
                    concept_summary=concept_summary,
                    grading_summary=grading_summary,
                    inter_rater=inter_rater,
                    simulated=True,
                )
            )
            return 0

        if not args.csv:
            raise AuditInputError("Provide --csv <path> or --dry-run.")

        rows_a = load_audit_csv(Path(args.csv))
        concept_summary = analyze_concept_mapping(rows_a)
        grading_summary = analyze_grading(rows_a, n_boot=args.boot, seed=args.seed)
        inter_rater = None
        if args.second_csv:
            rows_b = load_audit_csv(Path(args.second_csv))
            inter_rater = analyze_inter_rater(rows_a, rows_b, n_boot=args.boot, seed=args.seed)
        print(
            format_audit_report(
                concept_summary=concept_summary,
                grading_summary=grading_summary,
                inter_rater=inter_rater,
                simulated=False,
            )
        )
        return 0
    except AuditInputError as exc:
        print(f"Audit input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
