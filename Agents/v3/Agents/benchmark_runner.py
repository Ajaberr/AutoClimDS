#!/usr/bin/env python3
"""
Climate Benchmark Runner & Integrated Evaluation Bridge
=======================================================

Runs Ray's `climate_bench` 10-question suite (`tests/benchmark/tasks.jsonl`)
through AutoClimDS (`climate_research_orchestrator_new_V1.py`), formats outputs
into Ray's `<answers>.jsonl` submission schema, scores A1 / A2 / A3 + anti-leak
log checks via `tests/benchmark/score.py` (with AWS Bedrock or rule-only judge),
logs every query into `query_ledger.db`, computes a Combined Quality Score, and
regenerates the system performance report.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

_HERE = Path(__file__).resolve().parent
_REPO_ROOT = _HERE.parent.parent.parent
for p in (str(_HERE), str(_REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import query_ledger  # noqa: E402
import metrics_report  # noqa: E402
from tests.shared_item_format import load_shared_items, validate_shared_item  # noqa: E402

DEFAULT_BENCHMARK_DIR = _REPO_ROOT / "tests" / "benchmark"
DEFAULT_SUB_JSONL = _REPO_ROOT / "docs" / "reports" / "benchmark_answers.jsonl"
DEFAULT_SCORE_JSON = _REPO_ROOT / "docs" / "reports" / "score_benchmark_answers.json"
DEFAULT_ACTIVE_MODEL = "us.anthropic.claude-sonnet-5"


def _load_score_module():
    score_path = DEFAULT_BENCHMARK_DIR / "score.py"
    spec = importlib.util.spec_from_file_location("climate_bench_score", str(score_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BedrockJudge:
    """Adapter implementing `climate_bench/score.py`'s `Judge` interface over AWS Bedrock."""

    def __init__(self, model_id: Optional[str] = None, region: Optional[str] = None):
        import boto3

        self.kind = "bedrock"
        self.model = model_id or os.getenv("BEDROCK_JUDGE_MODEL_ID") or DEFAULT_ACTIVE_MODEL
        self.region = region or os.getenv("BEDROCK_REGION", "us-east-2")
        self.client = boto3.client("bedrock-runtime", region_name=self.region)
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.lock = threading.Lock()

    @property
    def on(self) -> bool:
        return True

    def ask_json(self, system: str, user: str) -> Dict[str, Any]:
        with self.lock:
            self.usage["calls"] += 1

        payload: Dict[str, Any] = {
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 8192,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if not any(t in self.model.lower() for t in ("claude-5", "sonnet-5", "opus-5", "opus-4-7")):
            payload["temperature"] = 0.0

        try:
            resp = self.client.invoke_model(modelId=self.model, body=json.dumps(payload))
        except Exception as exc:
            if "temperature" in payload and ("temperature" in str(exc).lower() or "deprecated" in str(exc).lower()):
                payload.pop("temperature", None)
                resp = self.client.invoke_model(modelId=self.model, body=json.dumps(payload))
            else:
                raise

        body = json.loads(resp["body"].read())
        usage = body.get("usage") or {}
        with self.lock:
            self.usage["input_tokens"] += int(usage.get("input_tokens") or 0)
            self.usage["output_tokens"] += int(usage.get("output_tokens") or 0)

        text_blocks = [
            b.get("text", "")
            for b in body.get("content", [])
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        text = "\n".join(text_blocks) if text_blocks else ""
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}


class _BenchCallback:
    """Minimal LangChain-compatible callback capturing tool traces, badges, and token usage."""

    def __init__(self):
        try:
            from langchain.callbacks.base import BaseCallbackHandler
        except ImportError:
            class BaseCallbackHandler:  # type: ignore[no-redef]
                pass

        self.tool_events: List[Dict[str, str]] = []
        self._active: Optional[Dict[str, str]] = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.model_id = os.getenv("BEDROCK_MODEL_ID", DEFAULT_ACTIVE_MODEL)
        self.log_lines: List[str] = []

        outer = self

        class _Handler(BaseCallbackHandler):
            def on_llm_end(self, response: Any, **kwargs: Any) -> None:
                llm_out = getattr(response, "llm_output", None) or {}
                usage = llm_out.get("token_usage") or {}
                outer.input_tokens += int(usage.get("input_tokens") or 0)
                outer.output_tokens += int(usage.get("output_tokens") or 0)
                if llm_out.get("model_id"):
                    outer.model_id = str(llm_out["model_id"])

            def on_tool_start(self, serialized: Dict[str, Any], input_str: str, **kwargs: Any) -> None:
                tname = serialized.get("name", "unknown_tool")
                outer._active = {"tool": tname, "input": str(input_str)[:500], "output": ""}
                outer.log_lines.append(f"[TOOL_START] {tname}: {str(input_str)[:300]}")

            def on_tool_end(self, output: str, **kwargs: Any) -> None:
                raw = str(output)
                if outer._active is not None:
                    outer._active["output"] = raw[:6000]
                    outer.tool_events.append(outer._active)
                    outer._active = None
                outer.log_lines.append(f"[TOOL_END] {raw[:600]}")

            def on_tool_error(self, error: Exception, **kwargs: Any) -> None:
                outer.log_lines.append(f"[TOOL_ERROR] {type(error).__name__}: {error}")

        self.handler = _Handler()


def _build_benchmark_prompt(question: str) -> str:
    return (
        "BENCHMARK EVALUATION MODE (Non-Interactive, Single-Turn Structured Output):\n"
        "- Step 1 (A1): Use Knowledge Graph discovery tools (e.g. NASA CMR/NOAA/Simulation KG) to identify the exact authoritative datasets, variables, periods, resolutions, and official publisher access URLs.\n"
        "- Step 2 (A2): Formulate the complete, explicit scientific methodology and key analytical decisions/parameters.\n"
        "- Step 3 (A3): Only run fast local/sample checks if available cleanly in <15s; NEVER launch multi-year (>1 year) Copernicus CDS/ESGF/ERDDAP/HTTP bulk downloads or year-by-year download loops and NEVER call literature/Semantic Scholar search tools (paper lookup is prohibited). Do NOT ask STOP_EXECUTION_AND_ASK_USER. Do NOT fabricate numbers—if raw multi-decade downloads are skipped, set unavailable numeric fields in A3.report to null and report scientifically grounded methodology/qualitative findings honestly.\n"
        "- End your Final Answer with ONE valid JSON object matching this exact schema:\n"
        '{"A1": [{"name": "<product>", "role": "<reference_observation|evaluated_product|predictor|auxiliary>", '
        '"variables": ["..."], "period": "...", "region": "...", "temporal_resolution": "...", '
        '"spatial_resolution": "...", "access": ["<official URL>"]}], '
        '"A2": {"summary": "<1 sentence>", "steps": ["step 1", "step 2"]}, '
        '"A3": {"report": {"1": "<value|direction|list|text>"}, "results": ["..."], "conclusions": ["..."]}}\n\n'
        f"Research Question:\n{question}"
    )


def _repair_json_candidate(raw: str) -> Optional[Dict[str, Any]]:
    cleaned = re.sub(r",(\s*[}\]])", r"\1", (raw or "").strip())
    for suffix in ("", "}", "}}", "]}", "]}}"):
        try:
            obj = json.loads(cleaned + suffix)
            if isinstance(obj, dict):
                if (
                    isinstance(obj.get("A2"), dict)
                    and "A3" not in obj
                    and isinstance(obj["A2"].get("A3"), dict)
                ):
                    obj["A3"] = obj["A2"].pop("A3")
                if any(k in obj for k in ("A1", "A2", "A3")):
                    return obj
        except Exception:
            continue
    return None


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S | re.I)
    for raw in reversed(fenced):
        obj = _repair_json_candidate(raw)
        if obj is not None:
            return obj
    matches = re.findall(r"\{.*\}", text or "", re.S)
    for raw in reversed(matches):
        obj = _repair_json_candidate(raw)
        if obj is not None:
            return obj
    return None


