# Cost Proposal 1 — Detailed Ongoing Sandbox & Maintenance Costs (AutoClimDS `v3`)

> **Purpose:** Provide an itemized, auditable **6- to 12-month AWS cost estimate** separating **graph construction** (occasional) from **front-end & query use** (lean classroom vs. research modes), so leadership can right-size the new sandbox account and set realistic runway budgets.  
> **Target Region:** US East (Ohio) / `us-east-2`  |  **Reference Old Account:** `6820-3346-7946`  
> **Updated:** December 28, 2026  |  **Prepared for:** Prof. Tian Zheng  |  **Prepared by:** Ayon Roy & Ray Tang  
> **Companion Docs:** [`COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md) | [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) | [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)

---

## 1. Executive Summary & Monthly Compute Savings Captured

Following the Dec 27–28, 2026 shutdown of idle compute in the old account (`6820-3346-7946`), the ongoing list-rate compute burn dropped by **~98.5%** (`~$1,195/mo` → `~$17–$18/mo` while the dormant ALB awaits Dec 31 deletion, and **`~$2.15–$3.22/mo`** dormant archive storage once deleted).

| Shut-Down Resource (Old Account `6820-3346-7946`) | Region | Prior Config | Prior Monthly List Rate | Status (Dec 28, 2026) | Ongoing Monthly Cost Now |
| :--- | :---: | :--- | :---: | :---: | :---: |
| **`columbia-library-neptune`** *(Library)* | `us-east-1` | `2 × db.r8g.xlarge` (`~$0.478/hr` each) | **`~$697.88 / mo`** | Manual snapshot **`cliosnapshot`** saved (`Dec 27, 14:08:23`); Writer, Reader & cluster **deleted** | **`~$0.21–$0.63 / mo`** *(snapshot only)* |
| **`g-i89ayfy7d2`** *(AutoClimDS KG)* | `us-east-2` | `16 m-NCU` (`$0.03/m-NCU-hr` = `$0.48/hr`) | **`~$350.40 / mo`** *(active)* / `$35.04` *(paused)* | Snapshot saved; deletion protection off; graph **deleted** (Ray approved) | **`~$0.21–$0.63 / mo`** *(snapshot only)* |
| **`AutoClimDS-MCP-Service`** *(ECS Fargate)* | `us-east-2` | `1` Fargate task *(est. `1 vCPU, 4 GB`)* | **`~$43.47 / mo`** | Scaled to **`0/0` Tasks running** | **`$0.00 / mo`** |
| **`AutoClimDS-Task-service-qndjc3v8`** *(ECS Fargate)* | `us-east-2` | `2` Fargate tasks *(est. `1 vCPU, 4 GB` each)* | **`~$86.94 / mo`** | Scaled to **`0/0` Tasks running** | **`$0.00 / mo`** |
| **Dormant ALB (`climds-alb-...`)** | `us-east-2` | `1` ALB base (`$0.0225/hr × 730`) | `~$16.43 / mo` | Remains until Dec 31 delete | `~$16.43 / mo` *(drops to `$0` on Dec 31)* |
| **S3 (`s3://autoclimds-simulation-kg/`)** | `us-east-2` | `~10–20 GB` (`neptune_csvs/` + JSONs) | `~$0.23–$0.46 / mo` | Retained until off-AWS archive verified | `~$0.23–$0.46 / mo` |
| **Total Monthly List Run-Rate** | | | **`~$1,195 / mo`** *(if all left running)* | | **`~$17–$18 / mo`** *(drops to `~$2.15–$3.22/mo` post-ALB)* |

> **Audit Caveat — List Rates vs. Billed Actuals:** All figures in this document use official AWS on-demand list pricing (`aws.amazon.com`). Actual December month-to-date billed totals (including historical ECS CPU/memory sizing, EFS GB, EBS/snapshot GB, and CloudWatch log volume) should be reconciled against **AWS Billing → Cost Explorer** (see Section 8 template).

---

## 2. Official AWS Unit Rate Assumptions (`us-east-2` & `us-east-1`)

| Service | Pricing Unit | List Rate | Region | Calculation Basis & Notes |
| :--- | :--- | :---: | :---: | :--- |
| **ECS Fargate — vCPU** | per vCPU-hour | `$0.04135` | `us-east-2` | `730 hrs/mo` (24/7) or `220 hrs/mo` (`10 hrs/day × 22` lab days) |
| **ECS Fargate — Memory** | per GB-hour | `$0.004548` | `us-east-2` | First `20 GB` ephemeral task storage included free |
| **Application Load Balancer** | base/hr + LCU/hr | `$0.0225` + `$0.008` | `us-east-2` | Base = `$16.43/mo`; light classroom traffic ≈ `0.3–1.0 LCU` |
| **Amazon EFS (Standard)** | per GB-month | `$0.30` | `us-east-2` | Persistent `/mnt/efs/data` (`query_ledger.db`, sessions, reports) |
| **Amazon S3 (Standard)** | per GB-month | `$0.023` | `us-east-2` | First `100 GB/mo` Internet egress is **`$0.00`** |
| **Amazon ECR** | per GB-month | `$0.10` | `us-east-2` | Lifecycle policy keeps last `5` images (`autoclimds-stack.yaml`) |
| **CloudWatch Logs** | ingest + storage | `$0.50/GB` + `$0.03/GB` | `us-east-2` | `30-day` retention (`AppLogGroup` in CloudFormation) |
| **Neptune Analytics (Active)** | per m-NCU-hour | `$0.03` | `us-east-2` | `16 m-NCU` = **`$0.48/hr`**, `32 m-NCU` = `$0.96/hr`, `64 m-NCU` = `$1.92/hr` |
| **Neptune Analytics (Paused)** | per m-NCU-hour | `$0.003` *(10%)* | `us-east-2` | `16 m-NCU` paused = `$0.048/hr` (`$35.04/mo`) |
| **Neptune DB (`db.r8g.xlarge`)** | per instance-hour | `~$0.478` | `us-east-1` | Used by retired `columbia-library-neptune` (2 instances = `~$697.88/mo`) |
| **Neptune Snapshot Storage** | per GB-month | `$0.021` | Both | Applies to manual DB snapshots & Neptune Analytics snapshots |
| **Bedrock — Haiku 4.5** | input / output per 1M tokens | `$0.80` / `$4.00` | `us-east-2` | Classroom & benchmark judge tier |
| **Bedrock — Sonnet 5** | input / output per 1M tokens | `$3.00` / `$15.00` | `us-east-2` | Research & multi-agent synthesis tier |

---

## 3. Graph Engine Architecture & Cost Comparison

Separating **graph construction** (occasional batch import) from **graph querying** (daily classroom/research use) is the single largest cost lever:

| Graph Option | Runtime Pattern | Monthly Compute Cost | Monthly Storage Cost | Capabilities & Trade-Offs |
| :--- | :--- | :---: | :---: | :--- |
| **Neptune Analytics 24/7 (`16 m-NCU`)** | Always on (`730 hrs/mo`) | **`$350.40 / mo`** | `~$0.21 / mo` | **Not recommended** for pilots; burns `~$4,205/yr` even when idle. |
| **Neptune Analytics Paused (`16 m-NCU`)** | Paused (`10%` rate) | **`$35.04 / mo`** | `~$0.21 / mo` | Fast resume (~minutes), still costs `~$420/yr` when unused. |
| **On-Demand Neptune Analytics** | Spun up only for KG builds & research (`20–25 hrs/mo` @ `16 m-NCU`) | **`$9.60 – $12.00 / mo`** | `~$0.28–$0.63 / mo` | **Best hybrid for research:** full ~1.48M-node semantic search when needed, `$0` compute when idle. |
| **Zero-Neptune Local SQLite / Open-Source Graph** *(e.g. `SQLite + BGE` or `Neo4j Community`)* | Embedded in existing ECS/EFS | **`$0.00 / mo`** *(extra)* | `~$0.30–$1.50 / mo` *(EFS)* | **Best for classroom:** `climate_knowledge_graph.db` already serves `3,498` observational + `847` simulation datasets (`CMIP6` + `ERA5`) at `$0` Neptune cost. One-time dev effort needed to index remaining ~106K NASA/NOAA nodes locally if full parity is desired. |

---

## 4. Detailed Monthly Operating Scenarios (Line-by-Line Formulas)

### Scenario A — Classroom Sandbox (Scheduled Lab Hours, Zero Idle Neptune, Haiku 4.5)
*Assumes UI runs `10 hrs/day × 22 weekdays = 220 hrs/mo` (`DesiredCount=0` nights/weekends) via EventBridge Scheduler or manual toggle.*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`1 vCPU, 4 GB`)** | `220 hrs × ($0.04135 + 4 × $0.004548)` = `220 × $0.059542` | **`$13.10`** |
| **ALB (`base + light LCU`)** | `(730 × $0.0225) + (220 × 0.5 × $0.008)` = `$16.43 + $0.88` | **`$17.31`** |
| **S3 Standard (`15 GB`)** | `15 GB × $0.023` *(metadata, `neptune_csvs/`, backups)* | **`$0.35`** |
| **EFS Standard (`5 GB`)** | `5 GB × $0.30` *(`query_ledger.db`, sessions, reports)* | **`$1.50`** |
| **ECR (`4 GB`) + CloudWatch Logs** | `(4 × $0.10) + ~$1.00 logs` | **`$1.40`** |
| **Neptune Snapshots (`2 × ~10 GB`)** | `20 GB × $0.021` *(`AutoClimDS` + `cliosnapshot`)* | **`$0.42`** |
| **Bedrock Haiku 4.5 (`300` student queries)** | `300 × (15K×$0.80 + 3K×$4.00)/1M` = `300 × $0.024` | **`$7.20`** |
| **Total Monthly — Scenario A (Scheduled)** | | **`~$41.28 / mo`** |

