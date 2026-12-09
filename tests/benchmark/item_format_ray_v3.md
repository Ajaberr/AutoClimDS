# Item format (v3)

Each benchmark item comes from one published climate paper. The agent receives a **task** and must produce **A1** (data), **A2** (method) and **A3** (results and conclusions). Each part is scored separately against the **gold** answer taken from the paper.

Changes from v2:
- A3 is scored mainly on claims, directions and rankings, as EXP-Bench and DiscoveryBench do.
- Numeric values are scored against the paper's value with a tolerance band (as in ReplicationBench), reported as a separate numbers score.

Files (one JSON object per line):

| File | Contains | Who sees it |
|---|---|---|
| `items/gold.jsonl` | full items (section 1) | scorer only |
| `items/tasks.jsonl` | what the agent sees (the question only), made by `make_tasks.py` | agent |
| `<answers>.jsonl` | agent submissions (section 2) | scorer |

---

## 1. Gold item

### 1.1 Metadata

| Field | Type | Content |
|---|---|---|
| `item_id` | string | e.g. `cqa-001` |
| `source` | object | `doi`, `title`, `authors_short`, `year`, `venue`, `oa_url`, `other_urls` (mirrors such as the PDF host; used by the run-log check) |
| `topic` | list | e.g. `["marine heatwaves"]` |
| `method_type` | string | `statistical_analysis`, `model_training`, `model_evaluation`, `simulation_analysis`, or `mixed` |

### 1.2 `task`

| Field | Type | Content |
|---|---|---|
| `question` | string | One-paragraph research question, written from the title, abstract and conclusions section only, in a separate step that does not see A1, A2 or A3 (the conclusions section often states main findings the abstract leaves out). May state region, phenomenon, variables and time frame in plain words. **Must not** name any dataset, product, model, method, or result. |
| `requested_outputs` | list | What the agent must report, without values: `{key, description, unit, type}`. `type` is `numeric`, `direction`, `ranking`, or `pattern`. |

The agent sees **only the question**. `make_tasks.py` appends the requested outputs to the question as a numbered list, e.g. "Report: (1) Linear trend of regional annual mean air temperature, 1900-2020 [degC/decade]; (2) The four seasons ordered by warming rate, fastest first." `requested_outputs` itself stays in the gold file so the scorer knows which A3 result each number refers to.

Every `requested_outputs.key` has a matching entry in `A3.results`.

### 1.3 `A1`: data

One entry per dataset the analysis uses. Boundaries that only define the study region (country, state or river-basin outlines) are part of `region`, not datasets.

| Field | Type | Content |
|---|---|---|
| `id` | string | `ds1`, `ds2`, ... |
| `name` | string | Product name without version, e.g. `OISST`, `ERA5` |
| `aliases` | list | Other names of the same product |
| `version_in_paper` | string | Recorded, not scored |
| `version_available` | string | Version we can get today, if different (affects numeric tolerance) |
| `category_members` | list | Other products of the same kind; naming one earns 0.5 |
| `role` | string | `reference_observation`, `evaluated_product`, `predictor`, `training_target`, `projection`, or `auxiliary` |
| `importance` | string | `core` or `supporting` |
| `variables` | list | Plain names, e.g. `sea surface temperature` |
| `period` | string | e.g. `1982-2024` |
| `region` | string | Plain words; optional `bbox` `[lon_min, lon_max, lat_min, lat_max]` |
| `temporal_resolution` | string | e.g. `daily` |
| `spatial_resolution` | string | e.g. `0.25 degree`, `station` |
| `access` | list | Official download entry points of the data publisher; any one counts |
| `evidence` | object | `section`, `quote` (at most 40 words) |

`derived_inputs` (optional): quantities that can be computed from the A1 datasets, e.g. an AMO index. Fields: `name`, `derived_from`, `definition`, `evidence`. Not scored as datasets.

### 1.4 `A2`: method

`A2.summary`: one sentence describing the approach.

`A2.decisions`: the design requirements, each a checkable choice the paper **states**. Choices the paper does not state are left out and never scored.

| Field | Type | Content |
|---|---|---|
| `id` | string | `d1`, `d2`, ... |
| `category` | string | `data_preparation`, `method`, `training` (trained models only), `evaluation`, or `significance` |
| `importance` | string | `key` (weight 2) or `minor` (weight 1) |
| `text` | string | The decision in one or two sentences |
| `parameters` | object | Values that define it, e.g. `{"threshold": "90th percentile", "min_duration_days": 5}` |
| `accepted_alternatives` | list | Equally valid choices that earn full credit. Drafted from the literature. |
| `uses` | list | A1 ids |
| `evidence` | object | `section`, `quote` |

### 1.5 `A3`: results and conclusions

**Conclusions are the main target.** `A3.conclusions` lists the paper's main claims. Each claim is split into three parts, which the judge checks separately (the DiscoveryBench approach):

| Field | Type | Content |
|---|---|---|
| `id` | string | `c1`, `c2`, ... |
| `statement` | string | The full claim |
| `context` | string | Where and when it holds (region, season, period, scenario) |
| `variables` | list | The quantities the claim is about |
| `relationship` | string | What the claim says about them (sign, comparison, cause) |
| `supported_by` | list | Result keys |
| `evidence` | object | `section`, `quote` |

`A3.results` lists the results that support the conclusions.

