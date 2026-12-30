# AutoClimDS AWS Migration & New-Account Rebuild Guide

> **Goal:** Rebuild **AutoClimDS (`v3`)** cleanly inside a new target AWS account (`us-east-2` Ohio) using [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml), verify the Knowledge Graph on demand, and decommission old AutoClimDS compute without touching **Canvas’s climate-resilient app**.  
> **Companion Docs:** [`docs/COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md) | [`docs/COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md) | [`docs/DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) | [`docs/USER_GUIDE.md`](USER_GUIDE.md)

---

## 1. Current Migration Status Checklist (Updated Dec 28, 2026)
- **Library Neptune (`columbia-library-neptune`, `us-east-1`):** `DONE` — Manual snapshot **`cliosnapshot`** saved (`Available`, `Completed`, `Dec 27, 2026, 14:08:23`); both `db.r8g.xlarge` instances & cluster deleted.
- **AutoClimDS Neptune Analytics (`g-i89ayfy7d2`, `us-east-2`, `16 m-NCU`):** `DONE` — Snapshot saved, deletion protection disabled, and graph deleted (Ray approved; `autoclim-kg` MCP endpoint offline).
- **AutoClimDS ECS Services (`AutoClimDS-Cluster`, `us-east-2`):** `DONE (Paused at 0/0)` — Both `AutoClimDS-MCP-Service` and `AutoClimDS-Task-service-qndjc3v8` scaled to **`0/0` Tasks running**. Dormant ALB (`climds-alb-...`) remains until final Dec 31 delete.
- **AutoClimDS Source Data (`s3://autoclimds-simulation-kg/`):** **`DONE` (Dec 28)** — Backed up off-AWS (`157` files, **`6.59 GB`**, SHA-256 verified in `backup_manifest.json`).
- **New Sandbox Live (`917866274995`, `us-east-2`, Dec 30):** `DONE` — Stack **`autoclimds`** is `CREATE_COMPLETE` (`1/1` ECS task running, `HTTP 200 ok`, Bedrock `Claude Haiku 4.5` verified in `737 ms`, live ERA5 query passed, `$0/mo` idle Neptune).
  - **`AlbUrl`:** `http://autocl-AppLo-32a0Qsj8stbF-919741217.us-east-2.elb.amazonaws.com`
  - **`EcrRepositoryUri`:** `917866274995.dkr.ecr.us-east-2.amazonaws.com/autoclimds-app`
  - **`DataBucketName` (stack):** `autoclimds-databucket-xywzg0spmapk` *(6.1 GB backup in `autoclimds-databucket-xmveusoekmlf`)*
  - **`EfsFileSystemId`:** `fs-067b97b9b84520936`
  - **`NeptuneS3ImportRoleArn`:** `arn:aws:iam::917866274995:role/autoclimds-NeptuneS3ImportRole-IdLOp4JVdYW6`
- **Canvas Climate-Resilient App:** **Do not modify or delete.**

---

## 2. Step 1 — Back Up Old-Account Assets Outside AWS
```bash
# Downloads neptune_csvs/ (~3 GB) + upstream metadata JSONs with SHA-256 manifest
python infra/scripts/export_and_backup.py \
  --bucket autoclimds-simulation-kg \
  --out-dir ./autoclimds_s3_backup_2026-12 \
  --no-sign-request
```
*(Optional, if live writes occurred in `g-i89ayfy7d2` after the last CSV upload: run `--snapshot-graph-id g-i89ayfy7d2 --snapshot-name autoclimds-final-2026-12` and/or `--export-graph-id`.)*

Also copy `query_ledger.db`, `user_config.json`, and `sessions/` from the old EFS mount (`/mnt/efs/data`) if preserving historical portal sessions/logs.

---

## 3. Step 2 — Deploy the CloudFormation Stack in the New AWS Account
Deploy [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml) in **`us-east-2`** (CLI or AWS Console → CloudFormation → Create stack):

```bash
aws cloudformation deploy \
  --region us-east-2 \
  --stack-name autoclimds-v3 \
  --template-file infra/cloudformation/autoclimds-stack.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    ProjectName=AutoClimDS \
    EnvironmentName=classroom \
    VpcId=<TARGET_VPC_ID> \
    PublicSubnetIds=<SUBNET_1>,<SUBNET_2> \
    PrivateOrEfsSubnetIds=<SUBNET_1>,<SUBNET_2> \
    DataBucketName=<UNIQUE_NEW_S3_BUCKET> \
    TaskCpu=1024 \
    TaskMemory=4096 \
    DesiredCount=1 \
    BedrockModelId=us.anthropic.claude-haiku-4-5-20251001-v1:0 \
    AdminPassword=<STRONG_ADMIN_PASSWORD> \
    MonthlyBudgetLimitUsd=100 \
    BudgetAlertEmail=<TEAM_EMAIL>
```
Save the stack **Outputs**: `AlbUrl`, `EcrRepositoryUri`, `DataBucketName`, `EfsFileSystemId`, `EcsClusterName`, `EcsServiceName`, and `NeptuneS3ImportRoleArn`.

> **Important Setup Lessons Learned (Dec 29–30, 2026):**
> - Set **`DesiredCount=0`** on the *initial* CloudFormation deploy (before the first image is pushed to ECR) so `AppService` never hangs waiting for an empty ECR repo; flip `0 → 1` right after pushing the image.
> - **Brand-new AWS accounts** need the one-time ECS service-linked role (`aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com`) and the one-time **Anthropic Bedrock use-case form** (via Playground).
> - **Columbia SAML / Shibboleth sandboxes** have no `awsapps.com` `aws configure sso` URL — use **CodeBuild** (`autoclimds-codebuild-role` with `iam:PassRole` allowing `codebuild.amazonaws.com`) + **CloudShell** instead of local keys.
> - **`climate_knowledge_graph.db` (`15.88 MB`) is gitignored** — upload it directly to S3/EFS so the new container has it. To achieve full ~106K NASA/NOAA parity at **`$0/mo` Neptune cost**, run:
>   ```bash
>   python infra/scripts/import_neptune_csvs_to_sqlite.py \
>     --csv-dir ./autoclimds_s3_backup_2026-12/neptune_csvs \
>     --db-path Agents/v3/Agents/climate_knowledge_graph.db \
>     --with-links --with-edges
>   ```
>   This populates `stored_datasets`, `dataset_relationships`, and the `stored_datasets_fts` FTS5 index (queried automatically by `search_datasets_by_keywords` and `get_dataset_relationships` when Neptune is off).

> **Cost-Saving Tips:**
> - Set `DesiredCount=0` between semesters/idle weeks to drop ECS Fargate cost to `$0`.
> - Use `us.anthropic.claude-haiku-4-5-20251001-v1:0` for classroom pilots and switch to `us.anthropic.claude-sonnet-5` only for research/benchmarks.
> - Leave `GraphId=""` when running strictly in local SQLite + live-API mode (`$0` Neptune cost).

---

## 4. Step 3 — Upload Data to the New S3 Bucket & Push the Container Image
```bash
# 1. Upload backed-up metadata & neptune_csvs/
aws s3 sync ./autoclimds_s3_backup_2026-12/ s3://<UNIQUE_NEW_S3_BUCKET>/ --exclude "backup_manifest.json"

# 2. Build & push Docker image (from Agents/v3/ — NEVER include .env or secrets.toml)
aws ecr get-login-password --region us-east-2 | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.us-east-2.amazonaws.com
docker build --platform linux/amd64 -t <ECR_REPOSITORY_URI>:latest Agents/v3/
docker push <ECR_REPOSITORY_URI>:latest

# 3. Trigger ECS rollout
aws ecs update-service --region us-east-2 --cluster <ECS_CLUSTER_NAME> --service <ECS_SERVICE_NAME> --force-new-deployment
```

---

## 5. Step 4 — Temporary On-Demand Neptune Analytics Import & Validation
Only spin up Neptune Analytics when validating the full ~1.48M-node graph or running a KG rebuild:
```bash
# Create temporary 16 m-NCU (or higher if memory requires) graph & import CSVs
aws neptune-graph create-graph --region us-east-2 --graph-name autoclimds-kg-verify --provisioned-memory 16
aws neptune-graph start-import-task --region us-east-2 \
  --graph-identifier <NEW_GRAPH_ID> \
  --source s3://<UNIQUE_NEW_S3_BUCKET>/neptune_csvs/ \
  --format CSV \
  --role-arn <NEPTUNE_S3_IMPORT_ROLE_ARN>
```
1. Wait for import completion (`aws neptune-graph get-import-task`).
2. Save a snapshot (`python infra/scripts/export_and_backup.py --snapshot-graph-id <NEW_GRAPH_ID> --snapshot-name autoclimds-verified-v3`).
3. Verify queries against the graph, then **delete or pause** the running graph if continuous Neptune runtime is not required.

---

## 6. Step 5 — Validate Rebuild Before Cutting Over
1. **Health Check:** `curl http://<ALB_URL>/_stcore/health` → expect `200 ok`.
2. **Unit Test Suite:** `python -m unittest discover -s tests -v` → expect all tests `OK`.
3. **UI Smoke Test:** Sign in at `http://<ALB_URL>`, run one **ERA5**, one **CMIP6**, and one **NASA/NOAA** query (confirm links & downloads work).
4. **Old-Account Final Cleanup (Dec 31, Only After Ray Signs Off):**
   - `g-i89ayfy7d2` and `columbia-library-neptune` are already snapshotted & deleted, and both ECS services are scaled to `0/0`.
   - Delete the two dormant `0/0` ECS services (`AutoClimDS-MCP-Service`, `AutoClimDS-Task-service-qndjc3v8`) and old `climds-alb-...` in account `6820-3346-7946` (`us-east-2`) to eliminate the remaining `~$16.43/mo` base ALB fee.
   - Confirm **`Canvas`'s climate-resilient app** remains completely untouched.
   - Verify in **Billing → Cost Explorer** that daily Neptune & ECS charges drop to `~$0`.

---

## 7. Quick Cost Reference (See Detailed Proposals)
- **Ongoing Maintenance ([`COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md)):**
  - Old idle compute shut down (Dec 27–28): Neptune actuals **`$1,418.72–$1,466.01/mo`** (Oct–Nov Cost Explorer) + ECS (`$224.05/mo` acct total, old app ran `4 vCPU × 2 tasks`) stopped. Residual old-account infra still running (`NAT`, `4 VPC endpoints`, `public IPv4`, `WAF`, `2 EC2s`, `ALB`) totals **`~$151–$156/mo`** until audited/deleted (storage alone is `~$2.15–$3.22/mo`).
  - **Scenario A (Classroom Scheduled, Haiku `us.` +10%):** `~$44/mo` (`~$264` / 6 mo, `~$528` / 12 mo).
  - **Scenario B (Classroom 24/7, Haiku `us.` +10%):** `~$75–$85/mo` (`~$450–$509` / 6 mo, `~$899–$1,018` / 12 mo).
  - **Scenario C (Research 24/7 + On-Demand Neptune + Sonnet 5 `us.` +10%):** `~$128–$143/mo` (`~$771–$860` / 6 mo, `~$1,542–$1,720` / 12 mo).
- **One-Time Transition ([`COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md)):**
  - Total one-time migration & temporary Neptune validation: **`~$19.86 – $48.67`** (expected `~$25.67`, payback **`< 1 day`**).
