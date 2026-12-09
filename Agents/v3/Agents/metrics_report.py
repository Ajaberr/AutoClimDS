#!/usr/bin/env python3
"""
System Metrics & Performance Report Generator for AutoClimDS
============================================================

Generates Markdown and JSON system reports directly from:
1. The Query-Level Ledger (`query_ledger.py` / `query_ledger.db`)
2. The Local SQLite Knowledge Graph (`climate_knowledge_graph.db`)
3. Optional bounded live link-reachability checks against stored KG URLs

Supports before/after comparison across `run_tag`, `model_id`, or saved JSON
baseline reports (e.g., comparing `claude-sonnet-4` vs `claude-sonnet-4-5`,
or pre-KG-update vs post-KG-update).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import query_ledger  # noqa: E402

_REPORTS_BASE = (
    (_REPO_ROOT / "docs" / "reports")
    if (_REPO_ROOT / "docs").is_dir()
    else Path(os.getenv("AUTO_CLIM_DATA_DIR") or str(_HERE)) / "reports"
)
DEFAULT_KG_DB = str(_HERE / "climate_knowledge_graph.db")
DEFAULT_REPORT_MD = str(_REPORTS_BASE / "latest_metrics_report.md")
DEFAULT_REPORT_JSON = str(_REPORTS_BASE / "latest_metrics_report.json")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def collect_kg_coverage(kg_db_path: Optional[str] = None) -> Dict[str, Any]:
    """Inspect local SQLite KG tables, dataset counts, sources, and link coverage."""
    db_path = kg_db_path or os.getenv("AUTOCLIMDS_KG_DB", DEFAULT_KG_DB)
    coverage: Dict[str, Any] = {
        "kg_db_path": db_path,
        "kg_db_exists": os.path.exists(db_path),
        "stored_datasets": 0,
        "dataset_relationships": 0,
        "simulation_datasets": 0,
        "datasets_with_links": 0,
        "dataset_link_coverage_pct": 0.0,
        "sources_covered": {},
        "sample_urls": [],
        "neptune_graph_id_configured": bool(os.getenv("GRAPH_ID")),
    }
    if not coverage["kg_db_exists"]:
        return coverage

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "stored_datasets" in tables:
            coverage["stored_datasets"] = conn.execute("SELECT COUNT(*) FROM stored_datasets").fetchone()[0]
            rows = conn.execute(
                "SELECT dataset_id, title, short_name, dataset_properties, links FROM stored_datasets"
            ).fetchall()
            sources: Dict[str, int] = {}
            with_links = 0
            sample_urls: List[Dict[str, str]] = []
            for did, title, sname, props_j, links_j in rows:
                src = "unknown"
                try:
                    props = json.loads(props_j or "{}")
                    src = (
                        props.get("source")
                        or props.get("data_center")
                        or props.get("archive_center")
                        or props.get("organization")
                        or "unknown"
                    )
                except Exception:
                    pass
                sources[src] = sources.get(src, 0) + 1
                try:
                    links = json.loads(links_j or "[]")
                except Exception:
                    links = []
                valid_urls = [
                    (l.get("url") or l.get("href", ""))
                    for l in links
                    if isinstance(l, dict) and str(l.get("url") or l.get("href", "")).startswith("http")
                ]
                if valid_urls:
                    with_links += 1
                    for u in valid_urls[:2]:
                        sample_urls.append({"dataset_id": did, "title": title or sname or did, "url": u})
            coverage["sources_covered"] = sources
            coverage["datasets_with_links"] = with_links
            if coverage["stored_datasets"] > 0:
                coverage["dataset_link_coverage_pct"] = round(
                    100.0 * with_links / coverage["stored_datasets"], 2
                )
            coverage["sample_urls"] = sample_urls

        if "dataset_relationships" in tables:
            coverage["dataset_relationships"] = conn.execute(
                "SELECT COUNT(*) FROM dataset_relationships"
            ).fetchone()[0]

        if "simulation_datasets" in tables:
            coverage["simulation_datasets"] = conn.execute(
                "SELECT COUNT(*) FROM simulation_datasets"
            ).fetchone()[0]
    finally:
        conn.close()
    return coverage


def _probe_single_url(item: Dict[str, str], timeout_sec: float) -> Dict[str, Any]:
    import requests

    url = item.get("url", "")
    status_code: Optional[int] = None
    ok = False
    err = ""
    try:
        resp = requests.head(url, timeout=timeout_sec, allow_redirects=True)
        status_code = resp.status_code
        if status_code == 405:
            resp = requests.get(url, timeout=timeout_sec, stream=True)
            status_code = resp.status_code
        ok = status_code < 400
    except Exception as exc:
        err = type(exc).__name__
    return {
        "dataset_id": item.get("dataset_id", ""),
        "url": url,
        "status_code": status_code,
        "reachable": ok,
        "error": err,
    }


def check_live_kg_links(sample_urls: List[Dict[str, str]], max_links: int = 10, timeout_sec: float = 5.0) -> Dict[str, Any]:
    """Concurrently probe a bounded sample of stored KG URLs for live HTTP reachability."""
    candidates: List[Dict[str, str]] = []
    seen = set()
    for item in sample_urls:
        url = item.get("url", "")
        if not url or url in seen:
            continue
        seen.add(url)
        candidates.append(item)
        if len(candidates) >= max_links:
            break

    details: List[Dict[str, Any]] = []
    if candidates:
        max_workers = min(5, len(candidates))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_probe_single_url, item, timeout_sec) for item in candidates]
            for fut in as_completed(futures):
                details.append(fut.result())

    checked = len(details)
    reachable = sum(1 for d in details if d.get("reachable"))
    return {
        "live_links_checked": checked,
        "live_links_reachable": reachable,
        "live_link_reachability_pct": round(100.0 * reachable / checked, 2) if checked > 0 else 0.0,
        "details": details,
    }


def _compute_cohort_summary(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary = query_ledger.summarize_ledger(entries=entries)
    pass_cnt = sum(1 for e in entries if e.get("evaluation") == "pass")
    fail_cnt = sum(1 for e in entries if e.get("evaluation") == "fail")
    partial_cnt = sum(1 for e in entries if e.get("evaluation") == "partial")
    pending_cnt = sum(1 for e in entries if e.get("evaluation") == "pending_review")
    summary["eval_counts"] = {
        "pass": pass_cnt,
        "partial": partial_cnt,
        "fail": fail_cnt,
        "pending_review": pending_cnt,
    }
    summary["eval_pass_rate_pct"] = (
        round(100.0 * pass_cnt / len(entries), 2) if entries else 0.0
    )
    return summary


def build_before_after_comparison(
    entries: List[Dict[str, Any]],
    compare_by: str = "run_tag",
    label_a: Optional[str] = None,
    label_b: Optional[str] = None,
    compare_initiators: str = "interactive",
) -> Optional[Dict[str, Any]]:
    """
    Compare two cohorts (e.g., two model IDs or two run_tags) before vs after.
    `compare_initiators`:
      - 'interactive' (default): compare only 'real user' + 'developer/tester' queries so
        fast automated 'system test' checks do not skew LLM latency comparisons.
      - 'all': include all initiators.
      - 'system test' | 'real user' | 'developer/tester': single initiator only.
    """
    if compare_by not in ("run_tag", "model_id"):
        compare_by = "run_tag"

    if compare_initiators == "interactive":
        allowed_inits = {"real user", "developer/tester"}
        scoped_entries = [e for e in entries if e.get("initiator") in allowed_inits]
        # Fall back to all entries if no interactive rows exist in both cohorts
        if not scoped_entries:
            scoped_entries = entries
            scope_label = "all"
        else:
            scope_label = "real user + developer/tester"
    elif compare_initiators == "all":
        scoped_entries = entries
        scope_label = "all"
    else:
        scoped_entries = [e for e in entries if e.get("initiator") == compare_initiators]
        scope_label = compare_initiators

    groups: Dict[str, List[Dict[str, Any]]] = {}
    for e in scoped_entries:
        val = str(e.get(compare_by) or "").strip()
        if val:
            groups.setdefault(val, []).append(e)

    if not label_a or not label_b:
        if len(groups) < 2:
            return None
        # Order cohorts chronologically by their earliest entry timestamp
        ordered = sorted(
            groups.keys(),
            key=lambda k: min(str(x.get("timestamp", "")) for x in groups[k]),
        )
        label_a = label_a or ordered[0]
        label_b = label_b or ordered[-1]

    rows_a = groups.get(label_a, [])
    rows_b = groups.get(label_b, [])
    if not rows_a and not rows_b:
        return None

    sum_a = _compute_cohort_summary(rows_a)
    sum_b = _compute_cohort_summary(rows_b)

    return {
        "compare_by": compare_by,
        "initiator_scope": scope_label,
        "before_label": label_a,
        "after_label": label_b,
        "before": sum_a,
        "after": sum_b,
        "deltas": {
            "queries": sum_b["total_queries"] - sum_a["total_queries"],
            "success_rate_pp": round(sum_b["success_rate"] - sum_a["success_rate"], 2),
            "avg_response_time_sec": round(
                sum_b["avg_response_time_sec"] - sum_a["avg_response_time_sec"], 3
            ),
            "link_reachability_pp": round(
                sum_b["link_reachability_pct"] - sum_a["link_reachability_pct"], 2
            ),
            "eval_pass_rate_pp": round(
                sum_b["eval_pass_rate_pct"] - sum_a["eval_pass_rate_pct"], 2
            ),
        },
    }


def build_baseline_diff(current_report: Dict[str, Any], baseline_report: Dict[str, Any]) -> Dict[str, Any]:
    """Compare a newly generated report dict against a previously saved JSON report."""
    cur_l = current_report.get("ledger_metrics", {})
    base_l = baseline_report.get("ledger_metrics", {})
    cur_kg = current_report.get("kg_coverage", {})
    base_kg = baseline_report.get("kg_coverage", {})
    return {
        "baseline_generated_at": baseline_report.get("generated_at", "unknown"),
        "current_generated_at": current_report.get("generated_at", "unknown"),
        "deltas": {
            "total_queries": cur_l.get("total_queries", 0) - base_l.get("total_queries", 0),
            "success_rate_pp": round(cur_l.get("success_rate", 0.0) - base_l.get("success_rate", 0.0), 2),
            "avg_response_time_sec": round(
                cur_l.get("avg_response_time_sec", 0.0) - base_l.get("avg_response_time_sec", 0.0),
                3,
            ),
            "link_reachability_pp": round(
                cur_l.get("link_reachability_pct", 0.0) - base_l.get("link_reachability_pct", 0.0),
                2,
            ),
            "stored_datasets": cur_kg.get("stored_datasets", 0) - base_kg.get("stored_datasets", 0),
            "dataset_relationships": cur_kg.get("dataset_relationships", 0)
            - base_kg.get("dataset_relationships", 0),
        },
    }


def generate_report_data(
    *,
    ledger_db_path: Optional[str] = None,
    kg_db_path: Optional[str] = None,
    check_live_links: bool = False,
    max_live_links: int = 8,
    compare_by: str = "run_tag",
    compare_a: Optional[str] = None,
    compare_b: Optional[str] = None,
    compare_initiators: str = "interactive",
    baseline_json_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Gather all metrics and comparisons into a serializable dictionary."""
    entries = query_ledger.query_entries(limit=10000, db_path=ledger_db_path)
    ledger_metrics = _compute_cohort_summary(entries)

    # Per-source latency + success breakdown
    by_source_detail: Dict[str, Dict[str, Any]] = {}
    grouped_src: Dict[str, List[Dict[str, Any]]] = {}
    for e in entries:
        grouped_src.setdefault(e.get("source", "General"), []).append(e)
    for src, rows in sorted(grouped_src.items()):
        by_source_detail[src] = _compute_cohort_summary(rows)

    kg_cov = collect_kg_coverage(kg_db_path)
    live_links: Optional[Dict[str, Any]] = None
    if check_live_links and kg_cov.get("sample_urls"):
        live_links = check_live_kg_links(kg_cov["sample_urls"], max_links=max_live_links)

    comparison = build_before_after_comparison(
        entries,
        compare_by=compare_by,
        label_a=compare_a,
        label_b=compare_b,
        compare_initiators=compare_initiators,
    )

    benchmark_rows = [
        e for e in entries
        if e.get("a1_f1") is not None or e.get("combined_quality_score") is not None
    ]
    benchmark_baseline: Optional[Dict[str, Any]] = None
    if benchmark_rows:
        # Keep latest entry per benchmark item_id cleanly
        latest_by_item: Dict[str, Dict[str, Any]] = {}
        for row in benchmark_rows:
            meta = row.get("metadata") or {}
            iid = str(meta.get("benchmark_item_id") or "")
            if not iid:
                m = __import__("re").search(r"\b(cqa-\d+)\b", row.get("query", ""))
                iid = m.group(1) if m else row.get("entry_uuid", "")[:12]
            if iid not in latest_by_item:
                latest_by_item[iid] = row
        ordered_items = sorted(latest_by_item.items(), key=lambda kv: kv[0])

        def _avg_field(field: str) -> Optional[float]:
            vals = [float(r[field]) for _, r in ordered_items if r.get(field) is not None]
            return round(sum(vals) / len(vals), 3) if vals else None

        b_rows = [r for _, r in ordered_items]
        b_sum = query_ledger.summarize_ledger(entries=b_rows)
        benchmark_baseline = {
            "n_items": len(ordered_items),
            "success_rate": b_sum["success_rate"],
            "avg_response_time_sec": b_sum["avg_response_time_sec"],
            "mean_a1_f1": _avg_field("a1_f1"),
            "mean_a2_score": _avg_field("a2_score"),
            "mean_a3_results_score": _avg_field("a3_results_score"),
            "mean_a3_conclusions_score": _avg_field("a3_conclusions_score"),
            "mean_a3_numbers_score": _avg_field("a3_numbers_score"),
            "mean_combined_quality_score": _avg_field("combined_quality_score"),
            "items": [
                {
                    "item_id": iid,
                    "source": r.get("source", ""),
                    "a1_f1": r.get("a1_f1"),
                    "a2_score": r.get("a2_score"),
                    "a3_results_score": r.get("a3_results_score"),
                    "a3_conclusions_score": r.get("a3_conclusions_score"),
                    "a3_numbers_score": r.get("a3_numbers_score"),
                    "combined_quality_score": r.get("combined_quality_score"),
                    "log_check_status": r.get("log_check_status", ""),
                    "success": r.get("success", False),
                    "response_time_sec": r.get("response_time_sec", 0.0),
                    "run_tag": r.get("run_tag", ""),
                }
                for iid, r in ordered_items
            ],
        }

    report: Dict[str, Any] = {
        "generated_at": _utc_now_iso(),
        "commit_sha": query_ledger._current_commit_sha(),
        "ledger_db_path": query_ledger.get_ledger_db_path(ledger_db_path),
        "ledger_metrics": ledger_metrics,
        "by_source_detail": by_source_detail,
        "kg_coverage": {k: v for k, v in kg_cov.items() if k != "sample_urls"},
        "live_link_probe": live_links,
        "before_after_comparison": comparison,
        "benchmark_baseline": benchmark_baseline,
        "baseline_diff": None,
    }

    if baseline_json_path and os.path.exists(baseline_json_path):
        with open(baseline_json_path, "r", encoding="utf-8") as bf:
            base_data = json.load(bf)
        report["baseline_diff"] = build_baseline_diff(report, base_data)

    return report


