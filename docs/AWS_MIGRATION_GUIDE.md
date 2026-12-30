# AutoClimDS AWS Migration & New-Account Rebuild Guide

> **Goal:** Rebuild **AutoClimDS (`v3`)** cleanly inside a new target AWS account (`us-east-2` Ohio) using [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml), run at **`$0/mo` idle Neptune cost** via the 109K-dataset SQLite FTS5 knowledge graph, and decommission old AutoClimDS compute without touching **Canvas’s climate-resilient app**.  
> **Updated:** December 30, 2026  |  **Permission Policy:** `Autoclim-dev` (SSO/SAML `PowerUser` + scoped service roles)  
> **Companion Docs:** [`docs/COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md) | [`docs/COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md) | [`docs/DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) | [`docs/USER_GUIDE.md`](USER_GUIDE.md)

---

## 1. Current Migration Status (Dec 30, 2026)
- **Old Account (`6820-3346-7946`) Shutdown:**
  - `columbia-library-neptune` (`us-east-1`, `2 × db.r8g.xlarge`): **`DONE`** — Manual snapshot **`cliosnapshot`** saved (`Dec 27, 2026, 14:08:23`); both instances & cluster deleted.
  - `g-i89ayfy7d2` (`us-east-2`, `16 m-NCU` Neptune Analytics): **`DONE`** — Snapshot saved, deletion protection disabled, graph deleted (`autoclim-kg` MCP offline).
  - `AutoClimDS-Cluster` ECS (`us-east-2`): **`DONE (Paused at 0/0)`** — `AutoClimDS-MCP-Service` and `AutoClimDS-Task-service-qndjc3v8` scaled to `0/0`.
  - **Still-running legacy `us-east-2` infra (audit before Dec 31 close-off):** NAT Gateway (`~$32/mo`), 4 VPC endpoints (`~$29/mo`), public IPv4 (`~$32/mo`), WAF (`~$7/mo`), 2 EC2 instances (`bastion` + `t3.medium`, `~$35–$40/mo`), and dormant ALB (`climds-alb-...`, `~$16.43/mo`). See [`COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md) Section 4B.
- **Off-AWS & S3 Backups (All `11/11` Prefixes):** **`DONE`** — `157` files (`6.59 GB`, SHA-256 verified) + `MLModel/predictions/cmr_dataset_predictions.csv` (`66.52 MB`) + `StormEventsData/storm_events_consolidated.csv` (`42.27 MB`) + unified **`climate_knowledge_graph.db`** (`582.5 MB`, `109,492` datasets, FTS5 `0.5–13 ms`).
- **New Sandbox Live (`917866274995`, `us-east-2`):** **`DONE`** — Stack **`autoclimds`** is `CREATE_COMPLETE` (`PRIMARY | COMPLETED | 1/1`, `HTTP 200 ok`, Admin login + `Claude Haiku 4.5` + ERA5 + CMIP6 `HTTP 200` verified, `$0/mo` idle Neptune, `v3` commit `fee1907` deployed):
  - **`AlbUrl`:** `http://autocl-AppLo-32a0Qsj8stbF-919741217.us-east-2.elb.amazonaws.com`
  - **`EcrRepositoryUri`:** `917866274995.dkr.ecr.us-east-2.amazonaws.com/autoclimds-app`
  - **`DataBucketName` (stack):** `autoclimds-databucket-xywzg0spmapk` *(active `DataBucket`, contains `climate_knowledge_graph.db` `582.5 MB`)*
  - **`BackupBucket`:** `autoclimds-databucket-xmveusoekmlf` *(complete `11/11` prefix backup + `climate_knowledge_graph.db`)*
  - **`EfsFileSystemId`:** `fs-067b97b9b84520936`
  - **`NeptuneS3ImportRoleArn`:** `arn:aws:iam::917866274995:role/autoclimds-NeptuneS3ImportRole-IdLOp4JVdYW6`
- **Canvas Climate-Resilient App:** **Do not modify or delete.**

