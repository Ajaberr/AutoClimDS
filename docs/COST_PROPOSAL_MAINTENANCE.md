# Cost Proposal 1 — Detailed Ongoing Sandbox & Maintenance Costs (AutoClimDS `v3`)

> **Purpose:** Provide an itemized, auditable **6- to 12-month AWS cost estimate** separating **graph construction** (occasional) from **front-end & query use** (lean classroom vs. research modes), so leadership can right-size the new sandbox account and set realistic runway budgets.  
> **Target Region:** US East (Ohio) / `us-east-2`  |  **Reference Old Account:** `6820-3346-7946`  
> **Updated:** December 30, 2026  |  **Permission Policy:** `Autoclim-dev`  |  **Prepared for:** Prof. Tian Zheng  |  **Prepared by:** Ayon Roy & Ray Tang  
> **Companion Docs:** [`COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md) | [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) | [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)

---

## 0. Key Pricing, Access & Sizing Assumptions
- **Permission Policy (`Autoclim-dev`):** Base `PowerUser` (`NotAction: [iam:*, cloudtrail:*]`, read-only `budgets:View*`) plus temporary inline policy `TempAutoClimDSStackRoles` scoped to `role/autoclimds-*` (`ecs-tasks`, `neptune-graph`, `codebuild`). **Zero IAM users or permanent access keys.** Full policy & setup gotchas live in [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) Section 2.
- **Claude Bedrock Pricing (`us.` +10% Inference-Profile Premium):**
  - **Haiku 4.5:** `$1.00 / $5.00` base → **`$1.10 / $5.50` per MTok** (**`~$0.033/query`** @ 15K in / 3K out)
  - **Sonnet 5:** `$2.00 / $10.00` base → **`$2.20 / $11.00` per MTok** (**`~$0.099/query`** @ 15K in / 6K out)
  - *(Verified directly in `us-east-2` Bedrock Console; note `Claude Haiku 5.5` is also available at `$0.11 / $0.55` per MTok as a future cost-reduction test option.)*
- **App Task Sizing Caveat:** Old account ran **`4 vCPU × 2` app tasks** (`$224.05/mo` Nov ECS actual). New sandbox runs **`1 vCPU / 4 GB × 1` task** (`$43.47/mo` 24/7). Confirm responsiveness under multi-user classroom load before locking in budget (`+$30.18/mo` for 2 vCPU, `+$90.55/mo` for 4 vCPU).
- **Cost-Allocation Tags:** `Project=AutoClimDS` and `Environment=classroom|research` are applied on all resources; payer-account activation is managed by CUIT.

---

## 1. Executive Summary & Monthly Compute Savings Captured

Following the Dec 27–28, 2026 shutdown of idle compute in the old account (`6820-3346-7946`), the two Neptune services alone — verified at **`$1,418.72/mo` (Nov 2026) and `$1,466.01/mo` (Oct 2026)** in AWS Cost Explorer — are now shut down, along with the AutoClimDS ECS tasks (account-wide ECS billed **`$224.05/mo` in Nov 2026**).

| Shut-Down Resource (Old Account `6820-3346-7946`) | Region | Verified Config | Verified Nov 2026 Actual | Status (Dec 28, 2026) | Ongoing Monthly Cost Now |
| :--- | :---: | :--- | :---: | :---: | :---: |
| **`columbia-library-neptune`** *(Library)* | `us-east-1` | `2 × db.r8g.xlarge` | **`~$1,073 – $1,109 / mo`** *(Oct/Nov delta over baseline)* | Manual snapshot **`cliosnapshot`** saved (`Dec 27, 14:08:23`); Writer, Reader & cluster **deleted** | **`~$0.21–$0.63 / mo`** *(snapshot only)* |
| **`g-i89ayfy7d2`** *(AutoClimDS KG)* | `us-east-2` | `16 m-NCU` (`$0.48/hr` exact) | **`$345.60 – $357.12 / mo`** *(Jun–Aug exact actuals)* | Snapshot saved; deletion protection off; graph **deleted** (Ray approved) | **`~$0.21–$0.63 / mo`** *(snapshot only)* |
| **`AutoClimDS-MCP-Service` + `AutoClimDS-Task-service-qndjc3v8`** *(ECS)* | `us-east-2` | `1` MCP task + **`2 × 4 vCPU` app tasks** | **`$224.05 / mo`** *(total account ECS, Nov 2026)* | Both scaled to **`0/0` Tasks running** | **`$0.00 / mo`** *(AutoClimDS tasks)* |
| **Dormant ALB (`climds-alb-...`)** | `us-east-2` | `1` ALB base (`$0.0225/hr`) | `~$16.43 / mo` *(subset of `$48.64` acct ELB)* | Remains until Dec 31 delete | `~$16.43 / mo` *(drops to `$0` on Dec 31)* |
| **S3 (`s3://autoclimds-simulation-kg/`)** | `us-east-2` | **`6.59 GB` (`157` files verified)** | **`$1.17 / mo`** *(total acct S3, Nov 2026)* | **Backed up off-AWS** w/ SHA-256 manifest | `~$0.15 / mo` *(bucket subset)* |
| **Neptune + ECS Savings Captured** | | | **`~$1,643 / mo` *(Nov billed)*** | | **`~$17–$18 / mo`** *(drops to `~$2–$3/mo` post-ALB)* |

> **Note on Shared Account Charges (`6820-3346-7946`):** Cost Explorer also shows non-Neptune/non-AutoClimDS services — **VPC (`$115–$119/mo`)**, **App Runner (`$60–$63/mo`)**, **additional ELBs (`~$32/mo`)**, **EC2-Other (`$34–$36/mo`)**, **EC2-Instances (`$36.61` in Nov)**, **WAF (`~$7/mo`)**, and **GuardDuty (`~$3.50/mo`)** — some of which belong to **Canvas's climate-resilient app** or shared VPC/NAT infrastructure. Leave those untouched unless an account admin confirms ownership.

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
| **Bedrock — Haiku 4.5** | input / output per 1M tokens | `$1.00` / `$5.00` *(base)* · **`$1.10` / `$5.50` (`us.` +10%)** | `us-east-2` | Classroom & benchmark judge tier (`~$0.033/query` @ 15K in / 3K out) |
| **Bedrock — Sonnet 5** | input / output per 1M tokens | `$2.00` / `$10.00` *(base)* · **`$2.20` / `$11.00` (`us.` +10%)** | `us-east-2` | Research & multi-agent synthesis tier (`~$0.099/query` @ 15K in / 6K out) |

---

## 3. Graph Engine Architecture & Cost Comparison

Separating **graph construction** (occasional batch import) from **graph querying** (daily classroom/research use) is the single largest cost lever:

| Graph Option | Runtime Pattern | Monthly Compute Cost | Monthly Storage Cost | Capabilities & Trade-Offs |
| :--- | :--- | :---: | :---: | :--- |
| **Neptune Analytics 24/7 (`16 m-NCU`)** | Always on (`730 hrs/mo`) | **`$350.40 / mo`** | `~$0.21 / mo` | **Not recommended** for pilots; burns `~$4,205/yr` even when idle. |
| **Neptune Analytics Paused (`16 m-NCU`)** | Paused (`10%` rate) | **`$35.04 / mo`** | `~$0.21 / mo` | Fast resume (~minutes), still costs `~$420/yr` when unused. |
| **On-Demand Neptune Analytics** | Spun up only for KG builds & research (`20–25 hrs/mo` @ `16 m-NCU`) | **`$9.60 – $12.00 / mo`** | `~$0.28–$0.63 / mo` | **Best hybrid for research:** full ~1.48M-node semantic search when needed, `$0` compute when idle. |
| **Zero-Neptune Local SQLite / Open-Source Graph** *(e.g. `SQLite FTS5`)* | Embedded in existing ECS/EFS | **`$0.00 / mo`** *(extra)* | `~$0.01–$1.50 / mo` *(S3/EFS)* | **Best for classroom:** Originally only covered `3,498` stored + `847` simulation datasets (missing ~106K NASA/NOAA nodes). **Updated Dec 30 (`v3` `fee1907`):** `climate_knowledge_graph.db` (`582.5 MB`) now includes all **`106,001` NASA/NOAA nodes, `511,587` links, `1.10M` edges, and FTS5 (`0.5–13 ms`)**. Only **384-d semantic vector similarity & graph rebuilds** remain Neptune-only. |

---

## 4. Detailed Monthly Operating Scenarios (Line-by-Line Formulas)

### Scenario A — Classroom Sandbox (Scheduled Lab Hours, Zero Idle Neptune, Haiku 4.5)
*Assumes UI runs `10 hrs/day × 22 weekdays = 220 hrs/mo` (`DesiredCount=0` nights/weekends). **Sizing & Coverage Note:** Uses `1 vCPU / 4 GB` (down from the old account’s `4 vCPU × 2 tasks` — confirm responsiveness under classroom load during smoke testing before locking in!). Previously, SQLite-only missed ~106K NASA/NOAA nodes; as of Dec 30 (`v3` `fee1907`), those `106,001` nodes + FTS5 index are imported into `climate_knowledge_graph.db` (`582.5 MB`), leaving only **384-d semantic vector search & graph rebuilds** as Neptune-only.*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`1 vCPU, 4 GB`)** | `220 hrs × ($0.04135 + 4 × $0.004548)` = `220 × $0.059542` | **`$13.10`** |
| **ALB (`base + light LCU`)** | `(730 × $0.0225) + (220 × 0.5 × $0.008)` = `$16.43 + $0.88` | **`$17.31`** |
| **S3 Standard (`15 GB`)** | `15 GB × $0.023` *(metadata, `neptune_csvs/`, backups)* | **`$0.35`** |
| **EFS Standard (`5 GB`)** | `5 GB × $0.30` *(`query_ledger.db`, sessions, reports)* | **`$1.50`** |
| **ECR (`4 GB`) + CloudWatch Logs** | `(4 × $0.10) + ~$1.00 logs` | **`$1.40`** |
| **Neptune Snapshots (`2 × ~10 GB`)** | `20 GB × $0.021` *(`AutoClimDS` + `cliosnapshot`)* | **`$0.42`** |
| **Bedrock Haiku 4.5 (`us.` +10%, `300` queries)** | `300 × (15K×$1.10 + 3K×$5.50)/1M` = `300 × $0.033` | **`$9.90`** |
| **Total Monthly — Scenario A (Scheduled)** | | **`~$43.98 / mo`** |