### Scenario B — Classroom Always-On Portal (24/7 UI, Zero Idle Neptune, Haiku 4.5)
*Matches default CloudFormation deployment (`TaskCpu=1024`, `TaskMemory=4096`, `DesiredCount=1`).*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`1 vCPU, 4 GB`, `730 hrs/mo`)** | `730 × $0.059542` | **`$43.47`** |
| **ALB + S3 + EFS + ECR + Logs + Snapshots** | `$17.90 + $0.35 + $1.50 + $1.40 + $0.42` | **`$21.57`** |
| **Bedrock Haiku 4.5 (`300–600` student queries)** | `300–600 × $0.024` | **`$7.20 – $14.40`** |
| **Total Monthly — Scenario B (24/7 UI)** | | **`~$72.24 – $79.44 / mo`** |

### Scenario C — Research & Benchmark Mode (24/7 UI, On-Demand Neptune, Sonnet 5)
*Supports heavier multi-agent synthesis, `ClimateBench` evaluations, and occasional KG rebuilds (`TaskCpu=2048`, `TaskMemory=4096`).*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`2 vCPU, 4 GB`, `730 hrs/mo`)** | `730 × (2×$0.04135 + 4×$0.004548)` = `730 × $0.100892` *(or `$22.20` if scheduled)* | **`$73.65`** |
| **ALB + S3 (`20 GB`) + EFS (`10 GB`) + ECR (`6 GB`) + Logs** | `$18.50 + $0.46 + $3.00 + $0.60 + $2.00` | **`$24.56`** |
| **On-Demand Neptune Analytics (`16 m-NCU`, `25 hrs/mo`)** | `(25 × $0.48) + (20 GB × $0.021)` | **`$12.42`** |
| **Bedrock Sonnet 5 (`150–300` queries) + Haiku judge** | `(150–300 × $0.135) + $3.00 judge` *(15K in / 6K out per query)* | **`$23.25 – $43.50`** |
| **Total Monthly — Scenario C (Research 24/7)** | | **`~$133.88 – $154.13 / mo`** |

