from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models.concept import Concept
from app.db.models.pyq_item import PyqItem
from app.db.models.subject import Subject
from app.services.concepts import normalize_module_label


@dataclass
class ConceptWeightItem:
    """Expected exam marks weight and observation counts for a single concept."""

    concept_id: uuid.UUID
    topic: str
    canonical_key: str
    module: Optional[str]
    expected_marks: float
    raw_marks_per_paper: float
    module_average_marks: float
    total_effective_marks: float
    n_papers_observed: int
    n_items: int


@dataclass
class ExamWeightsResult:
    """Concept exam weight distribution and tagging/review coverage statistics."""

    subject_id: uuid.UUID
    subject_code: Optional[str]
    total_papers: int
    items_total: int
    items_included: int
    items_without_concept: int
    draft_items_count: int
    total_marks: float
    tagged_marks: float
    tagged_marks_share: float
    choice_discount_enabled: bool
    smoothing_pseudo_count: float
    concepts: List[ConceptWeightItem] = field(default_factory=list)


async def compute_concept_weights(
    db: AsyncSession,
    subject_id: uuid.UUID,
    years: Optional[Iterable[int]] = None,
    only_reviewed: bool = True,
    settings: Optional[Settings] = None,
) -> ExamWeightsResult:
    """Compute per-concept expected exam marks per paper from stored PYQ items.

    Choice-group assumption:
      When ``settings.EXAM_CHOICE_DISCOUNT`` is True (default), items sharing a
      non-empty ``choice_group`` within the same sitting ``(exam_year, exam_session)``
      are grouped by distinct ``question_no`` into ``k`` equally likely alternatives
      (sub-parts sharing a ``question_no`` belong to the same alternative). The
      student chooses one alternative, so each row contributes
      ``effective_marks = marks / k``. When False or ``choice_group`` is empty,
      ``effective_marks = float(marks)``.

    Empirical-Bayes smoothing formula:
      To prevent concepts observed in only one paper from being over-weighted, each
      concept's estimate is shrunk toward its module's pooled average using
      configurable pseudo-count ``m = settings.EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT``:

          expected_marks(c) = (M_c + m * mu_mod(c)) / (n_c + m)

      where:
        - ``M_c`` = sum of ``effective_marks`` for items tagged to concept ``c``
        - ``n_c`` = ``n_papers_observed(c)`` (distinct papers containing ``c``)
        - ``mu_mod(c)`` = pooled marks-per-observation across concepts in ``c``'s
          module: ``sum(M_k) / sum(n_k)`` for ``k`` in that module (falling back to
          the subject-wide pooled average when ``c`` has no module or is the sole
          concept in its module).
    """
    cfg = settings or get_settings()
    choice_discount = bool(cfg.EXAM_CHOICE_DISCOUNT)
    pseudo_count = max(0.0, float(cfg.EXAM_WEIGHT_SMOOTHING_PSEUDO_COUNT))

    subj = (await db.execute(select(Subject).where(Subject.id == subject_id))).scalar_one_or_none()
    subj_code = subj.code if subj else None

    stmt = select(PyqItem).where(PyqItem.subject_id == subject_id)
    year_list = list(years) if years is not None else None
    if year_list is not None:
        if not year_list:
            return ExamWeightsResult(
                subject_id=subject_id,
                subject_code=subj_code,
                total_papers=0,
                items_total=0,
                items_included=0,
                items_without_concept=0,
                draft_items_count=0,
                total_marks=0.0,
                tagged_marks=0.0,
                tagged_marks_share=0.0,
                choice_discount_enabled=choice_discount,
                smoothing_pseudo_count=pseudo_count,
                concepts=[],
            )
        stmt = stmt.where(PyqItem.exam_year.in_(year_list))

    all_items = list((await db.execute(stmt)).scalars().all())
    draft_items_count = sum(1 for it in all_items if it.review_status == "DRAFT")

    active_items = (
        [it for it in all_items if it.review_status == "REVIEWED"]
        if only_reviewed
        else list(all_items)
    )

    if not active_items:
        return ExamWeightsResult(
            subject_id=subject_id,
            subject_code=subj_code,
            total_papers=0,
            items_total=len(all_items),
            items_included=0,
            items_without_concept=0,
            draft_items_count=draft_items_count,
            total_marks=0.0,
            tagged_marks=0.0,
            tagged_marks_share=0.0,
            choice_discount_enabled=choice_discount,
            smoothing_pseudo_count=pseudo_count,
            concepts=[],
        )

    def _paper_key(item: PyqItem) -> Tuple[int, str]:
        return (item.exam_year, (item.exam_session or "").strip())

    # Count distinct alternatives (question_no values) per choice_group in each sitting;
    # sub-parts that share a question_no belong to the same alternative.
    group_alternatives: Dict[Tuple[int, str, str], Set[str]] = defaultdict(set)
    for it in active_items:
        cg = (it.choice_group or "").strip()
        if cg:
            pk = _paper_key(it)
            qno = (it.question_no or "").strip()
            group_alternatives[(pk[0], pk[1], cg)].add(qno)

    # Load concepts referenced by active items
    concept_ids = {it.concept_id for it in active_items if it.concept_id is not None}
    concepts_by_id: Dict[uuid.UUID, Concept] = {}
    if concept_ids:
        c_rows = (
            await db.execute(select(Concept).where(Concept.id.in_(concept_ids)))
        ).scalars().all()
        concepts_by_id = {c.id: c for c in c_rows}

    total_marks = 0.0
    tagged_marks = 0.0
    items_without_concept = 0
    all_papers: Set[Tuple[int, str]] = set()

    concept_marks: Dict[uuid.UUID, float] = defaultdict(float)
    concept_items: Dict[uuid.UUID, int] = defaultdict(int)
    concept_papers: Dict[uuid.UUID, Set[Tuple[int, str]]] = defaultdict(set)
    concept_fallback_module: Dict[uuid.UUID, Optional[str]] = {}

    for it in active_items:
        pk = _paper_key(it)
        all_papers.add(pk)

        cg = (it.choice_group or "").strip()
        if choice_discount and cg:
            denom = max(1, len(group_alternatives[(pk[0], pk[1], cg)]))
            eff_marks = float(it.marks) / float(denom)
        else:
            eff_marks = float(it.marks)

        total_marks += eff_marks
        if it.concept_id is None or it.concept_id not in concepts_by_id:
            items_without_concept += 1
            continue

        tagged_marks += eff_marks
        cid = it.concept_id
        concept_marks[cid] += eff_marks
        concept_items[cid] += 1
        concept_papers[cid].add(pk)
        if cid not in concept_fallback_module and it.module:
            concept_fallback_module[cid] = normalize_module_label(it.module)

    # Resolve module label per observed concept and compute pooled module & subject averages
    concept_module: Dict[uuid.UUID, Optional[str]] = {}
    mod_marks_sum: Dict[str, float] = defaultdict(float)
    mod_obs_sum: Dict[str, int] = defaultdict(int)
    mod_concept_count: Dict[str, int] = defaultdict(int)

    subj_marks_sum = 0.0
    subj_obs_sum = 0

    for cid, m_total in concept_marks.items():
        c_obj = concepts_by_id[cid]
        mod_label = normalize_module_label(c_obj.module) or concept_fallback_module.get(cid)
        concept_module[cid] = mod_label
        n_obs = len(concept_papers[cid])
        subj_marks_sum += m_total
        subj_obs_sum += n_obs
        if mod_label:
            mod_marks_sum[mod_label] += m_total
            mod_obs_sum[mod_label] += n_obs
            mod_concept_count[mod_label] += 1

    subject_pooled_avg = (subj_marks_sum / subj_obs_sum) if subj_obs_sum > 0 else 0.0

    weights: List[ConceptWeightItem] = []
    for cid, m_total in concept_marks.items():
        c_obj = concepts_by_id[cid]
        n_obs = len(concept_papers[cid])
        n_it = concept_items[cid]
        raw_avg = m_total / float(n_obs) if n_obs > 0 else 0.0
        mod_label = concept_module[cid]

        if mod_label and mod_concept_count.get(mod_label, 0) > 1 and mod_obs_sum[mod_label] > 0:
            prior_avg = mod_marks_sum[mod_label] / float(mod_obs_sum[mod_label])
        else:
            prior_avg = subject_pooled_avg

        if n_obs + pseudo_count > 0:
            expected = (m_total + pseudo_count * prior_avg) / (float(n_obs) + pseudo_count)
        else:
            expected = raw_avg

        weights.append(
            ConceptWeightItem(
                concept_id=cid,
                topic=c_obj.topic,
                canonical_key=c_obj.canonical_key,
                module=mod_label,
                expected_marks=round(expected, 4),
                raw_marks_per_paper=round(raw_avg, 4),
                module_average_marks=round(prior_avg, 4),
                total_effective_marks=round(m_total, 4),
                n_papers_observed=n_obs,
                n_items=n_it,
            )
        )

    weights.sort(key=lambda w: (-w.expected_marks, -w.n_papers_observed, w.topic.lower()))

    tagged_share = (tagged_marks / total_marks) if total_marks > 0 else 0.0

    return ExamWeightsResult(
        subject_id=subject_id,
        subject_code=subj_code,
        total_papers=len(all_papers),
        items_total=len(all_items),
        items_included=len(active_items),
        items_without_concept=items_without_concept,
        draft_items_count=draft_items_count,
        total_marks=round(total_marks, 4),
        tagged_marks=round(tagged_marks, 4),
        tagged_marks_share=round(tagged_share, 4),
        choice_discount_enabled=choice_discount,
        smoothing_pseudo_count=pseudo_count,
        concepts=weights,
    )
