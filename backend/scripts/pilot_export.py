"""De-identified CSV export for PADAM adaptive pilot evaluation (C2).

Exports answer_events, recommendation_log, and experiment arm_assignments using
the salted one-way SHA-256 hash from app.learner.db. Synthetic demo accounts
(@demo.padam.invalid) and non-student accounts are excluded by default, and no
emails, usernames, or raw user UUIDs are ever written.

Usage:
    cd backend
    python -m scripts.pilot_export --output-dir ../evaluation/pilot
"""

import argparse
import asyncio
import csv
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.models.answer_event import AnswerEvent  # noqa: E402
from app.db.models.concept import Concept  # noqa: E402
from app.db.models.experiment_assignment import ExperimentAssignment  # noqa: E402
from app.db.models.recommendation_log import RecommendationLog  # noqa: E402
from app.db.models.subject import Subject  # noqa: E402
from app.db.models.user import User  # noqa: E402
from app.db.session import async_session_factory  # noqa: E402
from app.learner.db import DEMO_EMAIL_SUFFIX, hash_student_id  # noqa: E402


async def export_pilot_csvs(
    session: AsyncSession,
    *,
    output_dir: Path,
    subject_code: Optional[str] = None,
    experiment: str = "adaptive_study_plan_v1",
    include_demo: bool = False,
    salt: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Export de-identified pilot CSVs into `output_dir` and return counts."""
    cfg = settings or get_settings()
    effective_salt = salt if salt is not None else cfg.LEARNER_HASH_SALT

    output_dir.mkdir(parents=True, exist_ok=True)

    target_subject_id: Optional[uuid.UUID] = None
    if subject_code:
        subj = (
            await session.execute(select(Subject).where(Subject.code == subject_code.strip().upper()))
        ).scalar_one_or_none()
        if subj is not None:
            target_subject_id = subj.id
        else:
            # No matching subject -> write empty header-only CSVs cleanly
            target_subject_id = uuid.UUID("00000000-0000-0000-0000-000000000000")

    def _eligible_user_filters(stmt):
        stmt = stmt.where(User.role == "student")
        if not include_demo:
            stmt = stmt.where(~func.lower(User.email).endswith(DEMO_EMAIL_SUFFIX))
        return stmt

    # 1. answer_events.csv
    ae_stmt = (
        select(AnswerEvent, Concept, User.id)
        .join(User, AnswerEvent.user_id == User.id)
        .outerjoin(Concept, AnswerEvent.concept_id == Concept.id)
    )
    ae_stmt = _eligible_user_filters(ae_stmt)
    if target_subject_id is not None:
        ae_stmt = ae_stmt.where(AnswerEvent.subject_id == target_subject_id)
    ae_stmt = ae_stmt.order_by(AnswerEvent.created_at.asc(), AnswerEvent.id.asc())
    ae_rows = (await session.execute(ae_stmt)).all()

    ae_path = output_dir / "answer_events.csv"
    with ae_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "student_hash",
            "subject_id",
            "concept_id",
            "concept_key",
            "source",
            "score",
            "is_correct",
            "hints_used",
            "confidence",
            "response_ms",
            "created_at",
        ])
        for ae, concept, uid in ae_rows:
            s_hash = hash_student_id(uid, effective_salt)
            c_key = (
                f"{concept.subject_id}:{concept.canonical_key}"
                if concept is not None
                else f"{ae.subject_id or 'none'}:__unmapped__"
            )
            writer.writerow([
                s_hash,
                str(ae.subject_id or ""),
                str(ae.concept_id or ""),
                c_key,
                ae.source,
                f"{float(ae.score):.6f}",
                "1" if ae.is_correct else "0",
                int(ae.hints_used or 0),
                "" if ae.confidence is None else int(ae.confidence),
                "" if ae.response_ms is None else int(ae.response_ms),
                ae.created_at.isoformat(),
            ])

    # 2. recommendation_log.csv
    rec_stmt = select(RecommendationLog, User.id).join(User, RecommendationLog.user_id == User.id)
    rec_stmt = _eligible_user_filters(rec_stmt)
    if target_subject_id is not None:
        rec_stmt = rec_stmt.where(RecommendationLog.subject_id == target_subject_id)
    rec_stmt = rec_stmt.order_by(RecommendationLog.generated_at.asc(), RecommendationLog.id.asc())
    rec_rows = (await session.execute(rec_stmt)).all()

    rec_path = output_dir / "recommendation_log.csv"
    with rec_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "rec_id",
            "student_hash",
            "subject_id",
            "generated_at",
            "arm",
            "policy_name",
            "reliability",
            "weights_confidence",
            "assumed_exam_date",
            "recommended_concept_ids",
            "recommended_concept_keys",
        ])
        for rec, uid in rec_rows:
            s_hash = hash_student_id(uid, effective_salt)
            items_raw = (rec.plan_json or {}).get("items", []) if isinstance(rec.plan_json, dict) else []
            rec_cids = "|".join(str(it.get("concept_id") or "") for it in items_raw)
            rec_ckeys = "|".join(str(it.get("concept_key") or it.get("display_name") or "") for it in items_raw)
            writer.writerow([
                str(rec.id),
                s_hash,
                str(rec.subject_id),
                rec.generated_at.isoformat(),
                rec.arm,
                rec.policy_name,
                rec.reliability,
                rec.weights_confidence,
                "1" if rec.assumed_exam_date else "0",
                rec_cids,
                rec_ckeys,
            ])

    # 3. arm_assignments.csv
    arm_stmt = select(ExperimentAssignment, User.id).join(User, ExperimentAssignment.user_id == User.id)
    arm_stmt = _eligible_user_filters(arm_stmt)
    if experiment:
        arm_stmt = arm_stmt.where(ExperimentAssignment.experiment == experiment)
    arm_stmt = arm_stmt.order_by(ExperimentAssignment.assigned_at.asc(), ExperimentAssignment.id.asc())
    arm_rows = (await session.execute(arm_stmt)).all()

    arm_path = output_dir / "arm_assignments.csv"
    with arm_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["student_hash", "experiment", "arm", "assigned_at"])
        for assn, uid in arm_rows:
            s_hash = hash_student_id(uid, effective_salt)
            writer.writerow([
                s_hash,
                assn.experiment,
                assn.arm,
                assn.assigned_at.isoformat(),
            ])

    return {
        "output_dir": str(output_dir),
        "answer_events_count": len(ae_rows),
        "recommendation_log_count": len(rec_rows),
        "arm_assignments_count": len(arm_rows),
        "files": [str(ae_path), str(rec_path), str(arm_path)],
    }


async def _async_main(args: argparse.Namespace) -> Dict[str, Any]:
    async with async_session_factory() as session:
        return await export_pilot_csvs(
            session,
            output_dir=Path(args.output_dir),
            subject_code=args.subject_code,
            experiment=args.experiment,
            include_demo=args.include_demo,
            salt=args.salt,
        )


def main() -> int:
    default_out = Path(__file__).resolve().parent.parent.parent / "evaluation" / "pilot"
    parser = argparse.ArgumentParser(description="Export de-identified PADAM pilot datasets.")
    parser.add_argument("--output-dir", default=str(default_out), help="Directory to write CSV files.")
    parser.add_argument("--subject-code", default=None, help="Optional subject code filter (e.g. CST401).")
    parser.add_argument("--experiment", default="adaptive_study_plan_v1", help="Experiment name filter.")
    parser.add_argument("--include-demo", action="store_true", help="Include @demo.padam.invalid accounts.")
    parser.add_argument("--salt", default=None, help="Optional override hash salt (defaults to LEARNER_HASH_SALT).")
    args = parser.parse_args()

    res = asyncio.run(_async_main(args))
    print(
        f"Exported de-identified pilot CSVs to {res['output_dir']}:\n"
        f"  answer_events:      {res['answer_events_count']}\n"
        f"  recommendation_log: {res['recommendation_log_count']}\n"
        f"  arm_assignments:    {res['arm_assignments_count']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
