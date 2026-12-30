# Cost Proposal 2 — Detailed Migration & Transition Costs (One-Time Window)

> **Purpose:** Itemize all one-time AWS costs to complete the **export, cleanup, new-account CloudFormation rebuild, and temporary Neptune graph verification** while leaving **Canvas’s climate-resilient app untouched**.  
> **Regions:** `us-east-2` (Ohio — AutoClimDS) & `us-east-1` (N. Virginia — Library cleanup)  
> **Updated:** December 30, 2026  |  **Permission Policy:** `Autoclim-dev`  |  **Prepared for:** Prof. Tian Zheng  |  **Prepared by:** Ayon Roy & Ray Tang  
> **Companion Docs:** [`COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md) | [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) | [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)

> **Key Assumptions:** `Autoclim-dev` (Shibboleth SAML `PowerUser` + scoped `role/autoclimds-*` service roles, no IAM users) is used for deployment via CloudShell + CodeBuild (`DesiredCount=0` on initial CloudFormation deploy). Claude Bedrock rates use **`us.` +10% inference-profile pricing** (`Haiku 4.5`: `$1.10/$5.50`, `~$0.033/q`; `Sonnet 5`: `$2.20/$11.00`, `~$0.099/q`). See [`AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) Section 2 for full prerequisites.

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

## 4. Residual Old-Account Storage & Still-Running Infrastructure (`6820-3346-7946`)

### 4A. Pure Dormant Archive Storage (Zero Compute)

| Retained Dormant Asset | Size Estimate | Monthly Storage Cost | Notes |
| :--- | :---: | :---: | :--- |
| **`cliosnapshot`** (Library Neptune manual snapshot, `us-east-1`) | `~10–30 GB` | `$0.21 – $0.63 / mo` | Can be restored into a DB cluster if Library resumes |
| **`g-i89ayfy7d2` snapshot** (AutoClimDS Neptune Analytics, `us-east-2`) | `~10–30 GB` | `$0.21 – $0.63 / mo` | Fast restore backup of final KG state |
| **`s3://autoclimds-simulation-kg/`** (`neptune_csvs/` + metadata JSONs) | `~10–20 GB` | `$0.23 – $0.46 / mo` | Public source CSVs & 384-d vectors |
| **Old `AutoclimDS-Storage` EFS** *(until migrated or deleted)* | `~5 GB` | `$1.50 / mo` | `query_ledger.db`, sessions, reports |
| **Subtotal — Dormant Archive Storage Only** | | **`~$2.15 – $3.22 / mo`** | **`~$26 – $39 / year`** |

### 4B. Remaining Active `us-east-2` Infrastructure (Unless Deleted!)

> **Important Audit Finding:** Scaling ECS to `0/0` and deleting Neptune stopped `~$1,643/mo`, **but the following legacy `us-east-2` resources are still running** in `6820-3346-7946`. **Until these are deleted**, Step 5 (“old-account charges drop to `~$0` in Cost Explorer”) will **not** happen!

| Still-Running Old-Account Resource (`us-east-2`) | Est. Monthly Cost | Notes / Action |
| :--- | :---: | :--- |
| **NAT Gateway** | **`~$32 / mo`** | Confirm ownership before deleting (check shared VPC/Canvas) |
| **4 VPC Endpoints** | **`~$29 / mo`** | Delete only after confirming no active project uses them |
| **Public IPv4 Addresses** | **`~$32 / mo`** | Tied to active ENIs / ALB / NAT / EC2 |
| **AWS WAF** | **`~$7 / mo`** | Review web ACL association |
| **2 EC2 Instances (`bastion` + `t3.medium`)** | **`~$35 – $40 / mo`** | Matches Nov Cost Explorer `EC2-Instances` (`$36.61`) |
| **Dormant ALB (`climds-alb-...`)** | **`~$16.43 / mo`** | Pending Dec 31 delete |
| **Subtotal — Remaining Active `us-east-2` Infra** | **`~$151 – $156 / mo`** | |
| **Combined Old-Account Residual (4A + 4B)** | **`~$154 – $159 / mo`** | **Drops to `~$2–$3/mo` only after 4B cleanup** |

---

## 5. Verification Checklist Before Final Dec 31 Decommission

1. **`DONE` (Dec 27–28):** `cliosnapshot` (`us-east-1`) and `g-i89ayfy7d2` snapshot (`us-east-2`) saved; both Neptune runtimes deleted; both ECS services scaled to `0/0`.
2. **`DONE` (Dec 28–30):** Off-AWS S3 backup completed to `C:\Users\ayon-\Desktop\autoclimds_s3_backup_2026-12` (**all 11/11 prefixes**, incl. `MLModel/` & `StormEventsData/`, SHA-256 verified) + uploaded to new sandbox bucket `autoclimds-databucket-xmveusoekmlf`. *Still confirm `ColumbiaLibraryDataGraph` source CSVs/JSONs are backed up outside AWS.*
3. **`DONE` (Dec 30):** New sandbox (`917866274995`, `us-east-2`) deployed & verified live (`http://autocl-AppLo-32a0Qsj8stbF-919741217.us-east-2.elb.amazonaws.com`, `200 ok`, `Claude Haiku 4.5`, ERA5 & CMIP6 `HTTP 200`, `582.5 MB` 109K SQLite FTS5 DB live at `$0/mo` idle Neptune).
4. **`PENDING (Dec 31 — Admin Audit):** Delete dormant old ECS services (`AutoClimDS-MCP-Service`, `AutoClimDS-Task-service-qndjc3v8`) and `climds-alb-...` (`~$16.43/mo`), **and** review/delete the remaining active `us-east-2` resources in Section 4B (NAT Gateway, 4 VPC endpoints, public IPv4s, WAF, bastion + `t3.medium` EC2s) once confirmed unused by **Canvas’s climate-resilient app**.
5. **`PENDING (Dec 31+):** Confirm in **AWS Billing → Cost Explorer** that old-account `6820-3346-7946` spend drops to **`~$2–$3/mo` archive storage** (or note any Canvas-owned items explicitly left running).
