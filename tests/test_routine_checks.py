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

    def test_token_cost_unification_and_csv_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "tok_ledger.db")
            csv_path = Path(tmp) / "token_usage_log.csv"
            csv_path.write_text(
                "Timestamp,Email,Session_ID,Model,Input_Tokens,Output_Tokens,Total_Tokens,Cost_Est_USD,Query\n"
                "2026-12-01T12:00:00Z,trial@columbia.edu,s-1,us.anthropic.claude-sonnet-4-5-20250929-v1:0,1000,500,1500,0.0105,Legacy query\n",
                encoding="utf-8",
            )
            imported = query_ledger.import_token_usage_csv(str(csv_path), db_path=db_path)
            self.assertEqual(imported, 1)
            # Idempotent re-import
            imported_again = query_ledger.import_token_usage_csv(str(csv_path), db_path=db_path)
            self.assertEqual(imported_again, 1)

            eid = query_ledger.log_query_entry(
                query="New unified query",
                response="OK",
                initiator="developer/tester",
                source="ERA5",
                model_id="us.anthropic.claude-sonnet-4-5-20250929-v1:0",
                input_tokens=2000,
                output_tokens=1000,
                db_path=db_path,
            )
            rows = query_ledger.query_entries(limit=50, db_path=db_path)
            self.assertEqual(len(rows), 2)
            summary = query_ledger.summarize_ledger(rows, db_path=db_path)
            self.assertEqual(summary["total_tokens"], 4500)
            self.assertGreater(summary["total_cost_usd"], 0.02)
            new_row = next(r for r in rows if r["entry_uuid"] == eid)
            self.assertEqual(new_row["total_tokens"], 3000)

    def test_structured_validation_badges_from_cesm_verification_agent(self):
        try:
            import cesm_verification_agent as cva
        except ImportError as exc:
            self.skipTest(f"cesm_verification_agent dependencies unavailable: {exc}")

        cva.pop_validation_badges()
        gen_out = cva.GeneralInfoValidationTool()._run("overview")
        db_out = cva.DatabaseValidationTool()._run("both")
        self.assertIn("[VALIDATION_BADGE] check=general_info status=pass", gen_out)
        self.assertIn("[VALIDATION_BADGE] check=databases status=", db_out)

        badges = cva.pop_validation_badges()
        self.assertGreaterEqual(len(badges), 2)
        src, val_items, _, _ = query_ledger.infer_source_and_validation(
            "verify cesm databases",
            gen_out,
            tool_events=[{"tool": "verify_research_workflow", "output": db_out}],
        )
        self.assertIn("verify:general_info=pass", val_items)
        self.assertTrue(any(v.startswith("verify:databases=") for v in val_items))

    def test_ray_benchmark_gold_validates_under_shared_spec(self):
        gold_path = REPO_ROOT / "tests" / "benchmark" / "gold.jsonl"
        self.assertTrue(gold_path.exists(), "tests/benchmark/gold.jsonl must exist")
        gold_items = load_shared_items(gold_path)
        self.assertEqual(len(gold_items), 10)
        self.assertEqual([g["item_id"] for g in gold_items][0], "cqa-001")

    def test_benchmark_runner_mock_pipeline_and_combined_report(self):
        import benchmark_runner
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "bench_ledger.db")
            kg_path = str(Path(tmp) / "bench_kg.db")
            sub_path = Path(tmp) / "answers.jsonl"
            score_path = Path(tmp) / "score_answers.json"
            rep_md = str(Path(tmp) / "bench_report.md")
            rep_json = str(Path(tmp) / "bench_report.json")
            sqlite3.connect(kg_path).close()

            out = benchmark_runner.run_benchmark_suite(
                mode="mock",
                judge_spec="none",
                run_tag="mock_bench_test",
                max_items=3,
                ledger_db_path=db_path,
                sub_out_path=sub_path,
                score_out_path=score_path,
                report_md_path=rep_md,
                report_json_path=rep_json,
                write_ledger=True,
            )
            self.assertEqual(out["n_items"], 3)
            self.assertTrue(sub_path.exists())
            self.assertTrue(score_path.exists())

            rep, md = metrics_report.write_report(
                output_md=rep_md,
                output_json=rep_json,
                ledger_db_path=db_path,
                kg_db_path=kg_path,
            )
            self.assertIsNotNone(rep.get("benchmark_baseline"))
            self.assertEqual(rep["benchmark_baseline"]["n_items"], 3)
            self.assertIn("Climate Benchmark Baseline", md)

    def test_unit_benchmark_suite_validates_and_runs_mock(self):
        import benchmark_runner
        from tests.shared_item_format import VALID_WORKFLOW_STAGES

        unit_gold_path = REPO_ROOT / "tests" / "benchmark" / "unit_gold.jsonl"
        unit_tasks_path = REPO_ROOT / "tests" / "benchmark" / "unit_tasks.jsonl"
        self.assertTrue(unit_gold_path.exists(), "tests/benchmark/unit_gold.jsonl must exist")
        self.assertTrue(unit_tasks_path.exists(), "tests/benchmark/unit_tasks.jsonl must exist")

        unit_items = load_shared_items(unit_gold_path, expected_kind="benchmark_gold")
        self.assertGreaterEqual(len(unit_items), 100)
        stages = {it.get("workflow_stage") for it in unit_items}
        self.assertEqual(stages, set(VALID_WORKFLOW_STAGES))

        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "unit_ledger.db")
            kg_path = str(Path(tmp) / "unit_kg.db")
            sub_path = Path(tmp) / "unit_sub.jsonl"
            score_path = Path(tmp) / "unit_score.json"
            rep_md = str(Path(tmp) / "unit_rep.md")
            rep_json = str(Path(tmp) / "unit_rep.json")
            sqlite3.connect(kg_path).close()

            out = benchmark_runner.run_benchmark_suite(
                mode="mock",
                judge_spec="none",
                run_tag="mock_unit_test",
                suite="unit",
                max_items=4,
                ledger_db_path=db_path,
                sub_out_path=sub_path,
                score_out_path=score_path,
                report_md_path=rep_md,
                report_json_path=rep_json,
                write_ledger=True,
            )
            self.assertEqual(out["n_items"], 4)
            self.assertTrue(sub_path.exists())
            self.assertTrue(score_path.exists())

    def test_build_benchmark_workflow_ledger_dag_and_blind_submit(self):
        import build_benchmark_agent as bba
        import benchmark_runner

        sample_ledger = {
            "paper": {
                "doi": "10.1000/test.2025",
                "title": "Synthetic Basin Divisions Study",
                "year": 2025,
                "authors": ["Test Author"],
                "code": "https://example.org/code",
                "data": "https://example.org/data",
            },
            "shared": {
                "raw_data": [
                    {
                        "id": "d1",
                        "product": "nClimGrid gridded temperature dataset",
                        "provider": "NOAA NCEI",
                        "variables": ["temperature"],
                        "resolution": "4 km; monthly",
                        "period": "1950-2022",
                        "region": "Colorado",
                        "access": "https://www.ncei.noaa.gov/thredds/nclimgrid",
                        "evidence": [{"loc": "Sec 2", "quote": "Monthly temperature grid"}],
                    }
                ],
                "methods": [
                    {"id": "m1", "what": "Ward's clustering", "stage": "intrinsic_structure", "purpose": "cluster grid", "used_by": ["t1"]},
                    {"id": "m2", "what": "Theil-Sen slope", "stage": "predictive_inferential_analysis", "purpose": "trend", "used_by": ["t3"]},
                ],
                "tasks": [
                    {
                        "id": "t1",
                        "name": "Compute clusters from nClimGrid",
                        "type": "data_processing",
                        "stage": "intrinsic_structure",
                        "workflows": ["w1", "w2"],
                        "input": ["d1"],
                        "methods": ["m1"],
                        "output": ["pd1"],
                    }
                ],
                "processed_data": [
                    {"id": "pd1", "description": "Derived 11 cluster mask", "produced_by": "t1"}
                ],
            },
            "workflows": [
                {
                    "id": "w1",
                    "research_question": {"text": "Can Ward's clustering define regions from nClimGrid?", "evidence": []},
                    "analysis_plan": {
                        "summary": "Cluster temperature",
                        "data": ["d1"],
                        "methods": ["m1"],
                        "subquestions": [{"id": "q1", "text": "How do Ward's clustering divisions map across Colorado?", "tasks": ["t1", "t2"]}],
                    },
                    "tasks": [
                        {"id": "t2", "name": "Analyze division map", "type": "analysis", "stage": "intrinsic_structure", "input": ["pd1"], "methods": ["m1"], "output": ["c1"]}
                    ],
                    "statements": [
                        {"id": "c1", "text": "Top separation follows mountain divide (+2.4°C).", "values": [{"value": 2.4, "unit": "degC", "type": "numeric"}], "status": "SHOWN", "produced_by": "t2"}
                    ],
                    "answer": {"text": "Clustering yields coherent regions."},
                },
                {
                    "id": "w2",
                    "research_question": {"text": "What trends appear across derived divisions?", "evidence": []},
                    "analysis_plan": {
                        "summary": "Estimate trend",
                        "data": ["d1"],
                        "methods": ["m2"],
                        "subquestions": [{"id": "q2", "text": "What is the Theil-Sen trend in degC?", "tasks": ["t3"]}],
                    },
                    "tasks": [
                        {"id": "t3", "name": "Compute divisional trends", "type": "analysis", "stage": "predictive_inferential_analysis", "input": ["pd1"], "methods": ["m2"], "output": ["c2"]}
                    ],
                    "statements": [
                        {"id": "c2", "text": "Northwestern division warmed fastest (+3.1°C).", "values": [{"value": 3.1, "unit": "degC", "type": "numeric"}], "status": "SHOWN", "produced_by": "t3"}
                    ],
                    "answer": {"text": "Northwest warmed fastest."},
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            ledger_file = tpath / "cqa-999_ledger.json"
            ledger_file.write_text(json.dumps(sample_ledger), encoding="utf-8")
            tasks_out = tpath / "blind_tasks.jsonl"
            gold_out = tpath / "gold_out.jsonl"

            res = bba.build_benchmark_suite(
                gold_path=None,
                ledger_paths=[ledger_file],
                out_gold_path=gold_out,
                out_tasks_path=tasks_out,
                tasks_only=True,
            )
            self.assertEqual(res["n_papers"], 1)
            self.assertEqual(res["n_unit_tasks"], 8)
            self.assertEqual(res["leakage_failures"], [])
            self.assertTrue(tasks_out.exists())
            self.assertFalse(gold_out.exists(), "--tasks-only must not write gold JSONL")
            self.assertIn("w2->t1", res["ledger_diagnostics"][0]["cross_workflow_dependencies"])

            # Verify full A1/A2/A3 mapping & real vs processed data separation directly
            gold_items, task_items, _ = bba.build_unit_benchmark_from_ledger(sample_ledger, source_path=ledger_file)
            for g in gold_items:
                self.assertEqual([d["id"] for d in g["A1"]], ["d1"])
                self.assertNotIn("target dataset", json.dumps({"A1": g["A1"], "A2": g["A2"], "A3": g["A3"]}))
            # Verify dataset-only scrubbing preserves method/author references in task text
            q1_task = [t for t in task_items if t["item_id"].endswith("-q1")][0]
            self.assertIn("Ward's clustering", q1_task["question"])
            # Verify distinct methodology summaries across subquestions
            meth_summaries = [g["A2"]["summary"] for g in gold_items if g["workflow_stage"] == "methodology"]
            self.assertEqual(len(meth_summaries), len(set(meth_summaries)))
            w2_res = [g for g in gold_items if g["item_id"].endswith("-c2")][0]
            self.assertIn("pd1", w2_res["A2"]["decisions"][0]["parameters"]["processed_data_lineage"])
            self.assertEqual(w2_res["A3"]["results"][0]["key"], "c2")

            # Verify blind submit-only + external score import with zero local gold file
            sub_out = tpath / "answers.jsonl"
            db_path = str(tpath / "blind_ledger.db")
            rep_md = str(tpath / "rep.md")
            rep_json = str(tpath / "rep.json")
            sqlite3.connect(tpath / "kg.db").close()

            sub_res = benchmark_runner.run_benchmark_suite(
                mode="mock",
                tasks_file=tasks_out,
                submit_only=True,
                run_tag="blind_test",
                max_items=2,
                sub_out_path=sub_out,
                ledger_db_path=db_path,
                write_ledger=True,
            )
            self.assertTrue(sub_res["submit_only"])
            self.assertEqual(sub_res["n_items"], 2)
            self.assertTrue(sub_out.exists())

            ext_scores = tpath / "score_answers.json"
            ext_scores.write_text(json.dumps({
                "items": [{
                    "item_id": "cqa-999-w1-u01-data",
                    "submitted": True,
                    "A1_data": {"f1": 1.0},
                    "A2_method": {"score": 1.0},
                    "A3_answer": {"results_score": None, "conclusions_score": None, "numbers_score": None},
                    "log_check": {"status": "clean"},
                }]
            }), encoding="utf-8")
            imp = benchmark_runner.import_external_scores(
                ext_scores, run_tag="blind_ext", ledger_db_path=db_path, report_md_path=rep_md, report_json_path=rep_json
            )
            self.assertEqual(imp["n_items"], 1)

    def test_guides_present(self):
        dev_guide = REPO_ROOT / "docs" / "DEVELOPER_GUIDE.md"
        user_guide = REPO_ROOT / "docs" / "USER_GUIDE.md"
        self.assertTrue(dev_guide.exists(), "docs/DEVELOPER_GUIDE.md must exist")
        self.assertTrue(user_guide.exists(), "docs/USER_GUIDE.md must exist")
        self.assertGreater(dev_guide.stat().st_size, 5000)
        self.assertGreater(user_guide.stat().st_size, 3000)


if __name__ == "__main__":
    unittest.main()