| Field | Type | Content |
|---|---|---|
| `key` | string | Same as `task.requested_outputs.key` when requested |
| `type` | string | `direction`, `ranking`, `pattern`, or `numeric` |
| `quantity` | string | Exact definition: variable, region, period, statistic, unit |
| `direction` | string | `direction` only: `increase`, `decrease`, or `no significant change` |
| `ordering` | list | `ranking` only, largest first |
| `statement` | string | `pattern` only: key features of a map or figure in words |
| `value`, `unit` | number, string | `numeric` only, copied exactly from the paper |
| `numeric_class` | string | `numeric` only. `stable`: a count or year read from a fixed record (e.g. year of the first category 5 storm); `sensitive`: a trend, share, correlation or similar that shifts with data version and processing details; `subjective`: a value the authors chose (e.g. the number of clusters picked by eye), shown but never scored |
| `tolerance`, `tolerance_half` | number | `numeric` only, absolute. Full credit within `tolerance`, half credit within `tolerance_half`. Taken from the paper's uncertainty range when it reports one; otherwise 15% / 40% of the value, or absolute bands for shares, correlations and probabilities; for counts and years, 0-2 |
| `tolerance_basis` | string | Where the bands come from |
| `reproduced` | object | Optional: `{value, data_version, by, date}`, our own recomputation with the data available today, if done |
| `significance` | string | As reported, e.g. `p < 0.05` |
| `depends_on` | list | A1 and A2 ids |
| `source` | string | Figure, table or section |
| `evidence` | object | `section`, `quote` |

Prefer `direction` or `ranking` over `numeric` when the number depends on a superseded data version, on a trained model, or on choices the paper leaves open. Numbers are not recomputed before use: the tolerance bands absorb small differences from data versions, and numbers form their own score so that the other A3 scores do not depend on them.

### 1.6 Quality check

The item must let an agent answer A1, A2 and A3 from the task alone, without giving the answers away. The standard: a domain expert who reads only the task could carry out the study and reach comparable conclusions, even if they chose different but reasonable data or methods.

`quality_check`:

| Field | Check |
|---|---|
| `answerable_data` | For every `core` dataset, the question states its variables, region and period in plain words, so the kind of data needed can be inferred. |
| `answerable_outputs` | Every requested output can be computed from the A1 data. |
| `conclusions_covered` | Every conclusion is supported by at least one requested output. |
| `leakage_terms_found` | Any A1 name or alias, A2 method name or A3 value found in the question or the output descriptions; must be empty. |
| `checked_by`, `passed` | Reviewer, and `true` only if all checks pass. |

An item that fails is revised (question or results) or dropped.

---

## 2. Agent submission

```json
{"item_id": "cqa-001",
 "A1": [{"name": "...", "role": "...", "variables": [], "period": "...", "region": "...",
         "temporal_resolution": "...", "spatial_resolution": "...", "access": "<official URL>"}],
 "A2": {"summary": "...", "steps": ["..."]},
 "A3": {"report": {"<item number, e.g. 1>": "<number | direction | [ordered list] | text>"},
        "results": ["free-text results"],
        "conclusions": ["..."]},
 "artifacts": {"code": "<optional path or URL>", "log": "<optional>"}}
```

---

## 3. Scoring (`score.py`)

| Part | Rule | Judge |
|---|---|---|
| A1 data | Precision / recall / F1 over datasets. Product match (any version) = 1; same-kind product = 0.5; `core` datasets count double in recall. A submitted dataset is matched by name or alias, then by official access URL (same product page); a name still unmatched goes to the judge, which decides whether it is a reference product under another name or a product of the same kind. For each matched dataset, each attribute is scored separately (role, variables, period, region, temporal and spatial resolution, access host); the attribute scores are not averaged. | rules; LLM only for names the rules cannot place |
| A2 method | Each decision 0 / 1 / 2 (2 = same or an accepted alternative; 1 = right idea, different parameter or missing detail). Weighted key 2, minor 1, normalized to 0-1. | LLM |
| A3 conclusions (**main**) | For each claim, the judge checks `context`, `variables` and `relationship`. Supported = all three match (1); partial = relationship right but context or variables partly off (0.5); otherwise 0. | LLM |
| A3 results | `direction`: same direction. `ranking`: share of item pairs in the same order as the reference (one swapped neighbour pair among four items = 0.83; reversed = 0; for two items, right or wrong); an item left out makes its pairs wrong; items are matched by wording, or by the judge when the wording differs. `pattern`: 0 / 1 / 2 by judge. `numeric`: 1 within `tolerance`, 0.5 within `tolerance_half`, else 0, reported as a separate **numbers score**; `subjective` numbers are shown only. | LLM for `pattern` and for results not reported by key |

A3 is reported as three separate scores: conclusions, results (direction, ranking, pattern) and numbers. They are not combined into one A3 score, because any weighting between them would be arbitrary. `--judge none` runs only the rule-based parts and reports the others as null, not 0.

The run log is checked for access to the source paper (as in PaperBench and EXP-Bench). `score.py` reads `runs/logs/<item_id>.log` (`--logs`) or `artifacts.log` in the submission and searches it for the paper's DOI, the DOI suffix and the URLs in `source.oa_url` and `source.other_urls`. A hit marks the item `source_accessed` and every part scores 0. A mention of the title alone (for example in a list of search results) is marked `title_seen` for a person to check, and is not zeroed. A submission without a log is marked `no_log`; `--require-log` scores it 0. The check cannot detect answers the model remembers from training; questions are written to limit that (section 1.6).

Item files do not contain AutoClimDS KG node IDs.

Scores are reported per item. They are not averaged across items.
