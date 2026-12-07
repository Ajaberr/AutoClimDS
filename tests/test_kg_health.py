import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
V3_AGENTS_DIR = REPO_ROOT / "Agents" / "v3" / "Agents"
if str(V3_AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(V3_AGENTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import load_new_datasets_to_sqlite as kg_loader  # noqa: E402
import metrics_report  # noqa: E402
from tests.shared_item_format import load_shared_items  # noqa: E402


class TestKGHealth(unittest.TestCase):
    """Unit tests covering KG schema integrity, link normalization, and dataset coverage."""

    def test_existing_or_fresh_kg_schema_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test_kg.db"
            conn = sqlite3.connect(str(db_path))
            kg_loader.ensure_schema(conn)
            sample_payload = {
                "Dataset": [
                    {
                        "dataset_id": "floodnet_test_01",
                        "title": "FloodNet Brooklyn Sensor Network",
                        "short_name": "FLOODNET_BK",
                        "science_keywords": ["FLOODS"],
                        "links": [
                            {"href": "https://api.floodnet.nyc/deployments"},
                            {"url": "s3://autoclimds-simulation-kg/floodnet/meta.json"},
                            {"href": "https://cmr.earthdata.nasa.gov/search/concepts/C123"},
                            {"url": "https://doi.org/10.5281/zenodo.12345"},
                        ],
                    }
                ]
            }
            inserted = kg_loader.insert_datasets(conn, "FloodNet", sample_payload)
            self.assertEqual(inserted, 1)

            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            self.assertTrue({"stored_datasets", "dataset_relationships"}.issubset(tables))

            row = conn.execute(
                "SELECT dataset_id, links, relationship_types FROM stored_datasets"
            ).fetchone()
            self.assertIsNotNone(row)
            links = json.loads(row[1])
            self.assertEqual(len(links), 4)
            types = [l["type"] for l in links]
            self.assertEqual(types, ["HTTP", "S3", "Earthdata", "DOI"])
            for l in links:
                self.assertIn("url", l)
                self.assertIn("href", l)
            conn.close()

    def test_insert_datasets_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cov_kg.db"
            conn = sqlite3.connect(str(db_path))
            kg_loader.ensure_schema(conn)
            kg_loader.insert_datasets(
                conn,
                "MRMS",
                {
                    "Dataset": [
                        {
                            "dataset_id": "mrms_qpe_01",
                            "title": "MRMS Hourly QPE",
                            "short_name": "MRMS_QPE",
                            "links": [{"url": "https://mrms.ncep.noaa.gov/data/"}],
                        },
                        {
                            "dataset_id": "mrms_no_link",
                            "title": "MRMS Metadata Only",
                            "short_name": "MRMS_META",
                            "links": [],
                        },
                    ]
                },
            )
            conn.close()

            cov = metrics_report.collect_kg_coverage(str(db_path))
            self.assertTrue(cov["kg_db_exists"])
            self.assertEqual(cov["stored_datasets"], 2)
            self.assertEqual(cov["datasets_with_links"], 1)
            self.assertEqual(cov["dataset_link_coverage_pct"], 50.0)
            self.assertEqual(cov["sources_covered"].get("MRMS"), 2)

    def test_shared_kg_health_items_valid(self):
        items = load_shared_items(REPO_ROOT / "tests" / "items")
        kg_items = [i for i in items if i["category"] == "kg_health"]
        self.assertGreaterEqual(len(kg_items), 2)

    def test_data_center_fallback_in_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "dc_kg.db"
            conn = sqlite3.connect(str(db_path))
            kg_loader.ensure_schema(conn)
            conn.execute(
                "INSERT INTO stored_datasets (dataset_id, title, short_name, dataset_properties, links) VALUES (?, ?, ?, ?, ?)",
                ("ds_dc_1", "NOAA OISST", "OISST", json.dumps({"data_center": "NOAA/NCEI"}), json.dumps([{"url": "https://ncei.noaa.gov"}])),
            )
            conn.commit()
            conn.close()
            cov = metrics_report.collect_kg_coverage(str(db_path))
            self.assertEqual(cov["sources_covered"].get("NOAA/NCEI"), 1)


if __name__ == "__main__":
    unittest.main()
