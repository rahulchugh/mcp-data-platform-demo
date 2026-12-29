"""Minimal MCP-style stdio server: newline-delimited JSON-RPC 2.0.

Supports `initialize`, `ping`, `tools/list`, and `tools/call` -- enough
for an MCP client to discover and invoke the governed tools, with no
external SDK. Run it with:

    python3 -m governed_data.server

Then send one JSON object per line, for example:

    {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "run_metric_query",
                "arguments": {"metric": "approval_rate",
                              "group_by": ["credit_band"]}}}

Set AUDIT_LOG=/path/to/audit.log to persist the audit trail to disk.
"""

import json
import sys

from .governance import GovernanceError
from .tools import TOOL_DESCRIPTORS, call_tool

PROTOCOL_VERSION = "2024-11-05"


def handle_request(request):
    """Handle one JSON-RPC request dict; return a response dict or None."""
    method = request.get("method")
    request_id = request.get("id")
    params = request.get("params") or {}

    if request_id is None:
        return None  # notification, e.g. notifications/initialized

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mcp-data-platform-demo", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOL_DESCRIPTORS}
        elif method == "tools/call":
            output = call_tool(params.get("name"), params.get("arguments"))
            result = {
                "content": [{"type": "text", "text": json.dumps(output, indent=2)}],
                "structuredContent": output,
                "isError": False,
            }
        else:
            return _error(request_id, -32601, f"method not found: {method}")
    except GovernanceError as error:
        # Governance rejections are tool errors, not protocol errors: the
        # caller should see why the allowlist said no.
        result = {
            "content": [{"type": "text", "text": str(error)}],
            "isError": True,
        }
    except (KeyError, TypeError) as error:
        return _error(request_id, -32602, f"invalid params: {error}")

    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def main(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "parse error")
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
            continue
        response = handle_request(request)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()


if __name__ == "__main__":
    main()
