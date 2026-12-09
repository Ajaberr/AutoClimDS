#!/usr/bin/env python3
"""
Context-Aware Evaluation Agent for AutoClimDS
=============================================

Inspects a Git commit (or changed file list), selects relevant unit tests from
the shared-item library (`tests/items/*.json` + `tests/test_*.py`), executes
them, measures execution speed, and logs each result to the Query-Level Ledger
with `initiator="system test"`.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
for p in (str(_HERE), str(_REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import query_ledger  # noqa: E402
from tests.shared_item_format import load_shared_items, select_items_for_paths  # noqa: E402

DEFAULT_ITEMS_DIR = _REPO_ROOT / "tests" / "items"


def get_commit_context(commit: str = "HEAD", diff_base: Optional[str] = None) -> Dict[str, Any]:
    """Read changed file paths and commit message for the target Git commit."""
    commit_sha = commit
    commit_msg = ""
    changed_files: List[str] = []

    try:
        commit_sha = subprocess.check_output(
            ["git", "rev-parse", "--short", commit],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        commit_msg = subprocess.check_output(
            ["git", "log", "-1", "--pretty=%s", commit],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()

        if diff_base:
            diff_out = subprocess.check_output(
                ["git", "diff", "--name-only", f"{diff_base}..{commit}"],
                cwd=str(_REPO_ROOT),
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            changed_files = [line.strip() for line in diff_out.splitlines() if line.strip()]
        else:
            diff_out = subprocess.check_output(
                ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", commit],
                cwd=str(_REPO_ROOT),
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            changed_files = [line.strip() for line in diff_out.splitlines() if line.strip()]

        # Include unstaged/staged working tree modifications if running locally on dirty tree
        status_out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(_REPO_ROOT),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        for line in status_out.splitlines():
            if len(line) > 3:
                path_part = line[3:].strip().split(" -> ")[-1]
                # Focus on active v3, tests, docs, and workflow changes
                if any(
                    path_part.startswith(pref)
                    for pref in ("Agents/v3/", "tests/", "docs/", ".github/", "KGNeptune/", "README.md")
                ):
                    if path_part not in changed_files:
                        changed_files.append(path_part)
    except Exception:
        pass

    return {
        "commit_sha": commit_sha,
        "commit_message": commit_msg,
        "changed_files": changed_files,
    }


def _expand_changed_paths_via_imports(changed_files: List[str]) -> List[str]:
    """
    Use Python AST imports across v3 Agents and tests to include downstream
    modules that import a modified `.py` file. Zero LLM cost.
    """
    expanded = list(changed_files)
    changed_stems = {
        Path(p).stem for p in changed_files if p.endswith(".py") and Path(p).stem != "__init__"
    }
    if not changed_stems:
        return expanded

    scan_dirs = [_HERE, _REPO_ROOT / "tests"]
    for sdir in scan_dirs:
        if not sdir.is_dir():
            continue
        for py_file in sdir.glob("*.py"):
            src_text = py_file.read_text(encoding="utf-8", errors="ignore")
            # Skip AST parsing large files that do not reference any modified module name
            if not any(stem in src_text for stem in changed_stems):
                continue
            try:
                tree = ast.parse(src_text)
            except SyntaxError:
                continue
            imported_names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_names.update(alias.name.split("."))
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported_names.update(node.module.split("."))
            if changed_stems.intersection(imported_names):
                rel = py_file.relative_to(_REPO_ROOT).as_posix()
                if rel not in expanded:
                    expanded.append(rel)
    return expanded


def select_tests_for_commit(
    changed_files: Optional[List[str]] = None,
    commit_message: str = "",
    run_all: bool = False,
    items_dir: Path | str = DEFAULT_ITEMS_DIR,
) -> Dict[str, Any]:
    """
    Contextually select unit tests & shared-format items based on changed paths,
    AST import dependencies, and commit message keywords.
    """
    all_items = load_shared_items(items_dir)
    if run_all:
        chosen_items = all_items
        reason = "All items selected (--all flag)"
    else:
        effective_paths = _expand_changed_paths_via_imports(changed_files) if changed_files else []
        chosen_items = select_items_for_paths(all_items, changed_files=effective_paths)
        msg_lower = (commit_message or "").lower()
        existing_ids = {it["item_id"] for it in chosen_items}

        # Keyword reinforcement from commit message
        keyword_tags = {
            "nasa": "nasa",
            "noaa": "noaa",
            "mrms": "noaa",
            "kg": "kg",
            "neptune": "kg",
            "sqlite": "kg",
            "ledger": "ledger",
            "ticket": "ledger",
            "report": "metrics",
            "metric": "metrics",
            "speed": "speed",
            "latency": "speed",
            "doc": "docs",
            "guide": "docs",
        }
        matched_tags = {tag for kw, tag in keyword_tags.items() if kw in msg_lower}
        for it in all_items:
            if it["item_id"] not in existing_ids and matched_tags.intersection(it.get("tags") or []):
                chosen_items.append(it)
                existing_ids.add(it["item_id"])

        reason = (
            f"Context-matched {len(chosen_items)} item(s) from {len(changed_files or [])} changed path(s) "
            f"({len(effective_paths)} incl. import dependents)"
            if changed_files
            else f"Defaulted to {len(chosen_items)} shared items (no explicit changed-file diff)"
        )

    targets: List[str] = []
    for it in chosen_items:
        tgt = it.get("unittest_target")
        if tgt and tgt not in targets:
            targets.append(tgt)

    return {
        "selected_items": chosen_items,
        "unittest_targets": targets,
        "selection_reason": reason,
    }


def run_selected_tests_and_log(
    *,
    commit: str = "HEAD",
    diff_base: Optional[str] = None,
    changed_files: Optional[List[str]] = None,
    run_all: bool = False,
    ledger_db_path: Optional[str] = None,
    dry_run: bool = False,
    run_tag: Optional[str] = None,
    model_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute context-selected unit tests and record `system test` entries in ledger."""
    ctx = get_commit_context(commit=commit, diff_base=diff_base)
    if changed_files is not None:
        ctx["changed_files"] = changed_files

    plan = select_tests_for_commit(
        changed_files=ctx["changed_files"],
        commit_message=ctx["commit_message"],
        run_all=run_all,
    )

    results: List[Dict[str, Any]] = []
    loader = unittest.TestLoader()
    active_run_tag = run_tag or os.getenv("AUTOCLIMDS_RUN_TAG", "v3_default")
    active_model = model_id or os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")

    for item in plan["selected_items"]:
        target = item.get("unittest_target")
        if not target:
            continue

        t0 = time.perf_counter()
        stream = io.StringIO()
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        try:
            suite = loader.loadTestsFromName(target)
            res = runner.run(suite)
            elapsed = round(time.perf_counter() - t0, 4)
            passed = res.wasSuccessful() and res.testsRun > 0
            err_msg = ""
            if res.failures or res.errors:
                err_msg = "\n".join(str(x[1]) for x in (res.failures + res.errors))[-500:]
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 4)
            passed = False
            err_msg = f"{type(exc).__name__}: {exc}"

        budget_ok = elapsed <= float(item.get("max_latency_sec", 5.0))
        overall_ok = passed and budget_ok
        if passed and not budget_ok:
            err_msg = f"Exceeded max_latency_sec ({elapsed}s > {item['max_latency_sec']}s)"

        validation_items = list(item.get("validation_rules", []))
        validation_items.append("latency_budget_ok" if budget_ok else "latency_budget_exceeded")

        status_label = "PASS" if overall_ok else "FAIL"
        response_summary = (
            f"{status_label}: {item['title']} | target={target} | duration={elapsed}s "
            f"(budget={item['max_latency_sec']}s)"
        )

        entry_uuid = None
        if not dry_run:
            entry_uuid = query_ledger.log_query_entry(
                query=f"[system test: {item['item_id']}] {item['query']}",
                response=response_summary,
                initiator="system test",
                source=item["source"],
                validation_items_shown=validation_items,
                evaluation="pass" if overall_ok else "fail",
                evaluation_notes=plan["selection_reason"],
                user_feedback="",
                ticket_status="open" if not overall_ok else "none",
                ticket_comment=err_msg if not overall_ok else "",
                response_time_sec=elapsed,
                success=overall_ok,
                error_message=err_msg,
                session_id=f"eval-{ctx['commit_sha']}",
                user_email="system@autoclimds.local",
                model_id=active_model,
                run_tag=active_run_tag,
                commit_sha=ctx["commit_sha"],
                metadata={
                    "shared_item_id": item["item_id"],
                    "category": item["category"],
                    "unittest_target": target,
                    "changed_files": ctx["changed_files"][:25],
                },
                db_path=ledger_db_path,
            )

        results.append(
            {
                "item_id": item["item_id"],
                "category": item["category"],
                "source": item["source"],
                "unittest_target": target,
                "success": overall_ok,
                "duration_sec": elapsed,
                "ledger_entry_uuid": entry_uuid,
                "error_message": err_msg,
            }
        )

    passed_count = sum(1 for r in results if r["success"])
    return {
        "commit_sha": ctx["commit_sha"],
        "commit_message": ctx["commit_message"],
        "changed_files": ctx["changed_files"],
        "selection_reason": plan["selection_reason"],
        "total_executed": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "dry_run": dry_run,
        "results": results,
    }


