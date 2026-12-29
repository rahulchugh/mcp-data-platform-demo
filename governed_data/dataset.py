"""Deterministic synthetic dataset.

Every record here is generated in code from a fixed seed. There is no real
customer, company, or production data in this project, and the schema is a
generic fintech-flavoured shape chosen only to make the governance patterns
concrete.
"""

import random

DATASET_NAME = "loan_applications_synthetic"

CHANNELS = ("web", "mobile", "partner", "branch")
CREDIT_BANDS = ("prime", "near_prime", "subprime")
REGIONS = ("west", "central", "east", "south")
MONTHS = ("2025-01", "2025-02", "2025-03", "2025-04", "2025-05", "2025-06")

# Approval probability by credit band, purely to make aggregates interesting.
_APPROVAL_RATE = {"prime": 0.82, "near_prime": 0.58, "subprime": 0.31}
# Mean requested amount by credit band (synthetic dollars).
_MEAN_AMOUNT = {"prime": 18_000, "near_prime": 12_000, "subprime": 7_000}


def generate_records(count=1200, seed=42):
    """Return `count` synthetic application records, deterministically."""
    rng = random.Random(seed)
    records = []
    for i in range(count):
        credit_band = rng.choice(CREDIT_BANDS)
        amount = max(500, int(rng.gauss(_MEAN_AMOUNT[credit_band], 3_500)))
        approved = rng.random() < _APPROVAL_RATE[credit_band]
        records.append(
            {
                "application_id": f"synthetic-{i:04d}",
                "month": rng.choice(MONTHS),
                "channel": rng.choice(CHANNELS),
                "credit_band": credit_band,
                "region": rng.choice(REGIONS),
                "amount": amount,
                "outcome": "approved" if approved else "declined",
            }
        )
    return records
