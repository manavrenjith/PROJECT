"""Compute spot-check approval metrics and 95% Wilson CI from reviewed spot-check CSV (B3).

Usage:
    cd backend
    python -m scripts.bank_spot_check_report --input spot_check_reviewed.csv
"""

import argparse
import csv
from pathlib import Path
import sys
from typing import List

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.learner.triage import SpotCheckReport, compute_spot_check_metrics  # noqa: E402


def compute_spot_check_report_from_csv(csv_path: Path) -> SpotCheckReport:
    """Read `decision` rows from CSV and compute SpotCheckReport with Wilson 95% CI."""
    src = Path(csv_path)
    if not src.exists():
        raise FileNotFoundError(f"Spot-check CSV not found: {src}")
    decisions: List[str] = []
    with src.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            decisions.append(row.get("decision") or "")
    return compute_spot_check_metrics(decisions)


def format_spot_check_report(rep: SpotCheckReport) -> str:
    return (
        f"Spot-check summary (n={rep.n_reviewed}, skipped_blank={rep.skipped_blank}):\n"
        f"  approvals={rep.approvals}, edits={rep.edits}, rejects={rep.rejects}\n"
        f"  approval_rate={rep.approval_rate:.4f}, "
        f"wilson_95_lower_bound={rep.wilson_low:.4f} "
        f"(Wilson 95% CI=[{rep.wilson_low:.4f}, {rep.wilson_high:.4f}])"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Report approval rate and 95% Wilson CI for triage spot check.")
    parser.add_argument("--input", required=True, help="Reviewed spot-check CSV exported by bank_export_drafts.")
    args = parser.parse_args()

    rep = compute_spot_check_report_from_csv(Path(args.input))
    print(format_spot_check_report(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
