import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
V3_AGENTS_DIR = REPO_ROOT / "Agents" / "v3" / "Agents"
if str(V3_AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(V3_AGENTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import load_new_datasets_to_sqlite as kg_loader  # noqa: E402
import metrics_report  # noqa: E402


class TestUnavailableNodes(unittest.TestCase):
    """Edge-case tests simulating unavailable NASA/NOAA endpoints and missing subagents."""

    def test_nasa_cmr_503_and_timeout_handled(self):
        urls = [
            {"dataset_id": "nasa_1", "url": "https://cmr.earthdata.nasa.gov/search/collections.json"},
            {"dataset_id": "nasa_2", "url": "https://podaac-opendap.jpl.nasa.gov/opendap/test.nc"},
        ]

        resp_503 = MagicMock(status_code=503)
        with patch("requests.head", side_effect=[resp_503, requests.Timeout("CMR timed out")]):
            probe = metrics_report.check_live_kg_links(urls, max_links=5, timeout_sec=0.1)

        self.assertEqual(probe["live_links_checked"], 2)
        self.assertEqual(probe["live_links_reachable"], 0)
        self.assertEqual(probe["live_link_reachability_pct"], 0.0)
        self.assertFalse(probe["details"][0]["reachable"])
        self.assertEqual(probe["details"][0]["status_code"], 503)
        self.assertEqual(probe["details"][1]["error"], "Timeout")

    def test_noaa_timeout_and_405_fallback(self):
        urls = [
            {"dataset_id": "noaa_1", "url": "https://mrms.ncep.noaa.gov/data/2D/"},
            {"dataset_id": "noaa_2", "url": "https://www.ncei.noaa.gov/access/services/data/v1"},
        ]
        head_405 = MagicMock(status_code=405)
        get_200 = MagicMock(status_code=200)

        with patch("requests.head", side_effect=[head_405, requests.ConnectionError("NOAA node unreachable")]), \
             patch("requests.get", return_value=get_200):
            probe = metrics_report.check_live_kg_links(urls, max_links=5, timeout_sec=0.1)

        self.assertEqual(probe["live_links_checked"], 2)
        self.assertEqual(probe["live_links_reachable"], 1)
        self.assertTrue(probe["details"][0]["reachable"])
        self.assertEqual(probe["details"][1]["error"], "ConnectionError")

    def test_orchestrator_cdsapi_and_cmr_fallbacks(self):
        try:
            import climate_research_orchestrator_new_V1 as orch
        except ImportError as exc:
            self.skipTest(f"Orchestrator dependencies unavailable: {exc}")

        fallback = orch._make_cdsapi_fallback("Simulation KG Agent")
        res = fallback.invoke({"input": "ERA5 temp"})
        self.assertIn("unavailable", res["output"])
        self.assertIn("FALLBACK", res["output"])

    def test_kg_loader_skips_missing_files_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_kg = Path(tmp) / "missing.db"
            cov = metrics_report.collect_kg_coverage(str(missing_kg))
            self.assertFalse(cov["kg_db_exists"])
            self.assertEqual(cov["stored_datasets"], 0)

            # Empty/invalid links should normalize without raising
            normalized = kg_loader.normalize_links([None, {}, {"href": ""}])
            self.assertEqual(len(normalized), 3)

    def test_cmip6_esgf_503_failover_to_aws_s3_zarr(self):
        v3_root = REPO_ROOT / "Agents" / "v3"
        if str(v3_root) not in sys.path:
            sys.path.insert(0, str(v3_root))
        from CMIP6Data import cmip6_meta_resolver

        resp_503 = MagicMock(status_code=503)
        with patch.object(cmip6_meta_resolver, "BACKOFF_SEC", 0.0), \
             patch.object(cmip6_meta_resolver.requests, "get", return_value=resp_503):
            node, docs = cmip6_meta_resolver.esgf_search({
                "experiment_id": "ssp585",
                "variable_id": "tas",
                "limit": "3",
            })
        self.assertEqual(node, "aws-open-data:s3://cmip6-pds")
        self.assertGreater(len(docs), 0)
        self.assertTrue(any("cmip6-pds.s3.amazonaws.com" in u for u in (docs[0].get("url") or [])))

    def test_chunked_ingestion_decompose_resume_and_memory_guard(self):
        import pandas as pd
        import chunked_ingestion

        subq = chunked_ingestion.decompose_year_range(2020, 2022)
        self.assertEqual([s["year"] for s in subq], [2020, 2021, 2022])
        self.assertEqual(chunked_ingestion.extract_years_from_query("Trends from 1995 to 2018"), [1995, 2018])

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "yearly.csv"
            pd.DataFrame([{"year": 2020, "val": 1.0}]).to_csv(ckpt, index=False)
            seen = []

            def step(yr):
                seen.append(yr)
                return pd.DataFrame([{"year": yr, "val": float(yr)}])

            res = chunked_ingestion.run_yearly_pipeline([2020, 2021, 2022], step, checkpoint_csv=str(ckpt))
            self.assertTrue(res["success"])
            self.assertEqual(seen, [2021, 2022])
            self.assertEqual(res["years_completed"], [2020, 2021, 2022])
            saved = pd.read_csv(ckpt)
            self.assertEqual(sorted(saved["year"].tolist()), [2020, 2021, 2022])

            with patch.object(chunked_ingestion, "memory_usage_pct", return_value=95.0):
                guarded = chunked_ingestion.run_yearly_pipeline([2023, 2024], step, max_memory_pct=85.0)
                self.assertFalse(guarded["success"])
                self.assertIn("Memory guard triggered", guarded["failures"][0]["error"])

    def test_simulation_kg_compact_catalog_and_failover(self):
        try:
            import simulation_kg_agent as sim_kg
        except ImportError as exc:
            self.skipTest(f"simulation_kg_agent optional dependencies unavailable: {exc}")

        era5_hits = sim_kg.ERA5_LOADER.search(query="precipitation", limit=3)
        self.assertGreater(len(era5_hits), 0)

        cmip6_hits = sim_kg.CMIP6_LOADER.search(filters={"experiment_id": "ssp585", "variable_id": "tas"}, limit=3)
        self.assertGreater(len(cmip6_hits), 0)

        with patch("requests.get", side_effect=requests.ConnectionError("ESGF down")):
            links = sim_kg.CMIP6_LOADER.fetch_download_links(cmip6_hits[0], limit=3)
        self.assertTrue(any("cmip6-pds.s3.amazonaws.com" in lk.url for lk in links))


if __name__ == "__main__":
    unittest.main()
