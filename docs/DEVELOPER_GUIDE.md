# AutoClimDS Developer Guide

> **Audience:** Incoming graduate researcher / developer taking over AutoClimDS (end-user instructions live separately in **[`docs/USER_GUIDE.md`](USER_GUIDE.md)**).  
> **Goal:** Run, update, extend, evaluate, and validate the AutoClimDS Knowledge Graph and agent suite without prior context.  
> **Active Branch / Codebase:** Branch `v3` (`NasaCMRData/`, `CMIP6Data/`, `ERA5Data/`, `ML Model/`, `KGNeptune/`, `tests/`, `.github/workflows/` + `Agents/v3/`).

---

## Start Here: The 30-Second Big Picture

Think of AutoClimDS as a climate research assistant backed by **two memory books**:
1. **The Cloud Map (AWS Neptune Analytics):** A large graph (~1.48M nodes) linking NASA satellites, NOAA stations, climate models (CMIP6 / ERA5 / CESM), and download URLs.
2. **The Local Notebook (`climate_knowledge_graph.db`):** A fast SQLite file on your computer for quick local datasets (NYC FloodNet, FloodSimBench, MRMS radar, 311 complaints), simulation catalogs, and cached search results.

### What Do You Need to Do Today?

| Your Goal | Jump To | Time / Cloud Cost |
| :--- | :--- | :--- |
| **Set up a brand-new laptop from scratch** | [Section 2 (Day-1 Setup)](#2-prerequisites-credentials--environment-setup) | ~10 min / `$0` |
| **Add a local/city dataset quickly (no cloud rebuild)** | [Phase 5B](#phase-5b-refresh-local-sqlite-cache) | ~2 min / `$0` |
| **Run a full Knowledge Graph rebuild on AWS** | [Section 4 (Phases 1 → 5A)](#4-kg-update-pipeline-scripts--exact-order-to-run-them) | 1–2 hrs / AWS Neptune |
| **Add a new dataset & its download routes** | [Section 5](#5-how-to-add-a-new-dataset-and-its-access-routes) | 15–30 min |
| **Check if an update worked** | [Section 6](#6-how-to-validate-after-an-update) | ~5 min |

### Jargon Decoder (Everyday Translation)

| Term | Plain-English Meaning |
| :--- | :--- |
| **OpenCypher CSVs** | Spreadsheet tables of nodes (`*_nodes.csv`) and connections (`*_edges.csv`) that AWS Neptune imports. |
| **Embeddings (`BAAI/bge-small-en-v1.5`)** | Turns text into 384 "meaning numbers" (`embedding:vector`) so `"rainfall"` matches `"precipitation"` automatically. |
| **CESM Variables** | Standardized NCAR climate model codes (`PRECT` = rain, `TREFHT` = 2m temperature) used to link agencies together. |
| **Link / `hasLink`** | The clickable download URLs and API endpoints stored inside the graph for each dataset. |
| **UMM-JSON / STAC / SODA** | Standard metadata formats used by NASA CMR (`UMM-JSON`), Copernicus ERA5 (`STAC`), and City Open Data (`SODA`). |
| **DRS Tuple / SigV4** | CMIP6's 10-part dataset naming convention (`DRS`) and AWS's secure request signing method (`SigV4`). |

---

## Table of Contents

1. [Architecture & Key Files (`v3`)](#1-architecture--key-files-v3)
2. [Prerequisites, Credentials & Environment Setup](#2-prerequisites-credentials--environment-setup)
3. [Data Sources Inventory](#3-data-sources-inventory)
4. [KG Update Pipeline: Scripts & Exact Order to Run Them](#4-kg-update-pipeline-scripts--exact-order-to-run-them)
5. [How to Add a New Dataset and Its Access Routes](#5-how-to-add-a-new-dataset-and-its-access-routes)
6. [How to Validate After an Update](#6-how-to-validate-after-an-update)
7. [Component Status Table](#7-component-status-table)
8. [Important Gotchas & Troubleshooting](#8-important-gotchas--troubleshooting)
9. [Known Issues & Half-Finished Work](#9-known-issues--half-finished-work)
10. [Query-Level Ledger, Metrics Report & Evaluation Suite](#10-query-level-ledger-metrics-report--evaluation-suite)

---

## 1. Architecture & Key Files (`v3`)

In plain English, upstream scrapers gather metadata JSONs → link checkers verify URLs → an AI classifier maps variables to CESM names → `json_to_csvs.py` compiles Neptune CSVs + 384-d vectors onto S3 → agents read from **AWS Neptune** (cloud) and **`climate_knowledge_graph.db`** (local SQLite).

```mermaid
flowchart TD
    subgraph S1["Phase 1: Data Source Scrapers"]
        NASA["NASA CMR (NasaDataAPI.py)"]
        NOAA["NOAA OneStop (NOAADataAPI.py)"]
        CESM["CESM2 Vars (cesm_scraper.py)"]
        CMIP6["CMIP6 (cmip6_meta_resolver.py)"]
        ERA5["ERA5 (era5_scraper.py)"]
        V3["FloodNet / FloodSimBench / MRMS / US311"]
    end

    subgraph S2["Phase 2 & 3: Clean Links & Map Variables"]
        LINKS["Link Checker (linkPreprocessing/*.py)"]
        ML["ClimateBERT Mapper (predict_cmr.py)"]
    end

    subgraph S3["Phase 4: Build Graph Tables"]
        CSV["OpenCypher CSV + 384-d Vectors<br/>json_to_csvs.py"]
        S3B[("Public S3 Bucket<br/>s3://autoclimds-simulation-kg/")]
    end

    subgraph S4["Phase 5: Runtime Stores & Agents"]
        NEP[("AWS Neptune Analytics<br/>(Full Cloud KG)")]
        SQL[("Local SQLite DB<br/>climate_knowledge_graph.db")]
        AGENTS["v3 Agents & Streamlit UI<br/>Agents/v3/Agents/"]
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

### Which Files Actually Run in `v3`?
The repo keeps older versions alongside `v3`. **Always edit the `v3` production column below:**

| Layer | Active Production File (`v3`) | Legacy Copy (Ignore) |
| :--- | :--- | :--- |
| **Streamlit Web UI** | `Agents/v3/Agents/app_new_streamlitv2.py` | `Agents/app_new_streamlitv1.py` |
| **Master Orchestrator** | `Agents/v3/Agents/climate_research_orchestrator_new_V1.py` | `Agents/v3/Agents/climate_research_orchestrator.py` |
| **NASA CMR + Cloud KG** | `Agents/v3/Agents/nasa_cmr_data_acquisition_agent_V1.py` | `Agents/v3/Agents/nasa_cmr_data_acquisition_agent.py` |
| **Standalone KG Agent** | `Agents/v3/Agents/knowledge_graph_agent_bedrock.py` | `Agents/knowledge_graph_agent_bedrock.py` |
| **Simulation KG Agent** | `Agents/v3/Agents/simulation_kg_agent.py` | `Agents/simulation_kg_agent.py` |
| **KG CSV Builder** | `Agents/v3/KGNeptune/json_to_csvs.py` (synced with root `KGNeptune/json_to_csvs.py`) | — |

---

## 2. Prerequisites, Credentials & Environment Setup

### 2.1 Install Python Packages (Python 3.10+ / 3.11)
```bash
pip install -r Agents/v3/Agents/requirements.txt   # Agents + Streamlit UI
pip install -r KGNeptune/requirements.txt          # CSV & embedding builder
pip install -r NasaCMRData/requirements.txt        # Scrapers & geospatial tools
pip install -r "ML Model/requirements.txt"         # ClimateBERT mapper
```
*(Docker builds in `Agents/v3/Dockerfile` use `python:3.11-slim` with `libgdal-dev` and `gdal-bin`.)*

### 2.2 Configure `.env`
Copy `Agents/v3/Agents/env_example` to `Agents/v3/Agents/.env` and fill in your credentials:

| Variable | Used For | Default / Notes |
| :--- | :--- | :--- |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | Bedrock, Neptune, S3 Uploads | Region: `us-east-2` |
| `BEDROCK_REGION`, `BEDROCK_MODEL_ID` | Claude LLM Reasoning | `us-east-2`, `us.anthropic.claude-sonnet-4-5-20250929-v1:0` |
| `NEPTUNE_REGION`, `GRAPH_ID` | Cloud KG Queries | `us-east-2`, Neptune Analytics graph ID (`g-xxxx`) |
| `EMBEDDING_MODEL_NAME` | Semantic Vector Search | `BAAI/bge-small-en-v1.5` (384-d; must match build & query!) |
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | NASA CMR Downloads | Register free at `urs.earthdata.nasa.gov` |
| `NOAA_CDO_TOKEN`, `NOAA_CDO_EMAIL` | NOAA CDO / `NOAADataAPI.py` | Token from `ncdc.noaa.gov/cdo-web/token` |
| `CDSAPI_URL`, `CDSAPI_KEY` | ERA5 Downloads | `https://cds.climate.copernicus.eu/api` |
| `SOCRATA_APP_TOKEN`, `MAPBOX_ACCESS_TOKEN` | Optional API Limits / Geocoding | Prevents 311 throttling; Mapbox fallback in `NasaDataAPI.py` |
| `AUTO_CLIM_DATA_DIR`, `AUTOCLIMDS_LEDGER_DB` | Persistent Runtime & Ledger Storage | Defaults to `.` locally; set `/mnt/efs/data` on ECS so sessions, logs, `query_ledger.db`, and `reports/` persist |
| `AUTOCLIMDS_RUN_TAG` | Before/After Metrics Cohort Tag | Optional tag (e.g., `prod_sonnet_4_5`, `kg_v3`) stamped onto ledger rows for A/B comparisons |

### 2.3 Public S3 Data Bucket (`s3://autoclimds-simulation-kg/`)
Large JSONs, ML predictions, and ~3 GB of Neptune CSVs are hosted on S3 instead of Git (`https://autoclimds-simulation-kg.s3.us-east-2.amazonaws.com/`). Anyone can **read** via public HTTPS; **writing** requires lab AWS IAM credentials.

### 2.4 Fresh-Machine S3 Bootstrap (Day-1 Setup)
After cloning (`git checkout v3`), pull Git LFS files and download the S3 metadata folders needed by `simulation_kg_agent.py` and `ML Model/predict_cmr.py`:

```bash
git lfs pull

# Simulation metadata (needed locally by simulation_kg_agent.py & predict_cmr.py)
aws s3 sync s3://autoclimds-simulation-kg/CMIP6Data/CMIP6Meta/ CMIP6Data/CMIP6Meta/ --no-sign-request
aws s3 sync s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/ ERA5Data/ERA5Meta/ --no-sign-request
aws s3 sync s3://autoclimds-simulation-kg/CMIP6Data/CMIP6Meta/ Agents/v3/CMIP6Data/CMIP6Meta/ --no-sign-request
aws s3 sync s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/ Agents/v3/ERA5Data/ERA5Meta/ --no-sign-request

# Observational metadata (needed if running ML Model/predict_cmr.py locally)
aws s3 sync s3://autoclimds-simulation-kg/NasaCMRData/ NasaCMRData/ --no-sign-request
aws s3 cp s3://autoclimds-simulation-kg/NOAAData/noaa_nasa_enhanced_multi_query.json NasaCMRData/noaa_json/noaa_nasa_enhanced_multi_query.json --no-sign-request
```

### 2.5 Required AWS IAM Permissions
- **Runtime / Developer Role:** `bedrock:InvokeModel` (`us-east-2`), `neptune-graph:*` (`ReadDataViaQuery`, `GetGraph`, `CreateGraph`, `DeleteGraph`), and `s3:GetObject` / `PutObject` / `ListBucket` on `arn:aws:s3:::autoclimds-simulation-kg/*`.
- **Neptune S3 Import Role:** Trust policy for `neptune-graph.amazonaws.com` with `s3:GetObject` + `s3:ListBucket` on `autoclimds-simulation-kg`.

### 2.6 Streamlit UI Authentication (`user_config.json`)
`Agents/v3/Agents/app_new_streamlitv2.py` gates the browser UI behind an email allowlist and password check (`ADMIN_DEFAULT_PASS = "admin123"`). Before testing in the browser:
1. Open `Agents/v3/Agents/user_config.json`.
2. Add your email to `"allowed_emails"` and update `"admin_email"`. *(If upgrading a user whose old `"password_hash"` does not start with `"pbkdf2_sha256$"`, remove their entry under `"users"` so a salted PBKDF2-HMAC-SHA256 hash is created on next login.)*
3. Sign in at `http://localhost:8501` (change `ADMIN_DEFAULT_PASS` before any public deployment).

### 2.7 Lab AWS Resource Inventory (Region: `us-east-2`)

| AWS Service | Resource Name / URI | Purpose |
| :--- | :--- | :--- |
| **S3** | `s3://autoclimds-simulation-kg/` | Source JSONs, ML predictions, ~3 GB `neptune_csvs/` |
| **Neptune Analytics** | Configured via `GRAPH_ID` (`g-...`) | Cloud OpenCypher + 384-d vector index |
| **ECS Cluster / Task** | `AutoClimDS-Cluster` / `AutoClimDS-Task` | Containerized Streamlit deployment (`aws_deployment_guide.md`) |
| **ECR Repository** | `682033467946.dkr.ecr.us-east-2.amazonaws.com/autoclimds` | Docker images built from `Agents/v3/Dockerfile` |
| **EFS Storage** | `AutoclimDS-Storage` (`/mnt/efs/data`) | Persistent storage for sessions, downloads, SQLite DB, `query_ledger.db`, and `reports/` |

---

## 3. Data Sources Inventory

| Source | Upstream Endpoint / Portal | Scraper Script | S3 Key (`s3://autoclimds-simulation-kg/...`) |
| :--- | :--- | :--- | :--- |
| **NASA CMR** | `cmr.earthdata.nasa.gov/search/collections.{json,umm_json}` | `NasaCMRData/NasaDataAPI.py` | `NasaCMRData/structured_cmr_data.json` |
| **NOAA OneStop / NCEI / ERDDAP / CO-OPS** | `data.noaa.gov/onestop`, `ncei.noaa.gov/cdo-web/api/v2` | `NasaCMRData/NOAADataAPI.py` | `NOAAData/noaa_nasa_enhanced_multi_query.json` |
| **CESM2 LENS2 Variables** | `cesm.ucar.edu/community-projects/lens2/output-variables` | `NasaCMRData/cesm_scraper.py` + `fix_cesm_csv.py` | `NasaCMRData/cesm_variables/cesm_variables_raw.csv` |
| **CMIP6 (ESGF)** | ESGF Solr (`llnl.gov`, `dkrz.de`, `ipsl.upmc.fr`) | `CMIP6Data/cmip6_meta_resolver.py` | `CMIP6Data/CMIP6Meta/` |
| **ECMWF ERA5 (CDS)** | `cds.climate.copernicus.eu` | `ERA5Data/era5_scraper.py` | `ERA5Data/ERA5Meta/` |
| **NYC FloodNet** | NYC Open Data `aq7i-eu5q.json` | `Agents/v3/FloodNetData/floodnet_scraper.py` | `FloodNetData/floodnet_data.json` |
| **FloodSimBench** | Hugging Face `chrimerss/FloodSimBench` | `Agents/v3/FloodSimBenchData/floodsimbench_scraper.py` | `FloodSimBenchData/floodsimbench_data.json` |
| **NOAA MRMS Radar** | `nssl.noaa.gov/projects/mrms/operational/tables.php` | `Agents/v3/MRMSData/mrms_scraper.py` | `MRMSData/mrms_data.json` |
| **US City 311** | Socrata (NYC `erm2-nwe9`, Chicago `v6vf-nfxy`, SF `vw6y-z8j6`, Austin `xwdj-i9he`) | `Agents/v3/US311Data/us311_scraper.py` | `US311Data/us311_data.json` |

> **Live-Only Sources (Queried at runtime, not pre-indexed in KG CSVs):** OpenFEMA (`fema_data_acquisition_agent.py`) and Semantic Scholar (`scholar_data_acquisition_agent.py`).

---

## 4. KG Update Pipeline: Scripts & Exact Order to Run Them

### Pick Your Update Scope

| Scope | When to Run | Phases Needed | Cost |
| :--- | :--- | :--- | :--- |
| **Fast Local / Urban Dataset** | Adding FloodNet, MRMS, FloodSimBench, US311, or custom JSON | Phase 1D → **Phase 5B** | `$0` |
| **Full Catalog Refresh** | Quarterly / Semesterly (NASA + NOAA + new v3 datasets) | Phase 1A → 2 → 3.3 → 4 → **5A** | Neptune import |
| **CESM Variable / Model Upgrade** | Only if NCAR adds CESM2 variables | Phase 1B → 3.1–3.3 → 4 → **5A** | GPU recommended |
| **New Timestamps for Live APIs** | Never (FloodNet, 311, MRMS, FEMA fetch live at query time) | *None* | `$0` |

### Safety First: Back Up Before Updating
> `json_to_csvs.py` overwrites `s3://autoclimds-simulation-kg/neptune_csvs/` on full S3 runs, and `load_new_datasets_to_sqlite.py` uses `INSERT OR REPLACE`. Snapshot first:
```bash
cp Agents/v3/Agents/climate_knowledge_graph.db Agents/v3/Agents/climate_knowledge_graph.db.bak_$(date +%Y%m%d)
aws s3 sync s3://autoclimds-simulation-kg/neptune_csvs/ s3://autoclimds-simulation-kg/backups/neptune_csvs_$(date +%Y%m%d)/
```

---

### Phase 1: Harvest Metadata from Upstream Sources
*In plain English: Download fresh catalog descriptions and download links from data providers.*

- **1A. NASA CMR & NOAA OneStop (writes locally → upload to S3):**
  ```bash
  cd NasaCMRData
  python NasaDataAPI.py    # -> json_files/structured_cmr_data.json, individual_cmr_data.json
  python NOAADataAPI.py    # -> noaa_json/noaa_nasa_enhanced_multi_query.json (needs NOAA_CDO_TOKEN)
  aws s3 cp json_files/structured_cmr_data.json s3://autoclimds-simulation-kg/NasaCMRData/structured_cmr_data.json
  aws s3 cp noaa_json/noaa_nasa_enhanced_multi_query.json s3://autoclimds-simulation-kg/NOAAData/noaa_nasa_enhanced_multi_query.json
  ```
- **1B. CESM2 Variables (only if NCAR updates variables):**
  ```bash
  cd NasaCMRData
  python cesm_scraper.py
  python fix_cesm_csv.py   # Defaults to ./cesm_variables/cesm_variables_raw.csv (or --input <path>)
  aws s3 cp cesm_variables/cesm_variables_raw.csv s3://autoclimds-simulation-kg/NasaCMRData/cesm_variables/cesm_variables_raw.csv
  ```
- **1C. Simulation Metadata (ERA5 & CMIP6):**
  ```bash
  cd ERA5Data && python era5_scraper.py
  aws s3 sync ERA5Meta/ s3://autoclimds-simulation-kg/ERA5Data/ERA5Meta/
  cd ../CMIP6Data && python cmip6_meta_resolver.py inspect
  ```
  *(Note: Keep local `ERA5Data/ERA5Meta/` and `CMIP6Data/CMIP6Meta/` synced for `simulation_kg_agent.py`.)*
- **1D. Urban, Radar & Flood Sources (these automatically upload to S3):**
  ```bash
  cd Agents/v3/FloodNetData && python floodnet_scraper.py
  cd ../FloodSimBenchData   && python floodsimbench_scraper.py
  cd ../MRMSData            && python mrms_scraper.py
  cd ../US311Data           && python us311_scraper.py
  ```

### Phase 2: Link & Domain Validation Preprocessing
*In plain English: Test which hosting domains actually serve downloadable files so agents don't chase dead web pages.*

```bash
cd NasaCMRData/linkPreprocessing
python count_parent_domains.py          # Outputs parent_domain_counts*.csv
python check_noaa_data_apis.py          # Probes OPeNDAP/ERDDAP/WMS/WFS/REST -> noaa_data_api_verification.csv
python verify_unknown_auth_children.py  # Verifies child data URLs -> noaa_unknown_auth_child_verification.csv
```
Append newly verified working hosts (`Parent Domain` column) to `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv`.

### Phase 3: ML Variable Mapping (ClimateBERT → CESM Variables)
*In plain English: Translate messy text descriptions across agencies into standardized CESM climate variable codes.*

Requires local metadata files from [Section 2.4](#24-fresh-machine-s3-bootstrap-day-1-setup).
```bash
cd "ML Model"
# python training_set_maker.py  # ONLY if CESM variable dictionary changed
# python train.py               # ONLY if retraining ClimateBERT classifier
python predict_cmr.py           # -> predictions/cmr_dataset_predictions.csv
aws s3 cp predictions/cmr_dataset_predictions.csv s3://autoclimds-simulation-kg/MLModel/predictions/cmr_dataset_predictions.csv
```

### Phase 4: Build OpenCypher CSVs & Vector Embeddings
*In plain English: Merge all S3 JSONs + ML variable mappings into Neptune node/edge CSVs and compute 384-d `BAAI/bge-small-en-v1.5` meaning vectors.*

```bash
export EMBEDDING_MODEL_NAME="BAAI/bge-small-en-v1.5"   # PowerShell: $env:EMBEDDING_MODEL_NAME="BAAI/bge-small-en-v1.5"
cd Agents/v3/KGNeptune
python json_to_csvs.py \
  --output-dir neptune_csvs \
  --generate-embeddings \
  --reliable-domains ../../../NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv
```
**Key Flags:**
- `--input`: Optional single local JSON or `s3://` URI for offline testing (skips overwriting `neptune_csvs/` on S3). Omit for the full 6-source + CMIP6/ERA5 S3 build.
- `--output-dir`: Local folder for CSVs and `conversion_summary.json` (default: `neptune_csvs`).
- `--generate-embeddings`: Writes 384-d vectors to `embedding:vector` (default: `True`).
- `--reliable-domains`: Path to `assumed_working_parent_domains.csv`.
- `--upload-s3` / `--s3-prefix`: Optional extra upload target (default S3 builds auto-upload to `s3://autoclimds-simulation-kg/neptune_csvs/`).

### Phase 5A: Refresh Cloud KG (AWS Neptune Analytics)
*In plain English: Spin up a fresh Neptune graph from the updated S3 CSVs, test it, switch `GRAPH_ID`, then delete the old graph.*

1. In **AWS Console → Amazon Neptune → Analytics → Graphs → Create graph** (or `aws neptune-graph create-graph`):
   - **Data source:** `s3://autoclimds-simulation-kg/neptune_csvs/` | **Format:** `OPEN_CYPHER` | **Vector dimension:** **`384`** | **Region:** `us-east-2`
2. Copy the new `GRAPH_ID` (`g-xxxxxxxxxx`) into `Agents/v3/Agents/.env` (and ECS Task Definition `AutoClimDS-Task` if deployed on AWS).
3. Validate ([Stage 3](#stage-3-aws-neptune-graph--vector-index-check)), then **delete the old graph** so you aren't billed ~$150–$350/mo twice.

### Phase 5B: Refresh Local SQLite Cache
*In plain English: Load new urban/radar JSONs straight into local SQLite in seconds with zero AWS Neptune wait.*

```bash
cd Agents/v3/Agents
python load_new_datasets_to_sqlite.py --from-s3   # pulls missing prebuilt JSONs from public S3
python -m streamlit run app_new_streamlitv2.py --server.port=8501
```
*(Automatically creates `stored_datasets` & `dataset_relationships` on fresh clones, downloads missing v3 JSONs from public S3 when `--from-s3` is passed, normalizes `href` → `url` + `type`, logs a `kg_update` ledger check, and refreshes the metrics report.)*

---

## 5. How to Add a New Dataset and Its Access Routes

### Step 1: Write a Metadata Scraper in KG JSON Format
Create `Agents/v3/<NewSource>Data/<newsource>_scraper.py` (modeled on `floodnet_scraper.py`) outputting a JSON with `"Dataset"`, `"Location"`, `"Variable"`, `"Organization"`, `"Platform"`, and `"ScienceKeyword"` lists.

<details>
<summary><b>Click to expand: Sample KG Dataset JSON Template</b></summary>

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
  "Location": [],
  "Variable": [],
  "Organization": [],
  "Platform": [],
  "ScienceKeyword": []
}
```
</details>

### Step 2: Define & Score Access Routes (`links` / `Link` / `hasLink`)
1. **`json_to_csvs.py` (`process_dataset_with_links`):** Reads each `link["href"]`, creates a `Link` node + `hasLink` edge, and auto-tags `link_type`:
   - `s3://...` → `S3` | Hostname `earthdata.nasa.gov` / `*.earthdata.nasa.gov` → `Earthdata` | `https://doi.org/...` → `DOI` | `http*` → `HTTP` | else `Other`.
   - Sets `has_reliable_link=True` if the URL ends with a climate file extension (`.nc`, `.nc4`, `.hdf`, `.grib2`, `.csv`, `.zarr`, etc.) **or** its host is in `NasaCMRData/linkPreprocessing/assumed_working_parent_domains.csv`.
2. **Runtime Link Resolution:** `nasa_cmr_data_acquisition_agent_V1.py` checks **local SQLite `stored_datasets.links` first** (`url` key, auto-normalized from `href` by `load_new_datasets_to_sqlite.py`), falling back to Neptune `hasLink` edges. Put direct data URLs (`rel: ".../data#"`) before docs links!
3. **Whitelist Domain:** Add any new host (e.g., `https://data.example.org`) to `assumed_working_parent_domains.csv`.

### Step 3: Register the Dataset in KG Builders
1. Upload JSON to S3: `aws s3 cp <newsource>_data.json s3://autoclimds-simulation-kg/<NewSource>Data/<newsource>_data.json`
2. Add `'<NewSource>Data/<newsource>_data.json'` to `nasa_noaa_files` inside `Agents/v3/KGNeptune/json_to_csvs.py` (and root `KGNeptune/json_to_csvs.py`).
3. Add `"<NewSource>": "../<NewSource>Data/<newsource>_json/<newsource>_data.json"` to `NEW_DATASET_FILES` inside `Agents/v3/Agents/load_new_datasets_to_sqlite.py`.
4. *(Optional)* Run `ML Model/predict_cmr.py` to generate CESM variable mappings.

### Step 4: Wire Runtime Acquisition (Only If Custom API/Auth)
- **Standard HTTP / S3 / NetCDF / CSV / OPeNDAP:** Already works automatically via `nasa_cmr_data_acquisition_agent_V1.py`!
- **Custom API / Pagination / Binary Format:** Copy `floodnet_data_acquisition_agent.py` to `Agents/v3/Agents/<newsource>_data_acquisition_agent.py` (`Search*KGTool` + `Download*Tool` writing to `<newsource>_downloads/`), then register `get_<newsource>_agent()`, `Call<NewSource>Agent(BaseTool)` in `all_tools`, and its routing rule in `Agents/v3/Agents/climate_research_orchestrator_new_V1.py`.

---

## 6. How to Validate After an Update

| Stage | What You Check | Pass Criteria |
| :--- | :--- | :--- |
| **1. Source JSON** | Valid schema & `links` | `Dataset` list > 0, every entry has valid `href`/`url` |
| **2. Neptune CSVs** | `conversion_summary.json` & `link_nodes.csv` | `total_nodes > 0`, `embedding_generation_enabled: true`, `embedding:vector` present |
| **3. AWS Neptune** | Node counts & 384-d vector search | Graph `AVAILABLE`, OpenCypher + `topKByEmbedding` return hits |
| **4. Local SQLite** | `climate_knowledge_graph.db` rows | `stored_datasets` & `simulation_datasets` populated with valid `links` JSON |
| **5. End-to-End** | HTTP reachability + Streamlit prompts | Routes respond HTTP 200/auth-expected; UI downloads real files |

<details>
<summary><b>Click to expand: Copy-Paste Validation Scripts (Stages 1–5)</b></summary>

#### Stage 1: Upstream JSON Check
```bash
python -c "
import json
path = 'Agents/v3/FloodNetData/floodnet_json/floodnet_data.json'
with open(path, encoding='utf-8') as f: d = json.load(f)
ds = d.get('Dataset', [])
with_links = sum(1 for x in ds if x.get('links'))
print(f'Datasets: {len(ds)}, With links: {with_links}')
assert len(ds) > 0 and with_links == len(ds)
"
```

#### Stage 2: Neptune OpenCypher CSV Check
```bash
python -c "
import json, pandas as pd
with open('Agents/v3/KGNeptune/neptune_csvs/conversion_summary.json') as f: s = json.load(f)
print(json.dumps(s, indent=2))
assert s['total_nodes'] > 0 and s['embedding_generation_enabled'] is True
df_link = pd.read_csv('Agents/v3/KGNeptune/neptune_csvs/link_nodes.csv', nrows=5)
print(df_link[['~id', 'link_type', 'url']])
"
```

#### Stage 3: AWS Neptune Graph & Vector Index Check
```bash
cd Agents/v3/Agents
python -c "
from knowledge_graph_agent_bedrock import kg_connector, EMBEDDING_MODEL_NAME
print('Embedding model:', EMBEDDING_MODEL_NAME)
print(kg_connector.execute_query('MATCH (n) RETURN labels(n) AS lbl, count(*) AS cnt ORDER BY cnt DESC LIMIT 10'))
hits = kg_connector.vector_search_by_type('surface precipitation rainfall', 'ScienceKeyword', top_k=5)
assert len(hits) > 0
for r in hits: print(' ', r.get('term'), 'score=', r.get('score'))
"
```

#### Stage 4: Local SQLite (`climate_knowledge_graph.db`) Check
```bash
cd Agents/v3/Agents
python -c "
import sqlite3, json
conn = sqlite3.connect('climate_knowledge_graph.db')
for tbl in ['stored_datasets', 'dataset_relationships', 'simulation_datasets']:
    print(tbl, conn.execute(f'SELECT count(*) FROM {tbl}').fetchone()[0])
for did, title, lj in conn.execute('SELECT dataset_id, title, links FROM stored_datasets LIMIT 10'):
    urls = [l.get('url') or l.get('href') for l in json.loads(lj or '[]') if isinstance(l, dict)]
    print(f'  [{did}] {title[:50]} | routes={len(urls)} | sample={urls[0] if urls else None}')
conn.close()
"
```

#### Stage 5: Link Reachability & Simulation Check
```bash
python -c "
import sqlite3, json, requests
conn = sqlite3.connect('Agents/v3/Agents/climate_knowledge_graph.db')
for did, lj in conn.execute('SELECT dataset_id, links FROM stored_datasets'):
    for l in json.loads(lj or '[]'):
        u = l.get('url') or l.get('href', '')
        if u.startswith('http'):
            try: print(requests.head(u, timeout=10, allow_redirects=True).status_code, did, u[:70])
            except Exception as e: print('ERR', did, e)
            break
"
cd Agents/v3/Agents && python simulation_kg_agent.py
```

</details>

**Final Streamlit UI Smoke Test:** Run `cd Agents/v3/Agents && python -m streamlit run app_new_streamlitv2.py` and test:
1. *"Find sea surface temperature datasets from NOAA or NASA and inspect their download links."*
2. *"Get monthly 2m temperature for New York City from ERA5 for 2020 and plot it."*
3. *"Search FloodNet flood depth events in Brooklyn and summarize peak depths."*
4. *"Find MRMS QPE hourly precipitation products."*
5. *"Retrieve NYC 311 street flooding complaints for September 2021."*

---

## 7. Component Status Table

| Component | Status | What Actually Happens Today |
| :--- | :--- | :--- |
| **Observational & CESM Scrapers (`NasaDataAPI.py`, `NOAADataAPI.py`, `cesm_scraper.py`, `fix_cesm_csv.py`)** | **Done** | Harvests NASA CMR (`structured_cmr_data.json`), NOAA OneStop/NCEI (`noaa_nasa_enhanced_multi_query.json`), and CESM2 LENS2 variables (`cesm_variables_raw.csv`); `fix_cesm_csv.py` uses relative paths + `--input`. |
| **v2/v3 Urban & Radar Scrapers (`floodnet_scraper.py`, `floodsimbench_scraper.py`, `mrms_scraper.py`, `us311_scraper.py`)** | **Done** | Fetches NYC FloodNet, Hugging Face FloodSimBench, NOAA MRMS, and 4-city US 311 metadata into KG JSON and auto-uploads to `s3://autoclimds-simulation-kg/`. |
| **Link & Domain Preprocessing (`NasaCMRData/linkPreprocessing/*.py`)** | **Done** | Extracts parent domains, probes OPeNDAP/ERDDAP/WMS/WFS/REST endpoints, verifies child URLs, and updates `assumed_working_parent_domains.csv` (Git LFS). |
| **ClimateBERT CESM Variable Mapper (`ML Model/train.py`, `predict_cmr.py`)** | **Done** | Fine-tuned `climatebert/distilroberta-base-climate-f` maps datasets to CESM variables (`cmr_dataset_predictions.csv` on S3); `predict_cmr.py` falls back cleanly to CPU if CUDA fails, though it reads local S3-bootstrapped JSONs. |
| **OpenCypher CSV & Vector Builder (`KGNeptune/json_to_csvs.py` & `Agents/v3/KGNeptune/json_to_csvs.py`)** | **Done** | Both copies are synced; writes Neptune OpenCypher CSVs + 384-d `BAAI/bge-small-en-v1.5` `embedding:vector` columns (all queued nodes flushed before CSV write), supports `--input` local/S3 runs, and uploads full builds to `neptune_csvs/`. |
| **AWS Neptune Analytics Cloud KG (`knowledge_graph_agent_bedrock.py`, `nasa_cmr_data_acquisition_agent_V1.py`)** | **Done** | SigV4 OpenCypher + `topKByEmbedding` vector search across ~1.48M nodes & `Link` traversal (`hasLink`) on AWS Neptune (`GRAPH_ID`) using Bedrock Claude Sonnet 4.5 (`temperature=0.1`) and strict `urlparse` URL checks. |
| **Multi-Agent Orchestrator & Web UI (`climate_research_orchestrator_new_V1.py`, `app_new_streamlitv2.py`)** | **Done** | Routes queries across NASA CMR, Simulation KG/Data, FloodNet, FloodSimBench, MRMS, US 311, OpenFEMA, Semantic Scholar, Verification, Comparison, and sandboxed code execution; logs per-query telemetry & feedback tickets to `query_ledger.db`. |
| **Query-Level Ledger & Ticket Triage (`query_ledger.py`, `sample_query_ledger.jsonl`)** | **Done** | SQLite ledger (`query_ledger.db`) logs every query, response, `validation_items_shown`, evaluation, user feedback (`open`/`closed` tickets), latency, source, and `initiator` (`developer/tester`, `system test`, `real user`), filterable in CLI and Admin Tab 6. |
| **System Metrics & Performance Report (`metrics_report.py`, `.github/workflows/eval_and_metrics.yml`)** | **Done** | Generates `docs/reports/latest_metrics_report.md` & `.json` from ledger + KG coverage + link reachability checks with before/after model/tag comparisons; runs on KG updates, commits/PRs, and daily schedule. |
| **Evaluation Agent & Unit-Test Library (`evaluation_agent.py`, `tests/`, `tests/shared_item_format.py`)** | **Done** | Shared JSON item format (`tests/items/core_eval_items.json`) + `unittest` suite covering KG health, unavailable NASA/NOAA edge cases, routine checks, and speed budgets; `evaluation_agent.py` context-selects tests from git commits and writes `system test` records to the ledger. |
| **Local SQLite Registry & Loader (`climate_knowledge_graph.db`, `load_new_datasets_to_sqlite.py`)** | **Done (Local v3 Scope)** | Auto-creates SQLite schema, normalizes `href` → `url` + `type`, loads FloodNet, FloodSimBench, MRMS, and US311 locally, logs `system test` update status to the ledger, and refreshes the metrics report; cloud ~106K NASA/NOAA vector index remains on Neptune. |
| **Simulation KG & ESGF/CDS Loaders (`simulation_kg_agent.py`, `ERA5Data/era5_scraper.py`, `CMIP6Data/cmip6_meta_resolver.py`)** | **Done** | Includes checked-in compact ERA5 (`47` datasets) & AWS Open Data CMIP6 Zarr (`800` datasets) catalogs (`era5_compact_catalog.json`, `cmip6_compact_catalog.json`) + `simulation_datasets` SQLite fallback and automatic ESGF HTTP 503/timeout failover to AWS Open Data `s3://cmip6-pds/` Zarr `.zmetadata`; full 520MB ESGF JSON remains optional. |
| **Streamlit Auth & Repo Cleanup (`user_config.json`, `Agents/v2_Deployment/`)** | **Partial** | Salted PBKDF2-HMAC-SHA256 (600k iterations) + allowlist auth exists in `app_new_streamlitv2.py` (clear legacy raw SHA-256 `password_hash` entries in `user_config.json` on upgrade), but ships with `ADMIN_DEFAULT_PASS = "admin123"`, pre-populated emails, and legacy duplicate folders (`v2_Deployment/`, non-V1 files). |
| **Lightweight JSONL Crawler (`Agents/v3/Agents/knowledge_graph_crawler.py`)** | **Prototype / Unwired** | Standalone demo script harvesting 10 sample ESGF/NASA CMR records to `raw_graph_data.jsonl`; not wired into `json_to_csvs.py` or `climate_knowledge_graph.db`. |
| **Pure-Local Vector Replacement for Full Neptune KG (~1.48M Nodes)** | **Not Implemented** | Full-catalog observational semantic search still requires a running AWS Neptune Analytics cluster (`GRAPH_ID`). |

---

## 8. Important Gotchas & Troubleshooting

| Problem | What to Do |
| :--- | :--- |
| **Poor vector search results after rebuild** | Ensure `EMBEDDING_MODEL_NAME` (`BAAI/bge-small-en-v1.5`) matches in both `json_to_csvs.py` and `knowledge_graph_agent_bedrock.py`. |
| **Agents say SQLite tables are empty** | Always launch Streamlit/scripts from **`Agents/v3/Agents/`** so every agent reads the same relative `climate_knowledge_graph.db`. |
| **`simulation_kg_agent.py` returns empty ERA5/CMIP6 results** | Sync `ERA5Data/ERA5Meta/` and `CMIP6Data/CMIP6Meta/` locally from S3 (see [Section 2.4](#24-fresh-machine-s3-bootstrap-day-1-setup)). |
| **Duplicate `json_to_csvs.py` copies drift apart** | Root `KGNeptune/json_to_csvs.py` and `Agents/v3/KGNeptune/json_to_csvs.py` are synced—always keep both identical if edited. |
| **AWS Bedrock throws `top_p` validation error** | Claude Sonnet 4.5 rejects passing both `temperature` and `top_p`—keep `temperature: 0.1` only. |
| **Model/CSV files fail to load (~130 bytes on disk)** | They are Git LFS pointers (`assumed_working_parent_domains.csv`, `ML Model/models/*.pth`)—run `git lfs pull` or fetch from S3. |

---

## 9. Known Issues & Half-Finished Work

1. **Full Observational Catalog Still Needs AWS Neptune:** Local SQLite caches selected/v3 datasets (`FloodNet`, `FloodSimBench`, `MRMS`, `US311`), but searching all ~106K NASA/NOAA datasets (~1.48M nodes) still requires a live Neptune Analytics graph (`GRAPH_ID`).
2. **Duplicated Folders & Slow Similarity Loop:** `KGNeptune/`, `NasaCMRData/`, and `ML Model/` are duplicated under `Agents/v3/`; also `create_cesm_similarity_relationships` runs pairwise `SequenceMatcher` over ~2,245 CESM variables (~2.5M comparisons), adding a few minutes even to small `--input` test runs, and full S3 runs auto-upload to `neptune_csvs/` without requiring `--upload-s3`.
3. **Optional Large Raw CMIP6 Snapshot:** Full 520MB ESGF JSON (`220514_CMIP6_metaData_restartedInd-24949000.json`) is optional; compact ERA5 (`47` datasets) and AWS Open Data CMIP6 Zarr (`800` datasets) catalogs ship in `Agents/v3/Agents/` + `simulation_datasets` SQLite with automatic ESGF 503/timeout failover to `s3://cmip6-pds/`. `ML Model/predict_cmr.py` still reads local S3-bootstrapped files.
4. **Unwired Prototype & Repo Hygiene:** `knowledge_graph_crawler.py` is an unwired 10-record demo; legacy `Agents/v2_Deployment/` and non-V1 files remain in `v3`; `climate_research_orchestrator_new_V1.py` routes Neptune discovery through `nasa_cmr_data_acquisition_agent_V1.py` instead of `knowledge_graph_agent_bedrock.py`; and `app_new_streamlitv2.py` ships with `ADMIN_DEFAULT_PASS = "admin123"`.

---

## 10. Query-Level Ledger, Metrics Report & Evaluation Suite

### 10.1 Query-Level Ledger (`Agents/v3/Agents/query_ledger.py`)
Every chat interaction (`app_new_streamlitv2.py`), KG update (`load_new_datasets_to_sqlite.py`), and automated test (`evaluation_agent.py`) logs to SQLite (`AUTOCLIMDS_LEDGER_DB`, else `$AUTO_CLIM_DATA_DIR/query_ledger.db`, else `Agents/v3/Agents/query_ledger.db`):

- **Captured fields:** `query`, `response`, `validation_items_shown`, `evaluation`, `user_feedback`, `ticket_status` (`none` | `open` | `closed`), `ticket_comment`, `initiator` (`developer/tester` | `system test` | `real user`), `source`, `model_id`, `run_tag`, `commit_sha`, `response_time_sec`, `success`, `links_checked`, `links_reachable`.
- **Seed & filter from CLI:**
  ```bash
  python Agents/v3/Agents/query_ledger.py --seed Agents/v3/Agents/sample_query_ledger.jsonl
  python Agents/v3/Agents/query_ledger.py --initiator "real user" --source FEMA --list
  python Agents/v3/Agents/query_ledger.py --ticket-status open --summary
  ```
- **Admin UI:** In `app_new_streamlitv2.py` Admin Portal, open **📋 Query Ledger & Tickets** to filter by initiator/source/ticket status and close resolved tickets.

### 10.2 System Metrics & Performance Report (`Agents/v3/Agents/metrics_report.py`)
Computes queries handled, success rate, response time (avg/median/p95), link reachability, KG coverage, open/closed tickets, and **before/after comparisons** (e.g., comparing models or KG updates):

```bash
python Agents/v3/Agents/metrics_report.py --compare-by run_tag --compare-a claude_sonnet_4 --compare-b claude_sonnet_4_5
```
- By default, before/after comparisons scope to interactive queries (`real user` + `developer/tester`) so fast `system test` unit checks do not skew LLM latency (`--compare-initiators all` overrides this).
- Probes live KG links concurrently (`--check-live-links`) and resolves `source` / `data_center` / `archive_center` metadata.
- Outputs [`docs/reports/latest_metrics_report.md`](reports/latest_metrics_report.md) and `docs/reports/latest_metrics_report.json`.
- Also runs automatically at the end of `load_new_datasets_to_sqlite.py` (KG updates) and in CI on commits/schedule.

### 10.3 Evaluation Agent, Climate Benchmark & Unified Spec (`evaluation_agent.py`, `benchmark_runner.py`, `tests/`)
- **Unified Shared Item Format (with Ray):** Defined in [`tests/shared_item_format.py`](../tests/shared_item_format.py) covering BOTH Ayon's unit tests ([`tests/items/core_eval_items.json`](../tests/items/core_eval_items.json)) and Ray's 10 `climate_bench` items ([`tests/benchmark/gold.jsonl`](../tests/benchmark/gold.jsonl) & [`tests/benchmark/tasks.jsonl`](../tests/benchmark/tasks.jsonl)). See [`docs/BENCHMARK_SPEC_REVIEW.md`](BENCHMARK_SPEC_REVIEW.md) for the schema review notes.
- **Unit-test modules:** `tests/test_kg_health.py`, `tests/test_edge_cases_unavailable_nodes.py` (mocked NASA/NOAA outages), `tests/test_routine_checks.py`, and `tests/test_speed_and_perf.py`.
- **Run full unit-test & spec-validation library:**
  ```bash
  python -m unittest discover -s tests -v
  ```
- **Run context-aware Evaluation Agent on a commit** (optionally combined with Climate Benchmark scoring via `--include-benchmark`):
  ```bash
  python Agents/v3/Agents/evaluation_agent.py --commit HEAD --run-tag v3_eval
  python Agents/v3/Agents/evaluation_agent.py --commit HEAD --include-benchmark --benchmark-judge bedrock
  ```
- **Run Ray's 10-query Climate Benchmark, Workflow-Ledger Decomposer, or Blind Solver Flow (`A1/A2/A3` + `combined_quality_score`):**
  ```bash
  # Decompose Ray's workflow-DAG ledger JSON (`*_ledger.json`) into blind tasks (or gold + tasks):
  python Agents/v3/Agents/build_benchmark_agent.py --ledger path/to/cqa-007_ledger.json --tasks-only --out-tasks tests/benchmark/cqa007_tasks.jsonl
  # Run AutoClimDS blindly against tasks-only JSONL (no gold required) & import external grades later:
  python Agents/v3/Agents/benchmark_runner.py --tasks-file path/to/unit_tasks.jsonl --submit-only --sub-out answers.jsonl
  python Agents/v3/Agents/benchmark_runner.py --import-scores path/to/score_answers.json --run-tag climate_bench_external
  # Legacy/unified suite run:
  python Agents/v3/Agents/benchmark_runner.py --suite paper --mode orchestrator --judge bedrock --run-tag climate_bench_baseline
  python Agents/v3/Agents/benchmark_runner.py --suite unit --mode orchestrator --judge bedrock --run-tag climate_bench_unit
  ```
  - `build_benchmark_agent.py` supports both Ray's workflow-DAG `*_ledger.json` schema (`paper` / `shared.raw_data` -> `A1`, `shared.methods` + `tasks` + `processed_data` -> `A2`, `statements` `produced_by` + `answer` -> `A3`, with `scope_problem` + `analysis_plan.subquestions` framing scope) and legacy `gold.jsonl` across `data_retrieval`, `methodology`, `computation_result`, and `synthesis_conclusion` with dataset/method/value anti-leakage sanitization.
- **Multi-Year Memory Guard & Single-Year Sub-Query Decomposition (`Agents/v3/Agents/chunked_ingestion.py`):**
  - `decompose_year_range`, `open_dataset_chunked` (NetCDF/GRIB/OPeNDAP/S3-Zarr lazy subsetting), and `run_yearly_pipeline` (sequential 1-year sub-queries, CSV checkpoints, `gc.collect()`, and virtual memory guard) are wired into `simulation_data_acquisition_agent.py`, `nasa_cmr_data_acquisition_agent_V1.py`, and the orchestrator system prompt.
  *(Note: Amazon Bedrock marked `us.anthropic.claude-sonnet-4-5-20250929-v1:0` Legacy in `us-east-2`; `benchmark_runner.py` and `climate_research_orchestrator_new_V1.py` support active `us.anthropic.claude-haiku-4-5-20251001-v1:0` and `us.anthropic.claude-sonnet-5` / `us.anthropic.claude-opus-4-7` without deprecated `temperature` errors.)*
- **Automated Schedule & Commit CI:** [`.github/workflows/eval_and_metrics.yml`](../.github/workflows/eval_and_metrics.yml) runs on every `push`/`pull_request` and daily at `06:00 UTC`.

### 10.4 AWS ECS / Docker Deployment Notes
- **New-Account Rebuild Kit (Phase 3):** Use [`infra/cloudformation/autoclimds-stack.yaml`](../infra/cloudformation/autoclimds-stack.yaml), [`infra/scripts/export_and_backup.py`](../infra/scripts/export_and_backup.py), and [`docs/AWS_MIGRATION_GUIDE.md`](AWS_MIGRATION_GUIDE.md) to stand up a clean tagged sandbox in another AWS account and safely back up/retire old resources.
- **Containerized build bundles Agents + simulation helpers:** `Agents/v3/Dockerfile` copies `Agents/`, `CMIP6Data/`, and `ERA5Data/`, bundling `app_new_streamlitv2.py`, `chunked_ingestion.py`, `era5_compact_catalog.json`, `cmip6_compact_catalog.json`, `query_ledger.py`, `metrics_report.py`, `evaluation_agent.py`, `build_benchmark_agent.py`, and `load_new_datasets_to_sqlite.py` with `psutil` + `zarr` + `s3fs` in `requirements.txt`.
- **Redeploy ECS to pick up UI/ledger changes:** Rebuild the image from `Agents/v3/`, push to ECR (`682033467946.dkr.ecr.us-east-2.amazonaws.com/autoclimds`), and force a new deployment on `AutoClimDS-Cluster` / `AutoClimDS-Task`.
- **Container persistence & report path fallback:**
  - Inside Docker (`/app/Agents`), repo-root `docs/` is not mounted, so `metrics_report.py` automatically writes reports to `$AUTO_CLIM_DATA_DIR/reports/` (or `/app/Agents/reports/`) instead of failing on `docs/reports/`.
  - Ensure `AUTO_CLIM_DATA_DIR=/mnt/efs/data` (backed by `AutoclimDS-Storage` EFS) is set in the ECS Task Definition so `query_ledger.db`, sessions, `token_usage_log.csv`, and generated reports survive container restarts.
  - Optionally set `AUTOCLIMDS_RUN_TAG` in the ECS Task Definition to label production deployments for before/after comparisons.