### Scenario B — Classroom Always-On Portal (24/7 UI, Zero Idle Neptune, Haiku 4.5)
*Matches default CloudFormation deployment (`TaskCpu=1024`, `TaskMemory=4096`, `DesiredCount=1` — confirm `1 vCPU / 4 GB` responsiveness vs. old `4 vCPU × 2` during load testing).*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`1 vCPU, 4 GB`, `730 hrs/mo`)** | `730 × $0.059542` *(if `2 vCPU`: `+$30.18/mo`; if `4 vCPU`: `+$90.55/mo`)* | **`$43.47`** |
| **ALB + S3 + EFS + ECR + Logs + Snapshots** | `$17.90 + $0.35 + $1.50 + $1.40 + $0.42` | **`$21.57`** |
| **Bedrock Haiku 4.5 (`us.` +10%, `300–600` queries)** | `300–600 × $0.033` | **`$9.90 – $19.80`** |
| **Total Monthly — Scenario B (24/7 UI)** | | **`~$74.94 – $84.84 / mo`** |

### Scenario C — Research & Benchmark Mode (24/7 UI, On-Demand Neptune, Sonnet 5)
*Supports heavier multi-agent synthesis, `ClimateBench` evaluations, and occasional KG rebuilds (`TaskCpu=2048`, `TaskMemory=4096`).*

