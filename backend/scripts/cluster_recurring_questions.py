"""Cluster recurring/near-duplicate PYQ items into question families across papers.

Reuses token_jaccard_similarity and NEAR_DUPLICATE_JACCARD_THRESHOLD (0.80) from
app.learner.triage. Supports persistent human overrides via family_overrides.csv.

Usage:
    cd backend
    python -m scripts.cluster_recurring_questions
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.triage import (  # noqa: E402
    NEAR_DUPLICATE_JACCARD_THRESHOLD,
    token_jaccard_similarity,
)

_REPO_ROOT = _BACKEND_DIR.parent
DEFAULT_PARSED_DIR = _REPO_ROOT / "content" / "2019" / "CS" / "S3" / "_parsed"

HIGH_CONF_THRESHOLD: float = NEAR_DUPLICATE_JACCARD_THRESHOLD  # 0.80
MEDIUM_CONF_THRESHOLD: float = 0.60
BORDERLINE_MIN_THRESHOLD: float = 0.45

_MONTH_NUM = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}

# Mutually exclusive key data-structure / algorithm term groups:
# If A has one group member (and not the other) and B has another, do not merge at medium confidence.
_CONFLICT_TERM_GROUPS: Tuple[Tuple[Set[str], ...], ...] = (
    ({"array", "arrays"}, {"linked"}),
    ({"stack", "stacks"}, {"queue", "queues"}),
    ({"bfs", "breadth"}, {"dfs", "depth"}),
    ({"singly"}, {"doubly"}),
    ({"quick", "quicksort"}, {"merge", "mergesort"}, {"heap", "heapsort"}, {"insertion"}, {"selection"}),
    ({"infix"}, {"postfix"}, {"prefix"}),
    ({"linear"}, {"binary"}),
)


def has_key_term_conflict(text_a: str, text_b: str) -> Optional[str]:
    """Return conflict label if two questions differ in mutually exclusive DS/algorithm terms."""
    import re
    toks_a = set(re.findall(r"[a-z0-9]+", (text_a or "").lower()))
    toks_b = set(re.findall(r"[a-z0-9]+", (text_b or "").lower()))
    for group in _CONFLICT_TERM_GROUPS:
        a_hits = [i for i, syn in enumerate(group) if toks_a & syn]
        b_hits = [i for i, syn in enumerate(group) if toks_b & syn]
        if len(a_hits) == 1 and len(b_hits) == 1 and a_hits[0] != b_hits[0]:
            t_a = sorted(toks_a & group[a_hits[0]])[0]
            t_b = sorted(toks_b & group[b_hits[0]])[0]
            return f"{t_a}_vs_{t_b}"
    return None


def make_item_key(row: Dict[str, str]) -> str:
    return "|".join([
        row.get("course_code", "").strip().upper(),
        row.get("paper_label", "").strip(),
        row.get("part", "").strip().upper(),
        row.get("question_no", "").strip(),
        row.get("subpart", "").strip(),
    ])


def _paper_sort_key(row: Dict[str, str]) -> Tuple[int, int, str]:
    try:
        yr = int(row.get("exam_year") or 0)
    except ValueError:
        yr = 0
    mo = _MONTH_NUM.get((row.get("exam_month") or "").strip().lower(), 0)
    return (yr, mo, row.get("paper_label", ""))


def _load_overrides(path: Path) -> Dict[str, Dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as f:
        return {
            row["item_key"].strip(): {
                "action": (row.get("action") or "").strip().lower(),
                "target_family_id": (row.get("target_family_id") or "").strip(),
            }
            for row in csv.DictReader(f)
            if (row.get("item_key") or "").strip()
        }


def cluster_questions(
    parsed_dir: Path = DEFAULT_PARSED_DIR,
    *,
    high_threshold: float = HIGH_CONF_THRESHOLD,
    medium_threshold: float = MEDIUM_CONF_THRESHOLD,
    borderline_min: float = BORDERLINE_MIN_THRESHOLD,
) -> Dict[str, int]:
    """Cluster pyq_items_draft.csv into families and write CSVs to parsed_dir."""
    draft_path = parsed_dir / "pyq_items_draft.csv"
    if not draft_path.exists():
        raise FileNotFoundError(f"pyq_items_draft.csv not found at {draft_path}")

    with draft_path.open("r", encoding="utf-8", newline="") as f:
        items = list(csv.DictReader(f))

    overrides = _load_overrides(parsed_dir / "family_overrides.csv")

    by_course: Dict[str, List[Dict[str, str]]] = defaultdict(list)
    for it in items:
        by_course[it["course_code"].strip().upper()].append(it)

    family_rows: List[Dict[str, Any]] = []
    member_rows: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []
    mod_freq_rows: List[Dict[str, Any]] = []

    for course_code in sorted(by_course.keys()):
        c_items = by_course[course_code]
        for it in c_items:
            it["_item_key"] = make_item_key(it)

        papers_in_course = {it["paper_label"] for it in c_items}
        n_papers_in_course = len(papers_in_course)

        # Union-find over items in same course across different papers
        parent: Dict[str, str] = {it["_item_key"]: it["_item_key"] for it in c_items}
        pair_scores: Dict[Tuple[str, str], float] = {}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                if ra < rb:
                    parent[rb] = ra
                else:
                    parent[ra] = rb

        for i in range(len(c_items)):
            for j in range(i + 1, len(c_items)):
                a, b = c_items[i], c_items[j]
                if a["paper_label"] == b["paper_label"]:
                    continue
                if (a.get("module") or "").strip() != (b.get("module") or "").strip():
                    continue
                sim = token_jaccard_similarity(a["question_text"], b["question_text"])
                conflict = has_key_term_conflict(a["question_text"], b["question_text"])
                if sim >= medium_threshold and not conflict:
                    union(a["_item_key"], b["_item_key"])
                    pair_scores[(a["_item_key"], b["_item_key"])] = sim
                if (borderline_min <= sim < high_threshold) or (sim >= high_threshold and conflict):
                    action = (
                        f"conflict_guard:{conflict}"
                        if conflict
                        else ("merge" if sim >= medium_threshold else "review")
                    )
                    review_rows.append({
                        "course_code": course_code,
                        "item_key_a": a["_item_key"],
                        "item_key_b": b["_item_key"],
                        "jaccard": f"{sim:.4f}",
                        "paper_a": a["paper_label"],
                        "paper_b": b["paper_label"],
                        "text_a": a["question_text"],
                        "text_b": b["question_text"],
                        "suggested_action": action,
                    })

        # Group by root, then apply persistent human overrides
        raw_groups: Dict[str, List[Dict[str, str]]] = defaultdict(list)
        for it in c_items:
            raw_groups[find(it["_item_key"])].append(it)

        # Assign deterministic family_id per cluster
        clusters_by_id: Dict[str, List[Dict[str, str]]] = {}
        item_to_fid: Dict[str, str] = {}
        sorted_roots = sorted(
            raw_groups.keys(),
            key=lambda r: min(_paper_sort_key(x) for x in raw_groups[r]),
        )
        for idx, root in enumerate(sorted_roots, start=1):
            fid = f"{course_code.lower()}.fam.{idx:03d}"
            clusters_by_id[fid] = raw_groups[root]
            for it in raw_groups[root]:
                item_to_fid[it["_item_key"]] = fid

        # Apply human overrides (merge / split)
        split_counter = 0
        for it in c_items:
            ik = it["_item_key"]
            ov = overrides.get(ik)
            if not ov:
                continue
            action = ov["action"]
            cur_fid = item_to_fid[ik]
            if action == "split":
                clusters_by_id[cur_fid] = [x for x in clusters_by_id[cur_fid] if x["_item_key"] != ik]
                split_counter += 1
                new_fid = ov["target_family_id"] or f"{course_code.lower()}.fam.split.{split_counter:03d}"
                clusters_by_id.setdefault(new_fid, []).append(it)
                item_to_fid[ik] = new_fid
            elif action == "merge" and ov["target_family_id"]:
                tgt = ov["target_family_id"]
                if tgt != cur_fid:
                    clusters_by_id[cur_fid] = [x for x in clusters_by_id[cur_fid] if x["_item_key"] != ik]
                    clusters_by_id.setdefault(tgt, []).append(it)
                    item_to_fid[ik] = tgt

        # Emit families & members
        for fid in sorted(clusters_by_id.keys()):
            members = clusters_by_id[fid]
            if not members:
                continue
            members_sorted_desc = sorted(members, key=_paper_sort_key, reverse=True)
            members_sorted_asc = sorted(members, key=_paper_sort_key)

            rep_text = members_sorted_desc[0]["question_text"]
            mods = sorted({m["module"] for m in members if m.get("module")})
            marks_seen = sorted({
                (m.get("marks_resolved") or m.get("marks") or "").strip()
                for m in members
                if (m.get("marks_resolved") or m.get("marks") or "").strip()
            })

            seen_papers: List[str] = []
            for m in members_sorted_asc:
                if m["paper_label"] not in seen_papers:
                    seen_papers.append(m["paper_label"])

            # Confidence
            if len(members) == 1:
                conf = "high"
            else:
                sims = [
                    pair_scores.get((a["_item_key"], b["_item_key"]))
                    or pair_scores.get((b["_item_key"], a["_item_key"]))
                    for i, a in enumerate(members)
                    for b in members[i + 1 :]
                ]
                valid_sims = [s for s in sims if s is not None]
                if not valid_sims:
                    conf = "low"
                elif min(valid_sims) >= high_threshold:
                    conf = "high"
                elif min(valid_sims) >= medium_threshold:
                    conf = "medium"
                else:
                    conf = "low"

            family_rows.append({
                "course_code": course_code,
                "family_id": fid,
                "representative_text": rep_text,
                "module": ";".join(mods),
                "marks_values_seen": ";".join(marks_seen),
                "papers": "; ".join(seen_papers),
                "n_papers": len(seen_papers),
                "n_papers_in_course": n_papers_in_course,
                "merge_confidence": conf,
            })

            for m in members_sorted_asc:
                member_rows.append({
                    "course_code": course_code,
                    "family_id": fid,
                    "item_key": m["_item_key"],
                    "paper_label": m["paper_label"],
                    "exam_year": m["exam_year"],
                    "part": m["part"],
                    "question_no": m["question_no"],
                    "subpart": m["subpart"],
                    "marks_resolved": (m.get("marks_resolved") or m.get("marks") or "").strip(),
                    "module": m["module"],
                    "question_text": m["question_text"],
                })

        # Module frequency per paper & average share across papers
        paper_mod_marks: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        paper_totals: Dict[str, int] = defaultdict(int)
        for it in c_items:
            p = it["paper_label"]
            mod = it.get("module") or "<UNASSIGNED>"
            raw_pts = (it.get("marks_resolved") or it.get("marks") or "").strip()
            try:
                pts = int(raw_pts) if raw_pts else 0
            except ValueError:
                pts = 0
            paper_mod_marks[p][mod] += pts
            paper_totals[p] += pts

        shares_by_mod: Dict[str, List[float]] = defaultdict(list)
        for p, mod_map in paper_mod_marks.items():
            tot = paper_totals[p] or 1
            for mod, pts in mod_map.items():
                shares_by_mod[mod].append(pts / tot)

        avg_share_by_mod = {
            mod: sum(vals) / len(vals) for mod, vals in shares_by_mod.items()
        }

        for p in sorted(paper_mod_marks.keys()):
            tot = paper_totals[p]
            for mod in sorted(paper_mod_marks[p].keys()):
                pts = paper_mod_marks[p][mod]
                share = (pts / tot) if tot > 0 else 0.0
                mod_freq_rows.append({
                    "course_code": course_code,
                    "paper_label": p,
                    "module": mod,
                    "marks": pts,
                    "paper_total_marks": tot,
                    "share": f"{share:.4f}",
                    "avg_course_share": f"{avg_share_by_mod.get(mod, 0.0):.4f}",
                })

    def _write(name: str, fields: List[str], rows: List[Dict[str, Any]]) -> None:
        with (parsed_dir / name).open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)

    _write(
        "question_families.csv",
        [
            "course_code",
            "family_id",
            "representative_text",
            "module",
            "marks_values_seen",
            "papers",
            "n_papers",
            "n_papers_in_course",
            "merge_confidence",
        ],
        family_rows,
    )
    _write(
        "family_members.csv",
        [
            "course_code",
            "family_id",
            "item_key",
            "paper_label",
            "exam_year",
            "part",
            "question_no",
            "subpart",
            "marks_resolved",
            "module",
            "question_text",
        ],
        member_rows,
    )
    _write(
        "family_review.csv",
        [
            "course_code",
            "item_key_a",
            "item_key_b",
            "jaccard",
            "paper_a",
            "paper_b",
            "text_a",
            "text_b",
            "suggested_action",
        ],
        review_rows,
    )
    _write(
        "module_frequency.csv",
        [
            "course_code",
            "paper_label",
            "module",
            "marks",
            "paper_total_marks",
            "share",
            "avg_course_share",
        ],
        mod_freq_rows,
    )

    return {
        "items": len(items),
        "families": len(family_rows),
        "borderline_pairs": len(review_rows),
        "module_freq_rows": len(mod_freq_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Cluster recurring PYQ items into question families.")
    parser.add_argument("--parsed-dir", type=Path, default=DEFAULT_PARSED_DIR)
    args = parser.parse_args()
    res = cluster_questions(args.parsed_dir)
    print(f"Clustered PYQ items in {args.parsed_dir}: {res}")


if __name__ == "__main__":
    main()
