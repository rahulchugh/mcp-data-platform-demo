# Governed Data Access for AI Agents (MCP-style demo)

A small, finished reference implementation of one idea: **an AI agent should
never get free-form SQL over enterprise data.** It should get a short
allowlist of metrics and dimensions, aggregate-only answers, small-cell
suppression, and an audit trail for every question it asks.

Everything here runs on synthetic data generated in code. No real customer,
company, or production data is involved, and this is a demo of the pattern,
not a production system.

## The problem

Teams want executives and agents to ask natural-language questions of
operational data: approval rates by channel, volume by region, trend by
month. The naive implementation hands an LLM a database connection and lets
it write SQL. That fails three ways:

1. **Privacy** — a clever `WHERE` clause isolates individuals.
2. **Correctness** — the model invents metric definitions that drift from
   the ones finance reports.
3. **Accountability** — nobody can reconstruct who asked what, when.

The fix is to move governance into the tool layer, so the agent can only
express questions the data platform has already approved.

## Architecture

```
  MCP client / agent / CLI
            |
            |  tools/list, tools/call  (stdio JSON-RPC 2.0)
            v
  +-----------------------+     +------------------------------+
  | governed_data/server  |---->| governed_data/tools          |
  | initialize, ping,     |     | list_datasets                |
  | tools/list, tools/call|     | describe_dataset             |
  +-----------------------+     | run_metric_query             |
                                +---------------+--------------+
                                                |
                                                v
                                +------------------------------+
                                | governed_data/governance     |
                                | - metric/dimension allowlist |
                                | - row-level access: denied   |
                                | - small-cell suppression     |
                                | - audit log (JSON lines)     |
                                +---------------+--------------+
                                                |
                                                v
                                +------------------------------+
                                | governed_data/dataset        |
                                | 1,200 synthetic records,     |
                                | deterministic seed           |
                                +------------------------------+
```

## Governance rules enforced in code

- **Allowlisted metrics only** — `application_count`, `approval_rate`,
  `total_amount`, `average_amount`. Metric definitions live in one place,
  so every caller gets the same number.
- **Allowlisted dimensions only** — `channel`, `credit_band`, `region`,
  `month`, at most three per query. Row identifiers are not dimensions,
  so grouping down to a person is not expressible.
- **Filters are allowlisted too**, including their values.
- **Small-cell suppression** — groups with fewer than 25 records are
  withheld entirely (the count of suppressed groups is reported, their
  values are not), so aggregates cannot be differenced down to a handful
  of records.
- **Every attempt is audit-logged** — allowed or rejected, with actor,
  timestamp, parameters, result count, and suppression count, as JSON
  lines ready to ship to a log platform.

## Run it (under 5 minutes, no installs)

Python 3 standard library only. From this directory:

```bash
python3 -m demo
```

That answers three questions end to end — applications by channel, approval
rate by credit band, and a deliberately fine-grained average-amount query
where 22 of 48 groups are suppressed as small cells — then prints the audit
log those queries produced.

Run the tests:

```bash
python3 -m unittest discover -s tests -v
```

14 tests cover the allowlist rejections, small-cell suppression (including
that suppressed values do not leak), audit logging for both allowed and
rejected queries, and the JSON-RPC tool interface.

Run it as an MCP-style stdio server:

```bash
AUDIT_LOG=/tmp/audit.log python3 -m governed_data.server
```

Then send newline-delimited JSON-RPC, for example:

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "run_metric_query", "arguments": {"metric": "approval_rate", "group_by": ["credit_band"]}}}
```

Governance rejections come back as tool errors with the reason, so an agent
can correct itself instead of failing opaquely.

## Design decisions and tradeoffs

- **Allowlists over free-form SQL.** Less flexible, deliberately. A new
  metric is a code review, not a prompt. That is the point: definitions
  stay governed, and the blast radius of a confused or manipulated agent
  is bounded by what the platform team approved.
- **Suppression over noise.** Differential-privacy noise is the stronger
  tool at scale, but it makes numbers hard to reconcile with finance
  reporting. Suppression with a clear threshold is auditable and
  explainable; the threshold is one constant (`MIN_CELL_SIZE`).
- **Framework-free tools.** Tools are plain functions plus JSON-schema
  descriptors, the same shape MCP advertises. The governance logic is
  unit-testable without an SDK, and the stdio server is a thin shell.
- **In-memory synthetic data.** Keeps the demo honest and runnable
  anywhere. The governed layer does not care where records come from;
  swapping in a warehouse query behind the same allowlist is the
  production move.

## What a production version would add

- Authenticated identity per caller (the `actor` field is currently
  self-declared), with per-role metric/dimension entitlements.
- A semantic layer over the warehouse instead of in-memory records, with
  metric definitions versioned and owned.
- Query cost limits, rate limits, and result-size caps.
- Audit log shipped to the central logging platform with retention and
  alerting on rejection spikes.
- Freshness and lineage metadata in `describe_dataset`, so agents can
  caveat answers correctly.

## Layout

```
demo.py                     CLI demo, three questions + audit trail
governed_data/dataset.py    deterministic synthetic data
governed_data/governance.py allowlists, suppression, audit log
governed_data/tools.py      MCP-style tool descriptors and functions
governed_data/server.py     stdio JSON-RPC server (initialize/tools/*)
tests/                      unittest suite (14 tests)
```

## License

MIT. See [LICENSE](LICENSE).
