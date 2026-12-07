# AutoClimDS User Guide

**Intelligent Climate Research Assistant — Columbia University (`v3`)**

> AutoClimDS is an AI-powered research platform that enables researchers and students to search, download, analyze, and visualize climate, satellite, urban, and disaster datasets through natural language.

---

## Table of Contents

1. [Getting Started](#1-getting-started)
2. [Workspace & Sidebar Overview](#2-workspace--sidebar-overview)
3. [Research Chat — Asking Questions](#3-research-chat--asking-questions)
4. [Supported Data Sources & Example Queries](#4-supported-data-sources--example-queries)
5. [Session Memory, Generated Files & PDF Export](#5-session-memory-generated-files--pdf-export)
6. [Rating Responses & Reporting Issues (Tickets)](#6-rating-responses--reporting-issues-tickets)
7. [API Credentials & Optional Settings](#7-api-credentials--optional-settings)
8. [Tips, Best Practices & FAQ](#8-tips-best-practices--faq)

---

## 1. Getting Started

### 1.1 Signing Up (`@columbia.edu`)
1. Open the AutoClimDS web URL shared by your instructor/admin (or launch locally from `Agents/v3/Agents/` via `python -m streamlit run app_new_streamlitv2.py`).
2. Switch to the **Register / Sign Up** tab.
3. Enter your **`@columbia.edu`** email address and choose a password (passwords are stored salted using PBKDF2-HMAC-SHA256).
4. Submit to register, then sign in on the **Login** tab.

### 1.2 Admin Portal vs. User View
* Standard `@columbia.edu` users land directly in **Research Chat**.
* Admin accounts see an **Admin Portal** radio switch in the sidebar (`Dashboard` vs. `Chat Simulator`), providing User Management, File System Explorer, Usage Analytics, System Health, User Inspector, **Query Ledger & Tickets**, and **Metrics Report**.

---

## 2. Workspace & Sidebar Overview

| Control / Section | What It Does |
| :--- | :--- |
| **🚪 Logout** | Clears your active session and returns to the login screen. |
| **⚙️ Configuration (`LAMBDA`)** | Enables optional Jupyter/Lambda analysis execution mode. |
| **🧪 Developer / Tester Mode** | Tags your queries in the Query-Level Ledger as `developer/tester` (default for admins) instead of `real user`. |
| **📚 Semantic Scholar Options** | Adjusts `Max papers to fetch` (1–15), year range (`From` / `To`), and `Summary Depth` (`Quick` / `Standard` / `Detailed`). |
| **🔑 API Credentials & Setup Guide** | Session overrides for **Earthdata Username/Password** and **NOAA CDO Token** if not already configured in `.env`. |
| **➕ Start New Fresh Session** | Resets conversation history, assigns a new Session ID, and clears per-session token counters. |
| **📂 Generated Data & Plots** | Lists `.nc`, `.csv`, `.png`, `.pdf`, and other outputs produced in the active session with **⬇️ Download** buttons. |
| **Prepare PDF Report** | Compiles your discussion transcript into a downloadable `AutoClimDS_Report.pdf`. |
| **💾 Session Memory** | Browse/resume **Previous Sessions** (with date filter), **Save Session** (custom tag + ZIP bundle), or **Load Session** from `.zip`/data uploads. |

---

## 3. Research Chat — Asking Questions

1. Type your research question in **"What is your research question?"** at the bottom of the screen.
2. Live tool cards appear while the orchestrator routes across Knowledge Graph discovery, data acquisition, verification, and Python analysis.
3. For large or ambiguous downloads, AutoClimDS may pause with a plan confirmation prompt (`STOP_EXECUTION_AND_ASK_USER`) before downloading multi-year archives.
4. Generated datasets and plots automatically appear under **📂 Generated Data & Plots** in the sidebar.

---

## 4. Supported Data Sources & Example Queries

| Data Source | Coverage | Example Prompt |
| :--- | :--- | :--- |
| **🛰️ NASA CMR & Cloud KG** | MODIS, GOES, GPM IMERG, Landsat (~106K collections + OPeNDAP/Earthdata links) | *"Search NASA CMR for GPM IMERG precipitation products covering Hurricane Sandy 2012."* |
| **🌊 NOAA OneStop / NCEI** | SST, coastal & atmospheric observations (THREDDS / HTTPS) | *"Find NOAA OneStop sea surface temperature datasets with valid HTTPS access links."* |
| **🌡️ ERA5 Reanalysis** | Hourly global climate variables from Copernicus CDS (1940–present) | *"Get monthly 2m temperature for New York City from ERA5 for 2020 and plot it."* |
| **🌐 CMIP6 & CESM2 LENS** | Climate model projections (`SSP2-4.5`, `SSP5-8.5`, CESM ensembles) | *"Compare CMIP6 SSP5-8.5 future temperature projections with ERA5 baseline for NYC."* |
| **🌪️ OpenFEMA** | US federal disaster declarations (deduplicated by `disasterNumber`) | *"How many unique flood disasters were declared in New York State since 2000?"* |
| **📡 NOAA MRMS** | ~1 km CONUS multi-radar precipitation (`QPE`), reflectivity, hail (`MESH`) | *"Find MRMS QPE hourly precipitation products and sample CONUS GRIB2 endpoints."* |
| **🌧️ NYC FloodNet** | Real-time & historical street-level IoT flood depth sensors in NYC | *"Search FloodNet flood depth events in Brooklyn and summarize peak depths."* |
| **🗺️ FloodSimBench** | 1m DEM & flood severity maps across 10 US cities (10–100 yr storms) | *"Inspect FloodSimBench 100-year storm flood depth benchmark datasets."* |
| **🏙️ US City 311 (Socrata)** | Service requests for **NYC, Chicago, San Francisco, and Austin** | *"Retrieve NYC 311 street flooding complaints for September 2021."* |
| **📚 Semantic Scholar** | Climate research papers & methodology context | *"Summarize recent literature on compound urban coastal flooding in NYC."* |

> **Important Notes:**
> - The **311 Agent** supports **NYC, Chicago, San Francisco, and Austin**. Unsupported cities will stop cleanly rather than substituting another city.
> - **FEMA** counts are deduplicated by `disasterNumber` so multi-county events are not overcounted.

---

## 5. Session Memory, Generated Files & PDF Export

* **Tagging & Saving ZIPs:** Expand **📦 Save Session**, add an optional tag (e.g., `nyc_ida_study`), choose whether to bundle memory markdown, downloaded data files, and a `.ipynb` notebook, and click **Build ZIP**.
* **Resuming or Uploading:** Expand **📜 My Previous Sessions** to reload prior chats, or **📂 Load Session** to upload a previously exported ZIP or external `.csv`/`.nc`/`.geojson`/`.tif` files for analysis.
* **Discussion PDF:** Check **Prepare PDF Report** in the sidebar to generate and download `AutoClimDS_Report.pdf`.

---

## 6. Rating Responses & Reporting Issues (Tickets)

Right below each completed response, expand **📝 Rate Latest Response / Open Issue Ticket**:

* Click **👍 Helpful** if the response, links, and outputs answered your question accurately.
* If a dataset link fails, results look incomplete, or an external service timed out, type a short note and click **👎 Report Issue / Open Ticket**.
* Every query, validation step shown, latency, and feedback ticket is logged to the **Query-Level Ledger** so maintainers can triage open tickets and measure improvements across model and Knowledge Graph updates.

---

## 7. API Credentials & Optional Settings

If your deployment does not pre-load credentials in `Agents/v3/Agents/.env`, expand **🔑 API Credentials & Setup Guide** in the sidebar:

* **NASA Earthdata Username/Password:** Free registration at [urs.earthdata.nasa.gov](https://urs.earthdata.nasa.gov) (required for authenticated NASA data downloads).
* **NOAA CDO Token:** Request at [ncdc.noaa.gov/cdo-web/token](https://www.ncdc.noaa.gov/cdo-web/token) (for station observations).
* **Copernicus CDS Key:** Register at [cds.climate.copernicus.eu](https://cds.climate.copernicus.eu) for ERA5 downloads.

---

## 8. Tips, Best Practices & FAQ

* **Be specific about region, variable, and dates:** Narrow bounding boxes and 1–2 year spans run dramatically faster than global multi-decade requests.
* **Inspect `.nc` (NetCDF) or `.grib` files:** Use Python (`xarray.open_dataset(...)`), NOAA/NASA Panoply, or CDO.
* **Agent seems stuck on old context?** Click **➕ Start New Fresh Session** to reset short-term conversation memory without losing saved session files.
* **For Developers & Maintainers:** See **[`docs/DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)** for Knowledge Graph updates, local SQLite bootstrapping, query-ledger analytics, and automated evaluation tests.

---

*Maintained by Team AutoClimDS — Columbia University*