---

## 2. Prerequisites, Assumptions & `Autoclim-dev` Permission Policy

### Environment Assumptions (Must Know Before Starting)
1. **Authentication (Shibboleth SAML — No IAM Users):** Columbia sandbox accounts (`917866274995`) use **Shibboleth SAML → CAS + Duo** straight into the Console. There are **no IAM users**, **no permanent `AKIA...` keys**, and **no `awsapps.com` `aws configure sso` start URL**. Use **AWS CloudShell (`>_`)** in **`us-east-2`** + **AWS CodeBuild** instead of local CLI credentials.
2. **Region:** Always verify the top-right AWS Console region is **United States (Ohio) `us-east-2`** before deploying CloudFormation, S3, ECR, CodeBuild, ECS, or Bedrock. *(Switching regions accidentally causes subnet errors or orphaned stacks.)*
3. **VPC Networking:** Default VPC must have **DNS hostnames enabled**, **DNS resolution enabled**, an Internet Gateway attached, and **at least 2 public subnets in different AZs** (e.g., `vpc-0ebfde1085526dc32` with `subnet-022dd43a166077732` + `subnet-04361e901596a876d`).
4. **One-Time Brand-New Account Prerequisites:**
   - **ECS service-linked role** *(Admin runs once in CloudShell)*:
     ```bash
     aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com
     ```
   - **Anthropic Bedrock use-case details form** *(once per account, unlocks all Anthropic models)*: Open **Bedrock → Playground → Claude Haiku 4.5** → send `"hi"` → submit the one-time form (*Columbia University / Education & Research / Internal users / AutoClimDS academic research & classroom assistant*).
5. **External Data Tokens (User/Session-Level, NOT AWS Keys):** Discovery/catalog queries (ERA5, CMIP6, NASA/NOAA metadata) work with **zero tokens**. Raw file downloads (NOAA CDO, NASA Earthdata, Copernicus CDS) reuse each user’s existing free tokens pasted into the app’s bottom-left **Configuration** panel.
6. **Cost Allocation Tags:** Every resource in `autoclimds-stack.yaml` is already tagged **`Project=AutoClimDS`** and **`Environment=classroom|research`**. Activating tags for Cost Explorer billing breakdowns happens at **Columbia’s CUIT payer account level** (not inside `917866274995`).
7. **Budgets Permission:** `Autoclim-dev` / `PowerUser` only includes `budgets:View*` (read-only). **Leave `BudgetAlertEmail` blank** when deploying as `Autoclim-dev` (or ask Admin to create the monthly Budget alert).

### `Autoclim-dev` Permission Policy (Scoped Service Roles Only)
Base `PowerUser` excludes `iam:*` and `cloudtrail:*` via `NotAction`. **Zero IAM users or access keys are created.** The 3 stack roles (`EcsExecutionRole`, `EcsTaskRole`, `NeptuneS3ImportRole`) plus `autoclimds-codebuild-role` are all **IAM service roles** scoped strictly to `role/autoclimds-*`. Attach this inline policy temporarily during initial stack/CodeBuild setup, then remove it if desired:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AutoClimDSServiceRoles",
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole",
        "iam:GetRole",
        "iam:TagRole",
        "iam:AttachRolePolicy",
        "iam:PutRolePolicy",
        "iam:DetachRolePolicy",
        "iam:DeleteRolePolicy",
        "iam:DeleteRole"
      ],
      "Resource": "arn:aws:iam::917866274995:role/autoclimds-*"
    },
    {
      "Sid": "PassAutoClimDSServiceRoles",
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:aws:iam::917866274995:role/autoclimds-*",
      "Condition": {
        "StringEquals": {
          "iam:PassedToService": [
            "ecs-tasks.amazonaws.com",
            "neptune-graph.amazonaws.com",
            "codebuild.amazonaws.com"
          ]
        }
      }
    }
  ]
}
```
> *Note:* In SSO/Console UIs (CloudFormation Step 3, CodeBuild create screen), you may see a harmless red `iam:ListRoles` warning because listing all account roles is omitted for least privilege. Leave optional existing-role dropdowns blank or use CloudShell.

---

## 3. Step 1 — Back Up All `11/11` Old-Account S3 Prefixes Off AWS
`infra/scripts/export_and_backup.py` (`v3` commit `2e19453`) now includes all **11 top-level prefixes** (`neptune_csvs/`, `NasaCMRData/`, `NOAAData/`, `CMIP6Data/`, `ERA5Data/`, `FloodNetData/`, `FloodSimBenchData/`, `MRMSData/`, `US311Data/`, **`MLModel/`**, and **`StormEventsData/`**):

```bash
python infra/scripts/export_and_backup.py \
  --bucket autoclimds-simulation-kg \
  --out-dir ./autoclimds_s3_backup_2026-12 \
  --no-sign-request
