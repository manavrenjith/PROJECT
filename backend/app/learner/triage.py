"""Pure standard-library structural, duplicate, answerability, and review-sampling triage helpers.

Contains no SQLAlchemy, FastAPI, retrieval, or LLM dependencies.
"""

from dataclasses import dataclass
import math
import random
import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.learner.items import wilson_interval

# Documented triage thresholds & bounds
MIN_STEM_CHARS: int = 15
MAX_STEM_CHARS: int = 1200
MCQ_EXPECTED_OPTIONS: int = 4
MIN_SHORT_KEY_POINTS: int = 2
NEAR_DUPLICATE_JACCARD_THRESHOLD: float = 0.80
SHORT_KEYPOINT_OVERLAP_THRESHOLD: float = 0.50

# Review policy thresholds (Part B3)
SPOT_CHECK_SAMPLE_FRACTION: float = 0.20
SPOT_CHECK_MIN_SAMPLES: int = 30
BULK_APPROVE_MIN_SAMPLES: int = 30
BULK_APPROVE_MIN_WILSON_LOW: float = 0.80

_OPT_PREFIX_RE = re.compile(r"^[A-Da-d][\)\.\:\-]\s*")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "what", "which",
    "when", "where", "does", "are", "was", "were", "can", "will", "how", "why",
    "who", "whom", "whose", "been", "being", "have", "has", "had", "not", "but",
})


@dataclass(frozen=True)
class SpotCheckReport:
    n_reviewed: int
    approvals: int
    edits: int
    rejects: int
    skipped_blank: int
    approval_rate: float
    wilson_low: float
    wilson_high: float


