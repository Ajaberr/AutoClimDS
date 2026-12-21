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

---

## 3. Workflow-DAG Paper Ledger Alignment (`items/ledgers/*_ledger.json`)

> **Updated per Prof. Chen & Ray alignment:** Keeps `TZstats-Columbia/climate_bench` independent from `AutoClimDS`, structures workflows sequentially (**paper & research question → problem scope & sub-questions → data collection → data processing/methodology → results → synthesis**), separates real data (`A1`) from processing (`A2`), and resolves `A3` via task outputs (`produced_by`).

### A1 / A2 / A3 Separation Rules
* **`A1` (Real External Data Only):** Drawn strictly from `shared.raw_data` (`d1..dN`). Derived intermediate artifacts (`processed_data`: `pd1..pdM`, e.g., anomaly grids, linkage matrices, clustered division masks) are **excluded** from `A1` and tracked as processing lineage inside `A2`.
* **`A2` (Data Processing & Methodology):** Captures `analysis_plan`, traversed upstream tasks across `shared.tasks` + `workflows[*].tasks`, `shared.methods` (`m1..mK`), and `processed_data` lineage (`parameters.processed_data_lineage`).
* **`A3` (Results & Conclusions):** Each statement (`c1..cN`) in `workflow.statements` maps to `A3.results` via `produced_by` (linking directly to the analysis task and its transitive `raw_data` + `tasks` chain rather than raw preprocessing tasks), while `workflow.answer` maps to `A3.conclusions` (`supported_by`).

### Observed Findings Testing [`build_benchmark_agent.py`](../Agents/v3/Agents/build_benchmark_agent.py) on `cqa-007_ledger.json`
1. **Multi-Workflow + Cross-Workflow DAG Tracing Works:** `cqa-007_ledger.json` contains `2` research questions (`w1`, `w2`), `4` `raw_data` items (`d1`–`d4`), `11` methods (`m1`–`m11`), `23` tasks (`t1`–`t23`), `10` derived `processed_data` artifacts (`pd1`–`pd10`), `6` sub-questions (`q1`–`q6`), and `24` statements (`c1`–`c24`), compiling into **`34` unit benchmark tasks** (`data_retrieval: 2`, `methodology: 6`, `computation_result: 24`, `synthesis_conclusion: 2`) with `leakage_failures: []`.
2. **Sub-Questions Must Be Scrubbed Before Blind Solving:** `analysis_plan.subquestions` (`q1`, `q4`) and `research_question` can name datasets (`nClimGrid`) or algorithms (`Ward`, `Theil-Sen`); the adapter scrubs product, author, and method identifiers cleanly before emitting `unit_tasks.jsonl`.
3. **Cross-Workflow Intermediate Dependency (`w2 -> pd4`):** `w2` (`t16`) consumes `pd4` generated by `shared.tasks` (`t4` in `w1`). Backward DAG traversal automatically pulls `t1..t4` and `d1` into `w2`'s dependency chain.
4. **Repository Independence (`--tasks-only`, `--submit-only`, `--import-scores`):**
   - `climate_bench` runs `build_benchmark_agent.py --ledger ... --tasks-only` to publish blind `tasks` files (`unit_tasks.jsonl`) without exposing `gold`.
   - `AutoClimDS` runs `benchmark_runner.py --tasks-file <tasks> --submit-only` to emit `answers.jsonl`, and imports external grades back via `--import-scores <score_answers.json>`.
