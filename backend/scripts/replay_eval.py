"""CLI for running offline learner replay evaluations on synthetic data or answer_events.

Usage:
  cd backend
  python -m scripts.replay_eval --data synthetic [--synthetic-mode both|matching|violating]
  python -m scripts.replay_eval --data db [--source QUIZ] [--grader DETERMINISTIC] [--strict]
"""
import argparse
from datetime import datetime
import sys
from pathlib import Path
from typing import Optional

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.replay import (  # noqa: E402
    format_markdown_report,
    run_replay,
    write_replay_outputs,
)
from app.learner.synthetic import (  # noqa: E402
    generate_matching_students,
    generate_violating_students,
)


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run leakage-free prequential learner evaluation and bootstrap comparison."
    )
    parser.add_argument(
        "--data",
        choices=["synthetic", "db"],
        default="synthetic",
        help="Data source: synthetic generator or answer_events DB table.",
    )
    parser.add_argument(
        "--synthetic-mode",
        choices=["matching", "violating", "both"],
        default="both",
        help="Which synthetic process to evaluate when --data synthetic.",
    )
    parser.add_argument("--n-students", type=int, default=100)
    parser.add_argument("--n-concepts", type=int, default=6)
    parser.add_argument("--events-per-student", type=int, default=40)
    parser.add_argument("--folds", type=int, default=5, help="Student-level CV folds.")
    parser.add_argument(
        "--temporal",
        nargs="?",
        const=0.7,
        default=None,
        type=float,
        help="Fit on earliest X fraction of events (default 0.7 if flag passed without value).",
    )
    parser.add_argument("--bootstrap", type=int, default=1000, help="Bootstrap resamples.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if dataset has fewer than 20 students or 500 events.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_REPO_ROOT / "evaluation" / "learner_replay",
        help="Directory to write markdown and JSON replay reports.",
    )

    # Database filter options (used only with --data db)
    parser.add_argument("--source", default=None, help="Comma-separated source filter.")
    parser.add_argument("--grader", default=None, help="Comma-separated grader filter.")
    parser.add_argument("--subject", default=None, help="Subject code filter (e.g., CST401).")
    parser.add_argument("--start-date", default=None, help="ISO-8601 start datetime.")
    parser.add_argument("--end-date", default=None, help="ISO-8601 end datetime.")
    parser.add_argument("--min-events", type=int, default=1, help="Minimum events per student.")

    args = parser.parse_args()

    datasets = []
    if args.data == "synthetic":
        if args.synthetic_mode in ("matching", "both"):
            datasets.append(
                (
                    "synthetic_matching",
                    generate_matching_students(
                        n_students=args.n_students,
                        n_concepts=args.n_concepts,
                        events_per_student=args.events_per_student,
                        seed=args.seed,
                    ),
                )
            )
        if args.synthetic_mode in ("violating", "both"):
            datasets.append(
                (
                    "synthetic_violating",
                    generate_violating_students(
                        n_students=args.n_students,
                        n_concepts=args.n_concepts,
                        events_per_student=args.events_per_student,
                        seed=args.seed + 59,
                    ),
                )
            )
    else:
        from app.learner.db import load_answer_observations_sync

        try:
            db_students = load_answer_observations_sync(
                sources=args.source,
                graders=args.grader,
                subject_code=args.subject,
                start_date=_parse_iso_dt(args.start_date),
                end_date=_parse_iso_dt(args.end_date),
                min_events_per_student=args.min_events,
            )
        except Exception as exc:
            print(f"ERROR: Could not load answer_events from database: {exc}", file=sys.stderr)
            return 1

        if not db_students:
            print(
                "WARNING: INSUFFICIENT DATA — 0 students and 0 events loaded from answer_events.",
                file=sys.stderr,
            )
            return 2 if args.strict else 0

        datasets.append(("db_answer_events", db_students))

    exit_code = 0
    for name, stu_map in datasets:
        report = run_replay(
            stu_map,
            dataset_name=name,
            n_folds=args.folds,
            temporal_frac=args.temporal,
            n_bootstrap=args.bootstrap,
            seed=args.seed,
        )
        if not report.sufficiency.is_sufficient and report.sufficiency.warning:
            print("=" * 78, file=sys.stderr)
            print(report.sufficiency.warning, file=sys.stderr)
            print("=" * 78, file=sys.stderr)
            if args.strict:
                exit_code = 2

        md_path, json_path = write_replay_outputs(report, args.output_dir, stem=name)
        print(format_markdown_report(report))
        print(f"Saved Markdown report: {md_path}")
        print(f"Saved JSON report    : {json_path}")
        print()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
