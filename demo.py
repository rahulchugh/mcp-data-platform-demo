"""CLI demo: three questions end to end, plus the audit trail.

    python3 -m demo
"""

import json
import os

from governed_data.governance import AuditLog, GovernedDataset
from governed_data.tools import reset_dataset, run_metric_query

QUESTIONS = [
    (
        "How many applications came through each channel?",
        {"metric": "application_count", "group_by": ["channel"]},
    ),
    (
        "What is the approval rate by credit band?",
        {"metric": "approval_rate", "group_by": ["credit_band"]},
    ),
    (
        "Average amount by channel, credit band, and region? "
        "(fine-grained on purpose: watch small-cell suppression)",
        {
            "metric": "average_amount",
            "group_by": ["channel", "credit_band", "region"],
        },
    ),
]


def main():
    audit_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit.log")
    if os.path.exists(audit_path):
        os.remove(audit_path)
    dataset = reset_dataset(GovernedDataset(audit_log=AuditLog(audit_path)))

    print("Governed data access demo (synthetic data only)")
    print(f"Dataset: loan_applications_synthetic, {dataset.row_count} rows, "
          f"row-level access denied, min cell size {dataset.min_cell_size}")
    print()

    for question, args in QUESTIONS:
        print(f"Q: {question}")
        result = run_metric_query(actor="demo-cli", **args)
        for row in result["rows"]:
            group = ", ".join(f"{k}={v}" for k, v in row["group"].items())
            print(f"  {group:<55} {result['metric']}={row['value']}  (n={row['n']})")
        if result["suppressed_groups"]:
            print(f"  [{result['suppressed_groups']} group(s) suppressed: "
                  f"fewer than {result['min_cell_size']} records]")
        print()

    print(f"Audit log ({audit_path}):")
    with open(audit_path, encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            print(
                f"  {entry['timestamp']} actor={entry['actor']} "
                f"tool={entry['tool']} status={entry['status']} "
                f"results={entry['result_count']} "
                f"suppressed={entry['suppressed_groups']} "
                f"params={json.dumps(entry['params'])}"
            )


if __name__ == "__main__":
    main()