def _normalize_submission(
    item_id: str,
    raw_output: str,
    tool_events: List[Dict[str, str]],
    run_log: str,
) -> Dict[str, Any]:
    parsed = _extract_json_block(raw_output)
    if not parsed:
        for ev in reversed(tool_events or []):
            parsed = _extract_json_block(ev.get("output", ""))
            if parsed:
                break
    parsed = parsed or {}

    a1_list = parsed.get("A1") if isinstance(parsed.get("A1"), list) else []
    if not a1_list:
        # Fallback extraction of URLs / candidate datasets from tool observations
        urls = re.findall(r"https?://[^\s\)\"'>]+", raw_output + "\n" + json.dumps(tool_events))
        known_products = []
        hay = (raw_output + "\n" + json.dumps(tool_events)).lower()
        for prod, pats in (
            ("ERA5", ("era5", "copernicus")),
            ("OISST", ("oisst", "oi sst")),
            ("GHCN-Daily", ("ghcn-daily", "ghcn")),
            ("HadISST", ("hadisst",)),
            ("USHCN", ("ushcn",)),
            ("GISTEMP", ("gistemp",)),
            ("nClimGrid", ("nclimgrid",)),
            ("JPL GRACE/GRACE-FO Mascon CRI", ("grace", "mascon")),
            ("IBTrACS", ("ibtracs",)),
            ("ERSST", ("ersst",)),
        ):
            if any(p in hay for p in pats):
                known_products.append(
                    {
                        "name": prod,
                        "role": "reference_observation",
                        "variables": [],
                        "period": "",
                        "region": "",
                        "temporal_resolution": "",
                        "spatial_resolution": "",
                        "access": urls[:2],
                    }
                )
        a1_list = known_products

    a2_obj = parsed.get("A2") if isinstance(parsed.get("A2"), dict) else {
        "summary": (raw_output or "").splitlines()[0][:240] if raw_output else "",
        "steps": [],
    }
    a3_obj = parsed.get("A3") if isinstance(parsed.get("A3"), dict) else {
        "report": {},
        "results": [raw_output[:600]] if raw_output else [],
        "conclusions": [],
    }
    a3_obj.setdefault("report", {})
    a3_obj.setdefault("results", [])
    a3_obj.setdefault("conclusions", [])

    return {
        "item_id": item_id,
        "A1": a1_list,
        "A2": a2_obj,
        "A3": a3_obj,
        "artifacts": {"log": run_log},
    }


