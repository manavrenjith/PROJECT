import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.experiment_assignment import ExperimentAssignment
from app.db.session import async_session_factory

logger = logging.getLogger("app.services.experiments")


def choose_arm(user_id: uuid.UUID, experiment: str, arm_weights: Dict[str, float]) -> str:
    """Deterministically map (user_id, experiment) to an arm using SHA-256 and configured weights."""
    valid_arms = [(str(arm), float(weight)) for arm, weight in sorted(arm_weights.items()) if float(weight) > 0]
    if not valid_arms:
        raise ValueError(f"Experiment '{experiment}' must define at least one arm with positive weight")

    total_weight = sum(weight for _, weight in valid_arms)
    digest = hashlib.sha256(f"{user_id}:{experiment}".encode("utf-8")).digest()
    bucket_int = int.from_bytes(digest[:8], "big")
    unit_val = bucket_int / float(1 << 64)
    target = unit_val * total_weight

    cumulative = 0.0
    for arm_name, weight in valid_arms:
        cumulative += weight
        if target < cumulative:
            return arm_name
    return valid_arms[-1][0]


def _resolve_arm_weights(experiment: str, settings: Settings) -> Dict[str, float]:
    arms_config = settings.EXPERIMENT_ARMS
    if isinstance(arms_config, dict):
        if experiment in arms_config:
            return arms_config[experiment]
        if "default" in arms_config:
            return arms_config["default"]
    return {"control": 0.5, "treatment": 0.5}


async def _get_or_assign_arm(
    session: AsyncSession,
    user_id: uuid.UUID,
    experiment: str,
    settings: Settings,
) -> str:
    norm_exp = experiment.strip()
    if not norm_exp:
        raise ValueError("experiment name must be non-empty")

    existing_stmt = select(ExperimentAssignment).where(
        ExperimentAssignment.user_id == user_id,
        ExperimentAssignment.experiment == norm_exp,
    )
    existing = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        return existing.arm

    arm_weights = _resolve_arm_weights(norm_exp, settings)
    chosen_arm = choose_arm(user_id, norm_exp, arm_weights)

    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    now = datetime.now(timezone.utc)

    if dialect_name in ("sqlite", "postgresql"):
        insert_fn = sqlite.insert if dialect_name == "sqlite" else postgresql.insert
        stmt = (
            insert_fn(ExperimentAssignment)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                experiment=norm_exp,
                arm=chosen_arm,
                assigned_at=now,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "experiment"])
        )
        await session.execute(stmt)
    else:
        try:
            async with session.begin_nested():
                session.add(
                    ExperimentAssignment(
                        id=uuid.uuid4(),
                        user_id=user_id,
                        experiment=norm_exp,
                        arm=chosen_arm,
                        assigned_at=now,
                    )
                )
                await session.flush()
        except IntegrityError:
            pass

    row = (await session.execute(existing_stmt)).scalar_one()
    return row.arm


async def get_arm(
    user_id: uuid.UUID,
    experiment: str,
    db: Optional[AsyncSession] = None,
    settings: Optional[Settings] = None,
) -> str:
    """Return the persistent deterministic experiment arm for (user_id, experiment)."""
    cfg = settings or get_settings()
    if db is not None:
        return await _get_or_assign_arm(db, user_id, experiment, cfg)

    async with async_session_factory() as session:
        arm = await _get_or_assign_arm(session, user_id, experiment, cfg)
        await session.commit()
        return arm


async def get_effective_arm(
    user_id: uuid.UUID,
    experiment: str,
    db: Optional[AsyncSession] = None,
    settings: Optional[Settings] = None,
    default_arm: str = "control",
) -> str:
    """Feature-flagged wrapper returning default_arm when ENABLE_ADAPTIVE_EXPERIMENTS is False."""
    cfg = settings or get_settings()
    if not cfg.ENABLE_ADAPTIVE_EXPERIMENTS:
        return default_arm
    return await get_arm(user_id=user_id, experiment=experiment, db=db, settings=cfg)
