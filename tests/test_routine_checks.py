import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
V3_AGENTS_DIR = REPO_ROOT / "Agents" / "v3" / "Agents"
if str(V3_AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(V3_AGENTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import metrics_report  # noqa: E402
import query_ledger  # noqa: E402
from tests.shared_item_format import load_shared_items, validate_shared_item  # noqa: E402


class TestRoutineChecks(unittest.TestCase):
    """Routine checks for shared items, query ledger filtering/tickets, metrics, and docs."""

    def test_shared_item_format_and_validation(self):
        items = load_shared_items(REPO_ROOT / "tests" / "items" / "core_eval_items.json")
        self.assertGreaterEqual(len(items), 8)
        ok, errs = validate_shared_item({"item_id": "bad"})
        self.assertFalse(ok)
        self.assertGreater(len(errs), 0)

    def test_ledger_filtering_and_tickets(self):
        sample_path = V3_AGENTS_DIR / "sample_query_ledger.jsonl"
        self.assertTrue(sample_path.exists(), "sample_query_ledger.jsonl must exist")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "test_ledger.db")
            imported = query_ledger.import_ledger_jsonl(str(sample_path), db_path=db_path)
            self.assertGreaterEqual(imported, 10)

            dev_rows = query_ledger.query_entries(initiator="developer/tester", db_path=db_path)
            sys_rows = query_ledger.query_entries(initiator="system test", db_path=db_path)
            usr_rows = query_ledger.query_entries(initiator="real user", db_path=db_path)
            self.assertGreater(len(dev_rows), 0)
            self.assertGreater(len(sys_rows), 0)
            self.assertGreater(len(usr_rows), 0)

            fema_rows = query_ledger.query_entries(source="FEMA", db_path=db_path)
            self.assertGreater(len(fema_rows), 0)
            self.assertTrue(all(r["source"] == "FEMA" for r in fema_rows))

            # Log new ticket & transition open -> closed
            eid = query_ledger.log_query_entry(
                query="Test query requiring ticket resolution",
                response="Initial response with warning",
                initiator="developer/tester",
                source="ERA5",
                validation_items_shown=["schema_or_netcdf_validated"],
                evaluation="partial",
                user_feedback="thumbs_down",
                ticket_status="open",
                ticket_comment="Check domain bounds",
                response_time_sec=1.25,
                success=True,
                db_path=db_path,
            )
            open_rows = query_ledger.query_entries(ticket_status="open", db_path=db_path)
            self.assertTrue(any(r["entry_uuid"] == eid for r in open_rows))

            updated = query_ledger.update_feedback(
                eid,
                ticket_status="closed",
                evaluation="pass",
                evaluation_notes="Verified fix",
                db_path=db_path,
            )
            self.assertTrue(updated)
            closed_rows = query_ledger.query_entries(ticket_status="closed", db_path=db_path)
            self.assertTrue(any(r["entry_uuid"] == eid and r["evaluation"] == "pass" for r in closed_rows))

    def test_metrics_report_and_model_comparison(self):
        sample_path = V3_AGENTS_DIR / "sample_query_ledger.jsonl"
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "report_ledger.db")
            kg_path = str(Path(tmp) / "empty_kg.db")
            out_md = str(Path(tmp) / "report.md")
            out_json = str(Path(tmp) / "report.json")

            sqlite3.connect(kg_path).close()
            query_ledger.import_ledger_jsonl(str(sample_path), db_path=db_path)

            report, md = metrics_report.write_report(
                output_md=out_md,
                output_json=out_json,
                ledger_db_path=db_path,
                kg_db_path=kg_path,
                compare_by="run_tag",
                compare_a="claude_sonnet_4",
                compare_b="claude_sonnet_4_5",
            )
            self.assertTrue(Path(out_md).exists())
            self.assertTrue(Path(out_json).exists())
            self.assertIn("Before / After Comparison", md)
            comp = report["before_after_comparison"]
            self.assertIsNotNone(comp)
            self.assertEqual(comp["before_label"], "claude_sonnet_4")
            self.assertEqual(comp["after_label"], "claude_sonnet_4_5")
            self.assertEqual(comp["initiator_scope"], "real user + developer/tester")
            # Sample JSONL has 5 interactive rows in claude_sonnet_4_5 (system test excluded by default)
            self.assertEqual(comp["after"]["total_queries"], 5)
            self.assertGreater(comp["after"]["success_rate"], comp["before"]["success_rate"])

    def test_ast_import_expansion_in_eval_agent(self):
        import evaluation_agent
        expanded = evaluation_agent._expand_changed_paths_via_imports(
            ["Agents/v3/Agents/query_ledger.py"]
        )
        self.assertIn("Agents/v3/Agents/metrics_report.py", expanded)
        self.assertIn("Agents/v3/Agents/evaluation_agent.py", expanded)

    def test_guides_present(self):
        dev_guide = REPO_ROOT / "docs" / "DEVELOPER_GUIDE.md"
        user_guide = REPO_ROOT / "docs" / "USER_GUIDE.md"
        self.assertTrue(dev_guide.exists(), "docs/DEVELOPER_GUIDE.md must exist")
        self.assertTrue(user_guide.exists(), "docs/USER_GUIDE.md must exist")
        self.assertGreater(dev_guide.stat().st_size, 5000)
        self.assertGreater(user_guide.stat().st_size, 3000)


if __name__ == "__main__":
    unittest.main()