def _norm_ws(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _strip_opt_prefix(text: str) -> str:
    return _OPT_PREFIX_RE.sub("", text.strip())


def tokenize_for_overlap(text: Optional[str]) -> set[str]:
    """Extract normalized word tokens (>= 2 chars, excluding common stopwords)."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 2 and w not in _STOPWORDS}


def token_jaccard_similarity(text_a: Optional[str], text_b: Optional[str]) -> float:
    """Symmetric Jaccard token similarity on substantive tokens."""
    ta = tokenize_for_overlap(text_a)
    tb = tokenize_for_overlap(text_b)
    if not ta or not tb:
        return 0.0
    return float(len(ta & tb)) / float(len(ta | tb))


def _mcq_matching_option_indices(
    correct_answer: str,
    options: Sequence[str],
) -> List[int]:
    ans_norm = _norm_ws(correct_answer)
    ans_body = _norm_ws(_strip_opt_prefix(correct_answer))
    if not ans_norm:
        return []

    matches: List[int] = []
    for idx, opt in enumerate(options):
        opt_norm = _norm_ws(opt)
        opt_body = _norm_ws(_strip_opt_prefix(opt))
        letter = chr(ord("a") + idx) if idx < 26 else ""
        if (
            opt_norm == ans_norm
            or (opt_body and ans_body and opt_body == ans_body)
            or (letter and ans_norm in {letter, f"{letter})", f"({letter})", f"option {letter}"})
        ):
            matches.append(idx)
    return matches


def check_item_structure(
    *,
    question_type: str,
    stem: str,
    options: Optional[Sequence[str]],
    correct_answer: Optional[str],
    key_points: Optional[Sequence[str]],
) -> List[str]:
    """Return structural triage failure reasons (empty list if structurally sound)."""
    reasons: List[str] = []
    q_type = (question_type or "").strip().upper()
    stem_clean = (stem or "").strip()

    if len(stem_clean) < MIN_STEM_CHARS:
        reasons.append(f"STRUCTURAL: stem too short ({len(stem_clean)} < {MIN_STEM_CHARS} chars)")
    elif len(stem_clean) > MAX_STEM_CHARS:
        reasons.append(f"STRUCTURAL: stem too long ({len(stem_clean)} > {MAX_STEM_CHARS} chars)")

    stem_norm = _norm_ws(stem_clean)
    ans_clean = (correct_answer or "").strip()
    if not ans_clean and q_type == "MCQ":
        reasons.append("STRUCTURAL: MCQ missing correct_answer")

    if q_type == "MCQ":
        opts = list(options or [])
        if len(opts) != MCQ_EXPECTED_OPTIONS:
            reasons.append(f"STRUCTURAL: MCQ must have exactly {MCQ_EXPECTED_OPTIONS} options (got {len(opts)})")
        non_empty_opts = [_norm_ws(o) for o in opts if o is not None and _norm_ws(o)]
        if len(non_empty_opts) != len(opts):
            reasons.append("STRUCTURAL: MCQ contains empty option(s)")
        # Also verify distinct options (both full and stripped-prefix normalized forms)
        body_set = {_norm_ws(_strip_opt_prefix(str(o))) for o in opts if o is not None and _norm_ws(str(o))}
        if len(set(non_empty_opts)) < len(non_empty_opts) or len(body_set) < len(non_empty_opts):
            reasons.append("STRUCTURAL: MCQ options are not distinct")

        matched_idxs = _mcq_matching_option_indices(ans_clean, [str(o) for o in opts])
        if len(matched_idxs) == 0:
            reasons.append("STRUCTURAL: MCQ correct_answer does not match any option")
        elif len(matched_idxs) > 1:
            reasons.append(f"STRUCTURAL: MCQ correct_answer matches {len(matched_idxs)} options (ambiguous)")

        ans_body = _norm_ws(_strip_opt_prefix(ans_clean))
        if ans_body and len(ans_body) >= 5 and re.search(rf"(?<!\w){re.escape(ans_body)}(?!\w)", stem_norm):
            reasons.append("STRUCTURAL: MCQ correct_answer text appears verbatim in stem")

    elif q_type in ("SHORT", "LONG"):
        pts = [_norm_ws(p) for p in (key_points or []) if p is not None and _norm_ws(p)]
        distinct_pts = list(dict.fromkeys(pts))
        if len(distinct_pts) < MIN_SHORT_KEY_POINTS:
            reasons.append(
                f"STRUCTURAL: {q_type} must have at least {MIN_SHORT_KEY_POINTS} distinct key points (got {len(distinct_pts)})"
            )
        ans_norm = _norm_ws(ans_clean)
        if ans_norm and len(ans_norm) >= 12 and ans_norm in stem_norm:
            reasons.append(f"STRUCTURAL: {q_type} answer text appears verbatim in stem")
    else:
        reasons.append(f"STRUCTURAL: unsupported question_type '{question_type}'")

    return reasons


def find_near_duplicate(
    *,
    stem: str,
    candidate_hash: str,
    existing_items: Iterable[Tuple[str, str]],
    threshold: float = NEAR_DUPLICATE_JACCARD_THRESHOLD,
) -> Tuple[bool, bool, float, Optional[str]]:
    """Check candidate against (content_hash, stem) pairs.

    Returns:
        (is_exact_hash_dup, is_near_dup, max_similarity, matched_hash)
    """
    best_sim = 0.0
    best_hash: Optional[str] = None
    for ex_hash, ex_stem in existing_items:
        if ex_hash == candidate_hash:
            return True, True, 1.0, ex_hash
        sim = token_jaccard_similarity(stem, ex_stem)
        if sim > best_sim:
            best_sim = sim
            best_hash = ex_hash
    return False, (best_sim >= threshold), best_sim, best_hash


def compare_mcq_answer(
    predicted: Optional[str],
    correct_answer: str,
    options: Sequence[str],
) -> bool:
    """Compare second-pass LLM MCQ answer against stored key via option-index alignment."""
    pred_clean = (predicted or "").strip()
    if not pred_clean:
        return False
    expected_idxs = _mcq_matching_option_indices(correct_answer, options)
    pred_idxs = _mcq_matching_option_indices(pred_clean, options)
    if len(expected_idxs) == 1 and len(pred_idxs) == 1:
        return expected_idxs[0] == pred_idxs[0]
    return _norm_ws(_strip_opt_prefix(pred_clean)) == _norm_ws(_strip_opt_prefix(correct_answer))


def compare_short_key_points(
    predicted: Optional[str],
    key_points: Sequence[str],
    *,
    threshold: float = SHORT_KEYPOINT_OVERLAP_THRESHOLD,
) -> Tuple[bool, float]:
    """Compare second-pass LLM SHORT answer against rubric key_points via token overlap."""
    pts = [str(p).strip() for p in key_points if p is not None and str(p).strip()]
    if not pts or not (predicted or "").strip():
        return False, 0.0
    pred_tokens = tokenize_for_overlap(predicted)
    if not pred_tokens:
        return False, 0.0

    covered = 0
    for pt in pts:
        pt_tokens = tokenize_for_overlap(pt)
        if not pt_tokens:
            continue
        overlap_ratio = float(len(pt_tokens & pred_tokens)) / float(len(pt_tokens))
        if overlap_ratio >= 0.50:
            covered += 1

    share = float(covered) / float(len(pts))
    return (share >= threshold), share


def classify_triage_outcome(
    *,
    structural_reasons: Sequence[str],
    quality_reason: Optional[str],
    is_exact_dup: bool,
    is_near_dup: bool,
    near_dup_sim: float = 0.0,
    answerability_checked: bool,
    answerability_ok: bool,
    answerability_detail: Optional[str] = None,
) -> Tuple[str, List[str]]:
    """Classify an item into AUTO_PASS, NEEDS_REVIEW, or AUTO_REJECT with reasons."""
    reasons: List[str] = list(structural_reasons)
    if quality_reason:
        reasons.append(f"QUALITY: {quality_reason}")
    if is_exact_dup:
        reasons.append("DUPLICATE: exact content_hash match")

    # Hard rejection triggers
    if structural_reasons or quality_reason or is_exact_dup:
        return "AUTO_REJECT", reasons

    # Soft flags requiring human eye
    soft_reasons: List[str] = []
    if is_near_dup:
        soft_reasons.append(f"NEAR_DUPLICATE: stem Jaccard={near_dup_sim:.2f} >= {NEAR_DUPLICATE_JACCARD_THRESHOLD:.2f}")
    if not answerability_checked:
        soft_reasons.append(answerability_detail or "ANSWERABILITY: passage check skipped or unavailable")
    elif not answerability_ok:
        soft_reasons.append(answerability_detail or "ANSWERABILITY: second-pass LLM disagreed with key")

    if soft_reasons:
        return "NEEDS_REVIEW", soft_reasons

    return "AUTO_PASS", []


def select_spot_check_indices(
    total_count: int,
    *,
    fraction: float = SPOT_CHECK_SAMPLE_FRACTION,
    min_count: int = SPOT_CHECK_MIN_SAMPLES,
    seed: int = 42,
) -> List[int]:
    """Pick seeded random sample of max(min_count, ceil(fraction*N)) indices (capped at N)."""
    n = max(0, int(total_count))
    if n == 0:
        return []
    target = max(int(min_count), int(math.ceil(float(fraction) * float(n))))
    k = min(n, target)
    rng = random.Random(seed)
    return sorted(rng.sample(range(n), k))


def compute_spot_check_metrics(decisions: Sequence[str]) -> SpotCheckReport:
    """Compute spot-check approval metrics and 95% Wilson CI over review decisions."""
    approvals = 0
    edits = 0
    rejects = 0
    blank = 0
    for raw in decisions:
        d = (raw or "").strip().lower()
        if not d:
            blank += 1
        elif d == "approve":
            approvals += 1
        elif d == "edit":
            edits += 1
        elif d == "reject":
            rejects += 1
    n_rev = approvals + edits + rejects
    rate = (float(approvals) / float(n_rev)) if n_rev > 0 else 0.0
    lo, hi = wilson_interval(approvals, n_rev) if n_rev > 0 else (0.0, 0.0)
    return SpotCheckReport(
        n_reviewed=n_rev,
        approvals=approvals,
        edits=edits,
        rejects=rejects,
        skipped_blank=blank,
        approval_rate=rate,
        wilson_low=lo,
        wilson_high=hi,
    )