def compute_combined_quality_score(
    score_rec: Dict[str, Any],
    success: bool,
) -> float:
    """
    Merge Ray's rubric scores (A1 F1, A2, A3 conclusions/results/numbers) with
    AutoClimDS operational health (runtime success + run-log integrity).
    Zeroes out if source paper leakage was detected (`zeroed`).
    """
    if score_rec.get("zeroed"):
        return 0.0

    dims: List[float] = []
    a1_f1 = (score_rec.get("A1_data") or {}).get("f1")
    if a1_f1 is not None:
        dims.append(float(a1_f1))
    a2_sc = (score_rec.get("A2_method") or {}).get("score")
    if a2_sc is not None:
        dims.append(float(a2_sc))
    a3 = score_rec.get("A3_answer") or {}
    for k in ("conclusions_score", "results_score", "numbers_score"):
        if a3.get(k) is not None:
            dims.append(float(a3[k]))

    bench_mean = (sum(dims) / len(dims)) if dims else 0.0
    log_status = (score_rec.get("log_check") or {}).get("status", "no_log")
    log_health = 1.0 if log_status in ("clean", "title_seen") else 0.5 if log_status == "no_log" else 0.0
    ops_score = 0.7 * (1.0 if success else 0.0) + 0.3 * log_health
    return round(0.8 * bench_mean + 0.2 * ops_score, 3)


