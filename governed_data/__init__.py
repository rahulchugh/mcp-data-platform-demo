"""Governed, aggregate-only data access with an MCP-style tool interface."""

from .governance import AuditLog, GovernedDataset, GovernanceError
from .tools import TOOL_DESCRIPTORS, call_tool

__all__ = [
    "AuditLog",
    "GovernedDataset",
    "GovernanceError",
    "TOOL_DESCRIPTORS",
    "call_tool",
]