| Line Item | Formula | Monthly Cost |
| :--- | :--- | :---: |
| **ECS Fargate (`2 vCPU, 4 GB`, `730 hrs/mo`)** | `730 × (2×$0.04135 + 4×$0.004548)` = `730 × $0.100892` *(or `$22.20` if scheduled)* | **`$73.65`** |
| **ALB + S3 (`20 GB`) + EFS (`10 GB`) + ECR (`6 GB`) + Logs** | `$18.50 + $0.46 + $3.00 + $0.60 + $2.00` | **`$24.56`** |
| **On-Demand Neptune Analytics (`16 m-NCU`, `25 hrs/mo`)** | `(25 × $0.48) + (20 GB × $0.021)` | **`$12.42`** |
| **Bedrock Sonnet 5 (`us.` +10%, `150–300` q) + Haiku judge** | `(150–300 × $0.099) + $3.00 judge` *(15K in / 6K out per query)* | **`$17.85 – $32.70`** |
| **Total Monthly — Scenario C (Research 24/7)** | | **`~$128.48 – $143.33 / mo`** |

> **Empirical Telemetry Anchor:** Verified `query_ledger.py` logs on `v3` recorded **`$1.78` total across `37` queries (`290,278` tokens)** — an observed blended average of **`$0.048/query`**, right between `us.` Haiku 4.5 (`$0.033/query`) and `us.` Sonnet 5 (`$0.099/query`).

