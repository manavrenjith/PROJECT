"""Pure-stdlib statistical computations for grading & concept-mapping human audits.

Maintains app/learner pure-library discipline: standard library only (no SQLAlchemy,
no FastAPI, no third-party packages).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
import math
import random
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.learner.items import wilson_interval


REQUIRED_AUDIT_COLUMNS: Tuple[str, ...] = (
    "event_id",
    "assigned_concept",
    "concept_correct",
    "answer_correct_human",
    "system_is_correct",
)

HUMAN_GRADE_LABELS: Tuple[str, ...] = ("yes", "no", "partially")


class AuditInputError(ValueError):
    """Raised when an audit CSV/table is empty or missing required columns."""


@dataclass(frozen=True)
class AuditRow:
    event_id: str
    question_type: str
    assigned_concept: str
    concept_correct: bool
    correct_concept: Optional[str]
    answer_correct_human: str  # "yes" | "no" | "partially"
    system_is_correct: bool
    system_score: Optional[float]
    labeller_name: str = ""

    @property
    def system_grade_label(self) -> str:
        """3-class system label compatible with human yes/no/partially."""
        if not self.system_is_correct:
            return "no"
        if self.system_score is not None and 0.0 < self.system_score < 0.99:
            return "partially"
        return "yes"

    @property
    def human_binary_lenient(self) -> str:
        """Collapsed binary label treating 'partially' as 'yes'."""
        return "yes" if self.answer_correct_human in ("yes", "partially") else "no"

    @property
    def human_binary_strict(self) -> str:
        """Collapsed binary label treating 'partially' as 'no'."""
        return "yes" if self.answer_correct_human == "yes" else "no"


@dataclass(frozen=True)
class KappaSummary:
    n: int
    raw_agreement: float
    kappa: float
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class ConceptAuditSummary:
    n: int
    correct: int
    accuracy: float
    ci_low: float
    ci_high: float
    confusion_pairs: Tuple[Tuple[str, str, int], ...]


@dataclass(frozen=True)
class GradingAuditSummary:
    n: int
    binary_accuracy_lenient: float
    binary_accuracy_strict: float
    false_accept_rate: Optional[float]  # P(system=yes | human=no)
    false_accept_count: int
    human_no_count: int
    false_reject_rate: Optional[float]  # P(system=no | human=yes)
    false_reject_count: int
    human_yes_count: int
    partially_count: int
    kappa_3class: KappaSummary
    kappa_collapsed_lenient: KappaSummary
    by_question_type: Dict[str, Dict[str, float]]


@dataclass(frozen=True)
class InterRaterSummary:
    n_matched: int
    concept_kappa: KappaSummary
    grading_kappa_3class: KappaSummary
    grading_kappa_collapsed: KappaSummary
    disagreed_event_ids: Tuple[str, ...]


def normalize_bool_label(raw: object, *, field_name: str, row_idx: int) -> bool:
    if isinstance(raw, bool):
        return raw
    s = str(raw if raw is not None else "").strip().lower()
    if s in ("yes", "y", "true", "1"):
        return True
    if s in ("no", "n", "false", "0"):
        return False
    raise AuditInputError(f"Row {row_idx}: invalid boolean value {raw!r} for '{field_name}'.")


def normalize_human_grade_label(raw: object, *, row_idx: int) -> str:
    s = str(raw if raw is not None else "").strip().lower()
    if s in ("yes", "y", "true", "1", "correct"):
        return "yes"
    if s in ("no", "n", "false", "0", "incorrect"):
        return "no"
    if s in ("partially", "partial", "part", "0.5", "0.7"):
        return "partially"
    raise AuditInputError(
        f"Row {row_idx}: invalid answer_correct_human {raw!r}; expected yes / no / partially."
    )


def parse_audit_dicts(
    raw_rows: Sequence[Dict[str, object]],
    *,
    fieldnames: Optional[Sequence[str]] = None,
) -> List[AuditRow]:
    """Validate and parse dictionary rows (e.g., from csv.DictReader)."""
    if fieldnames is not None:
        missing_cols = [c for c in REQUIRED_AUDIT_COLUMNS if c not in fieldnames]
        if missing_cols:
            raise AuditInputError(
                f"Missing required column(s): {', '.join(missing_cols)}"
            )
    if not raw_rows:
        raise AuditInputError("Audit input contains 0 rows.")

    parsed: List[AuditRow] = []
    for idx, row in enumerate(raw_rows, start=1):
        missing_row = [c for c in REQUIRED_AUDIT_COLUMNS if c not in row]
        if missing_row:
            raise AuditInputError(
                f"Row {idx}: missing required column(s): {', '.join(missing_row)}"
            )
        concept_raw = row.get("concept_correct")
        grade_raw = row.get("answer_correct_human")
        if str(concept_raw or "").strip() == "" or str(grade_raw or "").strip() == "":
            # Skip unlabelled template rows cleanly if some rows are blank; if none left, error below
            continue

        sys_score_val: Optional[float] = None
        raw_score = row.get("system_score")
        if raw_score is not None and str(raw_score).strip() != "":
            try:
                sys_score_val = float(str(raw_score).strip())
            except ValueError as exc:
                raise AuditInputError(
                    f"Row {idx}: invalid numeric system_score {raw_score!r}."
                ) from exc

        corr_concept = str(row.get("correct_concept") or "").strip() or None
        parsed.append(
            AuditRow(
                event_id=str(row.get("event_id") or "").strip() or f"row-{idx}",
                question_type=str(row.get("question_type") or "UNKNOWN").strip().upper() or "UNKNOWN",
                assigned_concept=str(row.get("assigned_concept") or "Unassigned").strip() or "Unassigned",
                concept_correct=normalize_bool_label(concept_raw, field_name="concept_correct", row_idx=idx),
                correct_concept=corr_concept,
                answer_correct_human=normalize_human_grade_label(grade_raw, row_idx=idx),
                system_is_correct=normalize_bool_label(
                    row.get("system_is_correct"), field_name="system_is_correct", row_idx=idx
                ),
                system_score=sys_score_val,
                labeller_name=str(row.get("labeller_name") or "").strip(),
            )
        )

    if not parsed:
        raise AuditInputError("No labelled audit rows found (concept_correct / answer_correct_human are blank).")
    return parsed


def cohens_kappa(labels_a: Sequence[str], labels_b: Sequence[str]) -> Tuple[float, float]:
    """Return (kappa, raw_agreement) for two aligned sequences of discrete labels."""
    if len(labels_a) != len(labels_b):
        raise ValueError("Label sequences must have equal length.")
    n = len(labels_a)
    if n == 0:
        raise AuditInputError("Cannot compute Cohen's kappa on empty sequences.")

    agree = sum(1 for a, b in zip(labels_a, labels_b) if a == b)
    raw_agreement = agree / n

    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a.keys()) | set(counts_b.keys())
    p_e = sum((counts_a[c] / n) * (counts_b[c] / n) for c in categories)

    if 1.0 - p_e <= 1e-12:
        # Degenerate zero marginal variance (both raters put ~100% into one category)
        kappa = 1.0 if abs(raw_agreement - 1.0) <= 1e-12 else 0.0
        return kappa, raw_agreement

    kappa = (raw_agreement - p_e) / (1.0 - p_e)
    return kappa, raw_agreement


def bootstrap_kappa_ci(
    labels_a: Sequence[str],
    labels_b: Sequence[str],
    *,
    n_boot: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> KappaSummary:
    """Compute Cohen's kappa with deterministic percentile bootstrap 95% confidence interval."""
    kappa, raw_agree = cohens_kappa(labels_a, labels_b)
    n = len(labels_a)
    if n <= 1 or n_boot <= 0:
        return KappaSummary(
            n=n,
            raw_agreement=raw_agree,
            kappa=kappa,
            ci_low=kappa,
            ci_high=kappa,
        )

    rng = random.Random(seed)
    boot_kappas: List[float] = []
    for _ in range(n_boot):
        indices = [rng.randrange(n) for _ in range(n)]
        sample_a = [labels_a[i] for i in indices]
        sample_b = [labels_b[i] for i in indices]
        k_val, _ = cohens_kappa(sample_a, sample_b)
        boot_kappas.append(k_val)
    boot_kappas.sort()
    lo_idx = max(0, min(len(boot_kappas) - 1, int(math.floor((alpha / 2.0) * len(boot_kappas)))))
    hi_idx = max(0, min(len(boot_kappas) - 1, int(math.ceil((1.0 - alpha / 2.0) * len(boot_kappas)) - 1)))
    return KappaSummary(
        n=n,
        raw_agreement=raw_agree,
        kappa=kappa,
        ci_low=boot_kappas[lo_idx],
        ci_high=boot_kappas[hi_idx],
    )