> **Empirical Telemetry Anchor:** Verified `query_ledger.py` logs on `v3` recorded **`$1.78` total across `37` queries (`290,278` tokens)** — an observed blended average of **`$0.048/query`**, right between Haiku 4.5 (`$0.024/query`) and Sonnet 5 (`$0.135/query`).

---

## 5. Sensitivity Analysis — Query Volume, Model Mix & Class Size

| Monthly Query Volume | All Haiku 4.5 (`$0.024/q`) | Blended 80% Haiku / 20% Sonnet (`$0.046/q`) | All Sonnet 5 (`$0.135/q`) | Notes |
| :---: | :---: | :---: | :---: | :--- |
| **100 queries/mo** *(pilot / small lab)* | `$2.40` | `$4.62` | `$13.50` | Minimal variable spend |
| **300 queries/mo** *(1 class, ~15–20 students)* | `$7.20` | `$13.86` | `$40.50` | Baseline Scenario A/B |
| **600 queries/mo** *(1 large class, ~30–40 students)* | `$14.40` | `$27.72` | `$81.00` | High classroom usage |
| **1,500 queries/mo** *(heavy research + multi-run benchmarks)* | `$36.00` | `$69.30` | `$202.50` | Use prompt caching / Haiku judge |

*Optional ECS right-sizing lever:* Scaling `TaskCpu=512, TaskMemory=2048` saves `~$19/mo` on 24/7 Fargate, but **`4096 MiB` (`4 GB`) is the recommended minimum** for `BAAI/bge-small-en-v1.5` embeddings + `pandas` multi-year chunked ingestion.