---

## 5. Sensitivity Analysis — Query Volume, Model Mix & Class Size

| Monthly Query Volume | All Haiku 4.5 `us.` (`$0.033/q`) | Blended 80% Haiku / 20% Sonnet (`$0.046/q`) | All Sonnet 5 `us.` (`$0.099/q`) | Notes |
| :---: | :---: | :---: | :---: | :--- |
| **100 queries/mo** *(pilot / small lab)* | `$3.30` | `$4.62` | `$9.90` | Minimal variable spend |
| **300 queries/mo** *(1 class, ~15–20 students)* | `$9.90` | `$13.86` | `$29.70` | Baseline Scenario A/B |
| **600 queries/mo** *(1 large class, ~30–40 students)* | `$19.80` | `$27.72` | `$59.40` | High classroom usage |
| **1,500 queries/mo** *(heavy research + multi-run benchmarks)* | `$49.50` | `$69.30` | `$148.50` | Use prompt caching / Haiku judge |

*Optional ECS right-sizing note:* The old account ran **`4 vCPU × 2 tasks`** (`$224.05/mo` total acct ECS). The new sandbox runs **`1 vCPU / 4 GB × 1 task`** (`$43.47/mo` 24/7); verify multi-user responsiveness during smoke testing before locking in final sizing. **`4096 MiB` (`4 GB`) is the recommended minimum** for `BAAI/bge-small-en-v1.5` embeddings + `pandas` multi-year chunked ingestion.

---

## 6. 6-Month & 12-Month Runway Summary & AWS Credit Sizing

| Scenario | Monthly Range | **6-Month Runway** | **12-Month Runway** | Suggested `MonthlyBudgetLimitUsd` |
| :--- | :---: | :---: | :---: | :---: |
| **A. Classroom (Scheduled, `$0` Neptune)** | `~$44 / mo` | **`~$264`** | **`~$528`** | **`$60 / mo`** |
| **B. Classroom (24/7 UI, `$0` Neptune)** | `~$75 – $85 / mo` | **`~$450 – $509`** | **`~$899 – $1,018`** | **`$110 / mo`** |
| **C. Research (24/7 UI + On-Demand KG + Sonnet 5)** | `~$128 – $143 / mo` | **`~$771 – $860`** | **`~$1,542 – $1,720`** | **`$170 / mo`** |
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

## 8. Verified Historical Cost Explorer Actuals (`6820-3346-7946`, Jun–Nov 2026)

Exported directly from **AWS Billing → Cost Explorer (`costs.csv`, unblended costs)**. Total 6-month spend: **`$7,781.29`** (**`$1,296.88/mo`** average; jumped to **`$1,988.67` in Oct** and **`$1,963.81` in Nov** after `columbia-library-neptune` launched Sep 25).

