#!/usr/bin/env python3
"""
Build Benchmark Agent for AutoClimDS & climate_bench
====================================================

Supports BOTH benchmark inputs:
1. New Workflow-DAG Paper Ledgers (`*_ledger.json` with top-level keys
   `paper`, `shared`, `workflows`), keeping strict separation between:
     - `A1` Real Data (`shared.raw_data` ONLY, never derived `processed_data`)
     - `A2` Data Processing & Methodology (`analysis_plan` + `shared.methods` +
       `tasks` + `processed_data` lineage)
     - `A3` Results & Conclusions (`statements` with `produced_by` + `answer`)
   and treating `research_question` + `scope_problem` + `analysis_plan.subquestions`
   as scope inputs flowing chronologically through:
     `data_retrieval` -> `methodology` -> `computation_result` -> `synthesis_conclusion`

2. Legacy Paper Gold Templates (`tests/benchmark/gold.jsonl`).

All generated tasks enforce strict anti-leakage scrubbing (dataset names,
publishers/DOIs, named statistical/ML methods, and exact gold numeric values)
and validate against `tests/shared_item_format.py`. Also supports `--tasks-only`
to emit blind solver questions without writing answer keys inside AutoClimDS.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
for p in (str(_HERE), str(_REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from tests.shared_item_format import (  # noqa: E402
    VALID_RES_TYPES,
    load_shared_items,
    validate_shared_item,
)

DEFAULT_GOLD_JSONL = _REPO_ROOT / "tests" / "benchmark" / "gold.jsonl"
DEFAULT_UNIT_GOLD_JSONL = _REPO_ROOT / "tests" / "benchmark" / "unit_gold.jsonl"
DEFAULT_UNIT_TASKS_JSONL = _REPO_ROOT / "tests" / "benchmark" / "unit_tasks.jsonl"

_METHOD_TYPE_BY_STAGE = {
    "intrinsic_structure": "statistical_analysis",
    "predictive_inferential_analysis": "statistical_analysis",
    "exploratory_analysis": "statistical_analysis",
    "data_cleaning_preprocessing": "statistical_analysis",
    "model_training": "model_training",
    "model_evaluation": "model_evaluation",
    "simulation_analysis": "simulation_analysis",
}

_DECISION_CAT_BY_STAGE = {
    "data_cleaning_preprocessing": "data_preparation",
    "data_collection": "data_preparation",
    "intrinsic_structure": "method",
    "exploratory_analysis": "method",
    "interpret_communicate": "evaluation",
    "scrutinization": "evaluation",
    "update_domain_knowledge": "evaluation",
    "predictive_inferential_analysis": "significance",
}

_KNOWN_DATASET_TOKENS = (
    "nClimGrid",
    "nClimDiv",
    "NCEI",
    "NOAA",
    "Dryad",
    "THREDDS",
    "COOP",
    "Climate at a Glance",
    "ERA5",
    "OISST",
    "CMIP6",
    "MERRA-2",
    "GHCN-Daily",
    "GHCN",
    "USHCN",
    "GISTEMP",
    "HadISST",
    "ERSST",
    "GRACE",
    "IBTrACS",
)

_KNOWN_METHOD_REPLACEMENTS = [
    (r"\bhierarchical\s+agglomerative\s+clustering\b", "spatial grouping analysis"),
    (r"\bhierarchical\s+cluster\s+analysis\b", "spatial grouping analysis"),
    (r"\bhierarchical\s+clustering\b", "spatial grouping analysis"),
    (r"\bWard(?:'s|’s|s)?\b", "selected clustering"),
    (r"\bTheil-Sen\b", "non-parametric trend"),
    (r"\bMann-Kendall\b", "rank trend significance"),
    (r"\bPearson\s+correlation\b", "pairwise linear association"),
    (r"\bSpearman(?:\s+rank)?\b", "rank association"),
    (r"\bcophenetic\b", "tree merge"),
    (r"\bscipy(?:\.[A-Za-z0-9_]+)*\b", "statistical library"),
    (r"\bfcluster\b", "cluster assignment"),
    (r"\bcriterion\s*=\s*['\"]maxclust['\"]", "cluster cutoff"),
    (r"\bcartopy\b", "mapping library"),
    (r"\bmatplotlib\b", "plotting library"),
    (r"\bxr\.open_dataset\b", "dataset reader"),
    (r"\bdendrogram\b", "cluster hierarchy"),
    (r"\blinkage\s+matrix\b", "hierarchical merge structure"),
]


def is_workflow_ledger(obj: Any) -> bool:
    """Return True if parsed JSON matches Ray's new workflow-DAG paper ledger schema."""
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("paper"), dict)
        and isinstance(obj.get("shared"), dict)
        and isinstance(obj.get("workflows"), list)
    )


def _infer_ledger_item_id(ledger: Dict[str, Any], source_path: Optional[Path] = None, override: Optional[str] = None) -> str:
    if override:
        return override.strip()
    if ledger.get("item_id"):
        return str(ledger["item_id"]).strip()
    if source_path is not None:
        stem = source_path.stem
        stem = re.sub(r"_ledger$", "", stem, flags=re.IGNORECASE)
        if stem:
            return stem
    doi = ((ledger.get("paper") or {}).get("doi") or "ledger").strip()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", doi).strip("-").lower()
    return slug[:32] or "ledger-001"


# =====================================================================
# Legacy gold.jsonl anti-leakage helpers
# =====================================================================

def _forbidden_terms(paper: Dict[str, Any]) -> List[str]:
    """Collect dataset names, aliases, category members, and paper identifiers to scrub from task text."""
    terms: List[str] = []
    for ds in paper.get("A1") or []:
        if ds.get("name"):
            terms.append(str(ds["name"]))
        for seq_key in ("aliases", "category_members"):
            for v in ds.get(seq_key) or []:
                if v and len(str(v).strip()) >= 3:
                    terms.append(str(v).strip())
    src = paper.get("source") or {}
    for k in ("doi", "title", "oa_url"):
        if src.get(k):
            terms.append(str(src[k]))
    return sorted({t.strip() for t in terms if len(t.strip()) >= 3}, key=len, reverse=True)


