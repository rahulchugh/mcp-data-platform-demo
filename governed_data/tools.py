"""MCP-style tool interface.

Tools are plain functions plus JSON-schema descriptors, the same shape an
MCP server advertises in `tools/list`. Keeping them framework-free means
the governance logic is testable without any SDK, and `server.py` is a
thin stdio JSON-RPC shell over exactly these functions.
"""

import os

from .governance import (
    ALLOWED_DIMENSIONS,
    ALLOWED_METRICS,
    MAX_GROUP_BY,
    AuditLog,
    GovernedDataset,
    GovernanceError,
)

_dataset = None


def get_dataset():
    """Process-wide dataset; audit path overridable via AUDIT_LOG env var."""
    global _dataset
    if _dataset is None:
        _dataset = GovernedDataset(audit_log=AuditLog(os.environ.get("AUDIT_LOG")))
    return _dataset


def reset_dataset(dataset=None):
    """Test/demo hook: swap in a fresh dataset (and fresh audit log)."""
    global _dataset
    _dataset = dataset
    return _dataset


TOOL_DESCRIPTORS = [
    {
        "name": "list_datasets",
        "description": "List datasets available through the governed layer.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "describe_dataset",
        "description": (
            "Describe a dataset: allowed metrics, allowed dimensions, and "
            "governance rules. Row-level data is never exposed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_metric_query",
        "description": (
            "Run an aggregate metric query. Metrics and dimensions are "
            "allowlisted; groups smaller than the minimum cell size are "
            "suppressed; every call is audit-logged."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "actor": {"type": "string", "description": "Who is asking, for the audit log."},
                "metric": {"type": "string", "enum": sorted(ALLOWED_METRICS)},
                "group_by": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(ALLOWED_DIMENSIONS)},
                    "maxItems": MAX_GROUP_BY,
                },
                "filters": {
                    "type": "object",
                    "description": "Equality filters on allowed dimensions only.",
                    "additionalProperties": {"type": "string"},
                },
            },
            "required": ["metric"],
            "additionalProperties": False,
        },
    },
]


def list_datasets():
    dataset = get_dataset()
    return {
        "datasets": [
            {
                "name": "loan_applications_synthetic",
                "row_count": dataset.row_count,
                "row_level_access": "denied",
            }
        ]
    }


def describe_dataset(name):
    if name != "loan_applications_synthetic":
        raise GovernanceError(f"unknown dataset: {name!r}")
    return get_dataset().describe()


def run_metric_query(metric, group_by=None, filters=None, actor="mcp-client"):
    return get_dataset().run_metric_query(actor, metric, group_by, filters)


_TOOLS = {
    "list_datasets": lambda args: list_datasets(),
    "describe_dataset": lambda args: describe_dataset(args["name"]),
    "run_metric_query": lambda args: run_metric_query(
        metric=args["metric"],
        group_by=args.get("group_by"),
        filters=args.get("filters"),
        actor=args.get("actor", "mcp-client"),
    ),
}


def call_tool(name, arguments=None):
    if name not in _TOOLS:
        raise GovernanceError(f"unknown tool: {name!r}. Available: {sorted(_TOOLS)}")
    return _TOOLS[name](arguments or {})
