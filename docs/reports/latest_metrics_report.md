# AutoClimDS System Metrics & Performance Report

- **Generated At:** `2026-12-07T21:38:03Z`
- **Git Commit:** `1aa9374`
- **Ledger Source:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\query_ledger.db`

---

## 1. Executive Summary

| Metric | Value |
| :--- | :--- |
| **Queries Handled** | 26 |
| **Success Rate** | 96.15% (25/26) |
| **Evaluation Pass Rate** | 92.31% (pass=24, partial=1, fail=1) |
| **Response Time (Avg / Median / P95)** | 4.41s / 1.806s / 12.1s |
| **Ledger Link Reachability** | 89.47% (34/38) |
| **Feedback Tickets** | Open: 2 / Closed: 2 |
| **Local KG Datasets / Relationships** | 7 datasets / 107 relationships (100.0% with HTTP links) |

**Live KG Link Probe:** 0/5 reachable (0.0%)

## 2. Breakdown by Initiator

| Initiator | Queries |
| :--- | :---: |
| `developer/tester` | 6 |
| `real user` | 7 |
| `system test` | 13 |

## 3. Breakdown by Dataset / Agent Source

| Source | Queries | Success Rate | Avg Latency | Link Reachability |
| :--- | :---: | :---: | :---: | :---: |
| `CMIP6` | 1 | 0.0% | 15.2s | 50.0% |
| `ERA5` | 2 | 100.0% | 15.505s | 100.0% |
| `FEMA` | 2 | 100.0% | 5.685s | 100.0% |
| `FloodNet` | 1 | 100.0% | 7.88s | 100.0% |
| `FloodSimBench` | 1 | 100.0% | 5.9s | 100.0% |
| `General` | 1 | 100.0% | 0.001s | 0.0% |
| `KG_Health` | 5 | 100.0% | 0.033s | 100.0% |
| `Ledger` | 3 | 100.0% | 0.103s | 0.0% |
| `MRMS` | 1 | 100.0% | 6.95s | 100.0% |
| `NASA_CMR` | 4 | 100.0% | 4.521s | 77.78% |
| `NOAA` | 3 | 100.0% | 1.977s | 83.33% |
| `US311` | 2 | 100.0% | 5.925s | 100.0% |

## 4. Knowledge Graph Coverage

- **SQLite KG Path:** `C:\Users\ayon-\Desktop\AutoClimDS1\autoclimds\Agents\v3\Agents\climate_knowledge_graph.db` (`exists=True`)
- **Stored Datasets:** 7 (`with_links=7`)
- **Dataset Relationships:** 107
- **Simulation Catalog Rows (`simulation_datasets`):** 0
- **Neptune `GRAPH_ID` Configured:** `False`

| Local KG Source | Datasets |
| :--- | :---: |
| `unknown` | 7 |

## 5. Before / After Comparison (`run_tag`)

Comparing **`claude_sonnet_4` (Before)** vs **`claude_sonnet_4_5` (After)**:

| Metric | Before | After | Delta |
| :--- | :---: | :---: | :---: |
| **Queries Handled** | 8 | 17 | +9 |
| **Success Rate** | 87.5% | 100.0% | +12.50 pp |
| **Eval Pass Rate** | 75.0% | 100.0% | +25.00 pp |
| **Avg Response Time** | 10.176s | 1.955s | -8.221s |
| **Link Reachability** | 88.24% | 90.48% | +2.24 pp |