```
- **Cross-account public S3 copy tip:** When copying from `s3://autoclimds-simulation-kg/` inside CloudShell without `s3:GetObjectTagging` permission, pass **`--copy-props none`**:
  ```bash
  aws s3 cp --copy-props none \
    s3://autoclimds-simulation-kg/MLModel/predictions/cmr_dataset_predictions.csv \
    s3://<BACKUP_BUCKET>/MLModel/predictions/cmr_dataset_predictions.csv
  ```
- **Verify integrity:** Check `backup_manifest.json` (`MISSING=0`, `BAD_SIZE=0`, `BAD_SHA256=0`).
- **Library data:** Confirm `ColumbiaLibraryDataGraph` source CSVs/JSONs are also archived outside AWS alongside `cliosnapshot` (`us-east-1`).

---

## 4. Step 2 — Build the Full 109K-Dataset SQLite KG (`$0/mo` Neptune Parity)
`climate_knowledge_graph.db` is **gitignored** (not baked into GitHub/CodeBuild images). Before our Dec 30 update, SQLite-only covered only `3,498` stored + `847` simulation datasets (missing ~106K NASA/NOAA nodes). Run the importer once to build full keyword-search parity at **`$0/mo` Neptune**:

```bash
python infra/scripts/import_neptune_csvs_to_sqlite.py \
  --csv-dir ./autoclimds_s3_backup_2026-12/neptune_csvs \
  --db-path ./climate_knowledge_graph.db \
  --with-links --with-edges
```
- **Verified output (31s):** `582.5 MB` single file · **`109,492` datasets** (`106,001` imported + existing rows preserved) · **`511,587` links** · **`1,104,272` relationships** · **`109,492` FTS5 rows** · **`0.5–13 ms` query latency**.
- **Remaining Neptune-only features:** 384-d semantic vector similarity search and full OpenCypher graph rebuilds.
- **Auto-download:** Upload the `.db` file to `s3://<DataBucketName>/climate_knowledge_graph.db`. On first local lookup, `_ensure_sqlite_kg_db()` in `Agents/v3/Agents/nasa_cmr_data_acquisition_agent.py` automatically downloads it once (atomic `.tmp` → rename) if missing or `< 100 MB`.

---

## 5. Step 3 — Deploy CloudFormation (`DesiredCount=0` First!)
Deploy [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml) in **`us-east-2` (Ohio)** — **stack name MUST be `autoclimds`** so auto-generated roles match `role/autoclimds-*`:

- **Critical:** Set **`DesiredCount=0`** on the *initial* deploy (before the first Docker image is pushed to ECR). Setting `DesiredCount=1` before pushing causes `AppService` to hang ~2 hours and roll back with `NotStabilized`.
- **Leave `BudgetAlertEmail` blank** when deploying under `Autoclim-dev` (`budgets:View*` only).
- **Select BOTH subnets** in **both** `PublicSubnetIds` and `PrivateOrEfsSubnetIds` (avoid `Fn::Select index 1` error).
- **Check** `I acknowledge that AWS CloudFormation might create IAM resources` → **Submit** (`CREATE_COMPLETE` in ~2–3 min).
- Save all 7 **Outputs**: `AlbUrl`, `DataBucketName`, `EcrRepositoryUri`, `EcsClusterName`, `EcsServiceName`, `EfsFileSystemId`, `NeptuneS3ImportRoleArn`.