def analyze_concept_mapping(rows: Sequence[AuditRow]) -> ConceptAuditSummary:
    if not rows:
        raise AuditInputError("Cannot analyze concept mapping on empty rows.")
    n = len(rows)
    correct = sum(1 for r in rows if r.concept_correct)
    acc = correct / n
    ci_lo, ci_hi = wilson_interval(correct, n)

    confusion: Counter[Tuple[str, str]] = Counter()
    for r in rows:
        if not r.concept_correct:
            target = r.correct_concept or "<unspecified>"
            confusion[(r.assigned_concept, target)] += 1

    pairs = tuple(
        (assigned, corrected, cnt)
        for (assigned, corrected), cnt in sorted(confusion.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    return ConceptAuditSummary(
        n=n,
        correct=correct,
        accuracy=acc,
        ci_low=ci_lo,
        ci_high=ci_hi,
        confusion_pairs=pairs,
    )


def analyze_grading(
    rows: Sequence[AuditRow],
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> GradingAuditSummary:
    if not rows:
        raise AuditInputError("Cannot analyze grading on empty rows.")
    n = len(rows)

    human_3 = [r.answer_correct_human for r in rows]
    sys_3 = [r.system_grade_label for r in rows]

    human_lenient = [r.human_binary_lenient for r in rows]
    human_strict = [r.human_binary_strict for r in rows]
    sys_bin = ["yes" if r.system_is_correct else "no" for r in rows]

    acc_lenient = sum(1 for h, s in zip(human_lenient, sys_bin) if h == s) / n
    acc_strict = sum(1 for h, s in zip(human_strict, sys_bin) if h == s) / n

    human_no_rows = [r for r in rows if r.answer_correct_human == "no"]
    human_yes_rows = [r for r in rows if r.answer_correct_human == "yes"]
    partially_count = sum(1 for r in rows if r.answer_correct_human == "partially")

    fa_count = sum(1 for r in human_no_rows if r.system_is_correct)
    fr_count = sum(1 for r in human_yes_rows if not r.system_is_correct)

    fa_rate = (fa_count / len(human_no_rows)) if human_no_rows else None
    fr_rate = (fr_count / len(human_yes_rows)) if human_yes_rows else None

    k_3 = bootstrap_kappa_ci(human_3, sys_3, n_boot=n_boot, seed=seed)
    k_bin = bootstrap_kappa_ci(human_lenient, sys_bin, n_boot=n_boot, seed=seed)

    by_type: Dict[str, Dict[str, float]] = {}
    grouped: Dict[str, List[AuditRow]] = defaultdict(list)
    for r in rows:
        grouped[r.question_type].append(r)
    for qt in sorted(grouped.keys()):
        sub = grouped[qt]
        sub_n = len(sub)
        sub_acc = sum(1 for r in sub if r.human_binary_lenient == ("yes" if r.system_is_correct else "no")) / sub_n
        sub_k, _ = cohens_kappa(
            [r.human_binary_lenient for r in sub],
            ["yes" if r.system_is_correct else "no" for r in sub],
        )
        by_type[qt] = {
            "n": float(sub_n),
            "binary_accuracy_lenient": sub_acc,
            "kappa_collapsed": sub_k,
        }

    return GradingAuditSummary(
        n=n,
        binary_accuracy_lenient=acc_lenient,
        binary_accuracy_strict=acc_strict,
        false_accept_rate=fa_rate,
        false_accept_count=fa_count,
        human_no_count=len(human_no_rows),
        false_reject_rate=fr_rate,
        false_reject_count=fr_count,
        human_yes_count=len(human_yes_rows),
        partially_count=partially_count,
        kappa_3class=k_3,
        kappa_collapsed_lenient=k_bin,
        by_question_type=by_type,
    )


def analyze_inter_rater(
    rows_a: Sequence[AuditRow],
    rows_b: Sequence[AuditRow],
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> InterRaterSummary:
    map_a = {r.event_id: r for r in rows_a}
    map_b = {r.event_id: r for r in rows_b}
    shared_ids = sorted(set(map_a.keys()) & set(map_b.keys()))
    if not shared_ids:
        raise AuditInputError("No overlapping event_id values found between labeller files.")

    c_a = ["yes" if map_a[eid].concept_correct else "no" for eid in shared_ids]
    c_b = ["yes" if map_b[eid].concept_correct else "no" for eid in shared_ids]
    g3_a = [map_a[eid].answer_correct_human for eid in shared_ids]
    g3_b = [map_b[eid].answer_correct_human for eid in shared_ids]
    gb_a = [map_a[eid].human_binary_lenient for eid in shared_ids]
    gb_b = [map_b[eid].human_binary_lenient for eid in shared_ids]

    disagreed = tuple(
        eid for eid in shared_ids if (map_a[eid].concept_correct != map_b[eid].concept_correct or map_a[eid].answer_correct_human != map_b[eid].answer_correct_human)
    )

    return InterRaterSummary(
        n_matched=len(shared_ids),
        concept_kappa=bootstrap_kappa_ci(c_a, c_b, n_boot=n_boot, seed=seed),
        grading_kappa_3class=bootstrap_kappa_ci(g3_a, g3_b, n_boot=n_boot, seed=seed),
        grading_kappa_collapsed=bootstrap_kappa_ci(gb_a, gb_b, n_boot=n_boot, seed=seed),
        disagreed_event_ids=disagreed,
    )


def generate_simulated_audit_pair(
    *,
    n: int = 100,
    seed: int = 42,
) -> Tuple[List[AuditRow], List[AuditRow]]:
    """Generate deterministic [SIMULATED] two-labeller audit rows for --dry-run testing."""
    rng = random.Random(seed)
    concepts = [
        "A* Search",
        "Alpha-Beta Pruning",
        "Constraint Satisfaction",
        "Resolution Proof",
        "Bayesian Networks",
        "Decision Tree Learning",
    ]
    rows_a: List[AuditRow] = []
    rows_b: List[AuditRow] = []

    for i in range(n):
        eid = f"sim-evt-{i + 1:04d}"
        q_type = "MCQ" if i % 2 == 0 else "SHORT_ANSWER"
        assigned = concepts[i % len(concepts)]
        true_concept_ok = rng.random() > 0.08  # ~92% concept mapping accuracy
        alt_concept = concepts[(i + 1) % len(concepts)] if not true_concept_ok else None

        if q_type == "MCQ":
            sys_correct = rng.random() < 0.65
            sys_score = 1.0 if sys_correct else 0.0
            true_human = "yes" if sys_correct else "no"
        else:
            r = rng.random()
            if r < 0.50:
                true_human = "yes"
                if rng.random() < 0.12:
                    sys_correct = False
                    sys_score = 0.0
                else:
                    sys_correct = True
                    sys_score = 1.0
            elif r < 0.70:
                true_human = "partially"
                sys_correct = True
                sys_score = 0.7
            else:
                true_human = "no"
                if rng.random() < 0.14:
                    sys_correct = True
                    sys_score = 0.7
                else:
                    sys_correct = False
                    sys_score = 0.0

        # Simulate small inter-rater noise on SHORT_ANSWER & concept check
        c_ok_a = true_concept_ok if rng.random() > 0.02 else not true_concept_ok
        c_ok_b = true_concept_ok if rng.random() > 0.03 else not true_concept_ok

        grade_a = true_human
        grade_b = true_human
        if q_type == "SHORT_ANSWER" and rng.random() < 0.09:
            grade_b = "partially" if true_human != "partially" else "yes"

        rows_a.append(
            AuditRow(
                event_id=eid,
                question_type=q_type,
                assigned_concept=assigned,
                concept_correct=c_ok_a,
                correct_concept=alt_concept if not c_ok_a else None,
                answer_correct_human=grade_a,
                system_is_correct=sys_correct,
                system_score=sys_score,
                labeller_name="sim_labeller_A",
            )
        )
        rows_b.append(
            AuditRow(
                event_id=eid,
                question_type=q_type,
                assigned_concept=assigned,
                concept_correct=c_ok_b,
                correct_concept=alt_concept if not c_ok_b else None,
                answer_correct_human=grade_b,
                system_is_correct=sys_correct,
                system_score=sys_score,
                labeller_name="sim_labeller_B",
            )
        )

    return rows_a, rows_b
