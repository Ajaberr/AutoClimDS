import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPORTER_PATH = ROOT / "infra" / "scripts" / "import_neptune_csvs_to_sqlite.py"


def _load_importer():
    spec = importlib.util.spec_from_file_location("import_neptune_csvs_to_sqlite", IMPORTER_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestSqliteKgFallback(unittest.TestCase):
    def test_import_neptune_csvs_and_fts5_search(self):
        mod = _load_importer()
        with tempfile.TemporaryDirectory() as tmp:
            csv_dir = Path(tmp) / "neptune_csvs"
            csv_dir.mkdir()
            (csv_dir / "dataset_nodes.csv").write_text(
                "~id,~label,title,short_name,data_center,science_keywords,links\n"
                'ds_1,Dataset,"GPM Daily Precipitation NYC",GPM_3IMERGDF,NASA,"rainfall precipitation",""\n'
                'ds_2,Dataset,"NOAA Sea Surface Temperature",SST_V5,NOAA,"ocean temperature",""\n',
                encoding="utf-8",
            )
            (csv_dir / "link_nodes.csv").write_text(
                "~id,~label,url,link_rel,link_type,title\n"
                "lnk_1,Link,https://example.org/gpm.nc,download,HTTP,Download\n",
                encoding="utf-8",
            )
            (csv_dir / "haslink_edges.csv").write_text(
                "~id,~from,~to,~label\n"
                "e_1,ds_1,lnk_1,hasLink\n",
                encoding="utf-8",
            )
            db_path = Path(tmp) / "test_kg.db"
            stats = mod.import_neptune_csvs(
                csv_dir=csv_dir,
                db_path=db_path,
                with_links=True,
                with_edges=True,
            )
            self.assertEqual(stats["imported_datasets"], 2)
            self.assertEqual(stats["imported_links"], 1)
            self.assertEqual(stats["imported_edges"], 1)
            self.assertEqual(stats["total_fts_rows"], 2)

            conn = sqlite3.connect(db_path)
            try:
                hits = conn.execute(
                    "SELECT dataset_id FROM stored_datasets_fts WHERE stored_datasets_fts MATCH 'precipitation'"
                ).fetchall()
                self.assertEqual(hits, [("ds_1",)])
                rels = conn.execute(
                    "SELECT relationship_type, connected_id FROM dataset_relationships WHERE dataset_id = 'ds_1'"
                ).fetchall()
                self.assertEqual(rels, [("hasLink", "lnk_1")])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
