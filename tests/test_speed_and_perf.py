import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
V3_AGENTS_DIR = REPO_ROOT / "Agents" / "v3" / "Agents"
if str(V3_AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(V3_AGENTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import evaluation_agent  # noqa: E402
import metrics_report  # noqa: E402
import query_ledger  # noqa: E402


class TestSpeedAndPerf(unittest.TestCase):
    """Latency / speed tests for query ledger operations, report generation, and eval selection."""

    def test_ledger_and_report_speed_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "perf_ledger.db")
            kg_path = str(Path(tmp) / "perf_kg.db")
            out_md = str(Path(tmp) / "perf_report.md")
            out_json = str(Path(tmp) / "perf_report.json")
            sqlite3.connect(kg_path).close()

            t0 = time.perf_counter()
            for i in range(50):
                query_ledger.log_query_entry(
                    query=f"Perf query {i}",
                    response=f"Response {i}",
                    initiator="system test" if i % 2 == 0 else "real user",
                    source="FEMA" if i % 3 == 0 else "ERA5",
                    run_tag="perf_a" if i < 25 else "perf_b",
                    response_time_sec=0.5 + (i % 5) * 0.1,
                    success=True,
                    db_path=db_path,
                )

            filtered = query_ledger.query_entries(initiator="system test", source="FEMA", db_path=db_path)
            self.assertGreater(len(filtered), 0)

            report, _ = metrics_report.write_report(
                output_md=out_md,
                output_json=out_json,
                ledger_db_path=db_path,
                kg_db_path=kg_path,
            )
            elapsed = time.perf_counter() - t0
            self.assertEqual(report["ledger_metrics"]["total_queries"], 50)
            self.assertLess(elapsed, 2.0, f"50-row ledger + report exceeded 2.0s budget ({elapsed:.3f}s)")

    def test_context_selection_speed_budget(self):
        t0 = time.perf_counter()
        changed = [
            "Agents/v3/Agents/nasa_cmr_data_acquisition_agent_V1.py",
            "Agents/v3/Agents/load_new_datasets_to_sqlite.py",
        ]
        selected = evaluation_agent.select_tests_for_commit(changed_files=changed)
        elapsed = time.perf_counter() - t0
        self.assertGreater(len(selected["unittest_targets"]), 0)
        self.assertLess(elapsed, 0.5, f"Context selection took {elapsed:.3f}s (>0.5s)")


if __name__ == "__main__":
    unittest.main()
