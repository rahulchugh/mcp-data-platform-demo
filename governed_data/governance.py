"""Governed query layer.

The design point of this project: an AI agent (or any caller) never gets
free-form SQL and never sees a row. Callers pick from an allowlist of
metrics and dimensions, groups smaller than a threshold are suppressed so
aggregates cannot be used to isolate individuals, and every attempt --
allowed or rejected -- lands in an audit log.
"""

import json
import os
import threading
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from .dataset import CHANNELS, CREDIT_BANDS, MONTHS, REGIONS, generate_records

MIN_CELL_SIZE = 25
MAX_GROUP_BY = 3

# The allowlists are the contract. Anything not named here does not exist
# as far as a caller is concerned.
ALLOWED_METRICS = {
    "application_count": "Number of applications in the group.",
    "approval_rate": "Share of applications approved, 0.0 to 1.0.",
    "total_amount": "Sum of requested amount in the group (synthetic dollars).",
    "average_amount": "Mean requested amount in the group (synthetic dollars).",
}

ALLOWED_DIMENSIONS = {
    "channel": CHANNELS,
    "credit_band": CREDIT_BANDS,
    "region": REGIONS,
    "month": MONTHS,
}


class GovernanceError(ValueError):
    """Raised when a query asks for something the allowlist does not permit."""


class AuditLog:
    """Append-only JSON-lines audit log. One entry per query attempt."""

    def __init__(self, path=None):
        self.path = path
        self.entries = []
        self._lock = threading.Lock()

    def record(self, actor, tool, params, status, result_count=0,
               suppressed_groups=0, reason=None):
        entry = {
            "audit_id": uuid.uuid4().hex[:12],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "tool": tool,
            "params": params,
            "status": status,
            "result_count": result_count,
            "suppressed_groups": suppressed_groups,
        }
        if reason:
            entry["reason"] = reason
        with self._lock:
            self.entries.append(entry)
            if self.path:
                directory = os.path.dirname(os.path.abspath(self.path))
                os.makedirs(directory, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry) + "\n")
        return entry


class GovernedDataset:
    """Aggregate-only access to a record set, behind the allowlists."""

    def __init__(self, records=None, audit_log=None, min_cell_size=MIN_CELL_SIZE):
        self._records = records if records is not None else generate_records()
        self.audit = audit_log if audit_log is not None else AuditLog()
        self.min_cell_size = min_cell_size

    @property
    def row_count(self):
        return len(self._records)

    def describe(self):
        return {
            "name": "loan_applications_synthetic",
            "description": (
                "Synthetic loan-application-like records generated in code. "
                "No real customer or company data."
            ),
            "row_count": self.row_count,
            "row_level_access": "denied",
            "allowed_metrics": ALLOWED_METRICS,
            "allowed_dimensions": {
                name: list(values) for name, values in ALLOWED_DIMENSIONS.items()
            },
            "min_cell_size": self.min_cell_size,
            "max_group_by": MAX_GROUP_BY,
        }

    def run_metric_query(self, actor, metric, group_by=None, filters=None):
        group_by = list(group_by or [])
        filters = dict(filters or {})
        params = {"metric": metric, "group_by": group_by, "filters": filters}
        try:
            self._validate(metric, group_by, filters)
        except GovernanceError as error:
            self.audit.record(actor, "run_metric_query", params,
                              status="rejected", reason=str(error))
            raise

        groups = defaultdict(list)
        for record in self._records:
            if all(record[key] == value for key, value in filters.items()):
                key = tuple(record[dim] for dim in group_by)
                groups[key].append(record)

        rows = []
        suppressed = 0
        for key in sorted(groups):
            members = groups[key]
            if len(members) < self.min_cell_size:
                # Small cell: suppress the value entirely. Reporting it
                # would let a caller narrow down to a handful of records.
                suppressed += 1
                continue
            rows.append(
                {
                    "group": dict(zip(group_by, key)),
                    "value": self._compute(metric, members),
                    "n": len(members),
                }
            )

        entry = self.audit.record(
            actor, "run_metric_query", params, status="ok",
            result_count=len(rows), suppressed_groups=suppressed,
        )
        return {
            "metric": metric,
            "group_by": group_by,
            "filters": filters,
            "rows": rows,
            "suppressed_groups": suppressed,
            "min_cell_size": self.min_cell_size,
            "audit_id": entry["audit_id"],
        }

    @staticmethod
    def _compute(metric, members):
        if metric == "application_count":
            return len(members)
        if metric == "approval_rate":
            approved = sum(1 for m in members if m["outcome"] == "approved")
            return round(approved / len(members), 4)
        if metric == "total_amount":
            return sum(m["amount"] for m in members)
        if metric == "average_amount":
            return round(sum(m["amount"] for m in members) / len(members), 2)
        raise GovernanceError(f"metric not allowed: {metric!r}")

    @staticmethod
    def _validate(metric, group_by, filters):
        if metric not in ALLOWED_METRICS:
            raise GovernanceError(
                f"metric not allowed: {metric!r}. "
                f"Allowed: {sorted(ALLOWED_METRICS)}"
            )
        if len(group_by) > MAX_GROUP_BY:
            raise GovernanceError(
                f"at most {MAX_GROUP_BY} group_by dimensions allowed"
            )
        if len(set(group_by)) != len(group_by):
            raise GovernanceError("group_by dimensions must not repeat")
        for dim in group_by:
            if dim not in ALLOWED_DIMENSIONS:
                raise GovernanceError(
                    f"dimension not allowed: {dim!r}. "
                    f"Allowed: {sorted(ALLOWED_DIMENSIONS)}"
                )
        for dim, value in filters.items():
            if dim not in ALLOWED_DIMENSIONS:
                raise GovernanceError(
                    f"filter not allowed: {dim!r}. "
                    f"Allowed: {sorted(ALLOWED_DIMENSIONS)}"
                )
            if value not in ALLOWED_DIMENSIONS[dim]:
                raise GovernanceError(
                    f"value not allowed for {dim}: {value!r}. "
                    f"Allowed: {list(ALLOWED_DIMENSIONS[dim])}"
                )
