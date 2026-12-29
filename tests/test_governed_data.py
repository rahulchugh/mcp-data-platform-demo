import json
import os
import tempfile
import unittest

from governed_data.governance import AuditLog, GovernedDataset, GovernanceError
from governed_data.server import handle_request
from governed_data.tools import TOOL_DESCRIPTORS, call_tool, reset_dataset


def make_records():
    """Small hand-built set with known aggregates.

    30 web/prime (24 approved), 30 mobile/subprime (9 approved),
    3 branch/prime (below the min cell size used in these tests).
    """
    records = []
    for i in range(30):
        records.append({
            "application_id": f"t-{len(records)}", "month": "2025-01",
            "channel": "web", "credit_band": "prime", "region": "west",
            "amount": 10_000, "outcome": "approved" if i < 24 else "declined",
        })
    for i in range(30):
        records.append({
            "application_id": f"t-{len(records)}", "month": "2025-01",
            "channel": "mobile", "credit_band": "subprime", "region": "east",
            "amount": 5_000, "outcome": "approved" if i < 9 else "declined",
        })
    for i in range(3):
        records.append({
            "application_id": f"t-{len(records)}", "month": "2025-01",
            "channel": "branch", "credit_band": "prime", "region": "west",
            "amount": 20_000, "outcome": "approved",
        })
    return records


class GovernedQueryTests(unittest.TestCase):
    def setUp(self):
        self.audit = AuditLog()
        self.dataset = GovernedDataset(
            records=make_records(), audit_log=self.audit, min_cell_size=10
        )

    def test_happy_path_aggregation(self):
        result = self.dataset.run_metric_query(
            "tester", "approval_rate", group_by=["credit_band"]
        )
        by_band = {row["group"]["credit_band"]: row for row in result["rows"]}
        self.assertEqual(by_band["prime"]["n"], 33)
        self.assertEqual(by_band["prime"]["value"], round(27 / 33, 4))
        self.assertEqual(by_band["subprime"]["value"], 0.3)
        self.assertEqual(result["suppressed_groups"], 0)

    def test_filters_narrow_the_population(self):
        result = self.dataset.run_metric_query(
            "tester", "application_count",
            group_by=["channel"], filters={"credit_band": "prime"},
        )
        rows = {row["group"]["channel"]: row["value"] for row in result["rows"]}
        self.assertEqual(rows, {"web": 30})  # branch group suppressed, see below

    def test_small_cell_suppression(self):
        result = self.dataset.run_metric_query(
            "tester", "average_amount", group_by=["channel"]
        )
        channels = {row["group"]["channel"] for row in result["rows"]}
        self.assertEqual(channels, {"web", "mobile"})
        self.assertEqual(result["suppressed_groups"], 1)
        # The suppressed group's value must not leak anywhere in the result.
        self.assertNotIn("20000", json.dumps(result))

    def test_metric_allowlist_rejection(self):
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query("tester", "median_income")

    def test_dimension_allowlist_rejection(self):
        # application_id is a row identifier: grouping by it is row access.
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query(
                "tester", "application_count", group_by=["application_id"]
            )

    def test_filter_allowlist_rejection(self):
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query(
                "tester", "application_count", filters={"outcome": "approved"}
            )
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query(
                "tester", "application_count", filters={"channel": "carrier_pigeon"}
            )

    def test_too_many_dimensions_rejected(self):
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query(
                "tester", "application_count",
                group_by=["channel", "credit_band", "region", "month"],
            )

    def test_audit_log_records_ok_and_rejected(self):
        self.dataset.run_metric_query("alice", "application_count", group_by=["channel"])
        with self.assertRaises(GovernanceError):
            self.dataset.run_metric_query("mallory", "raw_rows_please")
        self.assertEqual(len(self.audit.entries), 2)
        ok, rejected = self.audit.entries
        self.assertEqual((ok["actor"], ok["status"]), ("alice", "ok"))
        self.assertGreater(ok["result_count"], 0)
        self.assertEqual((rejected["actor"], rejected["status"]), ("mallory", "rejected"))
        self.assertIn("reason", rejected)
        for entry in self.audit.entries:
            self.assertIn("timestamp", entry)
            self.assertIn("audit_id", entry)

    def test_audit_log_persists_json_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "audit.log")
            dataset = GovernedDataset(
                records=make_records(), audit_log=AuditLog(path), min_cell_size=10
            )
            dataset.run_metric_query("tester", "application_count", group_by=["region"])
            with open(path, encoding="utf-8") as handle:
                lines = [json.loads(line) for line in handle]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["tool"], "run_metric_query")


class ToolInterfaceTests(unittest.TestCase):
    def setUp(self):
        reset_dataset(GovernedDataset(
            records=make_records(), audit_log=AuditLog(), min_cell_size=10
        ))

    def tearDown(self):
        reset_dataset(None)

    def test_descriptors_cover_three_tools(self):
        names = [tool["name"] for tool in TOOL_DESCRIPTORS]
        self.assertEqual(names, ["list_datasets", "describe_dataset", "run_metric_query"])
        for tool in TOOL_DESCRIPTORS:
            self.assertIn("inputSchema", tool)

    def test_call_tool_round_trip(self):
        listing = call_tool("list_datasets")
        self.assertEqual(listing["datasets"][0]["row_level_access"], "denied")
        description = call_tool(
            "describe_dataset", {"name": "loan_applications_synthetic"}
        )
        self.assertIn("approval_rate", description["allowed_metrics"])
        result = call_tool("run_metric_query", {
            "metric": "application_count", "group_by": ["region"], "actor": "tester",
        })
        self.assertTrue(result["rows"])

    def test_unknown_tool_and_dataset_rejected(self):
        with self.assertRaises(GovernanceError):
            call_tool("drop_table")
        with self.assertRaises(GovernanceError):
            call_tool("describe_dataset", {"name": "production_customers"})

    def test_jsonrpc_tools_list_and_call(self):
        response = handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        self.assertEqual(len(response["result"]["tools"]), 3)

        response = handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "run_metric_query",
                       "arguments": {"metric": "approval_rate",
                                     "group_by": ["channel"]}},
        })
        self.assertFalse(response["result"]["isError"])
        self.assertIn("rows", response["result"]["structuredContent"])

    def test_jsonrpc_governance_rejection_is_tool_error(self):
        response = handle_request({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "run_metric_query",
                       "arguments": {"metric": "select_star"}},
        })
        self.assertTrue(response["result"]["isError"])
        self.assertIn("not allowed", response["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