> **Rollback tip:** If a failed stack gets stuck in `ROLLBACK_FAILED` because `DataBucket` isn't empty, run `aws cloudformation delete-stack --region us-east-2 --stack-name autoclimds` once, then `aws cloudformation delete-stack --region us-east-2 --stack-name autoclimds --retain-resources DataBucket` to keep your uploaded S3 data safe.

---

## 6. Step 4 — Upload S3 Data & Build/Push Container via CodeBuild
Run in **AWS CloudShell (`us-east-2`)**:

```bash
# 1. Create CodeBuild service role (once; requires `autoclimds-*` + `codebuild.amazonaws.com` in Autoclim-dev)
aws iam create-role --role-name autoclimds-codebuild-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"codebuild.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam attach-role-policy --role-name autoclimds-codebuild-role --policy-arn arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryPowerUser
aws iam attach-role-policy --role-name autoclimds-codebuild-role --policy-arn arn:aws:iam::aws:policy/CloudWatchLogsFullAccess

# 2. Create CodeBuild project (builds Agents/v3/ directly from GitHub branch v3)
cat << 'EOF' > /tmp/cb.json
{
  "name": "autoclimds-docker-build",
  "source": {
    "type": "GITHUB",
    "location": "https://github.com/Ajaberr/AutoClimDS.git",
    "buildspec": "version: 0.2\nphases:\n  pre_build:\n    commands:\n      - aws ecr get-login-password --region us-east-2 | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.us-east-2.amazonaws.com\n  build:\n    commands:\n      - docker build --platform linux/amd64 -t <ECR_REPOSITORY_URI>:latest Agents/v3/\n  post_build:\n    commands:\n      - docker push <ECR_REPOSITORY_URI>:latest\n"
  },
  "sourceVersion": "v3",
  "artifacts": { "type": "NO_ARTIFACTS" },
  "environment": {
    "type": "LINUX_CONTAINER",
    "image": "aws/codebuild/standard:7.0",
    "computeType": "BUILD_GENERAL1_MEDIUM",
    "privilegedMode": true
  },
  "serviceRole": "arn:aws:iam::<ACCOUNT_ID>:role/autoclimds-codebuild-role"
}
EOF
aws codebuild create-project --region us-east-2 --cli-input-json file:///tmp/cb.json

# 3. Start build (~4-5 min)
aws codebuild start-build --region us-east-2 --project-name autoclimds-docker-build

# 4. Once SUCCEEDED, flip ECS DesiredCount 0 -> 1
aws ecs update-service --region us-east-2 --cluster autoclimds-cluster --service autoclimds-service --desired-count 1 --force-new-deployment
```
**Check rollout status:**
```bash
aws ecs describe-services --region us-east-2 --cluster autoclimds-cluster --services autoclimds-service \
  --query "services[0].deployments[].[status,rolloutState,runningCount,pendingCount,desiredCount]" --output table
```
Expect **`PRIMARY | COMPLETED | 1 | 0 | 1`**.

---

## 7. Step 5 — Temporary On-Demand Neptune Analytics (Only When Needed)
Keep `GraphId=""` for `$0/mo` idle Neptune. Only spin up Neptune Analytics (`$0.48/hr` at `16 m-NCU`) when rebuilding the full ~1.48M-node graph or testing 384-d vector search:
```bash
aws neptune-graph create-graph --region us-east-2 --graph-name autoclimds-kg-verify --provisioned-memory 16
aws neptune-graph start-import-task --region us-east-2 \
  --graph-identifier <NEW_GRAPH_ID> \
  --source s3://<BACKUP_BUCKET>/autoclimds_s3_backup_2026-12/neptune_csvs/ \
  --format CSV \
  --role-arn <NEPTUNE_S3_IMPORT_ROLE_ARN>
```
Snapshot after validation, then **delete** the running graph immediately so it doesn't bill `$350–$357/mo` idle. *(Note: AWS Neptune Analytics snapshots cannot be shared directly across accounts — only Neptune Database cluster snapshots like `cliosnapshot` can.)*

