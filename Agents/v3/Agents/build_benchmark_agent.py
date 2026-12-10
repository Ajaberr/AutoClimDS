#!/usr/bin/env python3
"""
Build Benchmark Agent for AutoClimDS
====================================

Decomposes Ray's paper-level climate benchmark ledger templates (`tests/benchmark/gold.jsonl`,
where each entry summarizes an entire published paper) into chronological, task-level
workflow Q&A benchmark items (`tests/benchmark/unit_tasks.jsonl` + `tests/benchmark/unit_gold.jsonl`)
covering:
  1. `data_retrieval`       - Identify & locate datasets for variables/region/period (A1)
  2. `methodology`          - Formulate explicit data prep / analytical / statistical workflow steps (A2)
  3. `computation_result`   - Produce an atomic quantitative/directional/ranking/spatial result (A3.results)
  4. `synthesis_conclusion` - Evaluate a domain scientific conclusion backed by observations (A3.conclusions)

All generated tasks enforce strict anti-leakage (no dataset names, aliases, paper titles, DOIs, or URLs)
and validate against `tests/shared_item_format.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
for p in (str(_HERE), str(_REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from tests.shared_item_format import load_shared_items, validate_shared_item  # noqa: E402

DEFAULT_GOLD_JSONL = _REPO_ROOT / "tests" / "benchmark" / "gold.jsonl"
DEFAULT_UNIT_GOLD_JSONL = _REPO_ROOT / "tests" / "benchmark" / "unit_gold.jsonl"
DEFAULT_UNIT_TASKS_JSONL = _REPO_ROOT / "tests" / "benchmark" / "unit_tasks.jsonl"


def _forbidden_terms(paper: Dict[str, Any]) -> List[str]:
    """Collect dataset names, aliases, category members, and paper identifiers to scrub from task text."""
    terms: List[str] = []
    for ds in paper.get("A1") or []:
        for key in ("name",):
            if ds.get(key):
                terms.append(str(ds[key]))
        for seq_key in ("aliases", "category_members"):
            for v in ds.get(seq_key) or []:
                if v and len(str(v).strip()) >= 3:
                    terms.append(str(v).strip())
    src = paper.get("source") or {}
    for k in ("doi", "title", "oa_url"):
        if src.get(k):
            terms.append(str(src[k]))
    # Sort longest-first so multi-word aliases scrub before short substrings
    return sorted({t.strip() for t in terms if len(t.strip()) >= 3}, key=len, reverse=True)


def _sanitize_text(text: str, forbidden: List[str]) -> str:
    """Replace any leaked dataset/product/paper identifiers with neutral scientific terms."""
    out = str(text or "")
    for term in forbidden:
        # Match case-insensitively on word/token boundaries
        esc = re.escape(term)
        pat = re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.IGNORECASE)
        out = pat.sub("the target dataset", out)
    # Collapse duplicate generic phrases cleanly
    out = re.sub(r"(the target dataset(?:\s*(?:,|and|or)\s*the target dataset)+)", "the relevant datasets", out, flags=re.I)
    return re.sub(r"\s{2,}", " ", out).strip()


def _detect_leakage(text: str, paper: Dict[str, Any]) -> List[str]:
    low = (text or "").lower()
    hits: List[str] = []
    for ds in paper.get("A1") or []:
        for candidate in [ds.get("name")] + list(ds.get("aliases") or []):
            cand = str(candidate or "").strip()
            if len(cand) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(cand.lower())}(?![a-z0-9])", low):
                hits.append(cand)
    src = paper.get("source") or {}
    if src.get("doi") and str(src["doi"]).lower() in low:
        hits.append(str(src["doi"]))
    return sorted(set(hits))


def _first_sentence(text: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return parts[0] if parts else (text or "")


def _build_domain_context(paper: Dict[str, Any], forbidden: List[str]) -> str:
    q = (paper.get("task") or {}).get("question") or ""
    lead = _sanitize_text(_first_sentence(q), forbidden)
    regions = sorted({str(ds.get("region")).strip() for ds in (paper.get("A1") or []) if ds.get("region")})
    periods = sorted({str(ds.get("period")).strip() for ds in (paper.get("A1") or []) if ds.get("period")})
    topics = ", ".join(paper.get("topic") or [])
    bits = []
    if regions:
        bits.append(f"Region: {regions[0]}")
    if periods:
        bits.append(f"Period: {periods[0]}")
    if topics:
        bits.append(f"Topic: {topics}")
    meta_line = " | ".join(bits)
    return f"{lead} ({meta_line})" if meta_line else lead


def _make_unit_entry(
    *,
    unit_id: str,
    paper: Dict[str, Any],
    workflow_stage: str,
    question: str,
    requested_outputs: List[Dict[str, Any]],
    a1_subset: List[Dict[str, Any]],
    a2_decisions: List[Dict[str, Any]],
    a2_summary: str,
    a3_results: List[Dict[str, Any]],
    a3_conclusions: List[Dict[str, Any]],
    forbidden: List[str],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    clean_q = _sanitize_text(question, forbidden)
    leaks = _detect_leakage(clean_q, paper)
    if leaks:
        # Aggressive second pass scrubbing exact residual tokens
        clean_q = _sanitize_text(clean_q, leaks)

    # Append Report specification cleanly matching `make_tasks.py` convention
    if requested_outputs:
        req_lines = []
        for idx, ro in enumerate(requested_outputs, 1):
            unit_s = f" [{ro['unit']}]" if ro.get("unit") else ""
            req_lines.append(f"({idx}) {ro['description']}{unit_s}")
        full_task_q = f"{clean_q}\n\nReport: {'; '.join(req_lines)}. In A3.report, give each answer under its number."
    else:
        full_task_q = clean_q

    unit_gold = {
        "item_id": unit_id,
        "parent_item_id": paper["item_id"],
        "workflow_stage": workflow_stage,
        "source": paper["source"],
        "topic": paper["topic"],
        "method_type": paper["method_type"],
        "task": {
            "question": clean_q,
            "requested_outputs": requested_outputs,
        },
        "A1": a1_subset or list(paper["A1"]),
        "A2": {
            "summary": a2_summary,
            "decisions": a2_decisions,
        },
        "A3": {
            "results": a3_results,
            "conclusions": a3_conclusions,
        },
    }
    unit_task = {
        "item_id": unit_id,
        "parent_item_id": paper["item_id"],
        "workflow_stage": workflow_stage,
        "question": full_task_q,
    }
    return unit_gold, unit_task


def build_unit_benchmark_for_paper(paper: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Decompose one paper-level gold template into chronological workflow unit tasks."""
    pid = paper["item_id"]
    forbidden = _forbidden_terms(paper)
    ctx = _build_domain_context(paper, forbidden)

    a1_list = list(paper.get("A1") or [])
    ds_by_id = {ds.get("id"): ds for ds in a1_list if ds.get("id")}
    decisions = list((paper.get("A2") or {}).get("decisions") or [])
    dec_by_id = {d.get("id"): d for d in decisions if d.get("id")}
    results = list((paper.get("A3") or {}).get("results") or [])
    res_by_key = {r.get("key"): r for r in results if r.get("key")}
    conclusions = list((paper.get("A3") or {}).get("conclusions") or [])
    req_by_key = {r.get("key"): r for r in ((paper.get("task") or {}).get("requested_outputs") or []) if r.get("key")}

    gold_items: List[Dict[str, Any]] = []
    task_items: List[Dict[str, Any]] = []
    seq = 1

    def _next_id(tag: str) -> str:
        nonlocal seq
        uid = f"{pid}-u{seq:02d}-{tag}"
        seq += 1
        return uid

    def _linked_datasets(dec_subset: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        ids = []
        for d in dec_subset:
            for u in d.get("uses") or []:
                if u in ds_by_id and u not in ids:
                    ids.append(u)
        return [ds_by_id[i] for i in ids] if ids else list(a1_list)

    # --- Stage 1: Data Retrieval task(s) ---
    core_ds = [ds for ds in a1_list if ds.get("importance") == "core"] or a1_list[:2]
    all_vars = []
    for ds in a1_list:
        for v in ds.get("variables") or []:
            if v not in all_vars:
                all_vars.append(v)
    vars_str = ", ".join(all_vars[:8]) if all_vars else "the required climate variables"
    q_data = (
        f"For the study context: {ctx}. "
        f"Identify all authoritative datasets, variables ({vars_str}), temporal coverage, "
        f"spatial/temporal resolution, and official access routes needed to perform this analysis."
    )
    g1, t1 = _make_unit_entry(
        unit_id=_next_id("data"),
        paper=paper,
        workflow_stage="data_retrieval",
        question=q_data,
        requested_outputs=[],
        a1_subset=core_ds if len(core_ds) == len(a1_list) else a1_list,
        a2_decisions=[],
        a2_summary="Identify and verify authoritative datasets and access URLs matching domain requirements.",
        a3_results=[],
        a3_conclusions=[],
        forbidden=forbidden,
    )
    gold_items.append(g1)
    task_items.append(t1)

    # --- Stage 2: Chronological Methodology tasks (grouped by category) ---
    prep_decs = [d for d in decisions if d.get("category") == "data_preparation"]
    core_decs = [d for d in decisions if d.get("category") not in ("data_preparation", "significance", "evaluation")]
    eval_decs = [d for d in decisions if d.get("category") in ("significance", "evaluation")]

    stage_groups = [
        ("prep", "data preparation, alignment, and preprocessing", prep_decs),
        ("method", "core event detection / modeling / analytical computation", core_decs),
        ("eval", "statistical significance testing and evaluation", eval_decs),
    ]
    for tag, phrase, grp in stage_groups:
        if not grp:
            continue
        q_m = (
            f"Study context: {ctx}. "
            f"Design the explicit step-by-step {phrase} methodology (including exact thresholds, "
            f"baselines, spatial/temporal handling, and statistical choices) for this research workflow."
        )
        g_m, t_m = _make_unit_entry(
            unit_id=_next_id(tag),
            paper=paper,
            workflow_stage="methodology",
            question=q_m,
            requested_outputs=[],
            a1_subset=_linked_datasets(grp),
            a2_decisions=grp,
            a2_summary=f"Explicit {phrase} decisions derived from reference workflow.",
            a3_results=[],
            a3_conclusions=[],
            forbidden=forbidden,
        )
        gold_items.append(g_m)
        task_items.append(t_m)

    # --- Stage 3: Atomic Result Computation tasks (one per A3.results entry) ---
    for r in results:
        rkey = r.get("key", "")
        ro = req_by_key.get(rkey)
        desc = (ro or {}).get("description") or r.get("quantity") or rkey.replace("_", " ")
        desc = _sanitize_text(desc, forbidden)
        unit_s = (ro or r).get("unit") or ""
        req_out = {
            "key": rkey,
            "description": desc,
            "unit": unit_s,
            "type": r.get("type", "pattern"),
        }
        dep_decs = [dec_by_id[d_id] for d_id in (r.get("depends_on") or []) if d_id in dec_by_id]
        dep_ds = [ds_by_id[d_id] for d_id in (r.get("depends_on") or []) if d_id in ds_by_id]
        if not dep_ds:
            dep_ds = _linked_datasets(dep_decs)
        q_r = (
            f"Study context: {ctx}. "
            f"Identify the needed data, outline the calculation steps, and determine: {desc}."
        )
        g_r, t_r = _make_unit_entry(
            unit_id=_next_id("res"),
            paper=paper,
            workflow_stage="computation_result",
            question=q_r,
            requested_outputs=[req_out],
            a1_subset=dep_ds,
            a2_decisions=dep_decs,
            a2_summary=f"Compute and report '{rkey}'.",
            a3_results=[r],
            a3_conclusions=[],
            forbidden=forbidden,
        )
        gold_items.append(g_r)
        task_items.append(t_r)

    # --- Stage 4: Synthesis / Conclusion tasks (grouped up to 2 focused conclusions per paper) ---
    for idx, c in enumerate(conclusions[:2], 1):
        c_ctx = _sanitize_text(c.get("context") or "", forbidden)
        c_vars = ", ".join(c.get("variables") or []) or "key study variables"
        sup_res = [res_by_key[k] for k in (c.get("supported_by") or []) if k in res_by_key]
        dep_dec_ids = []
        for r in sup_res:
            for d_id in r.get("depends_on") or []:
                if d_id in dec_by_id and d_id not in dep_dec_ids:
                    dep_dec_ids.append(d_id)
        dep_decs = [dec_by_id[d_id] for d_id in dep_dec_ids]
        sup_reqs = [req_by_key[r["key"]] for r in sup_res if r.get("key") in req_by_key]
        q_c = (
            f"Within the context ({c_ctx or ctx}), evaluate the scientific relationship among {c_vars}, "
            f"state the supporting evidence, and formulate the resulting scientific conclusion."
        )
        g_c, t_c = _make_unit_entry(
            unit_id=_next_id(f"concl{idx}"),
            paper=paper,
            workflow_stage="synthesis_conclusion",
            question=q_c,
            requested_outputs=sup_reqs,
            a1_subset=_linked_datasets(dep_decs),
            a2_decisions=dep_decs,
            a2_summary=f"Synthesize findings for {c_vars} and state scientific conclusion.",
            a3_results=sup_res,
            a3_conclusions=[c],
            forbidden=forbidden,
        )
        gold_items.append(g_c)
        task_items.append(t_c)

    return gold_items, task_items


def _polish_question_with_llm(question: str) -> str:
    """Optional Bedrock LLM pass to polish task wording while preserving strict non-leakage."""
    import boto3
    from bedrock_helpers import DEFAULT_BEDROCK_MODEL_ID, invoke_bedrock_claude
    import os

    client = boto3.client("bedrock-runtime", region_name=os.getenv("BEDROCK_REGION", "us-east-2"))
    model_id = os.getenv("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL_ID)
    prompt = (
        "Rewrite the following climate data science benchmark task into one crisp, natural "
        "research instruction without adding dataset names, product names, methods not mentioned, "
        "or paper citations. Keep all Report: (...) items verbatim if present.\n\n"
        f"{question}"
    )
    txt, _, _ = invoke_bedrock_claude(client, model_id, [{"role": "user", "content": prompt}], max_tokens=1024)
    return txt or question


def build_benchmark_suite(
    *,
    gold_path: Path = DEFAULT_GOLD_JSONL,
    out_gold_path: Optional[Path] = DEFAULT_UNIT_GOLD_JSONL,
    out_tasks_path: Optional[Path] = DEFAULT_UNIT_TASKS_JSONL,
    refine_with_llm: bool = False,
) -> Dict[str, Any]:
    """Compile all paper-level gold records into validated task-level benchmark items."""
    papers = load_shared_items(gold_path, expected_kind="benchmark_gold")
    all_unit_gold: List[Dict[str, Any]] = []
    all_unit_tasks: List[Dict[str, Any]] = []
    stage_counts: Dict[str, int] = {}
    leakage_failures: List[str] = []

    for paper in papers:
        g_items, t_items = build_unit_benchmark_for_paper(paper)
        for g, t in zip(g_items, t_items):
            if refine_with_llm:
                try:
                    t["question"] = _polish_question_with_llm(t["question"])
                except Exception:
                    pass
            ok, errs = validate_shared_item(g, expected_kind="benchmark_gold")
            if not ok:
                raise ValueError(f"Generated unit gold item {g['item_id']} failed shared schema: {errs}")
            leaks = _detect_leakage(t["question"], paper)
            if leaks:
                leakage_failures.append(f"{t['item_id']}: {leaks}")
            st = g["workflow_stage"]
            stage_counts[st] = stage_counts.get(st, 0) + 1
            all_unit_gold.append(g)
            all_unit_tasks.append(t)

    if out_gold_path is not None:
        out_gold_path.parent.mkdir(parents=True, exist_ok=True)
        out_gold_path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in all_unit_gold) + "\n",
            encoding="utf-8",
        )
    if out_tasks_path is not None:
        out_tasks_path.parent.mkdir(parents=True, exist_ok=True)
        out_tasks_path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in all_unit_tasks) + "\n",
            encoding="utf-8",
        )

    return {
        "n_papers": len(papers),
        "n_unit_tasks": len(all_unit_gold),
        "stage_counts": stage_counts,
        "leakage_failures": leakage_failures,
        "out_gold_path": str(out_gold_path) if out_gold_path else None,
        "out_tasks_path": str(out_tasks_path) if out_tasks_path else None,
    }


def _cli():
    parser = argparse.ArgumentParser(description="Build task-level unit benchmark suite from paper-level gold.jsonl")
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_JSONL))
    parser.add_argument("--out-gold", default=str(DEFAULT_UNIT_GOLD_JSONL))
    parser.add_argument("--out-tasks", default=str(DEFAULT_UNIT_TASKS_JSONL))
    parser.add_argument("--refine-with-llm", action="store_true")
    args = parser.parse_args()

    res = build_benchmark_suite(
        gold_path=Path(args.gold),
        out_gold_path=Path(args.out_gold),
        out_tasks_path=Path(args.out_tasks),
        refine_with_llm=args.refine_with_llm,
    )
    print(json.dumps(res, indent=2))
    if res["leakage_failures"]:
        sys.exit(1)


if __name__ == "__main__":
    _cli()
