"""Offline statistical analysis and simulation tool for PADAM pilot studies (C3).

Reads de-identified CSVs exported by `scripts.pilot_export` (plus optional held-out
delayed test CSV) and runs pure-stdlib statistics from `app.learner.pilot`.

Usage:
    cd backend
    python -m scripts.pilot_analyze --pilot-dir ../evaluation/pilot [--delayed-test-csv delayed.csv]
    python -m scripts.pilot_analyze --dry-run
"""

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Dict, List, Optional, Tuple

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.pilot import (  # noqa: E402
    DelayedTestRow,
    PilotAnswerRow,
    PilotAssignmentRow,
    PilotRecItem,
    PilotRecommendationRow,
    analyze_primary_outcome,
    compute_engagement_by_arm,
    compute_follow_through,
    mde_table,
    run_null_fpr_benchmark,
    simulate_pilot,
)


def _parse_iso_ts(raw: str) -> Tuple[float, str]:
    s = (raw or "").strip()
    if not s:
        return 0.0, ""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.timestamp(), dt.date().isoformat()


def load_pilot_csv_dir(
    pilot_dir: Path,
    *,
    delayed_test_csv: Optional[Path] = None,
) -> Tuple[
    List[PilotAssignmentRow],
    List[PilotAnswerRow],
    List[PilotRecommendationRow],
    Optional[List[DelayedTestRow]],
    Optional[str],
]:
    """Load de-identified pilot CSVs from `pilot_dir` and optional delayed test CSV."""
    assn_rows: List[PilotAssignmentRow] = []
    ae_rows: List[PilotAnswerRow] = []
    rec_rows: List[PilotRecommendationRow] = []

    assn_path = pilot_dir / "arm_assignments.csv"
    if assn_path.exists():
        with assn_path.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ts, _ = _parse_iso_ts(row.get("assigned_at", ""))
                assn_rows.append(
                    PilotAssignmentRow(
                        student_id=row["student_hash"],
                        experiment=row["experiment"],
                        arm=row["arm"],
                        assigned_at=ts,
                    )
                )

    ae_path = pilot_dir / "answer_events.csv"
    if ae_path.exists():
        with ae_path.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ts, day_key = _parse_iso_ts(row.get("created_at", ""))
                conf_raw = (row.get("confidence") or "").strip()
                ae_rows.append(
                    PilotAnswerRow(
                        student_id=row["student_hash"],
                        subject_id=row.get("subject_id", ""),
                        concept_id=row.get("concept_id") or None,
                        concept_key=row.get("concept_key", ""),
                        timestamp=ts,
                        day_key=day_key,
                        score=float(row.get("score", 0.0)),
                        is_correct=row.get("is_correct") in ("1", "true", "True"),
                        hints_used=int(row.get("hints_used") or 0),
                        confidence=int(conf_raw) if conf_raw else None,
                        source=row.get("source", "QUIZ"),
                    )
                )

    rec_path = pilot_dir / "recommendation_log.csv"
    if rec_path.exists():
        with rec_path.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                ts, _ = _parse_iso_ts(row.get("generated_at", ""))
                cids = (row.get("recommended_concept_ids") or "").split("|") if row.get("recommended_concept_ids") else []
                ckeys = (row.get("recommended_concept_keys") or "").split("|") if row.get("recommended_concept_keys") else []
                n_it = max(len(cids), len(ckeys))
                items = tuple(
                    PilotRecItem(
                        concept_id=cids[i] if i < len(cids) and cids[i] else None,
                        concept_key=ckeys[i] if i < len(ckeys) else "",
                    )
                    for i in range(n_it)
                    if (i < len(cids) and cids[i]) or (i < len(ckeys) and ckeys[i])
                )
                rec_rows.append(
                    PilotRecommendationRow(
                        rec_id=row["rec_id"],
                        student_id=row["student_hash"],
                        subject_id=row.get("subject_id", ""),
                        generated_at=ts,
                        arm=row["arm"],
                        policy_name=row.get("policy_name", ""),
                        items=items,
                    )
                )

    delayed_rows: Optional[List[DelayedTestRow]] = None
    delayed_msg: Optional[str] = None
    if delayed_test_csv is None:
        delayed_msg = "No --delayed-test-csv supplied; primary held-out outcome cannot be computed."
    elif not delayed_test_csv.exists():
        delayed_msg = f"Delayed-test file not found at '{delayed_test_csv}'; primary outcome cannot be computed."
    else:
        delayed_rows = []
        with delayed_test_csv.open("r", newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                sid = (row.get("student_pseudonym") or row.get("student_hash") or row.get("student_id") or "").strip()
                item_id = (row.get("item_id") or "").strip()
                raw_corr = str(row.get("correct") or "0").strip().lower()
                corr = 1.0 if raw_corr in ("1", "true", "yes") else (0.0 if raw_corr in ("0", "false", "no") else float(raw_corr))
                if sid and item_id:
                    delayed_rows.append(DelayedTestRow(student_id=sid, item_id=item_id, correct=corr))

    return assn_rows, ae_rows, rec_rows, delayed_rows, delayed_msg


def _fmt_opt(val: Optional[float], digits: int = 4) -> str:
    return "n/a" if val is None else f"{val:.{digits}f}"


def format_analysis_report(
    *,
    assignments: List[PilotAssignmentRow],
    events: List[PilotAnswerRow],
    recommendations: List[PilotRecommendationRow],
    delayed_test_rows: Optional[List[DelayedTestRow]],
    missing_delayed_note: Optional[str] = None,
    window_hours: float = 48.0,
    is_simulated: bool = False,
    true_effect_for_label: Optional[float] = None,
    null_fpr: Optional[float] = None,
    mde_ns: Tuple[int, ...] = (10, 20, 40),
) -> str:
    """Run all pilot statistics and format a plain-text report."""
    lines: List[str] = []
    if is_simulated:
        lines.append("=== [SIMULATED] PILOT ANALYSIS DRY RUN (SYNTHETIC DATA — NOT REAL STUDENT EVIDENCE) ===")
        if true_effect_for_label is not None:
            lines.append(f"Injected ground-truth arm effect: +{true_effect_for_label:.3f} on held-out delayed test")
    else:
        lines.append("=== PADAM PILOT EVALUATION REPORT ===")

    lines.append(
        "\n1. Follow-through rate (observational concept+window match within "
        f"{window_hours:.0f}h; cannot establish causality on its own)"
    )
    ft = compute_follow_through(recommendations, events, window_hours=window_hours)
    if not ft:
        lines.append("  No recommendation rows found.")
    for arm, s in ft.items():
        lines.append(
            f"  arm={arm:10s} recs={s.n_recommendations:3d} concepts={s.n_concepts_practised}/{s.n_concepts_recommended} "
            f"mean_rate={_fmt_opt(s.mean_rate, 3)} 95%CI=[{_fmt_opt(s.ci_low, 3)}, {_fmt_opt(s.ci_high, 3)}]"
        )

    lines.append("\n2. Engagement per arm")
    eng = compute_engagement_by_arm(assignments, events)
    if not eng:
        lines.append("  No arm assignments found.")
    for arm, e in eng.items():
        lines.append(
            f"  arm={arm:10s} enrolled={e.enrolled_students} active={e.active_students} "
            f"answers={e.total_answers} mean_days={_fmt_opt(e.mean_active_days, 2)} "
            f"mean_ans={_fmt_opt(e.mean_answers_per_student, 2)} hint_rate={_fmt_opt(e.hint_usage_rate, 3)} "
            f"conf_rate={_fmt_opt(e.confidence_rating_rate, 3)} mean_conf={_fmt_opt(e.mean_confidence, 2)}"
        )

    lines.append("\n3. Primary outcome & attrition")
    if missing_delayed_note:
        lines.append(f"  NOTE: {missing_delayed_note}")
    po = analyze_primary_outcome(assignments, events, delayed_test_rows)
    lines.append(f"  status={po.status} ({po.note})")
    for arm, at in po.attrition.items():
        lines.append(
            f"  attrition arm={arm:10s} assigned={at.assigned_n} completed={at.completed_n} "
            f"dropped={at.attrition_n} rate={_fmt_opt(at.attrition_rate, 3)}"
        )
    if po.status == "ok":
        lines.append(
            f"  complete-case diff (T-C)={_fmt_opt(po.complete_case_diff, 4)} "
            f"perm_p={_fmt_opt(po.complete_case_p_value, 4)} "
            f"95%CI=[{_fmt_opt(po.complete_case_ci_low, 4)}, {_fmt_opt(po.complete_case_ci_high, 4)}]"
        )
        lines.append(
            f"  ITT ({po.itt_policy}) diff (T-C)={_fmt_opt(po.itt_diff, 4)} "
            f"perm_p={_fmt_opt(po.itt_p_value, 4)} "
            f"95%CI=[{_fmt_opt(po.itt_ci_low, 4)}, {_fmt_opt(po.itt_ci_high, 4)}]"
        )
        lines.append(f"  ANCOVA (adjusted by baseline events) diff={_fmt_opt(po.ancova_adjusted_diff, 4)}")

    lines.append("\n4. Minimum Detectable Effect (two-sample normal approximation; alpha=0.05 two-sided, power=0.80)")
    lines.append("  NOTE: Outcome SD below is an ASSUMPTION, not measured data.")
    for row in mde_table(n_values=mde_ns, sd_values=(0.12, 0.18, 0.25)):
        lines.append(
            f"  n_per_arm={row.n_per_arm:3d} assumed_sd={row.assumed_sd:.2f} -> MDE={row.mde_absolute:.4f} (Cohen d={row.cohens_d:.2f})"
        )

    if null_fpr is not None:
        lines.append(f"\n5. [SIMULATED] Null calibration check (true_arm_effect=0.0): false_positive_rate={null_fpr:.4f}")

    return "\n".join(lines)


def main() -> int:
    default_pilot_dir = Path(__file__).resolve().parent.parent.parent / "evaluation" / "pilot"
    parser = argparse.ArgumentParser(description="Analyze de-identified PADAM pilot CSVs or run --dry-run simulation.")
    parser.add_argument("--pilot-dir", default=str(default_pilot_dir), help="Directory with pilot CSV exports.")
    parser.add_argument("--delayed-test-csv", default=None, help="Optional CSV of held-out delayed test results.")
    parser.add_argument("--window-hours", type=float, default=48.0, help="Follow-through window in hours (default 48).")
    parser.add_argument("--dry-run", action="store_true", help="Run on SIMULATED pilot + null FPR calibration check.")
    parser.add_argument("--n-per-arm", type=int, default=30, help="Students per arm in --dry-run simulation.")
    parser.add_argument("--true-effect", type=float, default=0.12, help="True arm effect in --dry-run simulation.")
    parser.add_argument("--null-trials", type=int, default=200, help="Number of null pilots in --dry-run calibration check.")
    args = parser.parse_args()

    if args.dry_run:
        assn, evs, recs, delayed = simulate_pilot(
            n_per_arm=args.n_per_arm,
            true_arm_effect=args.true_effect,
            seed=101,
        )
        null_fpr = run_null_fpr_benchmark(n_trials=args.null_trials, n_per_arm=25, n_perm=400)
        report = format_analysis_report(
            assignments=assn,
            events=evs,
            recommendations=recs,
            delayed_test_rows=delayed,
            window_hours=args.window_hours,
            is_simulated=True,
            true_effect_for_label=args.true_effect,
            null_fpr=null_fpr,
        )
        print(report)
        return 0

    assn, evs, recs, delayed, missing_msg = load_pilot_csv_dir(
        Path(args.pilot_dir),
        delayed_test_csv=Path(args.delayed_test_csv) if args.delayed_test_csv else None,
    )
    report = format_analysis_report(
        assignments=assn,
        events=evs,
        recommendations=recs,
        delayed_test_rows=delayed,
        missing_delayed_note=missing_msg,
        window_hours=args.window_hours,
        is_simulated=False,
    )
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
