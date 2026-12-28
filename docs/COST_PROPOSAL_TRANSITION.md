# Cost Proposal 2 — Detailed Migration & Transition Costs (One-Time Window)

> **Purpose:** Itemize all one-time AWS costs to complete the **export, cleanup, new-account CloudFormation rebuild, and temporary Neptune graph verification** while leaving **Canvas’s climate-resilient app untouched**.  
> **Regions:** `us-east-2` (Ohio — AutoClimDS) & `us-east-1` (N. Virginia — Library cleanup)  
> **Updated:** December 28, 2026  |  **Prepared for:** Prof. Tian Zheng  |  **Prepared by:** Ayon Roy & Ray Tang  
> **Companion Docs:** [`COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md) | [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) | [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)

---

## 1. Old-Account Shutdown Status (`6820-3346-7946`)

| Resource | Region | Status (Dec 28, 2026) | Hourly Billing Stopped? | Verified Monthly Avoided |
| :--- | :---: | :--- | :---: | :---: |
| **`columbia-library-neptune`** (`2 × db.r8g.xlarge`) | `us-east-1` | Manual snapshot **`cliosnapshot`** saved (`Dec 27, 14:08:23`); Writer, Reader & cluster **deleted** | **Yes** | **`~$1,073 – $1,109 / mo`** *(Oct/Nov actual delta)* |
| **`g-i89ayfy7d2`** (`16 m-NCU` Neptune Analytics) | `us-east-2` | Snapshot saved, deletion protection disabled, graph **deleted** (Ray approved; `autoclim-kg` MCP offline) | **Yes** | **`$345.60 – $357.12 / mo`** *(Jun–Aug exact actuals)* |
| **`AutoClimDS-MCP-Service` + `AutoClimDS-Task-service-qndjc3v8`** (ECS) | `us-east-2` | Both scaled to **`0/0` Tasks running** | **Yes** | **Up to `$224.05 / mo`** *(total acct ECS, Nov 2026)* |
| **`climds-alb-...`** (Application Load Balancer) | `us-east-2` | Dormant pending Dec 31 delete after new-account check | Pending Dec 31 | `~$16.43 / mo` *(remaining)* |
| **`s3://autoclimds-simulation-kg/`** | `us-east-2` | **Backed up off-AWS** (`157` files, **`6.59 GB`**, SHA-256 manifest) | N/A | Storage only (`~$0.15/mo`) |
| **Canvas Climate-Resilient App** | Account | **100% Untouched** | N/A | N/A |
| **Total Monthly Neptune + ECS Avoided** | | | | **`~$1,643 / mo`** *(Nov billed actuals)* |

---

## 2. Itemized One-Time Transition Cost Breakdown (`us-east-2`)

| Phase | Service / Activity | Formula / Usage Assumption | Low Est. | Expected | High Est. |
| :--- | :--- | :--- | :---: | :---: | :---: |
| **1. Off-AWS Backup & Cross-Account S3 Copy** | S3 egress (`~5–20 GB`) + `PUT/LIST` requests | First `100 GB/mo` Internet egress = `$0.00`; same-region S3→S3 transfer = `$0.00`; `~20K PUT/LIST` @ `$0.005/1K` | **`$0.10`** | **`$0.40`** | **`$1.00`** |
| **2. Old-Account Final Snapshots** | Manual snapshots (`cliosnapshot` + `g-i89ayfy7d2`, `~10–30 GB` total) | `10–30 GB × $0.021/GB-mo` (1 transition month) | **`$0.21`** | **`$0.42`** | **`$0.63`** |
| **3. New-Account Docker Build & ECR Push** | CodeBuild `BUILD_GENERAL1_MEDIUM` (~10 min) + ECR (`4 GB`) | `10 min × ~$0.01/min` + `4 × $0.10` | **`$0.50`** | **`$0.75`** | **`$1.00`** |
| **4. New-Account Parallel Test Stack (7 Days)** | `1` ECS Fargate task (`1 vCPU, 4 GB`) + `1` ALB + EFS (`5 GB`) + S3 (`15 GB`) | `(168 × $0.0595) + (168 × $0.0225) + $1.50 + $0.35` *(plus LCU/logs)* | **`$15.63`** | **`$16.80`** | **`$18.00`** |
| **5. Temporary Neptune Analytics Import & Validation** | `16 m-NCU` (`4 hrs`) / `16 m-NCU` (`10 hrs`) / `32 m-NCU` (`12 hrs`) | Low: `4 × $0.48` · Exp: `10 × $0.48` · High: `12 × $0.96` *(delete immediately after snapshot & test)* | **`$1.92`** | **`$4.80`** | **`$11.52`** |
| **6. Higher-Memory Import Buffer (If Needed)** | Optional `64 m-NCU` (`$1.92/hr × 6 hrs`) | Applies only if `16–32 m-NCU` hits memory ceiling during bulk OpenCypher import of ~1.48M nodes | **`$0.00`** | **`$0.00`** | **`$11.52`** |
| **7. End-to-End Smoke & Benchmark Tests (Bedrock)** | `10–37` smoke/regression tests (`Haiku 4.5` + `Sonnet 5`) | Anchored to verified `query_ledger.py` actuals (`$1.78` for `37` queries) | **`$1.50`** | **`$2.50`** | **`$5.00`** |
| **Total One-Time Transition Cost** | | | **`~$19.86`** | **`~$25.67`** | **`~$48.67`** |

> **Payback Time:** Stopping old running Neptune & ECS compute (**`~$1,643/mo` verified Nov 2026 actuals**, or `~$55/day`) pays back the entire one-time transition cost (`~$20–$49`) in **less than 1 day** (expected payback **~11 hours**).

---

## 3. Temporary Neptune Analytics Import Sizing Matrix

Because `g-i89ayfy7d2` ran at `16 m-NCU`, start at **`16 m-NCU`** and scale up only if `StartImportTask` reports insufficient memory:

| Graph Size (`m-NCU`) | Active Hourly Rate | 4-Hour Validation Window | 8-Hour Validation Window | 12-Hour Validation Window |
| :---: | :---: | :---: | :---: | :---: |
| **`16 m-NCU`** *(prior prod size)* | `$0.48 / hr` | **`$1.92`** | `$3.84` | `$5.76` |
| **`32 m-NCU`** *(2× headroom)* | `$0.96 / hr` | `$3.84` | `$7.68` | **`$11.52`** |
| **`64 m-NCU`** *(bulk-import safety buffer)* | `$1.92 / hr` | `$7.68` | `$15.36` | `$23.04` |

*Rule:* Always take a snapshot and **delete** the temporary verification graph immediately after the validation query suite passes; keeping a `16 m-NCU` graph running adds `$11.52/day` (`$350.40/mo`).

---

## 4. Residual Monthly Storage (Zero Running Compute)

If the old account snapshots and buckets are retained dormant after Dec 31 ALB deletion:

| Retained Dormant Asset | Size Estimate | Monthly Storage Cost | Notes |
| :--- | :---: | :---: | :--- |
| **`cliosnapshot`** (Library Neptune manual snapshot, `us-east-1`) | `~10–30 GB` | `$0.21 – $0.63 / mo` | Can be restored into a DB cluster if Library resumes |
| **`g-i89ayfy7d2` snapshot** (AutoClimDS Neptune Analytics, `us-east-2`) | `~10–30 GB` | `$0.21 – $0.63 / mo` | Fast restore backup of final KG state |
| **`s3://autoclimds-simulation-kg/`** (`neptune_csvs/` + metadata JSONs) | `~10–20 GB` | `$0.23 – $0.46 / mo` | Public source CSVs & 384-d vectors |
| **Old `AutoclimDS-Storage` EFS** *(until migrated or deleted)* | `~5 GB` | `$1.50 / mo` | `query_ledger.db`, sessions, reports |
| **Total Dormant Archive Storage (Post-ALB Delete)** | | **`~$2.15 – $3.22 / mo`** | **`~$26 – $39 / year`** |

---

## 5. Verification Checklist Before Final Dec 31 Decommission

1. **`DONE` (Dec 27–28):** `cliosnapshot` (`us-east-1`) and `g-i89ayfy7d2` snapshot (`us-east-2`) saved; both Neptune runtimes deleted; both ECS services scaled to `0/0`.
2. **`DONE` (Dec 28):** Off-AWS S3 backup completed to `C:\Users\ayon-\Desktop\autoclimds_s3_backup_2026-12` (**`157` files, `6,594,408,324` bytes / `~6.59 GB`**, SHA-256 verified in `backup_manifest.json`). *Still confirm `ColumbiaLibraryDataGraph` source CSVs/JSONs are backed up outside AWS.*
3. **`PENDING`:** Ray deploys [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml) in the new AWS account, passes `/_stcore/health`, SQLite/CMIP6/ERA5 smoke tests, and temporary Neptune import validation (`StartImportTask` → snapshot → delete graph).
4. **`PENDING (Dec 31)`:** Delete dormant old ECS services (`AutoClimDS-MCP-Service`, `AutoClimDS-Task-service-qndjc3v8`) and `climds-alb-...` (drops the remaining `~$16.43/mo` base ALB fee). Confirm **Canvas’s climate-resilient app** is 100% untouched.
5. **`PENDING (Dec 31+)`:** Confirm in **AWS Billing → Cost Explorer** that daily Neptune & Fargate charges in `6820-3346-7946` dropped to `~$0`.