def render_markdown_report(report: Dict[str, Any]) -> str:
    """Format the computed report dictionary into human-readable Markdown."""
    lm = report["ledger_metrics"]
    kg = report["kg_coverage"]
    lines: List[str] = [
        "# AutoClimDS System Metrics & Performance Report",
        "",
        f"- **Generated At:** `{report['generated_at']}`",
        f"- **Git Commit:** `{report['commit_sha']}`",
        f"- **Ledger Source:** `{report['ledger_db_path']}`",
        "",
        "---",
        "",
        "## 1. Executive Summary",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| **Queries Handled** | {lm['total_queries']} |",
        f"| **Success Rate** | {lm['success_rate']}% ({lm['success_count']}/{lm['total_queries']}) |",
        f"| **Evaluation Pass Rate** | {lm['eval_pass_rate_pct']}% (pass={lm['eval_counts']['pass']}, partial={lm['eval_counts']['partial']}, fail={lm['eval_counts']['fail']}) |",
        f"| **Response Time (Avg / Median / P95)** | {lm['avg_response_time_sec']}s / {lm['median_response_time_sec']}s / {lm['p95_response_time_sec']}s |",
        f"| **Ledger Link Reachability** | {lm['link_reachability_pct']}% ({lm['links_reachable']}/{lm['links_checked']}) |",
        f"| **Total Tokens / Est. Cost** | {lm.get('total_tokens', 0):,} tokens / ${lm.get('total_cost_usd', 0.0):.4f} |",
        f"| **Feedback Tickets** | Open: {lm['tickets_open']} / Closed: {lm['tickets_closed']} |",
        f"| **Local KG Datasets / Relationships** | {kg['stored_datasets']} datasets / {kg['dataset_relationships']} relationships ({kg['dataset_link_coverage_pct']}% with HTTP links) |",
        "",
    ]

    if report.get("live_link_probe"):
        lp = report["live_link_probe"]
        lines.extend(
            [
                f"**Live KG Link Probe:** {lp['live_links_reachable']}/{lp['live_links_checked']} reachable ({lp['live_link_reachability_pct']}%)",
                "",
            ]
        )

    lines.extend(["## 2. Breakdown by Initiator", "", "| Initiator | Queries |", "| :--- | :---: |"])
    for init, cnt in sorted(lm.get("by_initiator", {}).items()):
        lines.append(f"| `{init}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 3. Breakdown by Dataset / Agent Source",
            "",
            "| Source | Queries | Success Rate | Avg Latency | Link Reachability |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]
    )
    for src, sm in report.get("by_source_detail", {}).items():
        lines.append(
            f"| `{src}` | {sm['total_queries']} | {sm['success_rate']}% | {sm['avg_response_time_sec']}s | {sm['link_reachability_pct']}% |"
        )

    lines.extend(
        [
            "",
            "## 4. Knowledge Graph Coverage",
            "",
            f"- **SQLite KG Path:** `{kg['kg_db_path']}` (`exists={kg['kg_db_exists']}`)",
            f"- **Stored Datasets:** {kg['stored_datasets']} (`with_links={kg['datasets_with_links']}`)",
            f"- **Dataset Relationships:** {kg['dataset_relationships']}",
            f"- **Simulation Catalog Rows (`simulation_datasets`):** {kg['simulation_datasets']}",
            f"- **Neptune `GRAPH_ID` Configured:** `{kg['neptune_graph_id_configured']}`",
            "",
        ]
    )
    if kg.get("sources_covered"):
        lines.append("| Local KG Source | Datasets |")
        lines.append("| :--- | :---: |")
        for sname, cnt in sorted(kg["sources_covered"].items()):
            lines.append(f"| `{sname}` | {cnt} |")
        lines.append("")

    comp = report.get("before_after_comparison")
    if comp:
        b = comp["before"]
        a = comp["after"]
        d = comp["deltas"]
        lines.extend(
            [
                f"## 5. Before / After Comparison (`{comp['compare_by']}`)",
                "",
                f"Comparing **`{comp['before_label']}` (Before)** vs **`{comp['after_label']}` (After)** *(scope: `{comp.get('initiator_scope', 'all')}`)*:",
                "",
                "| Metric | Before | After | Delta |",
                "| :--- | :---: | :---: | :---: |",
                f"| **Queries Handled** | {b['total_queries']} | {a['total_queries']} | {d['queries']:+d} |",
                f"| **Success Rate** | {b['success_rate']}% | {a['success_rate']}% | {d['success_rate_pp']:+.2f} pp |",
                f"| **Eval Pass Rate** | {b['eval_pass_rate_pct']}% | {a['eval_pass_rate_pct']}% | {d['eval_pass_rate_pp']:+.2f} pp |",
                f"| **Avg Response Time** | {b['avg_response_time_sec']}s | {a['avg_response_time_sec']}s | {d['avg_response_time_sec']:+.3f}s |",
                f"| **Link Reachability** | {b['link_reachability_pct']}% | {a['link_reachability_pct']}% | {d['link_reachability_pp']:+.2f} pp |",
                f"| **Total Tokens / Est. Cost** | {b.get('total_tokens', 0):,} (${b.get('total_cost_usd', 0.0):.4f}) | {a.get('total_tokens', 0):,} (${a.get('total_cost_usd', 0.0):.4f}) | {a.get('total_tokens', 0) - b.get('total_tokens', 0):+d} tok / ${a.get('total_cost_usd', 0.0) - b.get('total_cost_usd', 0.0):+.4f} |",
                "",
            ]
        )

    bb = report.get("benchmark_baseline")
    if bb:
        def _fmt_sc(val: Any) -> str:
            return "—" if val is None else f"{val:.3f}"

        lines.extend(
            [
                "## 6. Climate Benchmark Baseline (`A1` / `A2` / `A3` + Operational Metrics)",
                "",
                f"- **Items Evaluated:** {bb['n_items']} | **Benchmark Success Rate:** {bb['success_rate']}% | **Avg Response Time:** {bb['avg_response_time_sec']}s",
                f"- **Mean Scores:** `A1 F1={_fmt_sc(bb['mean_a1_f1'])}` | `A2={_fmt_sc(bb['mean_a2_score'])}` | `A3 Results={_fmt_sc(bb['mean_a3_results_score'])}` | `A3 Conclusions={_fmt_sc(bb['mean_a3_conclusions_score'])}` | `A3 Numbers={_fmt_sc(bb['mean_a3_numbers_score'])}` | **Combined Quality=`{_fmt_sc(bb['mean_combined_quality_score'])}`**",
                "",
                "| Item | A1 F1 | A2 Method | A3 Results | A3 Conclusions | A3 Numbers | Combined | Success | Latency (s) | Log Check |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
            ]
        )
        for it in bb["items"]:
            lines.append(
                f"| `{it['item_id']}` | {_fmt_sc(it['a1_f1'])} | {_fmt_sc(it['a2_score'])} | "
                f"{_fmt_sc(it['a3_results_score'])} | {_fmt_sc(it['a3_conclusions_score'])} | "
                f"{_fmt_sc(it['a3_numbers_score'])} | {_fmt_sc(it['combined_quality_score'])} | "
                f"{'yes' if it['success'] else 'no'} | {it['response_time_sec']}s | `{it['log_check_status'] or 'none'}` |"
            )
        lines.append("")

    bdiff = report.get("baseline_diff")
    if bdiff:
        d = bdiff["deltas"]
        lines.extend(
            [
                "## 7. Snapshot Diff vs Previous Baseline Report",
                "",
                f"- Baseline timestamp: `{bdiff['baseline_generated_at']}`",
                f"- Deltas: queries `{d['total_queries']:+d}`, success `{d['success_rate_pp']:+.2f} pp`, "
                f"avg latency `{d['avg_response_time_sec']:+.3f}s`, KG datasets `{d['stored_datasets']:+d}`",
                "",
            ]
        )

    return "\n".join(lines).rstrip() + "\n"


