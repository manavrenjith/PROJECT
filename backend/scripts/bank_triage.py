"""Run structural, quality, near-duplicate, and answerability auto-triage on DRAFT bank items (B2).

Usage:
    cd backend
    python -m scripts.bank_triage --subject CST401 [--max-items 50] [--max-llm-calls 30] [--dry-run]
"""

import argparse
import asyncio
import json
from pathlib import Path
import sys
from typing import Any, Dict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.db.session import async_session_factory  # noqa: E402
from app.services.bank_triage import triage_draft_items  # noqa: E402


async def _async_main(args: argparse.Namespace) -> Dict[str, Any]:
    async with async_session_factory() as session:
        return await triage_draft_items(
            session,
            subject=args.subject,
            sidecar_path=Path(args.sidecar_path) if args.sidecar_path else None,
            max_items=args.max_items,
            max_llm_calls=args.max_llm_calls,
            dry_run=args.dry_run,
            seed=args.seed,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-triage DRAFT question bank items into sidecar JSONL.")
    parser.add_argument("--subject", required=True, help="Subject code or UUID.")
    parser.add_argument("--sidecar-path", default=None, help="Optional custom JSONL sidecar output path.")
    parser.add_argument("--max-items", type=int, default=None, help="Maximum DRAFT items to triage.")
    parser.add_argument("--max-llm-calls", type=int, default=None, help="Hard cap on answerability LLM calls.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write sidecar file.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    args = parser.parse_args()

    res = asyncio.run(_async_main(args))
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