| AWS Service | Jun 2026 | Jul 2026 | Aug 2026 | Sep 2026 | Oct 2026 | Nov 2026 | **6-Mo Total** | Notes |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Amazon Neptune** | `$345.60` | `$357.12` | `$357.12` | `$519.34` | **`$1,466.01`** | **`$1,418.72`** | **`$4,463.91`** | Jun–Aug = `g-i89ayfy7d2` (`16 m-NCU` exact); Oct–Nov adds `columbia-library-neptune` (`~$1,073–$1,109/mo`) |
| **ECS (Fargate)** | `$199.13` | `$208.90` | `$225.76` | `$218.47` | `$225.82` | `$224.05` | **`$1,302.15`** | Account-wide ECS (AutoClimDS tasks scaled to `0/0` Dec 28) |
| **VPC** | `$93.88` | `$100.87` | `$104.09` | `$103.81` | `$119.09` | `$115.08` | **`$636.83`** | Shared NAT Gateway / public IPv4 (check before deleting) |
| **App Runner** | `$60.49` | `$62.52` | `$62.51` | `$60.67` | `$62.51` | `$60.50` | **`$369.19`** | Likely Canvas or another shared app — **do not touch** |
| **Elastic Load Balancing** | `$49.08` | `$50.64` | `$50.27` | `$48.67` | `$50.26` | `$48.64` | **`$297.55`** | Multiple ALBs (`climds-alb` ≈ `$16.43/mo` base) |
| **EC2-Other** | `$34.33` | `$35.41` | `$35.41` | `$34.33` | `$35.60` | `$34.33` | **`$209.40`** | EBS / NAT data transfer |
| **Bedrock (All Claude models + base)** | `$63.29` | `$143.49` | `$110.80` | `$36.38` | `$8.93` | `$7.67` | **`$372.62`** | 6-mo: Sonnet 4 `$180.90`, Sonnet 4.6 `$159.56`, Sonnet 5 `$17.49`, Sonnet 4.5 `$8.51`, Haiku 4.5 `$2.98`, other `$3.26` |
| **EC2-Instances** | `$0.00` | `$0.00` | `$0.00` | `$0.00` | `$0.94` | `$36.61` | **`$37.55`** | Spike in Nov 2026 — verify owner |
| **WAF + GuardDuty** | `$3.69` | `$4.72` | `$10.90` | `$10.77` | `$10.76` | `$10.55` | **`$51.40`** | Account-level security baseline |
| **CloudWatch** | `$0.43` | `$0.86` | `$3.86` | `$4.01` | `$3.94` | `$3.84` | **`$16.94`** | Logs & metrics |
| **S3** | `$1.25` | `$0.83` | `$4.13` | `$1.01` | `$1.23` | `$1.17` | **`$9.62`** | Verified off-AWS `autoclimds-simulation-kg` backup = **`6.59 GB`** |
| **EFS + ECR + KMS + Backup + CF** | `$1.51` | `$3.12` | `$4.92` | `$3.13` | `$3.96` | `$3.00` | **`$19.65`** | EFS actual = only `$0.27–$0.35/mo` in Oct–Nov |
| **Total Billed (incl. credits/data)** | **`$851.75`** | **`$968.08`** | **`$966.44`** | **`$1,042.54`** | **`$1,988.67`** | **`$1,963.81`** | **`$7,781.29`** | Excludes **Dec 2026 MTD** (add once invoice closes) |

*Key Takeaway:* Moving AutoClimDS to a **clean, dedicated sandbox account** avoids inheriting legacy shared VPC/NAT/App Runner charges (`~$225+/mo`), while eliminating continuous Neptune (`$1,419–$1,466/mo` actual) brings the entire project down to **`$41–$154/mo`** depending on Classroom vs. Research mode.

---

## 9. Open Decisions for Prof. Tian & Ray
1. Should the **Classroom** portal run **24/7** (`~$72–$79/mo`) or on a **scheduled class/lab window** (`~$41/mo`)?
2. What target monthly query volume should we lock in for Ray’s **`ClimateBench` / Sonnet 5** runs?
3. Confirm whether **`columbia-library-neptune`'s `cliosnapshot`** should stay retained (`~$0.21–$0.63/mo`) or be archived off AWS later.
4. Confirm whether separate AWS Organizations accounts are available for `AutoClimDS`, `Library`, and `Canvas`.