def _cli():
    parser = argparse.ArgumentParser(description="AutoClimDS Context-Aware Evaluation Agent")
    parser.add_argument("--commit", default="HEAD", help="Git commit SHA/ref to inspect")
    parser.add_argument("--diff-base", help="Optional base ref for git diff (e.g. origin/main)")
    parser.add_argument("--changed-files", nargs="*", help="Explicit changed file list override")
    parser.add_argument("--all", action="store_true", help="Run all shared evaluation items")
    parser.add_argument("--ledger-db", help="Override SQLite ledger database path")
    parser.add_argument("--run-tag", help="Tag for before/after comparison")
    parser.add_argument("--model-id", help="Model ID to tag on ledger entries")
    parser.add_argument("--dry-run", action="store_true", help="Select and run tests without writing to ledger")
    parser.add_argument(
        "--include-benchmark",
        action="store_true",
        help="Also run Climate Benchmark items via benchmark_runner and compute combined quality score",
    )
    parser.add_argument("--benchmark-mode", choices=["orchestrator", "mock"], default="orchestrator")
    parser.add_argument("--benchmark-judge", default="bedrock")
    parser.add_argument("--benchmark-max-items", type=int)
    args = parser.parse_args()

    summary = run_selected_tests_and_log(
        commit=args.commit,
        diff_base=args.diff_base,
        changed_files=args.changed_files,
        run_all=args.all,
        ledger_db_path=args.ledger_db,
        dry_run=args.dry_run,
        run_tag=args.run_tag,
        model_id=args.model_id,
    )
    if args.include_benchmark:
        import benchmark_runner
        bench_out = benchmark_runner.run_benchmark_suite(
            mode=args.benchmark_mode,
            judge_spec=args.benchmark_judge,
            model_id=args.model_id or benchmark_runner.DEFAULT_ACTIVE_MODEL,
            run_tag=args.run_tag or "eval_with_benchmark",
            max_items=args.benchmark_max_items,
            ledger_db_path=args.ledger_db,
            write_ledger=not args.dry_run,
        )
        comb_vals = [it["combined_quality_score"] for it in bench_out["items"] if it.get("combined_quality_score") is not None]
        unit_pass_rate = (summary["passed"] / summary["total_executed"]) if summary["total_executed"] else 1.0
        bench_mean = (sum(comb_vals) / len(comb_vals)) if comb_vals else 0.0
        summary["benchmark"] = {
            "n_items": bench_out["n_items"],
            "mean_combined_benchmark_score": round(bench_mean, 3),
            "unified_eval_plus_benchmark_score": round(0.5 * unit_pass_rate + 0.5 * bench_mean, 3),
        }
    print(json.dumps(summary, indent=2))
    if summary["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    _cli()
