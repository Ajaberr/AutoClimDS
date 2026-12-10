# AutoClimDS System Metrics & Performance Report

- **Generated At:** `2026-12-10T16:41:33Z`
- **Git Commit:** `5e61dce`
- **Ledger Source:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\query_ledger.db`

---

## 1. Executive Summary

| Metric | Value |
| :--- | :--- |
| **Queries Handled** | 37 |
| **Success Rate** | 97.3% (36/37) |
| **Evaluation Pass Rate** | 86.49% (pass=32, partial=4, fail=1) |
| **Response Time (Avg / Median / P95)** | 56.724s / 6.42s / 226.473s |
| **Ledger Link Reachability** | 80.49% (66/82) |
| **Total Tokens / Est. Cost** | 290,278 tokens / $1.7809 |
| **Feedback Tickets** | Open: 2 / Closed: 2 |
| **Local KG Datasets / Relationships** | 3498 datasets / 107 relationships (100.0% with HTTP links) |

## 2. Breakdown by Initiator

| Initiator | Queries |
| :--- | :---: |
| `developer/tester` | 6 |
| `real user` | 7 |
| `system test` | 24 |

## 3. Breakdown by Dataset / Agent Source

| Source | Queries | Success Rate | Avg Latency | Link Reachability |
| :--- | :---: | :---: | :---: | :---: |
| `CMIP6` | 2 | 50.0% | 16.611s | 66.67% |
| `ERA5` | 8 | 100.0% | 117.327s | 68.0% |
| `FEMA` | 2 | 100.0% | 5.685s | 100.0% |
| `FloodNet` | 1 | 100.0% | 7.88s | 100.0% |
| `FloodSimBench` | 1 | 100.0% | 5.9s | 100.0% |
| `General` | 1 | 100.0% | 0.001s | 0.0% |
| `KG_Health` | 4 | 100.0% | 0.048s | 100.0% |
| `Ledger` | 3 | 100.0% | 0.102s | 0.0% |
| `MRMS` | 1 | 100.0% | 6.95s | 100.0% |
| `NASA_CMR` | 4 | 100.0% | 4.521s | 77.78% |
| `NOAA` | 3 | 100.0% | 1.977s | 83.33% |
| `US311` | 7 | 100.0% | 152.904s | 80.95% |

## 4. Knowledge Graph Coverage

- **SQLite KG Path:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\climate_knowledge_graph.db` (`exists=True`)
- **Stored Datasets:** 3498 (`with_links=3498`)
- **Dataset Relationships:** 107
- **Simulation Catalog Rows (`simulation_datasets`):** 847
- **Neptune `GRAPH_ID` Configured:** `True`

| Local KG Source | Datasets |
| :--- | :---: |
| `FloodNet` | 2929 |
| `FloodSimBench` | 41 |
| `MRMS` | 17 |
| `NOAA_ONESTOP` | 5 |
| `POCLOUD` | 1 |
| `SCIOPS` | 1 |
| `US311` | 504 |

## 5. Before / After Comparison (`run_tag`)

Comparing **`claude_sonnet_4` (Before)** vs **`claude_sonnet_4_5` (After)** *(scope: `real user + developer/tester`)*:

| Metric | Before | After | Delta |
| :--- | :---: | :---: | :---: |
| **Queries Handled** | 8 | 5 | -3 |
| **Success Rate** | 87.5% | 100.0% | +12.50 pp |
| **Eval Pass Rate** | 75.0% | 100.0% | +25.00 pp |
| **Avg Response Time** | 10.176s | 6.492s | -3.684s |
| **Link Reachability** | 88.24% | 100.0% | +11.76 pp |
| **Total Tokens / Est. Cost** | 22,580 ($0.1203) | 24,350 ($0.1313) | +1770 tok / $+0.0110 |

## 6. Climate Benchmark Baseline (`A1` / `A2` / `A3` + Operational Metrics)

- **Items Evaluated:** 10 | **Benchmark Success Rate:** 100.0% | **Avg Response Time:** 196.276s
- **Mean Scores:** `A1 F1=0.653` | `A2=0.538` | `A3 Results=0.583` | `A3 Conclusions=0.542` | `A3 Numbers=0.093` | **Combined Quality=`0.591`**

| Item | A1 F1 | A2 Method | A3 Results | A3 Conclusions | A3 Numbers | Combined | Success | Latency (s) | Log Check |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `cqa-001` | 0.800 | 0.857 | 0.200 | 0.000 | 0.000 | 0.497 | yes | 286.55s | `clean` |
| `cqa-002` | 0.471 | 0.464 | 0.500 | 0.250 | 0.000 | 0.470 | yes | 117.758s | `clean` |
| `cqa-003` | 1.000 | 0.607 | 0.625 | 0.500 | 0.000 | 0.637 | yes | 231.564s | `clean` |
| `cqa-004` | 0.800 | 0.462 | 0.700 | 0.750 | 0.000 | 0.634 | yes | 206.923s | `clean` |
| `cqa-005` | 0.533 | 0.893 | 0.875 | 0.875 | 0.000 | 0.708 | yes | 162.576s | `clean` |
| `cqa-006` | 0.667 | 0.208 | 0.800 | 0.875 | 0.500 | 0.688 | yes | 204.246s | `clean` |
| `cqa-007` | 0.400 | 0.321 | 0.500 | 0.500 | — | 0.544 | yes | 186.193s | `clean` |
| `cqa-008` | 0.500 | 0.467 | 0.000 | 0.000 | 0.000 | 0.355 | yes | 129.196s | `clean` |
| `cqa-009` | 0.500 | 0.567 | 0.750 | 1.000 | 0.000 | 0.651 | yes | 226.473s | `clean` |
| `cqa-010` | 0.857 | 0.536 | 0.875 | 0.667 | 0.333 | 0.723 | yes | 211.278s | `clean` |
