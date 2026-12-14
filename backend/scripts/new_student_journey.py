"""Walk a brand-new student through registration -> CST201 adaptive journey against a running backend.

Usage:
    cd backend
    python -m scripts.new_student_journey --base-url http://127.0.0.1:8000 [--with-llm]
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import uuid

import httpx

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


@dataclass
class JourneyStep:
    step: str
    status: str  # OK | DEAD_END | FAIL | SKIPPED
    summary: str


def _emit(s: JourneyStep) -> JourneyStep:
    tag = "[DEAD END]" if s.status == "DEAD_END" else f"[{s.status}]"
    print(f"{tag} {s.step}: {s.summary}")
    return s


async def run_new_student_journey(
    *,
    base_url: str = "http://127.0.0.1:8000",
    subject_code: str = "CST201",
    branch: str = "CSE",
    semester: str = "S3",
    with_llm: bool = False,
) -> List[JourneyStep]:
    steps: List[JourneyStep] = []
    base = base_url.rstrip("/")
    suffix = uuid.uuid4().hex[:8]
    email = f"journey_{suffix}@example.com"
    username = f"journey_{suffix}"
    password = "JourneyUser123!"

    async with httpx.AsyncClient(base_url=base, timeout=30.0) as client:
        # 1. Register + Login
        r_reg = await client.post(
            "/api/v1/auth/register",
            json={"username": username, "email": email, "password": password},
        )
        if r_reg.status_code not in (200, 201):
            steps.append(_emit(JourneyStep("register", "FAIL", f"HTTP {r_reg.status_code}: {r_reg.text}")))
            return steps

        r_login = await client.post(
            "/api/v1/auth/login",
            json={"username_or_email": email, "password": password},
        )
        if r_login.status_code != 200:
            steps.append(_emit(JourneyStep("login", "FAIL", f"HTTP {r_login.status_code}: {r_login.text}")))
            return steps
        token = r_login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        steps.append(_emit(JourneyStep("register_login", "OK", f"Registered and logged in as {email}")))

        # 2. Set profile branch & active semester
        r_prof = await client.patch(
            "/api/v1/profile",
            json={"branch": branch, "active_semester": semester},
            headers=headers,
        )
        if r_prof.status_code != 200:
            steps.append(_emit(JourneyStep("profile", "FAIL", f"HTTP {r_prof.status_code}: {r_prof.text}")))
        else:
            p = r_prof.json()
            steps.append(_emit(JourneyStep("profile", "OK", f"branch={p.get('branch')} active_semester={p.get('active_semester')}")))

        # 3. List subjects & pick CST201
        r_subj = await client.get("/api/v1/subjects", headers=headers)
        if r_subj.status_code != 200:
            steps.append(_emit(JourneyStep("subjects", "FAIL", f"HTTP {r_subj.status_code}: {r_subj.text}")))
            return steps
        items = r_subj.json().get("items", [])
        target = next((s for s in items if str(s.get("code", "")).upper() == subject_code.upper()), None)
        if not target:
            steps.append(_emit(JourneyStep("subjects", "DEAD_END", f"Listed {len(items)} subjects; {subject_code} not visible for {branch}/{semester}")))
            return steps
        subject_id = target["id"]
        steps.append(_emit(JourneyStep("subjects", "OK", f"Listed {len(items)} subjects; picked {target['code']} - {target['name']}")))

        # 4. Adaptive features
        r_feat = await client.get("/api/v1/adaptive/features", headers=headers)
        if r_feat.status_code != 200:
            steps.append(_emit(JourneyStep("features", "FAIL", f"HTTP {r_feat.status_code}: {r_feat.text}")))
        else:
            steps.append(_emit(JourneyStep("features", "OK", f"features={r_feat.json()}")))

        # 5. Adaptive plan
        r_plan = await client.get(
            "/api/v1/adaptive/plan",
            params={"subject_id": subject_id, "minutes": 45},
            headers=headers,
        )
        if r_plan.status_code != 200:
            steps.append(_emit(JourneyStep("plan", "FAIL", f"HTTP {r_plan.status_code}: {r_plan.text}")))
        else:
            pl = r_plan.json()
            pl_items = pl.get("items", [])
            top = pl_items[0].get("display_name") if pl_items else "none"
            steps.append(_emit(JourneyStep(
                "plan",
                "OK",
                f"policy={pl.get('policy_name')} reliability={pl.get('reliability')} items={len(pl_items)} top='{top}'",
            )))

        # 6. Adaptive mastery
        r_mast = await client.get(
            "/api/v1/adaptive/mastery",
            params={"subject_id": subject_id},
            headers=headers,
        )
        if r_mast.status_code != 200:
            steps.append(_emit(JourneyStep("mastery", "FAIL", f"HTTP {r_mast.status_code}: {r_mast.text}")))
        else:
            ms = r_mast.json()
            steps.append(_emit(JourneyStep(
                "mastery",
                "OK",
                f"reliability={ms.get('reliability')} projected_score={ms.get('projected_score')} available_marks={ms.get('available_marks')} xp_today={ms.get('mastery_xp_today')}",
            )))

        # 7. Adaptive concepts
        r_conc = await client.get(
            "/api/v1/adaptive/concepts",
            params={"subject_id": subject_id},
            headers=headers,
        )
        first_concept: Optional[Dict[str, Any]] = None
        if r_conc.status_code != 200:
            steps.append(_emit(JourneyStep("concepts", "FAIL", f"HTTP {r_conc.status_code}: {r_conc.text}")))
        else:
            concs = r_conc.json().get("concepts", [])
            with_ids = [c for c in concs if c.get("concept_id")]
            first_concept = with_ids[0] if with_ids else (concs[0] if concs else None)
            steps.append(_emit(JourneyStep(
                "concepts",
                "OK",
                f"count={len(concs)} sample='{first_concept.get('display_name') if first_concept else 'none'}' module={first_concept.get('module') if first_concept else '-'}",
            )))

        # 8. With --with-llm: concept-targeted practice & hint tutor
        if not with_llm:
            steps.append(_emit(JourneyStep("targeted_practice", "SKIPPED", "--with-llm not passed")))
            steps.append(_emit(JourneyStep("hint_tutor", "SKIPPED", "--with-llm not passed")))
            return steps

        if not first_concept or not first_concept.get("concept_id"):
            steps.append(_emit(JourneyStep("targeted_practice", "DEAD_END", "No concept with concept_id available to target")))
            steps.append(_emit(JourneyStep("hint_tutor", "DEAD_END", "No concept/question available for hints")))
            return steps

        r_prac = await client.post(
            "/api/v1/exam-practice/generate",
            json={
                "subject_id": subject_id,
                "mode": "MODULE_PRACTICE",
                "module": first_concept.get("module") or "Module 1",
                "concept_id": str(first_concept["concept_id"]),
                "question_count": 5,
            },
            headers=headers,
        )
        if r_prac.status_code != 200:
            steps.append(_emit(JourneyStep(
                "targeted_practice",
                "DEAD_END",
                f"HTTP {r_prac.status_code}: {r_prac.text}",
            )))
            # Still test hint tutor directly with a raw question text on this subject/module to see what student sees
            r_hint = await client.post(
                "/api/v1/tutor/hint",
                json={
                    "subject_id": subject_id,
                    "module": first_concept.get("module") or "Module 1",
                    "question_stem": f"Explain {first_concept.get('display_name')} with an example.",
                    "level": 1,
                },
                headers=headers,
            )
            if r_hint.status_code != 200:
                steps.append(_emit(JourneyStep(
                    "hint_tutor",
                    "DEAD_END",
                    f"HTTP {r_hint.status_code}: {r_hint.text}",
                )))
            else:
                hb = r_hint.json()
                cits = hb.get("citations") or []
                status = "DEAD_END" if len(cits) == 0 else "OK"
                steps.append(_emit(JourneyStep(
                    "hint_tutor",
                    status,
                    f"HTTP 200 citations={len(cits)} grounded={hb.get('grounded')} preview={str(hb.get('hint', ''))[:100]!r}",
                )))
        else:
            pr = r_prac.json()
            qs = pr.get("questions", [])
            steps.append(_emit(JourneyStep(
                "targeted_practice",
                "OK",
                f"practice_id={pr.get('id')} targeting={pr.get('concept_targeting')} questions={len(qs)}",
            )))
            if qs:
                r_hint = await client.post(
                    "/api/v1/tutor/hint",
                    json={"question_ref": {"source": "exam_practice", "id": str(qs[0]["id"])}, "level": 1},
                    headers=headers,
                )
                if r_hint.status_code != 200:
                    steps.append(_emit(JourneyStep("hint_tutor", "DEAD_END", f"HTTP {r_hint.status_code}: {r_hint.text}")))
                else:
                    hb = r_hint.json()
                    steps.append(_emit(JourneyStep(
                        "hint_tutor",
                        "OK",
                        f"HTTP 200 citations={len(hb.get('citations') or [])} preview={str(hb.get('hint', ''))[:100]!r}",
                    )))
    return steps


def main() -> int:
    parser = argparse.ArgumentParser(description="Walk a new student through the CST201 adaptive journey.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--subject-code", default="CST201")
    parser.add_argument("--branch", default="CSE")
    parser.add_argument("--semester", default="S3")
    parser.add_argument("--with-llm", action="store_true")
    args = parser.parse_args()

    steps = asyncio.run(
        run_new_student_journey(
            base_url=args.base_url,
            subject_code=args.subject_code,
            branch=args.branch,
            semester=args.semester,
            with_llm=args.with_llm,
        )
    )
    dead_ends = sum(1 for s in steps if s.status == "DEAD_END")
    fails = sum(1 for s in steps if s.status == "FAIL")
    print(f"\nSUMMARY: total={len(steps)} ok={sum(1 for s in steps if s.status == 'OK')} dead_ends={dead_ends} fails={fails}")
    return 1 if fails > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
