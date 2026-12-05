"""CLI to run the exam-aware scheduler simulation grid and emit CSV + Markdown reports.

Usage:
  cd backend
  python -m scripts.scheduler_sim [--n-students 300] [--eval-seed 42] [--workers 6]
"""
import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.simulate import POLICY_NAMES, run_experiment_grid  # noqa: E402


def format_markdown_summary(res: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# Exam-Aware Scheduler Simulation Report")
    lines.append("")
    lines.append(
        f"- **Grid**: `{res['n_cells']}` cells × `{res['n_students_per_cell']}` paired students | "
        f"**Eval seed**: `{res['eval_seed']}` | **Calibration seed**: `{res['calibration_seed']}` | "
        f"**Bootstrap**: `{res['n_bootstrap']}` student resamples"
    )
    cal_str = ", ".join(
        f"`{k}`={v:.2f}" for k, v in sorted(res["calibration_baseline_means"].items())
    )
    lines.append(
        f"- **Strongest baseline (calibration seed set)**: `{res['strongest_baseline']}` ({cal_str})"
    )
    mod = res["moderate_pooled_advantage"]
    lines.append(
        f"- **Moderate-misspecification pooled P5 advantage vs `{res['strongest_baseline']}`**: "
        f"`{mod['mean']:+.4f}` 95% CI `[{mod['ci_low']:+.4f}, {mod['ci_high']:+.4f}]`"
    )
    lines.append(
        f"- **Cells where P5 is significantly worse**: `{res['n_losing_cells']}/{res['n_cells']}` "
        f"(`{res['losing_cell_share'] * 100:.1f}%`)"
    )
    lines.append(
        f"- **Pre-registered criterion outcome**: "
        f"**{'PASS' if res['pre_registered_criterion_passed'] else 'FAIL'}**"
    )

    # Main reference condition: 14 days, 45 min, 40 concepts, peaked, moderate
    main_cell = next(
        (
            c
            for c in res["cells"]
            if c["cell"]
            == {
                "days_left": 14,
                "budget": 45.0,
                "n_concepts": 40,
                "weight_shape": "peaked",
                "misspecification": "moderate",
            }
        ),
        None,
    )
    if main_cell is not None:
        lines.append("")
        lines.append("## Main Condition (14 days, 45 min, 40 concepts, peaked weights, moderate misspecification)")
        lines.append("")
        lines.append(f"| Policy | Expected Exam Score [95% CI] | Paired Diff vs `{res['strongest_baseline']}` [95% CI] |")
        lines.append("|---|---:|---:|")
        for p_name in POLICY_NAMES:
            ps = main_cell["policies"][p_name]
            pd = main_cell["paired_vs_strongest"][p_name]
            tag = " *(upper bound)*" if p_name == "P6_oracle_exam_aware" else ""
            lines.append(
                f"| `{p_name}`{tag} | {ps['mean']:.2f} [{ps['ci_low']:.2f}, {ps['ci_high']:.2f}] | "
                f"{pd['diff_mean']:+.2f} [{pd['ci_low']:+.2f}, {pd['ci_high']:+.2f}] |"
            )

    lines.append("")
    lines.append("## P5 Advantage by Factor Level (Mean Across Other Factors)")
    lines.append("")
    lines.append("| Factor | Level | Cells | Mean Δ Score | Min Δ | Max Δ | Sig Wins | Sig Losses |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for factor, lvls in res["factor_summary"].items():
        for lvl, st in lvls.items():
            lines.append(
                f"| `{factor}` | `{lvl}` | {st['n_cells']} | {st['mean_advantage']:+.3f} | "
                f"{st['min_advantage']:+.3f} | {st['max_advantage']:+.3f} | "
                f"{st['n_sig_wins']} | {st['n_sig_losses']} |"
            )

    lines.append("")
    lines.append("## Cells Where P5 Is Significantly Worse Than Strongest Baseline (95% CI < 0)")
    lines.append("")
    if not res["losing_cells"]:
        lines.append("_None (0 cells where P5 is significantly worse)._")
    else:
        lines.append("| Days | Budget | Concepts | Weights | Misspecification | Δ Mean | 95% CI |")
        lines.append("|---:|---:|---:|---|---|---:|---:|")
        for lc in res["losing_cells"]:
            lines.append(
                f"| {lc['days_left']} | {lc['budget']:.0f} | {lc['n_concepts']} | "
                f"{lc['weight_shape']} | {lc['misspecification']} | "
                f"{lc['diff_mean']:+.3f} | [{lc['ci_low']:+.3f}, {lc['ci_high']:+.3f}] |"
            )

    lines.append("")
    return "\n".join(lines)


def write_outputs(res: Dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / "scheduler_sim_report.md"
    json_path = output_dir / "scheduler_sim_results.json"
    csv_path = output_dir / "scheduler_sim_cells.csv"

    md_path.write_text(format_markdown_summary(res), encoding="utf-8")
    json_path.write_text(json.dumps(res, indent=2), encoding="utf-8")

    fieldnames = [
        "days_left",
        "budget",
        "n_concepts",
        "weight_shape",
        "misspecification",
        "strongest_baseline",
    ]
    for p in POLICY_NAMES:
        fieldnames.extend([f"{p}_mean", f"{p}_ci_low", f"{p}_ci_high"])
    fieldnames.extend(["P5_diff_vs_strongest", "P5_diff_ci_low", "P5_diff_ci_high"])

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in res["cells"]:
            row: Dict[str, Any] = {
                **r["cell"],
                "strongest_baseline": r["strongest_baseline"],
            }
            for p in POLICY_NAMES:
                ps = r["policies"][p]
                row[f"{p}_mean"] = ps["mean"]
                row[f"{p}_ci_low"] = ps["ci_low"]
                row[f"{p}_ci_high"] = ps["ci_high"]
            pd5 = r["paired_vs_strongest"]["P5_exam_aware"]
            row["P5_diff_vs_strongest"] = pd5["diff_mean"]
            row["P5_diff_ci_low"] = pd5["ci_low"]
            row["P5_diff_ci_high"] = pd5["ci_high"]
            writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run exam-aware scheduler simulation grid.")
    parser.add_argument("--n-students", type=int, default=300)
    parser.add_argument("--eval-seed", type=int, default=42)
    parser.add_argument("--calibration-seed", type=int, default=9001)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_REPO_ROOT / "evaluation" / "scheduler_sim",
    )
    args = parser.parse_args()

    res = run_experiment_grid(
        n_students=args.n_students,
        eval_seed=args.eval_seed,
        calibration_seed=args.calibration_seed,
        n_bootstrap=args.bootstrap,
        max_workers=args.workers,
    )
    write_outputs(res, args.output_dir)
    print(format_markdown_summary(res))
    print(f"Saved outputs to: {args.output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