def write_report(
    *,
    output_md: str = DEFAULT_REPORT_MD,
    output_json: str = DEFAULT_REPORT_JSON,
    ledger_db_path: Optional[str] = None,
    kg_db_path: Optional[str] = None,
    check_live_links: bool = False,
    max_live_links: int = 8,
    compare_by: str = "run_tag",
    compare_a: Optional[str] = None,
    compare_b: Optional[str] = None,
    compare_initiators: str = "interactive",
    baseline_json_path: Optional[str] = None,
) -> Tuple[Dict[str, Any], str]:
    """Generate and persist Markdown + JSON metrics reports."""
    report = generate_report_data(
        ledger_db_path=ledger_db_path,
        kg_db_path=kg_db_path,
        check_live_links=check_live_links,
        max_live_links=max_live_links,
        compare_by=compare_by,
        compare_a=compare_a,
        compare_b=compare_b,
        compare_initiators=compare_initiators,
        baseline_json_path=baseline_json_path,
    )
    md = render_markdown_report(report)

    for out_path, payload in (
        (output_md, md),
        (output_json, json.dumps(report, indent=2, default=str)),
    ):
        if out_path:
            parent = os.path.dirname(os.path.abspath(out_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(payload)

    return report, md


def _cli():
    parser = argparse.ArgumentParser(description="Generate AutoClimDS System Metrics & Performance Report")
    parser.add_argument("--ledger-db", help="Path to query_ledger.db")
    parser.add_argument("--kg-db", help="Path to climate_knowledge_graph.db")
    parser.add_argument("--output-md", default=DEFAULT_REPORT_MD, help="Markdown output path")
    parser.add_argument("--output-json", default=DEFAULT_REPORT_JSON, help="JSON output path")
    parser.add_argument("--check-live-links", action="store_true", help="Probe sample KG URLs over HTTP")
    parser.add_argument("--max-live-links", type=int, default=8, help="Max live KG URLs to probe")
    parser.add_argument("--compare-by", choices=["run_tag", "model_id"], default="run_tag")
    parser.add_argument("--compare-a", help="Before cohort label (run_tag or model_id)")
    parser.add_argument("--compare-b", help="After cohort label (run_tag or model_id)")
    parser.add_argument(
        "--compare-initiators",
        choices=["interactive", "all", "real user", "developer/tester", "system test"],
        default="interactive",
        help="Scope entries included in before/after comparison",
    )
    parser.add_argument("--baseline-json", help="Optional prior JSON report to diff against")
    args = parser.parse_args()

    report, _ = write_report(
        output_md=args.output_md,
        output_json=args.output_json,
        ledger_db_path=args.ledger_db,
        kg_db_path=args.kg_db,
        check_live_links=args.check_live_links,
        max_live_links=args.max_live_links,
        compare_by=args.compare_by,
        compare_a=args.compare_a,
        compare_b=args.compare_b,
        compare_initiators=args.compare_initiators,
        baseline_json_path=args.baseline_json,
    )
    print(f"Wrote Markdown report: {args.output_md}")
    print(f"Wrote JSON report:     {args.output_json}")
    print(
        f"Summary: queries={report['ledger_metrics']['total_queries']}, "
        f"success={report['ledger_metrics']['success_rate']}%, "
        f"kg_datasets={report['kg_coverage']['stored_datasets']}"
    )


if __name__ == "__main__":
    _cli()
