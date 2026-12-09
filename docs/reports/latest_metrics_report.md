# AutoClimDS System Metrics & Performance Report

- **Generated At:** `2026-12-09T03:22:16Z`
- **Git Commit:** `e285626`
- **Ledger Source:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\query_ledger.db`

---

## 1. Executive Summary

| Metric | Value |
| :--- | :--- |
| **Queries Handled** | 36 |
| **Success Rate** | 75.0% (27/36) |
| **Evaluation Pass Rate** | 66.67% (pass=24, partial=3, fail=9) |
| **Response Time (Avg / Median / P95)** | 21.422s / 6.27s / 70.014s |
| **Ledger Link Reachability** | 82.61% (38/46) |
| **Total Tokens / Est. Cost** | 164,214 tokens / $0.3797 |
| **Feedback Tickets** | Open: 2 / Closed: 2 |
| **Local KG Datasets / Relationships** | 3498 datasets / 107 relationships (100.0% with HTTP links) |

## 2. Breakdown by Initiator

| Initiator | Queries |
| :--- | :---: |
| `developer/tester` | 6 |
| `real user` | 7 |
| `system test` | 23 |

## 3. Breakdown by Dataset / Agent Source

| Source | Queries | Success Rate | Avg Latency | Link Reachability |
| :--- | :---: | :---: | :---: | :---: |
| `CMIP6` | 1 | 0.0% | 15.2s | 50.0% |
| `ERA5` | 5 | 100.0% | 25.459s | 60.0% |
| `FEMA` | 2 | 100.0% | 5.685s | 100.0% |
| `FloodNet` | 1 | 100.0% | 7.88s | 100.0% |
| `FloodSimBench` | 1 | 100.0% | 5.9s | 100.0% |
| `General` | 9 | 11.11% | 62.248s | 0.0% |
| `KG_Health` | 4 | 100.0% | 0.048s | 100.0% |
| `Ledger` | 3 | 100.0% | 0.102s | 0.0% |
| `MRMS` | 1 | 100.0% | 6.95s | 100.0% |
| `NASA_CMR` | 4 | 100.0% | 4.521s | 77.78% |
| `NOAA` | 3 | 100.0% | 1.977s | 83.33% |
| `US311` | 2 | 100.0% | 5.925s | 100.0% |

## 4. Knowledge Graph Coverage

- **SQLite KG Path:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\climate_knowledge_graph.db` (`exists=True`)
- **Stored Datasets:** 3498 (`with_links=3498`)
- **Dataset Relationships:** 107
- **Simulation Catalog Rows (`simulation_datasets`):** 1
- **Neptune `GRAPH_ID` Configured:** `False`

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

- **Items Evaluated:** 10 | **Benchmark Success Rate:** 20.0% | **Avg Response Time:** 65.319s
- **Mean Scores:** `A1 F1=0.742` | `A2=0.133` | `A3 Results=0.000` | `A3 Conclusions=0.000` | `A3 Numbers=0.000` | **Combined Quality=`0.230`**

| Item | A1 F1 | A2 Method | A3 Results | A3 Conclusions | A3 Numbers | Combined | Success | Latency (s) | Log Check |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `cqa-001` | 0.667 | 0.000 | 0.000 | 0.000 | 0.000 | 0.167 | no | 70.15s | `clean` |
| `cqa-002` | 0.889 | 0.000 | 0.000 | 0.000 | 0.000 | 0.202 | no | 70.013s | `clean` |
| `cqa-003` | 0.400 | 0.750 | 0.000 | 0.000 | 0.000 | 0.384 | yes | 32.077s | `clean` |
| `cqa-004` | 1.000 | 0.577 | 0.000 | 0.000 | 0.000 | 0.452 | yes | 60.88s | `clean` |
| `cqa-005` | 0.865 | 0.000 | 0.000 | 0.000 | 0.000 | 0.198 | no | 70.009s | `clean` |
| `cqa-006` | 0.571 | 0.000 | 0.000 | 0.000 | 0.000 | 0.151 | no | 70.014s | `clean` |
| `cqa-007` | 0.500 | 0.000 | 0.000 | 0.000 | — | 0.160 | no | 70.019s | `clean` |
| `cqa-008` | 0.667 | 0.000 | 0.000 | 0.000 | 0.000 | 0.167 | no | 70.007s | `clean` |
| `cqa-009` | 1.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.220 | no | 70.013s | `clean` |
| `cqa-010` | 0.857 | 0.000 | 0.000 | 0.000 | 0.000 | 0.197 | no | 70.004s | `clean` |
