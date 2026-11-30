# SPDX-License-Identifier: Apache-2.0
"""Count an exact export once per search while retaining each import action."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project
import report


class ImportCountsTests(unittest.TestCase):
    def test_twenty_records_three_actions_two_searches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "export.json"
            export.write_text(json.dumps([{"title": f"Paper {i}", "doi": f"10.5555/{i}"}
                                          for i in range(20)]), encoding="utf-8")
            first = project.ingest(root, [export], "database", method="database")
            repeat = project.ingest(root, [export], "database", method="database",
                                    same_search_as=first["import_id"])
            third = project.ingest(root, [export], "database", method="database")
            data = report.load_project(root)
            counts = report.stats(data)

            self.assertEqual(40, counts["n_identified"])
            self.assertEqual(40, counts["n_fetched"])
            self.assertEqual(20, counts["n_unique"])
            self.assertEqual(20, counts["n_dupes"])
            self.assertEqual({first["import_id"], repeat["import_id"], third["import_id"]},
                             {m["id"] for m in data["members"]})
            self.assertEqual(3, len(data["unique"][0]["found_by"]))

    def test_repeated_file_in_a_batch_preserves_other_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            one, two = root / "a.csv", root / "b.csv"
            one.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            two.write_text("title,doi\nTwo,10.5555/2\n", encoding="utf-8")
            first = project.ingest(root, [one], "email", method="citation")
            project.ingest(root, [one, two], "email", method="citation",
                           same_search_as=first["import_id"])
            data = report.load_project(root)
            counts = report.stats(data)
            self.assertEqual((2, 2, 2, 0), (counts["n_other"], counts["n_fetched"],
                                            counts["n_unique"], counts["n_dupes"]))

    def test_filtered_report_counts_the_copy_in_its_selected_source_or_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            first = project.ingest(root, [export], "first", block="A", method="database")
            project.ingest(root, [export], "second", block="B", method="database",
                           same_search_as=first["import_id"])
            for scope in ({"backends": ["manual:second"]}, {"blocks": ["B"]}):
                with self.subTest(scope=scope):
                    data = report.apply_filters(report.load_project(root), **scope)
                    counts = report.stats(data)
                    self.assertEqual((1, 1, 1), (counts["n_fetched"], counts["n_identified"],
                                                 counts["n_unique"]))
                    self.assertEqual(2, len(data["unique"][0]["found_by"]))

    def test_same_source_name_two_acquisition_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            project.ingest(root, [export], "provider", method="database")
            project.ingest(root, [export], "provider", method="citation")
            counts = report.stats(report.load_project(root))
            self.assertEqual((1, 1, 2), (counts["n_identified"], counts["n_other"],
                                         counts["n_fetched"]))


if __name__ == "__main__":
    unittest.main()
