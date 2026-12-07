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


if __name__ == "__main__":
    unittest.main()