---

## 8. Step 6 — Verification & Old-Account Close-Off
1. **Health Check:** `curl http://<ALB_URL>/_stcore/health` → expect **`HTTP/1.1 200 OK` — `ok`**.
2. **Unit Tests:** `python -m unittest discover -s tests -v` → expect all tests **`OK`**.
3. **UI Smoke Tests:** Sign in at `http://<ALB_URL>`, run 1 **ERA5**, 1 **CMIP6**, and 1 **NASA/NOAA** query (also check responsiveness of `1 vCPU / 4 GB` vs. the old account’s `4 vCPU × 2 tasks` under classroom load).
4. **Old-Account Final Cleanup (`6820-3346-7946`, Dec 31):**
   - `g-i89ayfy7d2` and `columbia-library-neptune` are already snapshotted & deleted; both ECS services are at `0/0`.
   - Delete dormant `0/0` ECS services + old `climds-alb-...` (`~$16.43/mo`).
   - **Audit still-running `us-east-2` infra (`~$151–$156/mo`):** NAT Gateway (`~$32`), 4 VPC endpoints (`~$29`), public IPv4 (`~$32`), WAF (`~$7`), bastion + `t3.medium` EC2s (`~$35–$40`). **Old-account Cost Explorer charges will NOT drop to `~$2–$3/mo` archive storage until these are confirmed unused by Canvas and deleted.**
   - Confirm **`Canvas`'s climate-resilient app** remains 100% untouched.

---

## 9. Quick Cost Reference (See Detailed Proposals)
- **Ongoing Maintenance ([`COST_PROPOSAL_MAINTENANCE.md`](COST_PROPOSAL_MAINTENANCE.md)):**
  - Bedrock `us.` rates (+10% premium): **Haiku 4.5** `$1.10 / $5.50` per MTok (**`~$0.033/query`**), **Sonnet 5** `$2.20 / $11.00` per MTok (**`~$0.099/query`**).
  - **Scenario A (Classroom Scheduled, `1 vCPU / 4 GB`, Haiku `us.`):** **`~$43.98/mo`** (`~$264` / 6 mo, `~$528` / 12 mo).
  - **Scenario B (Classroom 24/7, `1 vCPU / 4 GB`, Haiku `us.`):** **`~$74.94–$84.84/mo`** (`~$450–$509` / 6 mo, `~$899–$1,018` / 12 mo).
  - **Scenario C (Research 24/7, `2 vCPU / 4 GB` + On-Demand Neptune + Sonnet 5 `us.`):** **`~$128.48–$143.33/mo`** (`~$771–$860` / 6 mo, `~$1,542–$1,720` / 12 mo).
  - **Sizing caveat:** Old account ran `4 vCPU × 2 tasks` (`$224.05/mo` Nov ECS actual); confirm `1 vCPU / 4 GB` responsiveness under multi-user load before locking in budget (`+$30.18/mo` for 2 vCPU, `+$90.55/mo` for 4 vCPU).
- **One-Time Transition ([`COST_PROPOSAL_TRANSITION.md`](COST_PROPOSAL_TRANSITION.md)):**
  - One-time migration & temporary Neptune validation: **`~$19.86 – $48.67`** (expected `~$25.67`, payback **`< 1 day`** vs. `~$1,643/mo` stopped Neptune + ECS).
  - Pure archive storage: **`~$2.15–$3.22/mo`** *(vs. **`~$154–$159/mo`** while legacy `us-east-2` NAT/VPC endpoints/IPv4/WAF/EC2s/ALB remain running)*.
