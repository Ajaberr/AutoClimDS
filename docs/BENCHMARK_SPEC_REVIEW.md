# Review of Ray's `climate_bench` Item Format (v3) & Unified Spec

> **Context:** Review of [`TZstats-Columbia/climate_bench`](https://github.com/TZstats-Columbia/climate_bench/) (`docs/item_format.md`, `items/gold.jsonl`, `items/tasks.jsonl`, `score.py`) integrated with AutoClimDS's unit-test & telemetry pipeline (`tests/shared_item_format.py`, `query_ledger.py`, `metrics_report.py`).

---

## 1. What Works Very Well in Ray's Format

1. **Strict Anti-Leakage Split (`tasks.jsonl` vs `gold.jsonl`):**
   - `make_tasks.py` compiles only `task.question` + numbered `requested_outputs` (with units, never dataset names or gold values) into `items/tasks.jsonl`, and `quality_check.leakage_terms_found` verifies zero leakage.
2. **Rich, Domain-Realistic `A1` Dataset Matching:**
   - Separating exact `aliases` (credit `1.0`) and `category_members` (`0.5` same-kind credit), version-agnostic matching, `importance` (`core=2x`, `supporting=1x`), and official publisher host comparison matches how AutoClimDS actually resolves datasets across Neptune and SQLite.
3. **Structured `A3` Scoring Separation:**
   - Splitting `results` (`direction`, Kendall-pair `ranking`, `pattern`), `conclusions` (context/variables/relationship), and `numeric` (`stable` vs `sensitive` tolerance bands, with `subjective` excluded from scoring) avoids conflating noisy dataset-version drifts with scientific validity.
4. **Automated Contamination Check (`check_log`):**
   - Scanning `artifacts.log` for the paper's `doi` / `oa_url` (`source_accessed` → `0`) gives concrete auditability alongside `title_seen` warnings.

---

## 2. Suggested Changes & Unification Notes

1. **Support AWS Bedrock as an LLM Judge in `score.py`:**
   - *Observation:* `score.py` currently supports only direct `anthropic` (`ANTHROPIC_API_KEY`) or `openai` (`OPENAI_API_KEY`) SDK clients. AutoClimDS runs entirely on **AWS Bedrock (`boto3`, `us-east-2`)**.
   - *Action taken:* `benchmark_runner.py` supplies a `BedrockJudge` adapter compatible with `score.py`'s `Judge` interface so `A2`, `A3.conclusions`, and `A3.results (pattern)` can be scored using lab AWS Bedrock credentials with no extra API keys.
   - *Suggestion for `climate_bench`:* Upstream a `--judge bedrock:<model_id>` option into `score.py` (and handle Claude 4.7/5 models where `temperature` is deprecated).
2. **Couple Operational Telemetry (`success`, `response_time_sec`, `tokens/cost`, `validation_items_shown`):**
   - *Observation:* `climate_bench` focuses solely on answer quality (`A1/A2/A3`) and does not capture agent runtime errors, timeouts, latency, token cost, or KG link health.
   - *Action taken:* `query_ledger.py` & `metrics_report.py` record both per-item `A1/A2/A3` rubric scores **and** operational metrics, plus a combined quality indicator (`combined_quality_score = 0.8 * benchmark_mean + 0.2 * ops_score`) while continuing to report `A1`, `A2`, `A3` separately as specified.
3. **Standardize Submission Types (`A1.access` & `A3.report` keys):**
   - *Observation:* `gold.jsonl` stores `A1[].access` as `list[str]`, whereas `README.md` shows `"access": "<URL>"` (`str`), and `score.py` supports both (`str | list`). Recommending `list[str]` consistently and explicit string keys `"1".."N"` in `A3.report` removes submission parsing ambiguity.
4. **One Repository Validator for Both Ray's Benchmark Items & Ayon's Unit Tests:**
   - [`tests/shared_item_format.py`](../tests/shared_item_format.py) now validates `benchmark_gold` (`tests/benchmark/gold.jsonl`), `benchmark_submission`, and `unit_test` (`tests/items/core_eval_items.json`) against one unified spec (`python -m unittest tests.test_routine_checks`).
