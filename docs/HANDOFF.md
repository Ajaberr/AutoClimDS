# AutoClimDS Knowledge Graph (KG) Handoff Runbook

> **Audience:** Incoming graduate researcher / developer taking over AutoClimDS.  
> **Scope:** Complete operational guide to the AutoClimDS Knowledge Graph (KG) — data sources, update scripts and exact execution order, adding a new dataset and its access routes, and post-update validation.  
> **Active Branch / Codebase:** Branch `v3` (with core KG pipeline in root `NasaCMRData/`, `CMIP6Data/`, `ERA5Data/`, `ML Model/`, `KGNeptune/` and v3 runtime/agents/scrapers in `Agents/v3/`).

---

## Table of Contents

1. [Architecture & Intuition (Read This First)](#1-architecture--intuition-read-this-first)
   - [Canonical Production Entrypoints (`v3`)](#canonical-production-entrypoints-v3)
2. [Prerequisites, Credentials & Environment Setup](#2-prerequisites-credentials--environment-setup)
   - [Fresh-Machine S3 Bootstrap (Day-1 Setup)](#24-fresh-machine-s3-bootstrap-day-1-setup)
   - [Required AWS IAM Permissions](#25-required-aws-iam-permissions)
   - [Streamlit UI Authentication (`user_config.json`)](#26-streamlit-ui-authentication-user_configjson)
   - [Lab AWS Resource Inventory](#27-lab-aws-resource-inventory)
3. [Data Sources Inventory](#3-data-sources-inventory)
4. [KG Update Pipeline: Scripts & Exact Order to Run Them](#4-kg-update-pipeline-scripts--exact-order-to-run-them)
   - [Recommended Update Cadence](#recommended-update-cadence)
   - [Pre-Update Backup & Rollback Guardrails](#pre-update-backup--rollback-guardrails)
   - [Phase 1: Harvest Metadata from Upstream Sources](#phase-1-harvest-metadata-from-upstream-sources)
   - [Phase 2: Link & Domain Validation Preprocessing](#phase-2-link--domain-validation-preprocessing)
   - [Phase 3: ML Variable Mapping (ClimateBERT → CESM Variables)](#phase-3-ml-variable-mapping-climatebert--cesm-variables)
   - [Phase 4: Build OpenCypher CSVs & Vector Embeddings](#phase-4-build-opencypher-csvs--vector-embeddings)
   - [Phase 5A: Refresh Cloud KG (AWS Neptune Analytics)](#phase-5a-refresh-cloud-kg-aws-neptune-analytics)
   - [Phase 5B: Refresh Local SQLite Cache (`climate_knowledge_graph.db`)](#phase-5b-refresh-local-sqlite-cache-climate_knowledge_graphdb)
5. [How to Add a New Dataset and Its Access Routes](#5-how-to-add-a-new-dataset-and-its-access-routes)
   - [Step 1: Write a Metadata Scraper in KG JSON Format](#step-1-write-a-metadata-scraper-in-kg-json-format)
   - [Step 2: Define & Score Access Routes (`links` / `Link` / `hasLink`)](#step-2-define--score-access-routes-links--link--haslink)
   - [Step 3: Register the Dataset in KG Builders](#step-3-register-the-dataset-in-kg-builders)
   - [Step 4: Wire Runtime Acquisition & Orchestrator Routing (If Custom API)](#step-4-wire-runtime-acquisition--orchestrator-routing-if-custom-api)
6. [How to Validate After an Update](#6-how-to-validate-after-an-update)
   - [Validation Checklist Summary](#validation-checklist-summary)
   - [Stage 1: Upstream JSON & ML Predictions Check](#stage-1-upstream-json--ml-predictions-check)
   - [Stage 2: Neptune OpenCypher CSV & Summary Check](#stage-2-neptune-opencypher-csv--summary-check)
   - [Stage 3: AWS Neptune Graph & Vector Index Check](#stage-3-aws-neptune-graph--vector-index-check)
   - [Stage 4: Local SQLite (`climate_knowledge_graph.db`) Check](#stage-4-local-sqlite-climate_knowledge_graphdb-check)
   - [Stage 5: Access Route & End-to-End Agent Smoke Tests](#stage-5-access-route--end-to-end-agent-smoke-tests)
7. [Component Status Table](#7-component-status-table)
8. [Important Gotchas & Troubleshooting](#8-important-gotchas--troubleshooting)
9. [Known Issues & Half-Finished Work](#9-known-issues--half-finished-work)

---

## 1. Architecture & Intuition (Read This First)

AutoClimDS separates **conversational reasoning** (LLM agents powered by AWS Bedrock Claude) from **structured scientific memory** (the Knowledge Graph). Agents use the KG to find verified datasets, map layman variables (`"precipitation"`) to Earth System Model variables (`PRECT`, `pr`, `tp`), and retrieve **executable access routes** (HTTP/S3/OPeNDAP/API endpoints).

```mermaid
flowchart TD
    subgraph S1["Phase 1: Data Source Scrapers (JSON / CSV)"]
        NASA["NASA CMR<br/>NasaCMRData/NasaDataAPI.py"]
        NOAA["NOAA OneStop / NCEI<br/>NasaCMRData/NOAADataAPI.py"]
        CESM["CESM2 LENS2 Vars<br/>NasaCMRData/cesm_scraper.py"]
        CMIP6["CMIP6 ESGF<br/>CMIP6Data/cmip6_meta_resolver.py"]
        ERA5["ERA5 CDS<br/>ERA5Data/era5_scraper.py"]
        V3["FloodNet / FloodSimBench / MRMS / US311<br/>Agents/v3/*Data/*_scraper.py"]
    end

    subgraph S2["Phase 2 & 3: Preprocessing & ML Mapping"]
        LINKS["Link Validation<br/>NasaCMRData/linkPreprocessing/*.py"]
        ML["ClimateBERT CESM Mapper<br/>ML Model/predict_cmr.py"]
    end

    subgraph S3["Phase 4: Graph Compilation"]
        CSV["OpenCypher CSV + 384-d Embeddings<br/>KGNeptune/json_to_csvs.py"]
        S3B[("Public S3 Bucket<br/>s3://autoclimds-simulation-kg/")]
    end

    subgraph S4["Phase 5: Runtime KG Stores & Agents"]
        NEP[("AWS Neptune Analytics<br/>(Cloud OpenCypher + Vector Index)")]
        SQL[("Local SQLite DB<br/>climate_knowledge_graph.db")]
        AGENTS["v3 Agents & Orchestrator<br/>Agents/v3/Agents/"]
    end

    NASA --> LINKS
    NOAA --> LINKS
    NASA --> ML
    NOAA --> ML
    CESM --> ML
    LINKS --> CSV
    ML --> CSV
    CMIP6 --> S3B
    ERA5 --> S3B
    V3 --> S3B
    S3B --> CSV
    CSV -->|"neptune_csvs/"| S3B
    S3B -->|"Bulk Import"| NEP
    V3 -->|"Fast Local Load<br/>load_new_datasets_to_sqlite.py"| SQL
    NEP --> AGENTS
    SQL --> AGENTS
```

### Key Concept: Two-Tier KG Runtime Storage
AutoClimDS uses **two complementary KG stores** at runtime:
1. **Cloud Full KG (`AWS Neptune Analytics`, `GRAPH_ID`):** Holds the full ~1.48M+ nodes and ~5.8M+ edges built from `s3://autoclimds-simulation-kg/neptune_csvs/` (NASA CMR, NOAA OneStop, CMIP6, ERA5, CESM variables, ML workflows, and access `Link` nodes). Queried by `Agents/v3/Agents/knowledge_graph_agent_bedrock.py`.
2. **Local SQLite Cache & Fast Registry (`climate_knowledge_graph.db`):**
   - `stored_datasets` & `dataset_relationships`: Persisted observational/urban datasets (`FloodNet`, `FloodSimBench`, `MRMS`, plus any dataset saved by `store_dataset_relationships` in `knowledge_graph_agent_bedrock.py`). Checked **first** by `nasa_cmr_data_acquisition_agent_V1.py` before falling back to Neptune.
   - `simulation_datasets`, `simulation_download_checks`, `simulation_dataset_relationships`: Populated and queried by `Agents/v3/Agents/simulation_kg_agent.py` directly from local `ERA5Data/ERA5Meta/` and `CMIP6Data/CMIP6Meta/` JSON files (with zero Neptune dependency).

> **Note on Directory Layout (`root` vs `Agents/v3/`):**  
> On branch `v3`, `Agents/v3/` contains the complete v3 deployment bundle (including the 4 new scrapers `FloodNetData/`, `FloodSimBenchData/`, `MRMSData/`, `US311Data/`, `Agents/app_new_streamlitv2.py`, and `Agents/v3/KGNeptune/json_to_csvs.py`). Root `KGNeptune/json_to_csvs.py`, `NasaCMRData/`, `CMIP6Data/`, `ERA5Data/`, and `ML Model/` hold the shared upstream pipeline. Always check which copy you are running (see [Section 8](#8-important-gotchas--troubleshooting)).

### Canonical Production Entrypoints (`v3`)

The repository retains earlier iterations alongside `v3`. When modifying or debugging runtime behavior, edit the **active `v3` path**:

| Layer | Active Production File (`v3`) | Legacy / Do Not Edit by Mistake |
| :--- | :--- | :--- |
| **Streamlit Web UI** | `Agents/v3/Agents/app_new_streamlitv2.py` | Root `Agents/app_new_streamlitv1.py` |
| **Master Orchestrator** | `Agents/v3/Agents/climate_research_orchestrator_new_V1.py` | `Agents/v3/Agents/climate_research_orchestrator.py` |
| **NASA CMR + Cloud KG** | `Agents/v3/Agents/nasa_cmr_data_acquisition_agent_V1.py` (queries `climate_knowledge_graph.db` + Neptune `GRAPH_ID`) | `Agents/v3/Agents/nasa_cmr_data_acquisition_agent.py` |
| **Standalone KG Agent** | `Agents/v3/Agents/knowledge_graph_agent_bedrock.py` (used by CLI tests & `cesm_lens_langchain_agent.py`) | Root `Agents/knowledge_graph_agent_bedrock.py` |
| **Simulation KG Agent** | `Agents/v3/Agents/simulation_kg_agent.py` (reads local `ERA5Meta`/`CMIP6Meta` + `simulation_datasets` SQLite) | Root `Agents/simulation_kg_agent.py` |

---

## 2. Prerequisites, Credentials & Environment Setup

### 2.1 Python & Dependencies
Requires **Python 3.10+** (Docker image in `Agents/v3/Dockerfile` uses `python:3.11-slim` with `libgdal-dev` and `gdal-bin` for geospatial packages).

Install dependencies per component as needed:
```bash
# 1. Runtime Agents + Streamlit App
pip install -r Agents/v3/Agents/requirements.txt

# 2. KG CSV Builder (SentenceTransformer, pandas, boto3, requests)
pip install -r KGNeptune/requirements.txt

# 3. Upstream Scrapers & Geospatial Processing (shapely, geopandas, bs4)
pip install -r NasaCMRData/requirements.txt

# 4. ClimateBERT ML Mapper (PyTorch, transformers)
pip install -r "ML Model/requirements.txt"
```

### 2.2 Environment Variables (`.env`)
Copy `Agents/v3/Agents/env_example` to `Agents/v3/Agents/.env` (and `.env` in your working directory if running scripts outside `Agents/v3/Agents/`):

| Variable | Required For | Notes |
| :--- | :--- | :--- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | Bedrock, Neptune, S3 Uploads | Default region is `us-east-2` |
| `BEDROCK_REGION`, `BEDROCK_MODEL_ID` | LLM Reasoning Agents | Default: `us-east-2`, `us.anthropic.claude-sonnet-4-5-20250929-v1:0` |
| `NEPTUNE_REGION`, `GRAPH_ID` | Cloud KG Queries | `us-east-2`, Neptune Analytics graph ID (e.g. `g-xxxx`) |
| `EMBEDDING_MODEL_NAME` | Semantic Vector Search | Recommended: `BAAI/bge-small-en-v1.5` (384-dim). **Must match between CSV generation and agent queries!** |
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | NASA CMR Data Downloads | Free registration at `urs.earthdata.nasa.gov` |
| `NOAA_CDO_TOKEN`, `NOAA_CDO_EMAIL` | `NOAADataAPI.py` & NOAA CDO downloads | Token from `ncdc.noaa.gov/cdo-web/token` |
| `CDSAPI_URL`, `CDSAPI_KEY` | ERA5 CDS Downloads | `https://cds.climate.copernicus.eu/api` |
| `SOCRATA_APP_TOKEN` | US City 311 (`us311_scraper.py`, runtime) | Optional, prevents Socrata rate throttling |
| `MAPBOX_ACCESS_TOKEN` | `NasaCMRData/NasaDataAPI.py` (optional) | Used for polygon geocoding if offline shapefile fails |

### 2.3 Public S3 Data Bucket
All large pre-built artifacts (source JSONs, ML predictions, ~3 GB Neptune CSVs) live in S3 so they do not bloat Git:
- **S3 Bucket URI:** `s3://autoclimds-simulation-kg/`
- **Public HTTPS Base URL:** `https://autoclimds-simulation-kg.s3.us-east-2.amazonaws.com/`
- **Reading:** Public HTTPS read (no AWS credentials needed to download source JSONs or CSVs).
- **Writing:** Requires maintainer AWS IAM permissions on `autoclimds-simulation-kg`.

### 2.4 Fresh-Machine S3 Bootstrap (Day-1 Setup)
After cloning the repo (`git checkout v3`), large metadata folders and Git LFS pointers (`ML Model/models/*.pth`, `CMIP6Meta`, `ERA5Meta`, `NasaCMRData/json_files`) will be missing or ~130-byte LFS stubs locally. Run these once before executing `predict_cmr.py`, `simulation_kg_agent.py`, or local rebuilds:

```bash
# 1. Materialize Git LFS files if LFS is configured
git lfs pull

# 2. Pull local simulation metadata needed by simulation_kg_agent.py & predict_cmr.py
aws s3 sync s3://autoclimds-simulation-kg/CMIP6Data/CMIP6Meta/ CMIP6Data/CMIP6Meta/ --no-sign-request
aws s3 sync s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/ ERA5Data/ERA5Meta/ --no-sign-request

# 3. Mirror into Agents/v3/ if running v3 scripts directly inside Agents/v3/
aws s3 sync s3://autoclimds-simulation-kg/CMIP6Data/CMIP6Meta/ Agents/v3/CMIP6Data/CMIP6Meta/ --no-sign-request
aws s3 sync s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/ Agents/v3/ERA5Data/ERA5Meta/ --no-sign-request

# 4. Pull observational JSONs & CESM dictionaries if running ML Model/predict_cmr.py locally
aws s3 sync s3://autoclimds-simulation-kg/NasaCMRData/ NasaCMRData/ --no-sign-request
aws s3 cp s3://autoclimds-simulation-kg/NOAAData/noaa_nasa_enhanced_multi_query.json NasaCMRData/noaa_json/noaa_nasa_enhanced_multi_query.json --no-sign-request
```

### 2.5 Required AWS IAM Permissions
To run the full pipeline and cloud KG refresh without permission errors:
- **Developer / Runtime IAM User or ECS Task Role:**
  - `bedrock:InvokeModel` on `us-east-2` Claude Sonnet model(s).
  - `neptune-graph:*` (or `ReadDataViaQuery`, `GetGraph`, `CreateGraph`, `DeleteGraph`) on `us-east-2`.
  - `s3:GetObject`, `s3:PutObject`, `s3:ListBucket` on `arn:aws:s3:::autoclimds-simulation-kg/*` (for uploading refreshed JSONs, ML predictions, and `neptune_csvs/`).
- **Neptune Analytics S3 Import Service Role:**
  - When importing `s3://autoclimds-simulation-kg/neptune_csvs/` into Neptune Analytics, Neptune assumes an IAM service role with `neptune-graph.amazonaws.com` trust policy and `s3:GetObject` + `s3:ListBucket` access to `autoclimds-simulation-kg`.

### 2.6 Streamlit UI Authentication (`user_config.json`)
`Agents/v3/Agents/app_new_streamlitv2.py` enforces an email allowlist and admin password gate on startup (`ADMIN_DEFAULT_PASS = "admin123"`). Before testing in the browser (Stage 5):
1. Open `Agents/v3/Agents/user_config.json`.
2. Add your email address to `"allowed_emails"` and set `"admin_email"` to the new maintainer's email. (If upgrading an existing entry whose `"password_hash"` does not start with `"pbkdf2_sha256$"`, remove that entry under `"users"` so a salted PBKDF2-HMAC-SHA256 hash is created on next login.)
3. Log in at `http://localhost:8501` using that email (or update `ADMIN_DEFAULT_PASS` in `app_new_streamlitv2.py` before deploying publicly).

### 2.7 Lab AWS Resource Inventory
Reference identifiers for existing cloud infrastructure (all in **Ohio / `us-east-2`**; see `Agents/Final_LastWorkingCopy_DeployedForClass/aws_deployment_guide.md` for full ECS setup):

| AWS Service | Resource Name / URI | Purpose |
| :--- | :--- | :--- |
| **S3** | `s3://autoclimds-simulation-kg/` | Source metadata JSONs, ML predictions, and ~3 GB `neptune_csvs/` |
| **Neptune Analytics** | Configured via `GRAPH_ID` (`g-...`) in `.env` / ECS | Cloud OpenCypher + 384-d HNSW vector index |
| **ECS Fargate Cluster** | `AutoClimDS-Cluster` | Hosts containerized Streamlit UI |
| **ECS Task Definition** | `AutoClimDS-Task` | Container spec + env vars (`GRAPH_ID`, `AUTO_CLIM_DATA_DIR`, etc.) |
| **ECR Repository** | `682033467946.dkr.ecr.us-east-2.amazonaws.com/autoclimds` | Docker images built from `Agents/v3/Dockerfile` |
| **EFS File System** | `AutoclimDS-Storage` (mounted at `/mnt/efs/data`) | Persistent storage for sessions, downloaded data, and SQLite DB |

---

## 3. Data Sources Inventory

| Source | Upstream Endpoint / Origin | Scraper Script | Output File(s) | S3 Key (`s3://autoclimds-simulation-kg/...`) |
| :--- | :--- | :--- | :--- | :--- |
| **NASA CMR** | `cmr.earthdata.nasa.gov/search/collections.{json,umm_json}` | `NasaCMRData/NasaDataAPI.py` | `json_files/structured_cmr_data.json`<br/>`json_files/individual_cmr_data.json`<br/>`json_files/nasa_cmr.json` | `NasaCMRData/structured_cmr_data.json` |
| **NOAA OneStop / NCEI / ERDDAP / CO-OPS** | `data.noaa.gov/onestop/api/search/search`, `ncei.noaa.gov/cdo-web/api/v2` | `NasaCMRData/NOAADataAPI.py` | `noaa_json/noaa_nasa_enhanced_multi_query.json` | `NOAAData/noaa_nasa_enhanced_multi_query.json` |
| **CESM2 LENS2 Variables** | `cesm.ucar.edu/community-projects/lens2/output-variables` | `NasaCMRData/cesm_scraper.py` + `NasaCMRData/fix_cesm_csv.py` | `NasaCMRData/cesm_variables/cesm_variables_raw.csv` | `NasaCMRData/cesm_variables/cesm_variables_raw.csv` |
| **CMIP6 (ESGF)** | ESGF Solr nodes (`esgf-node.llnl.gov`, `dkrz.de`, `ipsl.upmc.fr`) | `CMIP6Data/cmip6_meta_resolver.py` | `CMIP6Data/CMIP6Meta/CMIP6_*.json`, `220514_CMIP6_metaData_restartedInd-24949000.json` | `CMIP6Data/CMIP6Meta/` |
| **ECMWF ERA5 (CDS)** | `cds.climate.copernicus.eu` (web crawl + STAC) | `ERA5Data/era5_scraper.py` | `ERA5Meta/dataset_reanalysis-era5-*.json` | `ERA5Data/ERA5Meta/` |
| **NYC FloodNet Sensors** | NYC Open Data SODA `aq7i-eu5q.json` | `Agents/v3/FloodNetData/floodnet_scraper.py` | `floodnet_json/floodnet_data.json` | `FloodNetData/floodnet_data.json` |
| **FloodSimBench** | Hugging Face `chrimerss/FloodSimBench` | `Agents/v3/FloodSimBenchData/floodsimbench_scraper.py` | `floodsimbench_json/floodsimbench_data.json` | `FloodSimBenchData/floodsimbench_data.json` |
| **NOAA MRMS Radar** | `nssl.noaa.gov/projects/mrms/operational/tables.php` | `Agents/v3/MRMSData/mrms_scraper.py` | `mrms_json/mrms_data.json` | `MRMSData/mrms_data.json` |
| **US City 311** | Socrata APIs: NYC (`erm2-nwe9`), Chicago (`v6vf-nfxy`), SF (`vw6y-z8j6`), Austin (`xwdj-i9he`) | `Agents/v3/US311Data/us311_scraper.py` | `us311_json/us311_data.json` | `US311Data/us311_data.json` |

> **Runtime-Only Sources (Not Pre-Indexed in KG CSVs):**
> - **OpenFEMA Disasters:** Queried live via `Agents/v3/Agents/fema_data_acquisition_agent.py`.
> - **Academic Literature:** Queried live via `Agents/v3/Agents/scholar_data_acquisition_agent.py` (Semantic Scholar).

---

## 4. KG Update Pipeline: Scripts & Exact Order to Run Them

Follow these phases **in exact order** when performing a full Knowledge Graph refresh. (If you are only adding a single new dataset, jump to [Section 5](#5-how-to-add-a-new-dataset-and-its-access-routes) or run Phase 5B for fast local testing.)

### Recommended Update Cadence

Not every change requires a 2-hour full Neptune rebuild. Choose the right update scope:

| Update Scope | When to Run | Phases Required | AWS Compute Cost |
| :--- | :--- | :--- | :--- |
| **Fast Local / New City or Sensor Dataset** | Adding FloodNet, MRMS, FloodSimBench, US311, or custom metadata | Phase 1D → **Phase 5B** | **$0** (local SQLite) |
| **Full Observational & Catalog Refresh** | Quarterly / Semesterly (new NASA CMR / NOAA collections) | Phase 1A → 2 → 3.3 → 4 → **5A** | Neptune Analytics import |
| **Model / CESM Taxonomy Upgrade** | Only if NCAR adds CESM2 variables or changing embedding model | Phase 1B → 3.1–3.3 → 4 → **5A** | GPU recommended for `train.py` |
| **Live Event Data (311 / FEMA / MRMS / FloodNet)** | Never needs KG rebuild just for new timestamps | *None* (acquisition agents query APIs live at runtime) | **$0** |

### Pre-Update Backup & Rollback Guardrails

> **Warning:** `KGNeptune/json_to_csvs.py` automatically overwrites `s3://autoclimds-simulation-kg/neptune_csvs/` at the end of `convert_to_csvs()`, and `load_new_datasets_to_sqlite.py` uses `INSERT OR REPLACE`. Always snapshot before overwriting!

```bash
# 1. Back up local SQLite database before running Phase 5B or agent tests
cp Agents/v3/Agents/climate_knowledge_graph.db Agents/v3/Agents/climate_knowledge_graph.db.bak_$(date +%Y%m%d)

# 2. Snapshot current S3 Neptune CSVs & source JSONs before running Phase 1 / Phase 4 uploads
aws s3 sync s3://autoclimds-simulation-kg/neptune_csvs/ s3://autoclimds-simulation-kg/backups/neptune_csvs_$(date +%Y%m%d)/
```
- **Neptune Rollback / Cost Rule:** Create the **new** Neptune Analytics graph (`g-new`), validate it with [Stage 3](#stage-3-aws-neptune-graph--vector-index-check), switch `GRAPH_ID` in `.env` / ECS, and **only then** delete the old graph (`g-old`). Never leave two Neptune graphs running idle (~$150–$350/mo each).

### Phase 1: Harvest Metadata from Upstream Sources

Run the scrapers for whichever sources you want to refresh.

#### 1A. NASA CMR & NOAA OneStop (Observational Core)
```bash
cd NasaCMRData

# 1. Fetch & spatially classify all NASA CMR collections (uses boundaries/boundaries.shp)
python NasaDataAPI.py
# Outputs: json_files/structured_cmr_data.json, json_files/individual_cmr_data.json

# 2. Fetch NOAA OneStop & apply NASA spatial/variable enhancements (needs NOAA_CDO_TOKEN in .env)
python NOAADataAPI.py
# Outputs: noaa_json/noaa_nasa_enhanced_multi_query.json
```
Upload updated JSONs to S3 (note: `NasaDataAPI.py` and `NOAADataAPI.py` write locally):
```bash
aws s3 cp json_files/structured_cmr_data.json s3://autoclimds-simulation-kg/NasaCMRData/structured_cmr_data.json
aws s3 cp noaa_json/noaa_nasa_enhanced_multi_query.json s3://autoclimds-simulation-kg/NOAAData/noaa_nasa_enhanced_multi_query.json
```

#### 1B. CESM2 Variables (Only needed if NCAR updates LENS2 variables)
```bash
cd NasaCMRData
python cesm_scraper.py
python fix_cesm_csv.py   # Defaults to ./cesm_variables/cesm_variables_raw.csv (or pass --input <path>)
aws s3 cp cesm_variables/cesm_variables_raw.csv s3://autoclimds-simulation-kg/NasaCMRData/cesm_variables/cesm_variables_raw.csv
```

#### 1C. Simulation Sources (ERA5 & CMIP6)
```bash
# ERA5 STAC metadata
cd ERA5Data
python era5_scraper.py
aws s3 sync ERA5Meta/ s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/

# CMIP6 metadata resolution (test/resolve ESGF endpoints)
cd ../CMIP6Data
python cmip6_meta_resolver.py inspect
```
> **Important:** `Agents/v3/Agents/simulation_kg_agent.py` reads ERA5 and CMIP6 metadata from **local** `ERA5Data/ERA5Meta/` and `CMIP6Data/CMIP6Meta/` directories relative to the repo root, whereas `KGNeptune/json_to_csvs.py` downloads them from **S3**. Keep both synced if deploying locally + cloud.

#### 1D. Urban, Radar & Flood Sources (v2/v3 Extensions)
Each of these 4 scrapers fetches upstream metadata, converts it to KG JSON format, **and automatically uploads** to `s3://autoclimds-simulation-kg/` via `boto3`:
```bash
cd Agents/v3/FloodNetData      && python floodnet_scraper.py       # -> FloodNetData/floodnet_data.json
cd ../FloodSimBenchData        && python floodsimbench_scraper.py  # -> FloodSimBenchData/floodsimbench_data.json
cd ../MRMSData                 && python mrms_scraper.py           # -> MRMSData/mrms_data.json
cd ../US311Data                && python us311_scraper.py          # -> US311Data/us311_data.json
```

---

### Phase 2: Link & Domain Validation Preprocessing

Before converting JSONs into Graph CSVs, validate domain accessibility so `json_to_csvs.py` accurately sets `has_reliable_link=True/False` on `Dataset` nodes:

```bash
cd NasaCMRData/linkPreprocessing

# 1. Extract and count all parent domains across NASA & NOAA JSON links
python count_parent_domains.py
# Reads: ../json_files/individual_cmr_data.json, ../noaa_json/noaa_nasa_enhanced_multi_query.json
# Outputs: parent_domain_counts.csv, parent_domain_counts_nasa_only.csv, parent_domain_counts_noaa_only.csv

# 2. Probe NOAA domains for OPeNDAP / ERDDAP / WMS / WFS / REST endpoints & auth requirements
python check_noaa_data_apis.py
# Outputs: noaa_data_api_verification.csv

# 3. Verify child data URLs under domains with unknown auth status
python verify_unknown_auth_children.py
# Outputs: noaa_unknown_auth_child_verification.csv
```
Merge newly verified accessible domains (`Parent Domain` column) into `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv` (note: this file may be stored via Git LFS; confirm it is materialized locally and not just a pointer file before running `json_to_csvs.py`).

---

### Phase 3: ML Variable Mapping (ClimateBERT → CESM Variables)

This phase maps observational/simulation dataset descriptions to standardized CESM variable names (`hasCESMVariable` / `hasCESMSimVariable` edges).

> **Prerequisite:** `ML Model/predict_cmr.py` reads **local** metadata files relative to repo root (`NasaCMRData/json_files/individual_cmr_data.json`, `NasaCMRData/noaa_json/noaa_nasa_enhanced_multi_query.json`, `CMIP6Data/CMIP6Meta/220514_CMIP6_metaData_restartedInd-24949000.json`, and `ERA5Data/ERA5Meta/*.json`) plus materialized `ML Model/models/*`. Complete [Section 2.4](#24-fresh-machine-s3-bootstrap-day-1-setup) before running.

```bash
cd "ML Model"

# Step 3.1 (ONLY if CESM variable list changed): Generate BART-paraphrased training data
python training_set_maker.py
# Reads: ../NasaCMRData/cesm_variables/cesm_variables_raw.csv -> TrainingSet/cesm_training_set.csv

# Step 3.2 (ONLY if retraining classifier): Fine-tune CESMBert (climatebert/distilroberta-base-climate-f)
python train.py
# Saves: models/cesm_model.pth, models/id2label.pth, models/label2id.pth, models/cesm_tokenizer/

# Step 3.3 (Run after updating NASA/NOAA/CMIP6/ERA5 JSONs): Generate dataset-to-CESM predictions
python predict_cmr.py
# Outputs: predictions/cmr_dataset_predictions.csv
```
Upload updated predictions to S3 so `json_to_csvs.py` pulls the latest mappings:
```bash
aws s3 cp predictions/cmr_dataset_predictions.csv s3://autoclimds-simulation-kg/MLModel/predictions/cmr_dataset_predictions.csv
```

---

### Phase 4: Build OpenCypher CSVs & Vector Embeddings

`json_to_csvs.py` merges the S3 JSON files, loads `cesm_variables_raw.csv` + `cmr_dataset_predictions.csv`, builds all nodes/edges + `Link` nodes, computes **384-dimensional vector embeddings**, writes `{label}_nodes.csv` & `{rel}_edges.csv`, and **automatically uploads** the CSVs to `s3://autoclimds-simulation-kg/neptune_csvs/`.

> **CRITICAL MODEL CONSISTENCY CHECK:**  
> Ensure `EMBEDDING_MODEL_NAME` matches between ingestion (`json_to_csvs.py`) and runtime (`knowledge_graph_agent_bedrock.py`).  
> - `Agents/v3/Agents/knowledge_graph_agent_bedrock.py` uses `os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-small-en-v1.5")`.  
> - Root `KGNeptune/json_to_csvs.py` also defaults to `BAAI/bge-small-en-v1.5`, whereas `Agents/v3/KGNeptune/json_to_csvs.py` includes the 4 new v3 JSON feeds (`FloodNet`, `FloodSimBench`, `MRMS`, `US311`) in `nasa_noaa_files`! Verify both `nasa_noaa_files` and the embedding model before running a full build.

Run the CSV converter:
```bash
# Set consistent embedding model
export EMBEDDING_MODEL_NAME="BAAI/bge-small-en-v1.5"   # PowerShell: $env:EMBEDDING_MODEL_NAME="BAAI/bge-small-en-v1.5"

cd Agents/v3/KGNeptune   # (or root KGNeptune/ if synced)
python json_to_csvs.py \
  --output-dir neptune_csvs \
  --generate-embeddings \
  --reliable-domains ../../../NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv
```
**CLI Flags Reference:**
- `--input`: Optional path to a single local JSON file or `s3://` URI for targeted/offline test conversion (skips auto-uploading to `neptune_csvs/`). When omitted, runs the full S3 multi-source merge (`NOAAData`, `NasaCMRData`, `FloodNet`, `FloodSimBench`, `MRMS`, `US311`, `CMIP6`, `ERA5`).
- `--output-dir`: Local folder for generated CSVs and `conversion_summary.json` (default: `neptune_csvs`).
- `--generate-embeddings`: Generates 384-d embeddings (`embedding:vector` column) for `DataCategory`, `Variable`, `CESMVariable`, `ScienceKeyword`, `Location`, `SpatialResolution`, `TemporalResolution`, and workflow nodes (default: `True`).
- `--reliable-domains`: Path to `assumed_working_parent_domains.csv` for setting `has_reliable_link`.
- `--upload-s3` / `--s3-prefix`: Optional extra upload target (`convert_to_csvs` already calls `_upload_csvs_to_s3(output_dir_path, 'neptune_csvs')` automatically on full default S3 runs if `boto3` S3 credentials exist).

---

### Phase 5A: Refresh Cloud KG (AWS Neptune Analytics)

Neptune Analytics builds its vector index at graph creation / import time from the OpenCypher CSVs on S3:

1. Ensure all updated CSVs are in `s3://autoclimds-simulation-kg/neptune_csvs/` and your Neptune S3 import service role has `s3:GetObject` / `s3:ListBucket` permissions.
2. In **AWS Console → Amazon Neptune → Analytics → Graphs → Create graph** (or AWS CLI `aws neptune-graph create-graph`):
   - **Data source:** `s3://autoclimds-simulation-kg/neptune_csvs/`
   - **Format:** `OPEN_CYPHER` (files use `~id`, `~label`, `~from`, `~to`)
   - **Vector search dimension:** **`384`** (required for both `BAAI/bge-small-en-v1.5` and `all-MiniLM-L6-v2`)
   - **Region:** `us-east-2` (to match Bedrock & S3)
3. Once status becomes `AVAILABLE`, copy the new Graph ID (`g-xxxxxxxxxx`) into:
   - `Agents/v3/Agents/.env` → `GRAPH_ID=g-xxxxxxxxxx`
   - **If deployed on AWS ECS Fargate / ECR:** Update `GRAPH_ID` in the ECS Task Definition (`AutoClimDS-Task`) and force a new deployment (and rebuild/push the Docker image from `Agents/v3/Dockerfile` if you added new Python agent code; see `Agents/Final_LastWorkingCopy_DeployedForClass/aws_deployment_guide.md`).
4. **Validate first** ([Stage 3](#stage-3-aws-neptune-graph--vector-index-check)), then delete or snapshot the old Neptune graph to avoid paying for two idle graphs (~$150–$350/mo per graph).

---

### Phase 5B: Refresh Local SQLite Cache (`climate_knowledge_graph.db`)

To test new datasets **immediately** in the Streamlit app and specialized agents without waiting for a full Neptune Analytics import (~30–60 min):

```bash
cd Agents/v3/Agents
python load_new_datasets_to_sqlite.py
```
What this does:
- Automatically creates `stored_datasets` and `dataset_relationships` tables in `Agents/v3/Agents/climate_knowledge_graph.db` if running on a fresh clone.
- Reads `FloodNetData/floodnet_json/floodnet_data.json`, `FloodSimBenchData/floodsimbench_json/floodsimbench_data.json`, `MRMSData/mrms_json/mrms_data.json`, and `US311Data/us311_json/us311_data.json` (skipping any JSON not downloaded locally yet; add custom JSONs to `NEW_DATASET_FILES` as needed).
- Normalizes `links` (populating both `"url"` and `"href"` plus `type`) and runs `INSERT OR REPLACE INTO stored_datasets`.
- Restart the Streamlit UI to pick up changes:
  ```bash
  cd Agents/v3/Agents
  python -m streamlit run app_new_streamlitv2.py --server.port=8501
  ```

---

## 5. How to Add a New Dataset and Its Access Routes

Adding a dataset properly means making it **discoverable** (metadata, keywords, variables, spatial/temporal bounds) **AND retrievable** (access routes stored in `links` / `Link` nodes so acquisition agents can download data autonomously).

### Step 1: Write a Metadata Scraper in KG JSON Format

Create `Agents/v3/<NewSource>Data/<newsource>_scraper.py` (modeled on `Agents/v3/FloodNetData/floodnet_scraper.py`). Your script must produce a JSON object with top-level class arrays matching `json_to_csvs.py` (`Dataset`, `Location`, `Variable`, `Organization`, `Platform`, `ScienceKeyword`):

```json
{
  "Dataset": [
    {
      "dataset_id": "MY_SOURCE_PRECIP_01",
      "short_name": "MY_SOURCE_PRECIP_01",
      "title": "My Source Daily Precipitation Gridded Dataset",
      "summary": "Daily precipitation estimates over CONUS in NetCDF format.",
      "description": "Detailed description used by embeddings and ML mapping.",
      "version_id": "1.0",
      "processing_level_id": "2",
      "online_access_flag": true,
      "data_center": "MY_AGENCY",
      "archive_center": "MY_ARCHIVE",
      "frequency": "daily",
      "time_start": "2020-01-01T00:00:00Z",
      "time_end": "2025-12-31T23:59:59Z",
      "boxes": ["24.0 -125.0 50.0 -66.0"],
      "polygons": [],
      "points": [],
      "organizations": [{"short_name": "MY_AGENCY"}],
      "platforms": [{"short_name": "MY_SENSOR"}],
      "science_keywords": [
        {
          "category": "EARTH SCIENCE",
          "topic": "ATMOSPHERE",
          "term": "PRECIPITATION",
          "variable_level_1": "LIQUID PRECIPITATION"
        }
      ],
      "links": [
        {
          "href": "https://data.example.org/thredds/dodsC/precip_daily.nc",
          "rel": "http://esipfed.org/ns/fedsearch/1.1/data#",
          "hreflang": "en-US",
          "description": "Direct OPeNDAP/NetCDF data access endpoint"
        },
        {
          "href": "https://data.example.org/docs/precip_daily",
          "rel": "http://esipfed.org/ns/fedsearch/1.1/metadata#",
          "hreflang": "en-US",
          "description": "Dataset documentation & landing page"
        }
      ]
    }
  ],
  "Location": [...],
  "Variable": [...],
  "Organization": [...],
  "Platform": [...],
  "ScienceKeyword": [...]
}
```

### Step 2: Define & Score Access Routes (`links` / `Link` / `hasLink`)

AutoClimDS determines how to download a dataset from its `links` array:

1. **How `KGNeptune/json_to_csvs.py` processes routes (`process_dataset_with_links`):**
   - Iterates `dataset["links"]` (requires `"href"` key on each link dict; NOAA format also reads `RelatedUrl`).
   - Creates a separate `Link` vertex (`link_{dataset_id}_{idx}`) and a `(:Dataset)-[:hasLink]->(:Link)` edge.
   - Automatically classifies `link_type` from URL pattern:
     - `s3://...` → `S3`
     - Hostname is `earthdata.nasa.gov` or `*.earthdata.nasa.gov` → `Earthdata`
     - Starts with `https://doi.org/` → `DOI`
     - Starts with `http` → `HTTP`
     - Anything else → `Other`
   - Calls `_check_reliable_link(links)` to set `has_reliable_link=True` on the `Dataset` node if any link:
     - Ends with a recognized climate file extension (`.nc`, `.nc3`, `.nc4`, `.hdf`, `.hdf5`, `.h5`, `.grib`, `.grib2`, `.grb`, `.grb2`, `.csv`, `.zarr`, `.netcdf`), **OR**
     - Has a parent domain (`https://host.domain`) listed in `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv`.

2. **How Runtime Agents Consume Access Routes:**
   - **Priority 1 (SQLite):** `nasa_cmr_data_acquisition_agent_V1.py` (`get_dataset_metadata`) checks `stored_datasets.links` in `climate_knowledge_graph.db`. Note that `stored_datasets.links` uses `"url"` (mapped automatically from Neptune `properties(link)` by `StoreDatasetRelationshipsTool`, or preserved directly by `load_new_datasets_to_sqlite.py`).
   - **Priority 2 (Neptune Fallback):** If not cached in SQLite, queries `MATCH (d:Dataset)-[:hasLink]-(link)` in Neptune.
   - **Tip for Direct Access:** Put direct downloadable data endpoints (S3, `.nc`/`.csv`/`.grib2` HTTP URLs, SODA `.json`, OPeNDAP/THREDDS, ERDDAP) **with `rel: ".../data#"`** first, and documentation/DOI links second!

3. **Whitelist New Domains:**
   - Append your new host domain (e.g., `https://data.example.org`) to `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv` so `has_reliable_link` evaluates to `True`.
   - Whitelist new domains in `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv` so `has_reliable_link` evaluates to `True`.
   - `load_new_datasets_to_sqlite.py` automatically normalizes `"href"` → `"url"` and infers `"type"` when loading scraper JSONs into `stored_datasets.links`.

> **Tip:** Both `KGNeptune/json_to_csvs.py` and `Agents/v3/KGNeptune/json_to_csvs.py` are now kept identical and support `EMBEDDING_MODEL_NAME` (`BAAI/bge-small-en-v1.5` default).

### Step 3: Register the Dataset in KG Builders

1. **Upload JSON to S3:**
   ```bash
   aws s3 cp <newsource>_data.json s3://autoclimds-simulation-kg/<NewSource>Data/<newsource>_data.json
   ```
2. **Add to `Agents/v3/KGNeptune/json_to_csvs.py` (and root `KGNeptune/json_to_csvs.py`) inside `convert_to_csvs()`:**
   ```python
   nasa_noaa_files = [
       'NOAAData/noaa_nasa_enhanced_multi_query.json',
       'NasaCMRData/structured_cmr_data.json',
       'FloodNetData/floodnet_data.json',
       'FloodSimBenchData/floodsimbench_data.json',
       'MRMSData/mrms_data.json',
       'US311Data/us311_data.json',
       '<NewSource>Data/<newsource>_data.json',  # <-- Add here
   ]
   ```
3. **Add to `Agents/v3/Agents/load_new_datasets_to_sqlite.py` inside `NEW_DATASET_FILES`:**
   ```python
   NEW_DATASET_FILES = {
       "FloodNet":      "../FloodNetData/floodnet_json/floodnet_data.json",
       "FloodSimBench": "../FloodSimBenchData/floodsimbench_json/floodsimbench_data.json",
       "MRMS":          "../MRMSData/mrms_json/mrms_data.json",
       "<NewSource>":   "../<NewSource>Data/<newsource>_json/<newsource>_data.json",  # <-- Add here
   }
   ```
4. **Optionally run `ML Model/predict_cmr.py`** if you want ClimateBERT CESM variable predictions (`hasCESMVariable`) generated for your new dataset entries.

### Step 4: Wire Runtime Acquisition & Orchestrator Routing (If Custom API)

- **Case A — Standard HTTP / S3 / NetCDF / CSV / OPeNDAP Dataset:**  
  No new agent needed! `knowledge_graph_agent_bedrock.py` discovers it from Neptune/SQLite, saves `links` into `climate_knowledge_graph.db`, and `nasa_cmr_data_acquisition_agent_V1.py` handles downloading/parsing via those links.
- **Case B — Custom API, Auth, Pagination, or Binary Format (like GRIB2 / Socrata / HuggingFace):**  
  1. Create `Agents/v3/Agents/<newsource>_data_acquisition_agent.py` using `floodnet_data_acquisition_agent.py` as template:
     - `Search<NewSource>KGTool(BaseTool)`: Queries `stored_datasets` in `climate_knowledge_graph.db`.
     - `Download<NewSource>Tool(BaseTool)`: Calls your API/endpoint and writes outputs to `<newsource>_downloads/` (so `CodeExecutionTool` & Streamlit 3-tier packaging discover them).
     - `get_<newsource>_agent()`: Returns a LangChain `AgentExecutor` backed by `BedrockClaudeLLM`.
  2. Wire into `Agents/v3/Agents/climate_research_orchestrator_new_V1.py`:
     - Add `get_<newsource>_agent()` accessor helper.
     - Add `Call<NewSource>Agent(BaseTool)` wrapper class.
     - Append `Call<NewSource>Agent()` to `all_tools` in `create_climate_research_orchestrator()`.
     - Add its tool description & routing rule in `template` (under `AVAILABLE SPECIALIZED AGENTS` and `INTELLIGENT AGENT SELECTION GUIDELINES`), and add `<newsource>_downloads` to `_known_dirs` in `CodeExecutionTool` if needed.

---

## 6. How to Validate After an Update

Never deploy or close an update without running these checks in order.

### Validation Checklist Summary

| Stage | What You Verify | Pass Criteria |
| :--- | :--- | :--- |
| **1. Source JSON & ML** | JSON structure, `links` populated, ML predictions | Valid JSON, `Dataset` list > 0, non-empty `href`/`url`, predictions CSV covers new IDs |
| **2. Neptune CSVs** | `conversion_summary.json` & CSV headers | Zero fatal errors, `embedding_generation_enabled: true`, `Dataset` + `Link` + `hasLink` counts match |
| **3. AWS Neptune** | Node/edge counts & 384-d `topKByEmbedding` query | Graph `AVAILABLE`, OpenCypher returns updated counts, vector search returns scores > 0.5 |
| **4. Local SQLite** | `climate_knowledge_graph.db` tables & JSON payloads | `stored_datasets` & `simulation_datasets` populated, `links` JSON parses cleanly |
| **5. End-to-End** | HTTP reachability + Streamlit / Orchestrator prompt | Agent finds new dataset, downloads real file, no hallucinated URLs |

---

### Stage 1: Upstream JSON & ML Predictions Check

Run from repo root (adjust path to the JSON you updated):
```bash
python -c "
import json
path = 'Agents/v3/FloodNetData/floodnet_json/floodnet_data.json'
with open(path, encoding='utf-8') as f:
    d = json.load(f)
ds = d.get('Dataset', [])
with_links = sum(1 for x in ds if x.get('links'))
print(f'Datasets: {len(ds)}, With links: {with_links}')
assert len(ds) > 0, 'Dataset list is empty!'
assert with_links == len(ds), 'Some datasets are missing links!'
print('Sample:', ds[0].get('dataset_id'), '->', ds[0]['links'][0])
"
```

### Stage 2: Neptune OpenCypher CSV & Summary Check

Inspect `neptune_csvs/conversion_summary.json` and check that embeddings were generated:
```bash
python -c "
import json, pandas as pd
with open('Agents/v3/KGNeptune/neptune_csvs/conversion_summary.json') as f:
    s = json.load(f)
print('Summary:', json.dumps(s, indent=2))
assert s['total_nodes'] > 0 and s['total_relationships'] > 0
assert s['embedding_generation_enabled'] is True
df_link = pd.read_csv('Agents/v3/KGNeptune/neptune_csvs/link_nodes.csv', nrows=5)
print('Sample Link nodes:\n', df_link[['~id', 'link_type:String', 'url:String']])
"
```

### Stage 3: AWS Neptune Graph & Vector Index Check

Run this snippet from `Agents/v3/Agents/` (with `.env` configured with the new `GRAPH_ID`):
```bash
cd Agents/v3/Agents
python -c "
from knowledge_graph_agent_bedrock import kg_connector, embedding_model, EMBEDDING_MODEL_NAME

print('Embedding model:', EMBEDDING_MODEL_NAME)
res = kg_connector.execute_query('MATCH (n) RETURN labels(n) AS lbl, count(*) AS cnt ORDER BY cnt DESC LIMIT 15')
print('Top node counts:', res.get('results', []))

vec_res = kg_connector.vector_search_by_type('surface precipitation rainfall', 'ScienceKeyword', top_k=5)
print('Vector search hits:', len(vec_res))
for r in vec_res:
    print(' ', r.get('term'), 'score=', r.get('score'))
assert len(vec_res) > 0, 'Vector search returned 0 results!'
"
```
Also verify an end-to-end graph traversal (`Dataset → hasLink → Link`) using `ExploreGraphStructureTool` or running `python knowledge_graph_agent_bedrock.py`.

### Stage 4: Local SQLite (`climate_knowledge_graph.db`) Check

Run from `Agents/v3/Agents/`:
```bash
cd Agents/v3/Agents
python -c "
import sqlite3, json
conn = sqlite3.connect('climate_knowledge_graph.db')
cur = conn.cursor()
for tbl in ['stored_datasets', 'dataset_relationships', 'simulation_datasets']:
    cur.execute(f'SELECT count(*) FROM {tbl}')
    print(f'{tbl}: {cur.fetchone()[0]} rows')

cur.execute('SELECT dataset_id, title, links FROM stored_datasets LIMIT 10')
for did, title, links_json in cur.fetchall():
    links = json.loads(links_json) if links_json else []
    urls = [l.get('url') or l.get('href') for l in links if isinstance(l, dict)]
    print(f'  [{did}] {title[:55]} | routes={len(urls)} | sample={urls[0] if urls else None}')
conn.close()
"
```

### Stage 5: Access Route & End-to-End Agent Smoke Tests

1. **Access Route Reachability Test** (checks HTTP 200 / auth status of stored routes):
   ```bash
   python -c "
   import sqlite3, json, requests
   conn = sqlite3.connect('Agents/v3/Agents/climate_knowledge_graph.db')
   rows = conn.execute('SELECT dataset_id, links FROM stored_datasets').fetchall()
   for did, lj in rows:
       for l in json.loads(lj or '[]'):
           u = l.get('url') or l.get('href', '')
           if u.startswith('http'):
               try:
                   r = requests.head(u, timeout=10, allow_redirects=True)
                   print(r.status_code, did, u[:70])
               except Exception as e:
                   print('ERR', did, u[:70], e)
               break
   "
   ```
2. **Simulation KG Check** (verifies ERA5 & CMIP6 local loaders):
   ```bash
   cd Agents/v3/Agents
   python simulation_kg_agent.py
   ```
3. **Full UI & Orchestrator Smoke Test:**
   Launch Streamlit (`python -m streamlit run app_new_streamlitv2.py`) and run these 5 test prompts:
   - **Observational + KG:** *"Find sea surface temperature datasets from NOAA or NASA and inspect their download links."*
   - **Simulation (ERA5):** *"Get monthly 2m temperature for New York City from ERA5 for 2020 and plot it."*
   - **Urban Flood Sensors:** *"Search FloodNet flood depth events in Brooklyn and summarize peak depths."*
   - **Radar Precipitation:** *"Find MRMS QPE hourly precipitation products."*
   - **311 Complaints:** *"Retrieve NYC 311 street flooding complaints for September 2021."*

---

## 7. Component Status Table

| Component | Status | What Actually Happens Today |
| :--- | :--- | :--- |
| **Observational & CESM Scrapers (`NasaDataAPI.py`, `NOAADataAPI.py`, `cesm_scraper.py`, `fix_cesm_csv.py`)** | **Done** | Harvests NASA CMR (`structured_cmr_data.json`), NOAA OneStop/NCEI (`noaa_nasa_enhanced_multi_query.json`), and CESM2 LENS2 variables (`cesm_variables_raw.csv`); `fix_cesm_csv.py` uses portable relative paths and `--input`. |
| **v2/v3 Urban & Radar Scrapers (`floodnet_scraper.py`, `floodsimbench_scraper.py`, `mrms_scraper.py`, `us311_scraper.py`)** | **Done** | Fetches NYC FloodNet, Hugging Face FloodSimBench, NOAA MRMS, and 4-city US 311 metadata into KG JSON and auto-uploads to `s3://autoclimds-simulation-kg/`. |
| **Link & Domain Preprocessing (`NasaCMRData/linkPreprocessing/*.py`)** | **Done** | Extracts parent domains, probes OPeNDAP/ERDDAP/WMS/WFS/REST capabilities, verifies child URLs, and updates `assumed_working_parent_domains.csv` (Git LFS). |
| **ClimateBERT CESM Variable Mapper (`ML Model/train.py`, `predict_cmr.py`)** | **Done** | Fine-tuned `climatebert/distilroberta-base-climate-f` maps datasets to CESM variables (`cmr_dataset_predictions.csv` on S3); `predict_cmr.py` falls back cleanly to CPU if CUDA fails, though it reads local S3-bootstrapped JSONs. |
| **OpenCypher CSV & Vector Builder (`KGNeptune/json_to_csvs.py` & `Agents/v3/KGNeptune/json_to_csvs.py`)** | **Done** | Both copies are synced; generates Neptune OpenCypher CSVs + 384-d `BAAI/bge-small-en-v1.5` `embedding:vector` columns (all queued nodes flushed before CSV write), supports `--input` local/S3 runs, and uploads full builds to `neptune_csvs/`. |
| **AWS Neptune Analytics Cloud KG (`knowledge_graph_agent_bedrock.py`, `nasa_cmr_data_acquisition_agent_V1.py`)** | **Done** | SigV4 OpenCypher + `topKByEmbedding` vector search across ~1.48M nodes & `Link` traversal (`hasLink`) on AWS Neptune (`GRAPH_ID`) using Bedrock Claude Sonnet 4.5 (`temperature=0.1`). |
| **Multi-Agent Orchestrator & Web UI (`climate_research_orchestrator_new_V1.py`, `app_new_streamlitv2.py`)** | **Done** | Routes queries across NASA CMR, Simulation KG/Data, FloodNet, FloodSimBench, MRMS, US 311, OpenFEMA, Semantic Scholar, Verification, Comparison, and sandboxed code execution. |
| **Local SQLite Registry & Loader (`climate_knowledge_graph.db`, `load_new_datasets_to_sqlite.py`)** | **Partial** | Auto-creates SQLite schema, normalizes `href` → `url` + `type`, and loads FloodNet, FloodSimBench, MRMS, and US311 locally; **however**, serves only as a queried-dataset cache + v3 registry and does **not** hold the ~106K NASA/NOAA vector index locally. |
| **Simulation KG & ESGF/CDS Loaders (`simulation_kg_agent.py`, `ERA5Data/era5_scraper.py`, `CMIP6Data/cmip6_meta_resolver.py`)** | **Partial** | Live CDS/STAC scraper for ERA5 and local SQLite `simulation_datasets` search/validation run offline without Neptune; **however**, CMIP6 has no automated full-catalog ESGF harvester (uses pre-built `220514_CMIP6_metaData_restartedInd-24949000.json` snapshot) and requires local `ERA5Meta/` + `CMIP6Meta/`. |
| **Streamlit Auth & Repo Cleanup (`user_config.json`, `Agents/v2_Deployment/`)** | **Partial** | Salted PBKDF2-HMAC-SHA256 (600k iterations) + allowlist auth exists in `app_new_streamlitv2.py` (clear legacy raw SHA-256 `password_hash` entries in `user_config.json` on upgrade), but ships with `ADMIN_DEFAULT_PASS = "admin123"`, pre-populated emails, and legacy duplicate folders (`v2_Deployment/`, non-V1 files). |
| **Lightweight JSONL Crawler (`Agents/v3/Agents/knowledge_graph_crawler.py`)** | **Prototype / Unwired** | Standalone demo script harvesting 10 sample ESGF/NASA CMR records to `raw_graph_data.jsonl`; not wired into `json_to_csvs.py` or `climate_knowledge_graph.db`. |
| **Pure-Local Vector Replacement for Full Neptune KG (~1.48M Nodes)** | **Not Implemented** | Full-catalog observational semantic search still requires a running AWS Neptune Analytics cluster (`GRAPH_ID`). |

---

## 8. Important Gotchas & Troubleshooting

1. **Embedding Model Consistency (`all-MiniLM-L6-v2` vs `BAAI/bge-small-en-v1.5`):**
   - Both produce **384-dimensional vectors**, so queries will not crash on dimension mismatch.
   - However, embedding spaces from different models are **not aligned**! Always ensure `EMBEDDING_MODEL_NAME` in `KGNeptune/json_to_csvs.py` matches `Agents/v3/Agents/knowledge_graph_agent_bedrock.py` (`BAAI/bge-small-en-v1.5` recommended) before regenerating Neptune CSVs.
2. **Duplicate `KGNeptune/json_to_csvs.py` Copies:**
   - Root `KGNeptune/json_to_csvs.py` and `Agents/v3/KGNeptune/json_to_csvs.py` are synced (both use `BAAI/bge-small-en-v1.5`, all 6 S3 observational/urban feeds, `--input`, and pre-CSV embedding flush). If you modify one, update the other so they stay identical.
3. **Working Directory Matters for `climate_knowledge_graph.db`:**
   - Agents use relative path `"climate_knowledge_graph.db"`. Always launch Streamlit or test scripts from **`Agents/v3/Agents/`** so all agents read and write to the exact same SQLite file!
4. **Local `ERA5Meta/` & `CMIP6Meta/` Required for `simulation_kg_agent.py`:**
   - `simulation_kg_agent.py` looks for `ERA5Data/ERA5Meta/` and `CMIP6Data/CMIP6Meta/` relative to the repo root (`ROOT_DIR`). If those folders are empty locally, download them from S3 (`aws s3 sync s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/ ERA5Data/ERA5Meta/`).
5. **AWS Bedrock `top_p` Parameter Error:**
   - Newer Claude models on Bedrock (`us.anthropic.claude-sonnet-4-5-20250929-v1:0`) do not allow specifying both `temperature` and `top_p`. Agents in `v3` use only `temperature: 0.1`.
6. **Git LFS Files:**
   - Check `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv` and `ML Model/models/*.pth` — if they show ~130-byte text pointers (`version https://git-lfs.github.com/spec/v1`), pull/fetch the actual assets from S3 (`s3://autoclimds-simulation-kg/`) or `git lfs pull`.

---

## 9. Known Issues & Half-Finished Work

Be aware of the following remaining architectural debt and incomplete migrations in the `v3` codebase before extending it:

### 9.1 Knowledge Graph & Ingestion Pipeline
1. **No Full-Catalog Local Vector Index Without AWS Neptune:**
   - Local `climate_knowledge_graph.db` (`stored_datasets`) acts as a **selected-dataset cache** plus the v2/v3 urban/radar datasets (`FloodNet`, `FloodSimBench`, `MRMS`, `US311`).
   - Full ~106K-dataset observational semantic vector search (`knowledge_graph_agent_bedrock.py`, `nasa_cmr_data_acquisition_agent_V1.py`) still requires a live **AWS Neptune Analytics** cluster (`GRAPH_ID`). Migrating all ~1.48M nodes/embeddings to a pure-local vector store (e.g., SQLite/FAISS/Chroma) is **not implemented** in `v3`.
2. **Structural Duplication & Slow O(N²) Similarity in `json_to_csvs.py`:**
   - Root `KGNeptune/`, `NasaCMRData/`, `ML Model/` are duplicated under `Agents/v3/` as part of the v3 deployment bundle; consolidating into a single package is unfinished.
   - `create_cesm_similarity_relationships` runs pairwise `SequenceMatcher` across ~2,245 CESM variables (~2.5M comparisons), adding several minutes even to targeted single-dataset `--input` runs.
   - `_upload_csvs_to_s3(output_dir_path, 'neptune_csvs')` still runs automatically on default (`--input` omitted) S3 builds even without `--upload-s3` (logs a warning if write credentials are absent).
3. **No Automated Full-Catalog CMIP6 Scraper:**
   - `CMIP6Data/cmip6_meta_resolver.py` inspects, searches, and downloads files *using* an existing local CMIP6 metadata JSON (`CMIP6Meta/220514_CMIP6_metaData_restartedInd-24949000.json`), rather than harvesting and rebuilding that ~100K+ CMIP6 catalog file from ESGF from scratch.
4. **`ML Model/predict_cmr.py` Local-Only Inputs:**
   - Reads metadata from local `NasaCMRData/`, `CMIP6Data/`, and `ERA5Data/` directories (requires running [Section 2.4](#24-fresh-machine-s3-bootstrap-day-1-setup) first; no automatic S3 fallback).

### 9.2 Agents, Prototypes & Deployment Hygiene
1. **Unwired Crawler Prototype (`knowledge_graph_crawler.py`):**
   - `Agents/v3/Agents/knowledge_graph_crawler.py` is a standalone demo script that harvests 10 sample ESGF/NASA CMR records into `raw_graph_data.jsonl`. It is **not** connected to `json_to_csvs.py` or `climate_knowledge_graph.db`.
2. **Duplicate Agent & Deployment Directories:**
   - The repo retains `Agents/v2_Deployment/` alongside `Agents/v3/`, plus legacy non-V1 files (`climate_research_orchestrator.py`, `nasa_cmr_data_acquisition_agent.py`) inside `Agents/v3/Agents/`. Cleaning up or archiving unused variants is still pending.
3. **Standalone `knowledge_graph_agent_bedrock.py` vs Orchestrator Routing:**
   - In `v3`, `climate_research_orchestrator_new_V1.py` routes observational discovery/Neptune calls through `nasa_cmr_data_acquisition_agent_V1.py` rather than calling `knowledge_graph_agent_bedrock.py` directly (`knowledge_graph_agent_bedrock.py` is only invoked standalone or by `cesm_lens_langchain_agent.py` / legacy `climate_research_orchestrator.py`).
4. **Hardcoded Admin Fallback & Auth Hardening:**
   - `Agents/v3/Agents/app_new_streamlitv2.py` ships with `ADMIN_DEFAULT_PASS = "admin123"` and personal Columbia emails in `Agents/v3/Agents/user_config.json`. Replace both before any multi-user or public deployment.