---

## 6. 6-Month & 12-Month Runway Summary & AWS Credit Sizing

| Scenario | Monthly Range | **6-Month Runway** | **12-Month Runway** | Suggested `MonthlyBudgetLimitUsd` |
| :--- | :---: | :---: | :---: | :---: |
| **A. Classroom (Scheduled, `$0` Neptune)** | `~$41 / mo` | **`~$248`** | **`~$495`** | **`$60 / mo`** |
| **B. Classroom (24/7 UI, `$0` Neptune)** | `~$72 – $79 / mo` | **`~$433 – $477`** | **`~$867 – $953`** | **`$100 / mo`** |
| **C. Research (24/7 UI + On-Demand KG + Sonnet 5)** | `~$134 – $154 / mo` | **`~$803 – $925`** | **`~$1,607 – $1,850`** | **`$180 / mo`** |
| **D. Blended Academic Year (8 mo B + 4 mo C)** | `~$93 – $104 / mo` *(avg)* | — | **`~$1,113 – $1,252`** | **`$120 / mo`** *(alert)* |

---

## 7. Project Workspace Isolation & Cost Governance

| Isolation Model | Pros | Cons | When to Use |
| :--- | :--- | :--- | :--- |
| **Separate AWS Accounts (AWS Organizations)** | Hard IAM/security boundary, separate monthly bills per project (`AutoClimDS`, `Library`, `Canvas`), independent budgets | Requires org admin to provision sub-accounts | **Recommended** if Columbia/LEAP IT permits |
| **Single Account + Tags + Budgets** *(built into `autoclimds-stack.yaml`)* | Ready today via `ProjectName` & `EnvironmentName` tags + `BudgetAlertEmail` (`80%` actual & `100%` forecasted alerts) | Shared account quotas & billing invoice | Best immediate option for pilot phase |

**Guardrails already codified in [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml):**
- `Project` and `Environment` tags on S3, ECR, CloudWatch Logs, EFS, ECS Cluster, ECS Service, ALB, and Task Definition.
- ECR Lifecycle Policy keeping only the **last 5 images** (prevents silent ECR storage creep).
- CloudWatch Log retention capped at **30 days**.
- Optional `AWS::Budgets::Budget` sending alerts at **80% actual** and **100% forecasted** monthly spend.

---

## 8. Cost Explorer Reconciliation Template (Actuals vs. Estimates)

Before finalizing grant/credit requests, record the actual billed figures from **AWS Billing → Cost Explorer (`6820-3346-7946`)** grouped by **Service** and **Region**:

| Service | Dec 2026 MTD Actual ($) | Estimated List Rate ($) | Variance Notes |
| :--- | :---: | :---: | :--- |
| Amazon Neptune (`us-east-1` + `us-east-2`) | `TBD (Console)` | `~$1,048/mo` *(if full month)* | Both runtimes deleted Dec 27–28 |
| Amazon ECS / Fargate (`us-east-2`) | `TBD (Console)` | `~$130/mo` *(3 tasks)* | Scaled to `0/0` Dec 28 |
| Elastic Load Balancing (`us-east-2`) | `TBD (Console)` | `~$16.43/mo` base | Pending Dec 31 delete |
| Amazon S3 / EFS / ECR / CloudWatch | `TBD (Console)` | `~$3–$6/mo` | Storage & logs |
| Amazon Bedrock | `TBD (Console)` | `$1.78` logged *(37 queries)* | Varies with non-ledger tests |

---

## 9. Open Decisions for Prof. Tian & Ray
1. Should the **Classroom** portal run **24/7** (`~$72–$79/mo`) or on a **scheduled class/lab window** (`~$41/mo`)?
2. What target monthly query volume should we lock in for Ray’s **`ClimateBench` / Sonnet 5** runs?
3. Confirm whether **`columbia-library-neptune`'s `cliosnapshot`** should stay retained (`~$0.21–$0.63/mo`) or be archived off AWS later.
4. Confirm whether separate AWS Organizations accounts are available for `AutoClimDS`, `Library`, and `Canvas`.
