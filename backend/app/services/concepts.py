import logging
import re
import uuid
from typing import Optional
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.concept import Concept
from app.db.session import async_session_factory

logger = logging.getLogger("app.services.concepts")

UNUSABLE_TOPIC_KEYS = {
    "",
    "none",
    "null",
    "n/a",
    "na",
    "unknown",
    "general",
    "core curriculum",
    "academic concept",
    "academic topic",
    "core concept",
    "exam practice",
    "pyq practice",
    "knowledge check",
    "practice",
    "assessment",
    "all modules",
    "comprehensive curriculum",
    "course introduction",
}

_ROMAN_TO_INT = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
}


def normalize_canonical_key(topic: Optional[str]) -> Optional[str]:
    """Normalize a topic string into a canonical lowercase, trimmed, single-spaced key."""
    if topic is None or not isinstance(topic, str):
        return None
    collapsed = re.sub(r"\s+", " ", topic.strip()).lower()
    if not collapsed:
        return None
    return collapsed[:255]


def normalize_module_label(module: Optional[str | int]) -> Optional[str]:
    """Normalize module identifiers (e.g., 1, '1', 'Module 1', 'mod ii') into 'Module X'."""
    if module is None:
        return None
    raw = re.sub(r"\s+", " ", str(module).strip())
    if not raw:
        return None
    if raw.isdigit():
        return f"Module {raw}"[:100]
    match = re.search(
        r"^(?:module|mod|unit|part|chapter|chap\.?)\s*[-:]?\s*([0-9]+|[ivxlcdm]+)\b",
        raw,
        re.IGNORECASE,
    )
    if match:
        token = match.group(1).lower()
        if token in _ROMAN_TO_INT:
            return f"Module {_ROMAN_TO_INT[token]}"[:100]
        if token.isdigit():
            return f"Module {token}"[:100]
    return raw[:100]


def is_usable_topic(topic: Optional[str]) -> bool:
    """Return True if topic string represents a meaningful concept rather than noise/placeholder."""
    key = normalize_canonical_key(topic)
    if not key:
        return False
    if key in UNUSABLE_TOPIC_KEYS:
        return False
    if len(key) < 2:
        return False
    # Reject strings with no alphabetic characters (e.g., '---', '1.2')
    if not re.search(r"[a-z]", key):
        return False
    return True


async def _upsert_concept(
    db: AsyncSession,
    subject_id: uuid.UUID,
    norm_module: Optional[str],
    display_topic: str,
    canonical_key: str,
) -> Concept:
    """Perform a race-safe insert-if-missing and return the persisted Concept row."""
    existing_stmt = select(Concept).where(
        Concept.subject_id == subject_id,
        Concept.canonical_key == canonical_key,
    )
    existing = (await db.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        return existing

    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    new_id = uuid.uuid4()

    if dialect_name in ("sqlite", "postgresql"):
        insert_fn = sqlite.insert if dialect_name == "sqlite" else postgresql.insert
        stmt = (
            insert_fn(Concept)
            .values(
                id=new_id,
                subject_id=subject_id,
                module=norm_module,
                topic=display_topic,
                canonical_key=canonical_key,
            )
            .on_conflict_do_nothing(index_elements=["subject_id", "canonical_key"])
        )
        await db.execute(stmt)
    else:
        try:
            async with db.begin_nested():
                concept = Concept(
                    id=new_id,
                    subject_id=subject_id,
                    module=norm_module,
                    topic=display_topic,
                    canonical_key=canonical_key,
                )
                db.add(concept)
                await db.flush()
        except IntegrityError:
            pass

    row = (await db.execute(existing_stmt)).scalar_one()
    return row


async def resolve_concept(
    subject_id: Optional[uuid.UUID],
    module: Optional[str | int],
    topic: Optional[str],
    db: Optional[AsyncSession] = None,
) -> Optional[Concept]:
    """Normalize topic into canonical_key, race-safely create Concept if missing, and return it.

    Returns None if subject_id is None or topic is empty/blank after normalization.
    """
    if subject_id is None:
        return None
    canonical_key = normalize_canonical_key(topic)
    if not canonical_key:
        return None

    display_topic = re.sub(r"\s+", " ", str(topic).strip())[:255]
    norm_module = normalize_module_label(module)

    if db is not None:
        return await _upsert_concept(db, subject_id, norm_module, display_topic, canonical_key)

    async with async_session_factory() as session:
        concept = await _upsert_concept(session, subject_id, norm_module, display_topic, canonical_key)
        await session.commit()
        return concept