def run_benchmark_suite(
    *,
    mode: str = "orchestrator",
    judge_spec: str = "bedrock:us.anthropic.claude-haiku-4-5-20251001-v1:0",
    model_id: str = DEFAULT_ACTIVE_MODEL,
    run_tag: str = "climate_bench_baseline",
    suite: str = "paper",
    tasks_file: Optional[Path] = None,
    submit_only: bool = False,
    item_filter: Optional[List[str]] = None,
    max_items: Optional[int] = None,
    max_iterations: int = 12,
    max_execution_time: Optional[int] = None,
    ledger_db_path: Optional[str] = None,
    sub_out_path: Optional[Path] = None,
    score_out_path: Optional[Path] = None,
    report_md_path: Optional[str] = None,
    report_json_path: Optional[str] = None,
    write_ledger: bool = True,
) -> Dict[str, Any]:
    """Execute benchmark items through AutoClimDS. Set `submit_only=True` for blind solver output without local gold/scoring."""
    # Ensure agents load active Bedrock model & autonomous benchmark mode before import
    prev_model = os.environ.get("BEDROCK_MODEL_ID")
    prev_bench_mode = os.environ.get("AUTOCLIMDS_BENCHMARK_MODE")
    os.environ["BEDROCK_MODEL_ID"] = model_id
    os.environ["AUTOCLIMDS_BENCHMARK_MODE"] = "1"
    if sub_out_path is None:
        sub_out_path = DEFAULT_SUB_JSONL if (write_ledger or submit_only) else None
    if score_out_path is None:
        score_out_path = DEFAULT_SCORE_JSON if write_ledger else None

    suite_norm = (suite or "paper").strip().lower()
    if suite_norm not in ("paper", "unit"):
        raise ValueError(f"Unsupported benchmark suite '{suite}'. Expected 'paper' or 'unit'.")
    gold_name = "unit_gold.jsonl" if suite_norm == "unit" else "gold.jsonl"
    tasks_name = "unit_tasks.jsonl" if suite_norm == "unit" else "tasks.jsonl"

    gold_map: Dict[str, Dict[str, Any]] = {}
    if not submit_only:
        gold_items = load_shared_items(DEFAULT_BENCHMARK_DIR / gold_name, expected_kind="benchmark_gold")
        gold_map = {g["item_id"]: g for g in gold_items}

    resolved_tasks_path = Path(tasks_file) if tasks_file else (DEFAULT_BENCHMARK_DIR / tasks_name)
    tasks = [
        json.loads(ln)
        for ln in resolved_tasks_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    if item_filter:
        wanted = set(item_filter)
        tasks = [t for t in tasks if t["item_id"] in wanted]
    if max_items is not None:
        tasks = tasks[: int(max_items)]

    orchestrator_factory = None
    if mode == "orchestrator":
        # Ensure relative SQLite files resolve cleanly from Agents/v3/Agents
        orig_cwd = os.getcwd()
        os.chdir(str(_HERE))
        try:
            from dotenv import load_dotenv
            load_dotenv(str(_HERE / ".env"), override=False)
            from climate_research_orchestrator_new_V1 import create_climate_research_orchestrator
            orchestrator_factory = create_climate_research_orchestrator
        finally:
            os.chdir(orig_cwd)

    submissions: List[Dict[str, Any]] = []
    run_telemetry: Dict[str, Dict[str, Any]] = {}

    for t in tasks:
        iid = t["item_id"]
        q_text = t["question"]
        t0 = time.perf_counter()
        cb = _BenchCallback()
        raw_out = ""
        err_msg = ""
        success = True

        if mode == "mock":
            # Deterministic smoke mock matching submission contract without gold leakage
            sub = {
                "item_id": iid,
                "A1": [{"name": "ERA5", "role": "reference_observation", "variables": ["temperature"], "period": "", "region": "", "temporal_resolution": "daily", "spatial_resolution": "", "access": ["https://cds.climate.copernicus.eu"]}],
                "A2": {"summary": "Mock AutoClimDS benchmark trace.", "steps": ["Query KG", "Compute summary statistics"]},
                "A3": {"report": {}, "results": ["Mock execution result."], "conclusions": ["Mock climate conclusion."]},
                "artifacts": {"log": f"[MOCK_RUN] {iid}"},
            }
            elapsed = round(time.perf_counter() - t0, 3)
        else:
            print(f"[BENCH] Running {iid} ...", flush=True)
            orig_cwd = os.getcwd()
            os.chdir(str(_HERE))
            try:
                orch = orchestrator_factory()
                orch.max_iterations = max_iterations
                orch.max_execution_time = max_execution_time

                def _invoke_orch():
                    return orch.invoke(
                        {"input": _build_benchmark_prompt(q_text)},
                        {"callbacks": [cb.handler]},
                    )

                if max_execution_time is not None:
                    item_pool = ThreadPoolExecutor(max_workers=1)
                    try:
                        fut = item_pool.submit(_invoke_orch)
                        res = fut.result(timeout=max_execution_time + 10)
                    finally:
                        item_pool.shutdown(wait=False, cancel_futures=True)
                else:
                    res = _invoke_orch()
                raw_out = str(res.get("output") or "")
                # If agent hit iteration/time cap cleanly or returned prose, mark stop condition
                if "Agent stopped due to iteration limit" in raw_out or "time limit" in raw_out.lower():
                    err_msg = raw_out[:300]
                    if parsed_from_tools := next(
                        (p for ev in reversed(cb.tool_events) if (p := _extract_json_block(ev.get("output", "")))),
                        None,
                    ):
                        raw_out = json.dumps(parsed_from_tools, ensure_ascii=False)
                        err_msg = ""
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                parsed_partial = next(
                    (p for ev in reversed(cb.tool_events) if (p := _extract_json_block(ev.get("output", "")))),
                    None,
                )
                if parsed_partial:
                    raw_out = json.dumps(parsed_partial, ensure_ascii=False)
                    success = True
                else:
                    success = False
                    raw_out = f"ERROR: {err_msg}"
            finally:
                os.chdir(orig_cwd)

            elapsed = round(time.perf_counter() - t0, 3)
            run_log = "\n".join(cb.log_lines + [f"[FINAL_OUTPUT] {raw_out[:1200]}"])
            sub = _normalize_submission(iid, raw_out, cb.tool_events, run_log)
            print(f"[BENCH] Done {iid} in {elapsed}s (ok={success}, A1={len(sub.get('A1', []))})", flush=True)

        ok_sub, errs = validate_shared_item(sub, expected_kind="benchmark_submission")
        if not ok_sub:
            success = False
            err_msg = f"Invalid benchmark submission: {'; '.join(errs)}"

        submissions.append(sub)
        run_telemetry[iid] = {
            "question": q_text,
            "raw_output": raw_out or json.dumps(sub, ensure_ascii=False),
            "tool_events": cb.tool_events,
            "input_tokens": cb.input_tokens,
            "output_tokens": cb.output_tokens,
            "model_id": cb.model_id,
            "elapsed_sec": elapsed,
            "success": success,
            "error_message": err_msg,
        }

    # Write submissions JSONL when requested (skipped on default dry-runs)
    if sub_out_path is not None:
        sub_out_path.parent.mkdir(parents=True, exist_ok=True)
        sub_out_path.write_text(
            "\n".join(json.dumps(s, ensure_ascii=False) for s in submissions) + "\n",
            encoding="utf-8",
        )

    if submit_only:
        blind_items: List[Dict[str, Any]] = []
        for s in submissions:
            iid = s["item_id"]
            tel = run_telemetry[iid]
            if write_ledger:
                src, val_items, l_chk, l_ok = query_ledger.infer_source_and_validation(
                    tel["question"], tel["raw_output"], tool_events=tel["tool_events"]
                )
                query_ledger.log_query_entry(
                    query=f"[climate_bench: {iid}] {tel['question'][:400]}",
                    response=tel["raw_output"],
                    initiator="system test",
                    source=src,
                    validation_items_shown=val_items,
                    evaluation="pending_review" if tel["success"] else "fail",
                    evaluation_notes=f"Blind submission emitted ({len(s.get('A1', []))} A1 datasets); awaiting climate_bench grading.",
                    response_time_sec=tel["elapsed_sec"],
                    success=tel["success"],
                    error_message=tel["error_message"],
                    links_checked=l_chk,
                    links_reachable=l_ok,
                    input_tokens=tel["input_tokens"],
                    output_tokens=tel["output_tokens"],
                    model_id=tel["model_id"],
                    run_tag=run_tag,
                    session_id=f"bench-{run_tag}",
                    user_email="benchmark@autoclimds.local",
                    metadata={"benchmark_item_id": iid, "submit_only": True},
                    db_path=ledger_db_path,
                )
            blind_items.append({
                "item_id": iid,
                "submitted": True,
                "success": tel["success"],
                "response_time_sec": tel["elapsed_sec"],
                "A1_count": len(s.get("A1", [])),
            })
        if prev_model is None:
            os.environ.pop("BEDROCK_MODEL_ID", None)
        else:
            os.environ["BEDROCK_MODEL_ID"] = prev_model
        if prev_bench_mode is None:
            os.environ.pop("AUTOCLIMDS_BENCHMARK_MODE", None)
        else:
            os.environ["AUTOCLIMDS_BENCHMARK_MODE"] = prev_bench_mode
        return {
            "run_tag": run_tag,
            "mode": mode,
            "model_id": model_id,
            "submit_only": True,
            "sub_out_path": str(sub_out_path) if sub_out_path else None,
            "n_items": len(blind_items),
            "items": blind_items,
        }

    # Score using Ray's exact score.py logic (+ BedrockJudge when --judge bedrock)
    score_mod = _load_score_module()
    if judge_spec == "bedrock" or judge_spec.startswith("bedrock:"):
        j_model = judge_spec.split(":", 1)[1] if ":" in judge_spec else model_id
        judge = BedrockJudge(model_id=j_model)
    else:
        judge = score_mod.Judge(judge_spec)

    subs_map = {s["item_id"]: s for s in submissions}
    scored_items: List[Dict[str, Any]] = []

    def _score_one(iid: str) -> Dict[str, Any]:
        g = gold_map[iid]
        s = subs_map[iid]
        a1 = score_mod.score_a1(g, s, judge)
        a2 = score_mod.score_a2(g, s, judge)
        a3 = score_mod.score_a3(g, s, judge)
        log_chk = score_mod.check_log(g, score_mod.read_log(s, None))
        rec = {
            "item_id": iid,
            "submitted": True,
            "A1_data": a1,
            "A2_method": a2,
            "A3_answer": a3,
            "log_check": log_chk,
        }
        if log_chk["status"] == "source_accessed":
            score_mod.zero_item(rec)
            rec["zeroed"] = "source_accessed"
        return rec

    with ThreadPoolExecutor(max_workers=4 if judge.on else 1) as ex:
        scored_items = list(ex.map(_score_one, [t["item_id"] for t in tasks]))

    # Enrich with Combined Quality Score and write to Query Ledger
    for rec in scored_items:
        iid = rec["item_id"]
        tel = run_telemetry[iid]
        comb = compute_combined_quality_score(rec, tel["success"])
        rec["combined_quality_score"] = comb
        rec["success"] = tel["success"]
        rec["response_time_sec"] = tel["elapsed_sec"]

        if write_ledger:
            src, val_items, l_chk, l_ok = query_ledger.infer_source_and_validation(
                tel["question"], tel["raw_output"], tool_events=tel["tool_events"]
            )
            val_items.append(f"benchmark_log:{rec['log_check']['status']}")
            if rec["A1_data"].get("f1") is not None:
                val_items.append(f"benchmark_a1_f1:{rec['A1_data']['f1']}")
            a2_sc = rec["A2_method"].get("score")
            a3 = rec["A3_answer"]
            eval_label = (
                "fail" if (not tel["success"] or rec.get("zeroed"))
                else "pass" if comb >= 0.5
                else "partial"
            )
            query_ledger.log_query_entry(
                query=f"[climate_bench: {iid}] {tel['question'][:400]}",
                response=tel["raw_output"],
                initiator="system test",
                source=src,
                validation_items_shown=val_items,
                evaluation=eval_label,
                evaluation_notes=(
                    f"A1_F1={rec['A1_data'].get('f1')} | A2={a2_sc} | "
                    f"A3_res={a3.get('results_score')} | A3_concl={a3.get('conclusions_score')} | "
                    f"A3_num={a3.get('numbers_score')} | Combined={comb}"
                ),
                response_time_sec=tel["elapsed_sec"],
                success=tel["success"],
                error_message=tel["error_message"],
                links_checked=l_chk,
                links_reachable=l_ok,
                input_tokens=tel["input_tokens"],
                output_tokens=tel["output_tokens"],
                model_id=tel["model_id"],
                run_tag=run_tag,
                a1_f1=rec["A1_data"].get("f1"),
                a2_score=a2_sc,
                a3_results_score=a3.get("results_score"),
                a3_conclusions_score=a3.get("conclusions_score"),
                a3_numbers_score=a3.get("numbers_score"),
                combined_quality_score=comb,
                log_check_status=rec["log_check"]["status"],
                session_id=f"bench-{run_tag}",
                user_email="benchmark@autoclimds.local",
                metadata={"benchmark_item_id": iid, "topic": gold_map[iid].get("topic", [])},
                db_path=ledger_db_path,
            )

    summary_payload = {
        "run_tag": run_tag,
        "mode": mode,
        "model_id": model_id,
        "judge": judge_spec,
        "n_items": len(scored_items),
        "judge_usage": judge.usage if judge.on else None,
        "items": scored_items,
    }
    if score_out_path is not None:
        score_out_path.parent.mkdir(parents=True, exist_ok=True)
        score_out_path.write_text(json.dumps(summary_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if write_ledger:
        metrics_report.write_report(
            output_md=report_md_path or metrics_report.DEFAULT_REPORT_MD,
            output_json=report_json_path or metrics_report.DEFAULT_REPORT_JSON,
            ledger_db_path=ledger_db_path,
        )

    if prev_model is None:
        os.environ.pop("BEDROCK_MODEL_ID", None)
    else:
        os.environ["BEDROCK_MODEL_ID"] = prev_model
    if prev_bench_mode is None:
        os.environ.pop("AUTOCLIMDS_BENCHMARK_MODE", None)
    else:
        os.environ["AUTOCLIMDS_BENCHMARK_MODE"] = prev_bench_mode

    return summary_payload


def rescore_saved_run(
    *,
    run_tag: str,
    judge_spec: str = "bedrock:us.anthropic.claude-haiku-4-5-20251001-v1:0",
    ledger_db_path: Optional[str] = None,
    sub_out_path: Optional[Path] = DEFAULT_SUB_JSONL,
    score_out_path: Optional[Path] = DEFAULT_SCORE_JSON,
    benchmark_dir: Path = DEFAULT_BENCHMARK_DIR,
) -> Dict[str, Any]:
    """Re-parse and re-score saved ledger responses for `run_tag` without re-invoking the agent."""
    import sqlite3

    db_file = Path(query_ledger.get_ledger_db_path(ledger_db_path))
    prev_logs: Dict[str, str] = {}
    if sub_out_path and sub_out_path.exists():
        for line in sub_out_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            prev_logs[row["item_id"]] = (row.get("artifacts") or {}).get("log", "")

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    db_rows = conn.execute(
        "SELECT * FROM query_ledger WHERE run_tag=? ORDER BY id ASC", (run_tag,)
    ).fetchall()
    if not db_rows:
        conn.close()
        raise RuntimeError(f"No ledger rows found for run_tag={run_tag!r}")

    gold_map = {
        json.loads(line)["item_id"]: json.loads(line)
        for line in (benchmark_dir / "gold.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    submissions: List[Dict[str, Any]] = []
    meta_by_id: Dict[str, Dict[str, Any]] = {}
    for r in db_rows:
        meta = json.loads(r["metadata_json"] or "{}")
        iid = meta.get("benchmark_item_id")
        if not iid or iid not in gold_map:
            continue
        sub = _normalize_submission(iid, r["response"] or "", [], prev_logs.get(iid, ""))
        submissions.append(sub)
        meta_by_id[iid] = {
            "row_id": r["id"],
            "success": bool(r["success"]),
            "elapsed_sec": float(r["response_time_sec"] or 0.0),
            "model_id": r["model_id"] or DEFAULT_ACTIVE_MODEL,
        }

    if sub_out_path is not None:
        sub_out_path.parent.mkdir(parents=True, exist_ok=True)
        sub_out_path.write_text(
            "\n".join(json.dumps(s, ensure_ascii=False) for s in submissions) + "\n",
            encoding="utf-8",
        )

    score_mod = _load_score_module()
    if judge_spec == "bedrock" or judge_spec.startswith("bedrock:"):
        j_model = judge_spec.split(":", 1)[1] if ":" in judge_spec else DEFAULT_ACTIVE_MODEL
        judge = BedrockJudge(model_id=j_model)
    else:
        judge = score_mod.Judge(judge_spec)

    subs_map = {s["item_id"]: s for s in submissions}

    def _score_one(iid: str) -> Dict[str, Any]:
        g = gold_map[iid]
        s = subs_map[iid]
        a1 = score_mod.score_a1(g, s, judge)
        a2 = score_mod.score_a2(g, s, judge)
        a3 = score_mod.score_a3(g, s, judge)
        log_chk = score_mod.check_log(g, score_mod.read_log(s, None))
        rec = {
            "item_id": iid,
            "submitted": True,
            "A1_data": a1,
            "A2_method": a2,
            "A3_answer": a3,
            "log_check": log_chk,
        }
        if log_chk["status"] == "source_accessed":
            score_mod.zero_item(rec)
            rec["zeroed"] = "source_accessed"
        return rec

    with ThreadPoolExecutor(max_workers=4 if judge.on else 1) as ex:
        scored_items = list(ex.map(_score_one, [s["item_id"] for s in submissions]))

    for rec in scored_items:
        iid = rec["item_id"]
        info = meta_by_id[iid]
        comb = compute_combined_quality_score(rec, info["success"])
        rec["combined_quality_score"] = comb
        rec["success"] = info["success"]
        rec["response_time_sec"] = info["elapsed_sec"]
        a2_sc = rec["A2_method"].get("score")
        a3 = rec["A3_answer"]
        eval_label = (
            "fail" if (not info["success"] or rec.get("zeroed"))
            else "pass" if comb >= 0.5
            else "partial"
        )
        notes = (
            f"A1_F1={rec['A1_data'].get('f1')} | A2={a2_sc} | "
            f"A3_res={a3.get('results_score')} | A3_concl={a3.get('conclusions_score')} | "
            f"A3_num={a3.get('numbers_score')} | Combined={comb}"
        )
        conn.execute(
            """
            UPDATE query_ledger
               SET evaluation=?, evaluation_notes=?,
                   a1_f1=?, a2_score=?, a3_results_score=?,
                   a3_conclusions_score=?, a3_numbers_score=?,
                   combined_quality_score=?, log_check_status=?
             WHERE id=?
            """,
            (
                eval_label,
                notes,
                rec["A1_data"].get("f1"),
                a2_sc,
                a3.get("results_score"),
                a3.get("conclusions_score"),
                a3.get("numbers_score"),
                comb,
                rec["log_check"]["status"],
                info["row_id"],
            ),
        )
    conn.commit()
    conn.close()

    summary_payload = {
        "run_tag": run_tag,
        "mode": "orchestrator",
        "model_id": meta_by_id[submissions[0]["item_id"]]["model_id"],
        "judge": judge_spec,
        "n_items": len(scored_items),
        "judge_usage": judge.usage if judge.on else None,
        "items": scored_items,
    }
    if score_out_path is not None:
        score_out_path.parent.mkdir(parents=True, exist_ok=True)
        score_out_path.write_text(json.dumps(summary_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    metrics_report.write_report(
        output_md=metrics_report.DEFAULT_REPORT_MD,
        output_json=metrics_report.DEFAULT_REPORT_JSON,
        ledger_db_path=ledger_db_path,
    )
    return summary_payload


def import_external_scores(
    score_json_path: Path,
    *,
    run_tag: str = "climate_bench_external",
    ledger_db_path: Optional[str] = None,
    report_md_path: Optional[str] = None,
    report_json_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Import externally computed `climate_bench` score JSON into AutoClimDS `query_ledger.db` without local gold."""
    payload = json.loads(Path(score_json_path).read_text(encoding="utf-8"))
    items = payload.get("items") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    imported = 0
    scored_items: List[Dict[str, Any]] = []
    for rec in items:
        iid = rec.get("item_id")
        if not iid:
            continue
        ok = bool(rec.get("success", rec.get("submitted", True)))
        comb = rec.get("combined_quality_score")
        if comb is None:
            comb = compute_combined_quality_score(rec, ok)
        a1_f1 = (rec.get("A1_data") or {}).get("f1")
        a2_sc = (rec.get("A2_method") or {}).get("score")
        a3 = rec.get("A3_answer") or {}
        log_st = (rec.get("log_check") or {}).get("status", "")
        eval_label = "fail" if (not ok or rec.get("zeroed")) else ("pass" if comb >= 0.5 else "partial")
        query_ledger.log_query_entry(
            query=f"[climate_bench_external: {iid}] Imported external score",
            response="",
            initiator="system test",
            source="General",
            validation_items_shown=[f"benchmark_log:{log_st}"] if log_st else [],
            evaluation=eval_label,
            evaluation_notes=(
                f"A1_F1={a1_f1} | A2={a2_sc} | A3_res={a3.get('results_score')} | "
                f"A3_concl={a3.get('conclusions_score')} | A3_num={a3.get('numbers_score')} | Combined={comb}"
            ),
            response_time_sec=float(rec.get("response_time_sec") or 0.0),
            success=ok,
            run_tag=run_tag,
            a1_f1=a1_f1,
            a2_score=a2_sc,
            a3_results_score=a3.get("results_score"),
            a3_conclusions_score=a3.get("conclusions_score"),
            a3_numbers_score=a3.get("numbers_score"),
            combined_quality_score=comb,
            log_check_status=log_st,
            session_id=f"bench-{run_tag}",
            user_email="benchmark@autoclimds.local",
            metadata={"benchmark_item_id": iid, "external_import": True},
            db_path=ledger_db_path,
        )
        imported += 1
        scored_items.append({**rec, "combined_quality_score": comb})

    metrics_report.write_report(
        output_md=report_md_path or metrics_report.DEFAULT_REPORT_MD,
        output_json=report_json_path or metrics_report.DEFAULT_REPORT_JSON,
        ledger_db_path=ledger_db_path,
    )
    return {"run_tag": run_tag, "n_items": imported, "items": scored_items}


def _cli():
    parser = argparse.ArgumentParser(description="Run Climate Benchmark suite through AutoClimDS & score with climate_bench")
    parser.add_argument("--mode", choices=["orchestrator", "mock"], default="orchestrator")
    parser.add_argument("--judge", default="bedrock:us.anthropic.claude-haiku-4-5-20251001-v1:0", help="none | bedrock | bedrock:<model> | anthropic:<model> | openai:<model>")
    parser.add_argument("--model-id", default=DEFAULT_ACTIVE_MODEL)
    parser.add_argument("--run-tag", default="climate_bench_baseline")
    parser.add_argument("--suite", choices=["paper", "unit"], default="paper")
    parser.add_argument("--tasks-file", default=None, help="Optional blind tasks JSONL path (use with --submit-only)")
    parser.add_argument("--submit-only", action="store_true", help="Emit answers.jsonl without local gold or scoring")
    parser.add_argument("--import-scores", default=None, help="Import externally scored climate_bench JSON into ledger")
    parser.add_argument("--items", nargs="*", help="Subset of item_ids (e.g., cqa-001 cqa-006)")
    parser.add_argument("--max-items", type=int, help="Cap number of items")
    parser.add_argument("--max-iterations", type=int, default=12)
    parser.add_argument("--max-execution-time", type=int, default=None, help="Optional per-item timeout in seconds (default: uncapped)")
    parser.add_argument("--ledger-db", help="Override ledger DB path")
    parser.add_argument("--sub-out", default=None)
    parser.add_argument("--score-out", default=None)
    parser.add_argument("--no-ledger", action="store_true")
    parser.add_argument("--rescore-run", help="Re-parse & re-score verbatim saved ledger responses for a run_tag")
    args = parser.parse_args()

    if args.import_scores:
        out = import_external_scores(
            Path(args.import_scores),
            run_tag=args.run_tag,
            ledger_db_path=args.ledger_db,
        )
        print(f"Imported {out['n_items']} external benchmark scores into ledger (run_tag={out['run_tag']}).")
        return

    if args.rescore_run:
        out = rescore_saved_run(
            run_tag=args.rescore_run,
            judge_spec=args.judge,
            ledger_db_path=args.ledger_db,
            sub_out_path=Path(args.sub_out) if args.sub_out else DEFAULT_SUB_JSONL,
            score_out_path=Path(args.score_out) if args.score_out else DEFAULT_SCORE_JSON,
        )
    else:
        out = run_benchmark_suite(
        mode=args.mode,
        judge_spec=args.judge,
        model_id=args.model_id,
        run_tag=args.run_tag,
        suite=args.suite,
        tasks_file=Path(args.tasks_file) if args.tasks_file else None,
        submit_only=args.submit_only,
        item_filter=args.items,
        max_items=args.max_items,
        max_iterations=args.max_iterations,
        max_execution_time=args.max_execution_time,
        ledger_db_path=args.ledger_db,
        sub_out_path=Path(args.sub_out) if args.sub_out else None,
        score_out_path=Path(args.score_out) if args.score_out else None,
        write_ledger=not args.no_ledger,
        )
    if out.get("submit_only"):
        print(f"Submitted {out['n_items']} blind items -> {out['sub_out_path']}")
        return
    for rec in out["items"]:
        a3 = rec["A3_answer"]
        print(
            f"{rec['item_id']}: A1_F1={rec['A1_data']['f1']} | A2={rec['A2_method']['score']} | "
            f"A3_res={a3['results_score']} A3_concl={a3['conclusions_score']} A3_num={a3['numbers_score']} | "
            f"Combined={rec['combined_quality_score']} | ok={rec['success']} | {rec['response_time_sec']}s"
        )


if __name__ == "__main__":
    _cli()