def _sanitize_text(text: str, forbidden: List[str], *, scrub_methods: bool = False) -> str:
    """Replace any leaked dataset/product/paper (and optionally method) identifiers cleanly."""
    out = str(text or "")
    for term in forbidden:
        esc = re.escape(term)
        pat = re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.IGNORECASE)
        out = pat.sub("the target dataset", out)
    if scrub_methods:
        for pat_str, repl in _KNOWN_METHOD_REPLACEMENTS:
            out = re.sub(pat_str, repl, out, flags=re.IGNORECASE)
    out = re.sub(r"\bofficial\s+the\s+target\s+dataset\b", "official reference", out, flags=re.I)
    out = re.sub(r"\bthe\s+(?:the\s+)+", "the ", out, flags=re.I)
    out = re.sub(
        r"(the target dataset(?:\s*(?:,|and|or)\s*the target dataset)+)",
        "the relevant datasets",
        out,
        flags=re.I,
    )
    return re.sub(r"\s{2,}", " ", out).strip()


def _detect_leakage(text: str, paper: Dict[str, Any], *, extra_terms: Optional[Iterable[str]] = None, check_methods: bool = False) -> List[str]:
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
    for tok in extra_terms or ():
        t = str(tok or "").strip()
        if len(t) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", low):
            hits.append(t)
    if check_methods:
        for pat_str, _ in _KNOWN_METHOD_REPLACEMENTS[:8]:
            m = re.search(pat_str, text or "", flags=re.IGNORECASE)
            if m:
                hits.append(m.group(0))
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
    scrub_methods: bool = False,
    scrub_from_paper_a1: bool = True,
    workflow_id: Optional[str] = None,
    subquestion_id: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    clean_q = _sanitize_text(question, forbidden, scrub_methods=scrub_methods)
    if scrub_from_paper_a1:
        leaks = _detect_leakage(clean_q, paper, check_methods=scrub_methods)
        if leaks:
            clean_q = _sanitize_text(clean_q, leaks, scrub_methods=scrub_methods)

    clean_req_outs: List[Dict[str, Any]] = []
    for ro in requested_outputs:
        ro_copy = dict(ro)
        if ro_copy.get("description"):
            d_txt = _sanitize_text(str(ro_copy["description"]), forbidden, scrub_methods=scrub_methods)
            if scrub_from_paper_a1:
                ro_leaks = _detect_leakage(d_txt, paper, check_methods=scrub_methods)
                if ro_leaks:
                    d_txt = _sanitize_text(d_txt, ro_leaks, scrub_methods=scrub_methods)
            ro_copy["description"] = d_txt
        clean_req_outs.append(ro_copy)

    if clean_req_outs:
        req_lines = []
        for idx, ro in enumerate(clean_req_outs, 1):
            unit_s = f" [{ro['unit']}]" if ro.get("unit") else ""
            req_lines.append(f"({idx}) {ro['description']}{unit_s}")
        full_task_q = f"{clean_q}\n\nReport: {'; '.join(req_lines)}. In A3.report, give each answer under its number."
    else:
        full_task_q = clean_q

    unit_gold: Dict[str, Any] = {
        "item_id": unit_id,
        "parent_item_id": paper["item_id"],
        "workflow_stage": workflow_stage,
        "source": paper["source"],
        "topic": paper["topic"],
        "method_type": paper["method_type"],
        "task": {
            "question": clean_q,
            "requested_outputs": clean_req_outs,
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
    if workflow_id:
        unit_gold["workflow_id"] = workflow_id
    if subquestion_id:
        unit_gold["subquestion_id"] = subquestion_id

    unit_task: Dict[str, Any] = {
        "item_id": unit_id,
        "parent_item_id": paper["item_id"],
        "workflow_stage": workflow_stage,
        "question": full_task_q,
    }
    if workflow_id:
        unit_task["workflow_id"] = workflow_id
    if subquestion_id:
        unit_task["subquestion_id"] = subquestion_id
    return unit_gold, unit_task


# =====================================================================
# Legacy gold.jsonl decomposer
# =====================================================================

def build_unit_benchmark_for_paper(paper: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Decompose one legacy paper-level gold template into chronological workflow unit tasks."""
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

    # --- Stage 1: Data Retrieval ---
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

    # --- Stage 2: Chronological Methodology tasks ---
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

    # --- Stage 3: Atomic Result Computation tasks ---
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

    # --- Stage 4: Synthesis / Conclusion tasks ---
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


# =====================================================================
# New Workflow-DAG Ledger Adapter (`*_ledger.json`: shared + workflows)
# =====================================================================

def _convert_evidence(ev: Any) -> Dict[str, str]:
    if isinstance(ev, dict):
        return {
            "section": str(ev.get("section") or ev.get("loc") or ""),
            "quote": str(ev.get("quote") or ""),
        }
    if isinstance(ev, list) and ev:
        first = ev[0] if isinstance(ev[0], dict) else {}
        return {
            "section": str(first.get("section") or first.get("loc") or ""),
            "quote": str(first.get("quote") or ""),
        }
    return {"section": "", "quote": ""}


def _raw_data_to_a1(rd: Dict[str, Any], *, importance: str = "core") -> Dict[str, Any]:
    """Convert one `shared.raw_data` item to strict `A1` reference data (excluding processed data)."""
    product = str(rd.get("product") or rd.get("name") or rd.get("id") or "Unknown dataset").strip()
    short_name = re.split(r"\s*[(\[,;]", product, maxsplit=1)[0].strip() or product
    aliases = [product] if product != short_name else []
    for tok in _KNOWN_DATASET_TOKENS:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])", product, flags=re.IGNORECASE):
            if tok not in aliases and tok.lower() != short_name.lower():
                aliases.append(tok)

    raw_access = rd.get("access") or ""
    urls = re.findall(r"https?://[^\s;)\]>\"']+", str(raw_access))
    if not urls and str(raw_access).strip():
        urls = [str(raw_access).strip()]

    res_str = str(rd.get("resolution") or "")
    parts = [p.strip() for p in res_str.split(";") if p.strip()]
    spatial_res = parts[0] if parts else res_str
    temporal_res = parts[1] if len(parts) > 1 else ""

    return {
        "id": str(rd.get("id") or "d1"),
        "name": short_name,
        "aliases": aliases,
        "provider": str(rd.get("provider") or ""),
        "role": "reference_observation",
        "importance": importance,
        "variables": list(rd.get("variables") or []),
        "period": str(rd.get("period") or ""),
        "region": str(rd.get("region") or ""),
        "temporal_resolution": temporal_res,
        "spatial_resolution": spatial_res,
        "access": urls,
        "evidence": _convert_evidence(rd.get("evidence")),
    }


def _ledger_forbidden_terms(ledger: Dict[str, Any]) -> List[str]:
    """Collect ONLY dataset product names & dataset URLs/DOIs to scrub from task prompts (never author citations or methods)."""
    dataset_only_tokens = {
        "nClimGrid",
        "nClimDiv",
        "Dryad",
        "THREDDS",
        "Climate at a Glance",
        "ERA5",
        "OISST",
        "CMIP6",
        "MERRA-2",
        "GHCN-Daily",
        "GHCN",
        "USHCN",
        "GISTEMP",
        "HadISST",
        "ERSST",
        "GRACE",
        "IBTrACS",
    }
    terms: List[str] = list(dataset_only_tokens)
    paper = ledger.get("paper") or {}
    for k in ("doi", "code", "data"):
        if paper.get(k):
            terms.append(str(paper[k]))

    for rd in (ledger.get("shared") or {}).get("raw_data") or []:
        prod = str(rd.get("product") or "").strip()
        if not prod:
            continue
        # Skip author-cited division references like "Wolter and Allured (2007) ..." so citations remain intact
        if re.search(r"\b(?:19|20)\d{2}\)", prod) and not any(t.lower() in prod.lower() for t in dataset_only_tokens):
            continue
        terms.append(prod)
        # Also catch shorter phrase without parenthetical/version notes, unless generic
        short = re.split(r"\s*[(\[,;]", prod, maxsplit=1)[0].strip()
        # Strip leading "Official NOAA " when extracting dataset identifier so "official climate divisions" stays readable
        short_clean = re.sub(r"^(?:Official\s+)?(?:NOAA\s+)?", "", short, flags=re.I).strip()
        for candidate in (short, short_clean):
            if len(candidate) >= 5 and "/" not in candidate and not re.search(r"climate divisions$", candidate, re.I):
                terms.append(candidate)
        if "official noaa climate divisions" in prod.lower():
            terms.extend(["official NOAA climate divisions", "official NOAA divisions"])

    return sorted({t.strip() for t in terms if len(t.strip()) >= 4}, key=len, reverse=True)


def _normalize_res_type(val_type: Optional[str], value: Any) -> str:
    vt = (val_type or "").strip().lower()
    if vt in VALID_RES_TYPES:
        return vt
    if isinstance(value, (int, float)):
        return "numeric"
    return "pattern"


def _scrub_numeric_answer_tokens(text: str, stmt_values: List[Dict[str, Any]]) -> str:
    """Scrub exact non-year numeric/answer values so derived task prompts never reveal findings."""
    out = text
    for v in stmt_values:
        raw = str(v.get("value") or "").strip()
        if not raw or len(raw) < 2:
            continue
        out = re.sub(re.escape(raw), "[target metric]", out, flags=re.IGNORECASE)
    out = re.sub(
        r"(?<![A-Za-z0-9/])[+~-]?\d+(?:\.\d+)?(?:\s*[–-]\s*[+~-]?\d+(?:\.\d+)?)?\s*(?:°[FC]|percent|%)(?![A-Za-z0-9])",
        "[value]",
        out,
    )
    out = re.sub(r"~\s*\d+(?:\.\d+)?", "[value]", out)
    return re.sub(r"\s{2,}", " ", out).strip()


_ENTITY_PHRASE_RE = re.compile(
    r"\b(?:"
    r"(?:two|three|five|eight|eleven|\d+)-cluster(?:\s+solution|\s+partition)?"
    r"|(?:east|west)\s+of\s+the\s+Continental\s+Divide"
    r"|Continental\s+Divide"
    r"|western\s+Colorado|eastern\s+Colorado|northern\s+Colorado|southern\s+Colorado|central\s+Colorado"
    r"|rolling\s+3-month(?:\s+periods|\s+averages|\s+data)?"
    r"|record\s+length|full[- ]record"
    r"|(?:18|19|20)\d{2}[–-](?:19|20)\d{2}(?:\s+average)?"
    r"|(?:spring|MAM)\s+20\d{2}"
    r"|(?:[A-Z][a-z]+(?:\s+(?:and|&|of|et)\s+[A-Z][a-z]+|\s+[A-Z][a-z]+|\s+al\.)*(?:\s*\(\d{4}\))?)"
    r")\b"
)

_LEADING_CONDITION_RE = re.compile(
    r"^(?:With|During|In|Under|Over|Since|Using)\s+([A-Za-z0-9\s\-–]{3,35})(?:,|\s+(?:is|are|was|were|intensified|decreased|increased|varies|vary|shows|show|expands|corresponds|resemble)\b)",
    re.IGNORECASE,
)


def _derive_pattern_focus(c_text: str, vals: List[Dict[str, Any]], subq_txt: str) -> str:
    """
    Extract what empirical pattern/direction/comparison should be investigated from `c.text`
    without leaking the qualitative answer or value itself.
    """
    ans_vals = [str(v.get("value") or "").strip().lower() for v in vals if v.get("value") is not None]
    text = str(c_text or "").strip()

    cond = ""
    m_cond = _LEADING_CONDITION_RE.match(text)
    if m_cond:
        cand = m_cond.group(1).strip()
        if (
            cand.lower() not in ("the full record",)
            and not re.search(r"\b(?:is|are|was|were|not|almost|more|less)\b", cand, re.I)
            and not any(av and av in cand.lower() for av in ans_vals)
        ):
            cond = cand

    # Collect neutral proper entities, regions, periods, and study features mentioned in text
    stopwords = {"The", "In", "Over", "With", "During", "Since", "Overall", "These", "However", "Although", "Colorado", "The Wolter and Allured"}
    entities: List[str] = []
    for m in _ENTITY_PHRASE_RE.finditer(text):
        ent = m.group(0).strip()
        if ent.startswith("The "):
            ent = ent[4:].strip()
        if ent in stopwords or len(ent) < 4:
            continue
        if any(av and av in ent.lower() and len(av) > 6 for av in ans_vals):
            continue
        if ent not in entities:
            entities.append(ent)

    val_types = sorted({str(v.get("type") or "pattern").lower() for v in vals if isinstance(v, dict)})
    kind = val_types[0] if val_types else "pattern"

    cues: List[str] = []
    low = text.lower()
    for cue_pat, label in (
        (r"correspond|resemble", "spatial correspondence / alignment"),
        (r"insensitive|sensitive|vary|robust|differ", "sensitivity across choices / sub-regions"),
        (r"station|continuous|unavailable", "station continuity and data limitations"),
        (r"trend|warming|cooling|steeper", "direction and change in trend across periods"),
        (r"drought|precipitation", "spatial precipitation / drought contrast"),
        (r"distinction|extreme|monitoring", "spatial distinctions for climate monitoring"),
        (r"split|partition|cluster", "spatial partition and regional boundaries"),
    ):
        if re.search(cue_pat, low) and label not in cues:
            cues.append(label)

    ent_str = ", ".join(entities[:6])
    cue_str = "; ".join(cues[:2]) or f"{kind} behavior"
    parts = [f"determine {cue_str}"]
    if cond and cond.lower() not in ent_str.lower():
        parts.append(f"under {cond}")
    if ent_str:
        parts.append(f"involving {ent_str}")
    elif subq_txt:
        parts.append(f"within \"{subq_txt}\"")
    return " ".join(parts)


def _statement_target_phrase(c: Dict[str, Any], task_name: str, subq_txt: str, vals: List[Dict[str, Any]]) -> str:
    """Build a specific yet non-leaking target metric description for statement `c`."""
    units = [str(v.get("unit") or "").strip() for v in vals if str(v.get("unit") or "").strip()]
    focus_parts = [task_name] if task_name else ([subq_txt] if subq_txt else [])
    if units:
        focus_parts.append(f"specifically reporting: {', '.join(dict.fromkeys(units))}")
    else:
        focus_parts.append(_derive_pattern_focus(str(c.get("text") or ""), vals, subq_txt))
    return "; ".join(p for p in focus_parts if p)


def build_unit_benchmark_from_ledger(
    ledger: Dict[str, Any],
    *,
    source_path: Optional[Path] = None,
    item_id_override: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    Convert one Ray workflow-DAG ledger JSON (`paper`, `shared`, `workflows`) into
    chronological unit benchmark tasks with strict A1/A2/A3 separation and diagnostics.
    """
    pid = _infer_ledger_item_id(ledger, source_path=source_path, override=item_id_override)
    paper_meta = ledger.get("paper") or {}
    shared = ledger.get("shared") or {}
    workflows = list(ledger.get("workflows") or [])

    raw_data_list = list(shared.get("raw_data") or [])
    raw_by_id: Dict[str, Dict[str, Any]] = {str(r["id"]): r for r in raw_data_list if r.get("id")}
    methods_by_id: Dict[str, Dict[str, Any]] = {str(m["id"]): m for m in (shared.get("methods") or []) if m.get("id")}
    shared_tasks = list(shared.get("tasks") or [])

    # Build global task, processed_data, and workflow maps across shared + all workflows
    all_tasks_by_id: Dict[str, Dict[str, Any]] = {str(t["id"]): t for t in shared_tasks if t.get("id")}
    all_pd_by_id: Dict[str, Dict[str, Any]] = {str(pd["id"]): pd for pd in (shared.get("processed_data") or []) if pd.get("id")}
    for wf in workflows:
        for t in wf.get("tasks") or []:
            if t.get("id"):
                all_tasks_by_id[str(t["id"])] = t
        for pd in wf.get("processed_data") or []:
            if pd.get("id"):
                all_pd_by_id[str(pd["id"])] = pd

    forbidden = _ledger_forbidden_terms(ledger)

    # Global paper shell in shared_item_format style so helper constructors stay uniform
    source_obj = {
        "doi": str(paper_meta.get("doi") or ""),
        "title": str(paper_meta.get("title") or pid),
        "authors_short": ", ".join((paper_meta.get("authors") or [])[:2]),
        "year": paper_meta.get("year") or 2024,
        "venue": "",
        "oa_url": str(paper_meta.get("data") or paper_meta.get("code") or ""),
        "other_urls": [u for u in (paper_meta.get("code"), paper_meta.get("data")) if u],
    }

    def _trace_upstream(seed_task_ids: Iterable[str]) -> Tuple[List[str], List[str], List[str], List[str]]:
        """
        Walk task inputs backward through `processed_data` and `tasks`.
        Returns `(raw_ids, task_ids_topo, method_ids, processed_data_ids)`.
        """
        visited_tasks: Set[str] = set()
        ordered_tasks: List[str] = []
        raw_ids: List[str] = []
        method_ids: List[str] = []
        pd_ids: List[str] = []

        def _visit_task(tid: str) -> None:
            if not tid or tid in visited_tasks or tid not in all_tasks_by_id:
                return
            visited_tasks.add(tid)
            task = all_tasks_by_id[tid]
            for inp in task.get("input") or []:
                s_inp = str(inp)
                if s_inp in raw_by_id:
                    if s_inp not in raw_ids:
                        raw_ids.append(s_inp)
                elif s_inp in all_pd_by_id:
                    if s_inp not in pd_ids:
                        pd_ids.append(s_inp)
                    prod_task = all_pd_by_id[s_inp].get("produced_by")
                    if prod_task:
                        _visit_task(str(prod_task))
            # Also follow direct task output links for `find_data` tasks
            for outp in task.get("output") or []:
                s_out = str(outp)
                if s_out in raw_by_id and s_out not in raw_ids:
                    raw_ids.append(s_out)
            ordered_tasks.append(tid)
            for mid in task.get("methods") or []:
                sm = str(mid)
                if sm in methods_by_id and sm not in method_ids:
                    method_ids.append(sm)

        for tid in seed_task_ids:
            _visit_task(str(tid))
        return raw_ids, ordered_tasks, method_ids, pd_ids

    def _tasks_to_a2_decisions(task_ids: List[str], method_ids: List[str], pd_ids: List[str], raw_ids: List[str]) -> List[Dict[str, Any]]:
        """Map ledger tasks + methods + processed_data lineage cleanly into A2 methodology decisions."""
        decisions: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        for tid in task_ids:
            t = all_tasks_by_id.get(tid)
            if not t or t.get("type") in ("scope_problem", "find_data", "interpret_results"):
                continue
            stage = str(t.get("stage") or "method")
            cat = _DECISION_CAT_BY_STAGE.get(stage, "method")
            m_desc = "; ".join(
                methods_by_id[mid]["what"] for mid in (t.get("methods") or []) if mid in methods_by_id
            )
            pd_out_desc = "; ".join(
                f"{p}: {all_pd_by_id[p]['description']}" for p in (t.get("output") or []) if p in all_pd_by_id
            )
            text_bits = [str(t.get("name") or tid)]
            if m_desc:
                text_bits.append(f"Methods: {m_desc}.")
            if pd_out_desc:
                text_bits.append(f"Produces intermediate data: {pd_out_desc}.")
            used_raw = [x for x in (t.get("input") or []) if x in raw_by_id] or raw_ids[:2]
            decisions.append({
                "id": tid,
                "category": cat,
                "importance": "key" if (t.get("methods") or []) else "minor",
                "text": " ".join(text_bits),
                "parameters": {
                    "stage": stage,
                    "methods": list(t.get("methods") or []),
                    "inputs": list(t.get("input") or []),
                    "outputs": list(t.get("output") or []),
                    "processed_data_lineage": [p for p in pd_ids if all_pd_by_id.get(p, {}).get("produced_by") == tid],
                },
                "accepted_alternatives": [],
                "uses": used_raw,
                "evidence": _convert_evidence(t.get("evidence")),
            })
            seen_ids.add(tid)

        # Include any standalone methods referenced but without a data_processing task entry
        for mid in method_ids:
            m = methods_by_id.get(mid)
            if not m:
                continue
            if any(mid in (d["parameters"].get("methods") or []) for d in decisions):
                continue
            decisions.append({
                "id": mid,
                "category": _DECISION_CAT_BY_STAGE.get(str(m.get("stage") or ""), "method"),
                "importance": "key",
                "text": f"{m.get('what')} (Purpose: {m.get('purpose') or ''})".strip(),
                "parameters": {"stage": str(m.get("stage") or "")},
                "accepted_alternatives": [],
                "uses": raw_ids[:2],
                "evidence": {"section": "", "quote": ""},
            })
        return decisions

    all_gold: List[Dict[str, Any]] = []
    all_tasks: List[Dict[str, Any]] = []
    seq = 1
    diag_workflows: List[Dict[str, Any]] = []
    cross_wf_deps: List[str] = []

    all_a1_paper = [_raw_data_to_a1(r) for r in raw_data_list]
    paper_regions = sorted({str(r.get("region") or "").strip() for r in raw_data_list if r.get("region")})
    region_hint = paper_regions[0] if paper_regions else "the target study region"

    for wf in workflows:
        wf_id = str(wf.get("id") or f"w{len(diag_workflows) + 1}")
        rq_text = ((wf.get("research_question") or {}).get("text") or "").strip()
        plan = wf.get("analysis_plan") or {}
        subqs = list(plan.get("subquestions") or [])
        wf_tasks = list(wf.get("tasks") or [])
        stmts = list(wf.get("statements") or [])
        answer_text = ((wf.get("answer") or {}).get("text") or "").strip()

        # Infer overall method_type for this workflow
        stages_present = {str(t.get("stage") or "") for t in wf_tasks}
        wf_method_type = "statistical_analysis"
        for st, mt in _METHOD_TYPE_BY_STAGE.items():
            if st in stages_present:
                wf_method_type = mt
                break

        # Detect cross-workflow dependency (e.g., w2 consuming pd4 produced by shared t4/w1)
        wf_own_task_ids = {str(t.get("id")) for t in wf_tasks}
        wf_all_seed_ids = [str(t.get("id")) for t in wf_tasks if t.get("id")]
        wf_raw_ids, wf_topo_tasks, wf_method_ids, wf_pd_ids = _trace_upstream(wf_all_seed_ids)
        for tid in wf_topo_tasks:
            if tid not in wf_own_task_ids and tid in {str(t.get("id")) for t in shared_tasks}:
                cross_wf_deps.append(f"{wf_id}->{tid}")

        # Fallback: include raw_ids mentioned directly in analysis_plan.data
        for d_id in plan.get("data") or []:
            sd = str(d_id)
            if sd in raw_by_id and sd not in wf_raw_ids:
                wf_raw_ids.append(sd)

        wf_a1 = [_raw_data_to_a1(raw_by_id[r_id]) for r_id in wf_raw_ids if r_id in raw_by_id] or list(all_a1_paper)

        paper_shell = {
            "item_id": pid,
            "source": source_obj,
            "topic": [s for s in sorted(stages_present) if s][:4] or ["climate analysis"],
            "method_type": wf_method_type,
            "A1": wf_a1,
        }

        scope_tasks = [t.get("name") for t in wf_tasks if t.get("type") == "scope_problem"]
        scope_line = _sanitize_text(scope_tasks[0] if scope_tasks else rq_text, forbidden, scrub_methods=False)
        rq_clean = _sanitize_text(rq_text, forbidden, scrub_methods=False)
        subq_clean_list = [_sanitize_text(q.get("text") or "", forbidden, scrub_methods=False) for q in subqs if q.get("text")]

        def _next_uid(tag: str) -> str:
            nonlocal seq
            uid = f"{pid}-{wf_id}-u{seq:02d}-{tag}"
            seq += 1
            return uid

        # --- Stage 1: Problem Scope + Subquestions -> Real Data Collection (A1) ---
        vars_needed: List[str] = []
        for rd_id in wf_raw_ids:
            for v in (raw_by_id.get(rd_id) or {}).get("variables") or []:
                if v not in vars_needed:
                    vars_needed.append(v)
        subq_scope_txt = (" Sub-questions in scope: " + " | ".join(subq_clean_list)) if subq_clean_list else ""
        q_data = (
            f"Problem scope: {scope_line or rq_clean} "
            f"(Research question: {rq_clean}.{subq_scope_txt}) "
            f"Identify all authoritative real datasets, variables ({', '.join(vars_needed) or 'target climate variables'}), "
            f"temporal coverage, spatial/temporal resolution, and official access routes over {region_hint}. "
            f"Distinguish raw observational/reanalysis data (A1) from derived processed datasets (A2)."
        )
        g_data, t_data = _make_unit_entry(
            unit_id=_next_uid("data"),
            paper=paper_shell,
            workflow_stage="data_retrieval",
            question=q_data,
            requested_outputs=[],
            a1_subset=wf_a1,
            a2_decisions=[],
            a2_summary="Identify authoritative real datasets (A1) without confusing derived intermediates (A2).",
            a3_results=[],
            a3_conclusions=[],
            forbidden=forbidden,
            scrub_methods=False,
            scrub_from_paper_a1=False,
            workflow_id=wf_id,
        )
        all_gold.append(g_data)
        all_tasks.append(t_data)

        # --- Stage 2: Subquestion-Scoped Data Processing & Methodology (A1 + A2) ---
        if subqs:
            for sq in subqs:
                sq_id = str(sq.get("id") or "q")
                sq_raw, sq_topo, sq_methods, sq_pds = _trace_upstream(sq.get("tasks") or [])
                sq_a1 = [_raw_data_to_a1(raw_by_id[r_id]) for r_id in sq_raw if r_id in raw_by_id] or wf_a1
                sq_a2 = _tasks_to_a2_decisions(sq_topo, sq_methods, sq_pds, sq_raw or wf_raw_ids)
                sq_raw_text = str(sq.get("text") or "").strip()
                sq_clean = _sanitize_text(sq_raw_text, forbidden, scrub_methods=False)
                step_names = [
                    str(all_tasks_by_id[tid].get("name") or tid)
                    for tid in sq_topo
                    if tid in all_tasks_by_id and all_tasks_by_id[tid].get("type") not in ("scope_problem", "find_data", "interpret_results")
                ]
                method_names = [methods_by_id[mid]["what"] for mid in sq_methods if mid in methods_by_id]
                sq_a2_summary = f"Sub-question {sq_id} ({sq_raw_text}): "
                if step_names:
                    sq_a2_summary += "Workflow steps: " + "; ".join(step_names) + "."
                if method_names:
                    sq_a2_summary += " Methods: " + "; ".join(method_names) + "."
                q_meth = (
                    f"Study context ({scope_line}): To address the sub-question \"{sq_clean}\", "
                    f"specify the data-processing steps, derived intermediate variables, alignment/aggregation rules, "
                    f"and analytical methodology required from the raw data (A1 -> A2)."
                )
                g_m, t_m = _make_unit_entry(
                    unit_id=_next_uid(sq_id),
                    paper=paper_shell,
                    workflow_stage="methodology",
                    question=q_meth,
                    requested_outputs=[],
                    a1_subset=sq_a1,
                    a2_decisions=sq_a2,
                    a2_summary=sq_a2_summary.strip(),
                    a3_results=[],
                    a3_conclusions=[],
                    forbidden=forbidden,
                    scrub_methods=False,
                    scrub_from_paper_a1=False,
                    workflow_id=wf_id,
                    subquestion_id=sq_id,
                )
                all_gold.append(g_m)
                all_tasks.append(t_m)
        else:
            wf_a2 = _tasks_to_a2_decisions(wf_topo_tasks, wf_method_ids, wf_pd_ids, wf_raw_ids)
            q_meth = (
                f"Study context ({scope_line}): Design the explicit data-processing, intermediate dataset "
                f"derivation, and analytical methodology for: {rq_clean}"
            )
            g_m, t_m = _make_unit_entry(
                unit_id=_next_uid("method"),
                paper=paper_shell,
                workflow_stage="methodology",
                question=q_meth,
                requested_outputs=[],
                a1_subset=wf_a1,
                a2_decisions=wf_a2,
                a2_summary=str(plan.get("summary") or "Workflow processing and methodology."),
                a3_results=[],
                a3_conclusions=[],
                forbidden=forbidden,
                scrub_methods=False,
                scrub_from_paper_a1=False,
                workflow_id=wf_id,
            )
            all_gold.append(g_m)
            all_tasks.append(t_m)

        # --- Stage 3: Result Computation Tasks (per workflow statement `c*`) ---
        task_to_subq: Dict[str, str] = {}
        for sq in subqs:
            for tid in sq.get("tasks") or []:
                task_to_subq.setdefault(str(tid), str(sq.get("id") or ""))

        wf_a3_results_all: List[Dict[str, Any]] = []
        for c in stmts:
            cid = str(c.get("id") or "c")
            prod_tid = str(c.get("produced_by") or "")
            c_raw, c_topo, c_methods, c_pds = _trace_upstream([prod_tid] if prod_tid else wf_all_seed_ids)
            c_a1 = [_raw_data_to_a1(raw_by_id[r_id]) for r_id in c_raw if r_id in raw_by_id] or wf_a1
            c_a2 = _tasks_to_a2_decisions(c_topo, c_methods, c_pds, c_raw or wf_raw_ids)
            vals = list(c.get("values") or [])
            primary_val = vals[0] if vals else {}
            r_type = _normalize_res_type(primary_val.get("type"), primary_val.get("value"))
            unit_str = str(primary_val.get("unit") or "").strip()

            res_entry: Dict[str, Any] = {
                "key": cid,
                "type": r_type,
                "quantity": str(c.get("text") or ""),
                "depends_on": (c_raw or wf_raw_ids) + [t for t in c_topo if t in {d["id"] for d in c_a2}],
                "source": f"Workflow {wf_id}, task {prod_tid or 'analysis'}",
                "evidence": _convert_evidence(all_tasks_by_id.get(prod_tid, {}).get("evidence")),
            }
            if r_type == "numeric":
                num_val = primary_val.get("value")
                try:
                    res_entry["value"] = float(re.sub(r"[^0-9.\-+]", "", str(num_val))) if not isinstance(num_val, (int, float)) else num_val
                except Exception:
                    res_entry["type"] = "pattern"
                    res_entry["statement"] = str(c.get("text") or "")
                res_entry["unit"] = unit_str
            else:
                res_entry["statement"] = str(c.get("text") or "")

            wf_a3_results_all.append(res_entry)

            linked_sq_id = task_to_subq.get(prod_tid)
            linked_sq_txt = next(
                (_sanitize_text(sq.get("text") or "", forbidden, scrub_methods=False) for sq in subqs if str(sq.get("id")) == linked_sq_id),
                rq_clean,
            )
            prod_task_name = _sanitize_text(
                str((all_tasks_by_id.get(prod_tid) or {}).get("name") or ""),
                forbidden,
                scrub_methods=False,
            )
            out_desc = _statement_target_phrase(c, prod_task_name, linked_sq_txt, vals)
            out_desc = _sanitize_text(out_desc, forbidden, scrub_methods=False)
            req_outs: List[Dict[str, Any]] = []
            if len(vals) > 1:
                for vi, vv in enumerate(vals, 1):
                    v_unit = str(vv.get("unit") or unit_str).strip()
                    v_type = _normalize_res_type(vv.get("type"), vv.get("value"))
                    req_outs.append({
                        "key": f"{cid}_{vi}" if vi > 1 else cid,
                        "description": f"{prod_task_name or linked_sq_txt} ({v_unit or f'part {vi}'})",
                        "unit": v_unit,
                        "type": v_type,
                    })
            else:
                req_outs.append({
                    "key": cid,
                    "description": out_desc,
                    "unit": unit_str,
                    "type": res_entry["type"],
                })
            q_res = (
                f"Study context ({scope_line}): Guided by the sub-question \"{linked_sq_txt}\", "
                f"identify the required raw data, execute the data processing and analysis workflow, "
                f"and determine ({cid}): {out_desc}."
            )
            g_r, t_r = _make_unit_entry(
                unit_id=_next_uid(cid),
                paper=paper_shell,
                workflow_stage="computation_result",
                question=q_res,
                requested_outputs=req_outs,
                a1_subset=c_a1,
                a2_decisions=c_a2,
                a2_summary=f"Compute and verify statement {cid} (produced by {prod_tid or wf_id}).",
                a3_results=[res_entry],
                a3_conclusions=[],
                forbidden=forbidden,
                scrub_methods=False,
                scrub_from_paper_a1=False,
                workflow_id=wf_id,
                subquestion_id=linked_sq_id,
            )
            all_gold.append(g_r)
            all_tasks.append(t_r)

        # --- Stage 4: Synthesis & Answer Interpretation (`workflow.answer`) ---
        wf_a2_full = _tasks_to_a2_decisions(wf_topo_tasks, wf_method_ids, wf_pd_ids, wf_raw_ids)
        concl_entry = {
            "id": f"{wf_id}_answer",
            "statement": answer_text or rq_text,
            "context": f"{region_hint}; Workflow {wf_id}",
            "variables": vars_needed or ["climate variables"],
            "relationship": answer_text[:280],
            "supported_by": [r["key"] for r in wf_a3_results_all],
            "evidence": _convert_evidence((wf.get("research_question") or {}).get("evidence")),
        }
        q_synth = (
            f"For research question: \"{rq_clean}\" ({scope_line}), synthesize findings across the workflow "
            f"sub-questions ({' | '.join(subq_clean_list) or 'all analysis steps'}) and formulate the overall scientific answer."
        )
        g_syn, t_syn = _make_unit_entry(
            unit_id=_next_uid("answer"),
            paper=paper_shell,
            workflow_stage="synthesis_conclusion",
            question=q_synth,
            requested_outputs=[],
            a1_subset=wf_a1,
            a2_decisions=wf_a2_full,
            a2_summary=str(plan.get("summary") or f"Synthesize workflow {wf_id} findings."),
            a3_results=wf_a3_results_all,
            a3_conclusions=[concl_entry],
            forbidden=forbidden,
            scrub_methods=False,
            scrub_from_paper_a1=False,
            workflow_id=wf_id,
        )
        all_gold.append(g_syn)
        all_tasks.append(t_syn)

        diag_workflows.append({
            "workflow_id": wf_id,
            "raw_data_ids": wf_raw_ids,
            "processed_data_ids": wf_pd_ids,
            "task_ids": wf_topo_tasks,
            "method_ids": wf_method_ids,
            "n_subquestions": len(subqs),
            "n_statements": len(stmts),
            "missing_stages": wf.get("missing_stages") or [],
        })

    diagnostics = {
        "item_id": pid,
        "format": "workflow_ledger_v2",
        "n_workflows": len(workflows),
        "n_raw_data": len(raw_data_list),
        "n_methods": len(methods_by_id),
        "n_processed_data": len(all_pd_by_id),
        "cross_workflow_dependencies": sorted(set(cross_wf_deps)),
        "workflows": diag_workflows,
    }
    return all_gold, all_tasks, diagnostics


def _polish_question_with_llm(question: str) -> str:
    """Optional Bedrock LLM pass to polish task wording while preserving strict non-leakage."""
    import os
    import boto3
    from bedrock_helpers import DEFAULT_BEDROCK_MODEL_ID, invoke_bedrock_claude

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


def _resolve_ledger_files(ledger_arg: Path) -> List[Path]:
    if ledger_arg.is_dir():
        return sorted(ledger_arg.glob("*.json"))
    if ledger_arg.is_file():
        return [ledger_arg]
    raise FileNotFoundError(f"Ledger path not found: {ledger_arg}")


def build_benchmark_suite(
    *,
    gold_path: Optional[Path] = DEFAULT_GOLD_JSONL,
    ledger_paths: Optional[List[Path]] = None,
    out_gold_path: Optional[Path] = DEFAULT_UNIT_GOLD_JSONL,
    out_tasks_path: Optional[Path] = DEFAULT_UNIT_TASKS_JSONL,
    tasks_only: bool = False,
    refine_with_llm: bool = False,
    item_id_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Compile paper-level gold records and/or new workflow-DAG ledgers into validated task-level items."""
    all_unit_gold: List[Dict[str, Any]] = []
    all_unit_tasks: List[Dict[str, Any]] = []
    stage_counts: Dict[str, int] = {}
    leakage_failures: List[str] = []
    ledger_diagnostics: List[Dict[str, Any]] = []
    n_inputs = 0

    if ledger_paths:
        for lp in ledger_paths:
            raw_obj = json.loads(Path(lp).read_text(encoding="utf-8"))
            if is_workflow_ledger(raw_obj):
                n_inputs += 1
                g_items, t_items, diag = build_unit_benchmark_from_ledger(
                    raw_obj, source_path=Path(lp), item_id_override=item_id_override
                )
                ledger_diagnostics.append(diag)
                ledger_forb = _ledger_forbidden_terms(raw_obj)
                for g, t in zip(g_items, t_items):
                    if refine_with_llm:
                        try:
                            t["question"] = _polish_question_with_llm(t["question"])
                        except Exception:
                            pass
                    ok, errs = validate_shared_item(g, expected_kind="benchmark_gold")
                    if not ok:
                        raise ValueError(f"Generated ledger unit item {g['item_id']} failed schema: {errs}")
                    leaks = _detect_leakage(
                        t["question"],
                        {"A1": [], "source": {"doi": (raw_obj.get("paper") or {}).get("doi")}},
                        extra_terms=ledger_forb,
                        check_methods=False,
                    )
                    if leaks:
                        leakage_failures.append(f"{t['item_id']}: {leaks}")
                    st = g["workflow_stage"]
                    stage_counts[st] = stage_counts.get(st, 0) + 1
                    all_unit_gold.append(g)
                    all_unit_tasks.append(t)
            else:
                raise ValueError(f"Unsupported JSON format in {lp}; expected workflow ledger with paper/shared/workflows keys.")
    elif gold_path is not None:
        # Auto-detect whether `--gold` was pointed at a `*_ledger.json` file
        if Path(gold_path).suffix.lower() == ".json":
            raw_obj = json.loads(Path(gold_path).read_text(encoding="utf-8"))
            if is_workflow_ledger(raw_obj):
                return build_benchmark_suite(
                    gold_path=None,
                    ledger_paths=[Path(gold_path)],
                    out_gold_path=out_gold_path,
                    out_tasks_path=out_tasks_path,
                    tasks_only=tasks_only,
                    refine_with_llm=refine_with_llm,
                    item_id_override=item_id_override,
                )
        papers = load_shared_items(gold_path, expected_kind="benchmark_gold")
        n_inputs = len(papers)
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

    written_gold = None
    if out_gold_path is not None and not tasks_only:
        out_gold_path.parent.mkdir(parents=True, exist_ok=True)
        out_gold_path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in all_unit_gold) + "\n",
            encoding="utf-8",
        )
        written_gold = str(out_gold_path)

    if out_tasks_path is not None:
        out_tasks_path.parent.mkdir(parents=True, exist_ok=True)
        out_tasks_path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in all_unit_tasks) + "\n",
            encoding="utf-8",
        )

    return {
        "n_papers": n_inputs,
        "n_unit_tasks": len(all_unit_gold),
        "stage_counts": stage_counts,
        "leakage_failures": leakage_failures,
        "tasks_only": tasks_only,
        "ledger_diagnostics": ledger_diagnostics,
        "out_gold_path": written_gold,
        "out_tasks_path": str(out_tasks_path) if out_tasks_path else None,
    }


def _cli():
    parser = argparse.ArgumentParser(
        description="Build task-level benchmark suite from Ray workflow ledgers (*_ledger.json) or legacy gold.jsonl"
    )
    parser.add_argument("--gold", default=str(DEFAULT_GOLD_JSONL), help="Legacy gold.jsonl path (or single *_ledger.json)")
    parser.add_argument("--ledger", default=None, help="Path to a *_ledger.json file or directory of ledgers")
    parser.add_argument("--item-id", default=None, help="Optional override item_id for single ledger")
    parser.add_argument("--out-gold", default=str(DEFAULT_UNIT_GOLD_JSONL))
    parser.add_argument("--out-tasks", default=str(DEFAULT_UNIT_TASKS_JSONL))
    parser.add_argument("--tasks-only", action="store_true", help="Emit blind solver tasks only without writing gold file")
    parser.add_argument("--report-out", default=None, help="Optional JSON path to save ledger decomposition diagnostics")
    parser.add_argument("--refine-with-llm", action="store_true")
    args = parser.parse_args()

    l_paths = _resolve_ledger_files(Path(args.ledger)) if args.ledger else None
    res = build_benchmark_suite(
        gold_path=None if l_paths else Path(args.gold),
        ledger_paths=l_paths,
        out_gold_path=None if args.tasks_only else Path(args.out_gold),
        out_tasks_path=Path(args.out_tasks),
        tasks_only=args.tasks_only,
        refine_with_llm=args.refine_with_llm,
        item_id_override=args.item_id,
    )
    if args.report_out:
        Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))
    if res["leakage_failures"]:
        sys.exit(1)


if __name__ == "__main__":
    _cli()
