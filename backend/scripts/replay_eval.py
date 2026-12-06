"""CLI for running offline learner replay evaluations on synthetic data or answer_events.

Usage:
  cd backend
  python -m scripts.replay_eval --data synthetic [--synthetic-mode all|matching|violating|heterogeneous]
  python -m scripts.replay_eval --data db [--by-source [SOURCE]] [--grader GRADER] [--min-events-per-student N] [--strict]
"""
import argparse
from datetime import datetime
from pathlib import Path
import sys
from typing import List, Optional, Tuple

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.events import AnswerObs  # noqa: E402
from app.learner.replay import (  # noqa: E402
    format_markdown_report,
    run_replay,
    write_replay_outputs,
)
from app.learner.synthetic import (  # noqa: E402
    generate_heterogeneous_students,
    generate_matching_students,
    generate_violating_students,
)

DB_SOURCES: Tuple[str, ...] = (
    "QUIZ",
    "EXAM_PRACTICE",
    "PYQ_PRACTICE",
    "DAILY_TASK",
    "TUTOR",
    "LEGACY",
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
        choices=["matching", "violating", "heterogeneous", "all", "both"],
        default="all",
        help="Which synthetic process(es) to evaluate when --data synthetic.",
    )
    parser.add_argument("--n-students", type=int, default=100)
    parser.add_argument("--n-concepts", type=int, default=6)
    parser.add_argument("--events-per-student", type=int, default=40)
    parser.add_argument("--ability-sd", type=float, default=1.0, help="Logit ability SD for heterogeneous synthetic.")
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
    parser.add_argument(
        "--by-source",
        nargs="?",
        const="__ALL__",
        default=None,
        help="Evaluate separately per source (or pass a specific source filter).",
    )
    parser.add_argument("--grader", default=None, help="Comma-separated grader filter (e.g., DETERMINISTIC).")
    parser.add_argument("--subject", default=None, help="Subject code filter (e.g., CST401).")
    parser.add_argument("--start-date", default=None, help="ISO-8601 start datetime.")
    parser.add_argument("--end-date", default=None, help="ISO-8601 end datetime.")
    parser.add_argument(
        "--min-events-per-student",
        "--min-events",
        dest="min_events_per_student",
        type=int,
        default=1,
        help="Minimum events required per student.",
    )
    parser.add_argument(
        "--include-demo",
        action="store_true",
        help="Include synthetic @demo.padam.invalid users (excluded by default).",
    )

    args = parser.parse_args()

    datasets: List[Tuple[str, dict[str, List[AnswerObs]]]] = []
    if args.data == "synthetic":
        mode = args.synthetic_mode
        if mode in ("matching", "both", "all"):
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
        if mode in ("violating", "both", "all"):
            datasets.append(
                (
                    "synthetic_violating",
                    generate_violating_students(
                        n_students=args.n_students,
                        n_concepts=args.n_concepts,
                        events_per_student=args.events_per_student,
                        seed=args.seed,
                    ),
                )
            )
        if mode in ("heterogeneous", "all"):
            datasets.append(
                (
                    "synthetic_heterogeneous",
                    generate_heterogeneous_students(
                        n_students=args.n_students,
                        n_concepts=args.n_concepts,
                        events_per_student=args.events_per_student,
                        ability_sd=args.ability_sd,
                        seed=args.seed,
                    ),
                )
            )
    else:
        from app.learner.db import load_answer_observations_sync

        start_dt = _parse_iso_dt(args.start_date)
        end_dt = _parse_iso_dt(args.end_date)

        def _load_db(src_filter: Optional[str]) -> dict[str, List[AnswerObs]]:
            return load_answer_observations_sync(
                sources=src_filter,
                graders=args.grader,
                subject_code=args.subject,
                start_date=start_dt,
                end_date=end_dt,
                min_events_per_student=args.min_events_per_student,
                include_demo=args.include_demo,
            )

        try:
            if args.by_source == "__ALL__":
                for src in DB_SOURCES:
                    stu_map = _load_db(src)
                    if stu_map:
                        datasets.append((f"db_source_{src.lower()}", stu_map))
            else:
                effective_source = args.by_source if args.by_source is not None else args.source
                db_students = _load_db(effective_source)
                if db_students:
                    stem = (
                        f"db_{effective_source.lower().replace(',', '_')}"
                        if effective_source
                        else "db_answer_events"
                    )
                    if args.grader:
                        stem = f"{stem}_{args.grader.lower().replace(',', '_')}"
                    datasets.append((stem, db_students))
        except Exception as exc:
            print(f"ERROR: Could not load answer_events from database: {exc}", file=sys.stderr)
            return 1

        if not datasets:
            print(
                "WARNING: INSUFFICIENT DATA — 0 students and 0 events loaded from answer_events.",
                file=sys.stderr,
            )
            return 2 if args.strict else 0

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
