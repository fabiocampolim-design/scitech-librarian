# SPDX-License-Identifier: Apache-2.0
"""Offline journal quartile and report metric selection regressions."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journals
import project
import report


class JournalMetricTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run = self.root / "runs" / "20260401T000000"
        rows = [{"title": "Paper " + name, "journal": name, "doi": "10.1234/" + name,
                 "backend": "ads", "block": "A"} for name in ("Alpha", "Beta", "Gamma")]
        project.write_json(self.run / "records" / "A_ads.json", rows)
        project.write_json(self.run / "all_records.json", rows)
        project.write_json(self.run / "counts.json", {"A": {"ads": 3}})

    def test_quartiles_follow_the_metric_and_year_in_each_import_order(self):
        scimago = "Title;Issn;SJR;SJR Best Quartile;H index\nAlpha;11111111;2.5;Q1;40\n"
        jcr = "Journal name,ISSN,2024 JIF,JCI Quartile,JIF Quartile\nAlpha,1111-1111,4,Q2,Q3\n"
        for jcr_first in (True, False):
            with self.subTest(jcr_first=jcr_first):
                store = {}
                if jcr_first:
                    journals.import_jcr(jcr, store)
                journals.import_scimago(scimago, "2024", store)
                if not jcr_first:
                    journals.import_jcr(jcr, store)
                journals.import_csv("name,value,q\nAlpha,1,Q4\n", "custom", "2024", store,
                                    "name", "value", quartile_col="q")
                journals.import_csv("name,value\nAlpha,8\n", "openalex_2yr", "2024", store,
                                    "name", "value")
                journals.save_store(self.root, store)
                data = report.load_run(self.run)
                for metric, expected in (("sjr", "Q1"), ("jcr_if", "Q3"), ("custom", "Q4"),
                                         ("openalex_2yr", ""), ("scimago_h", "")):
                    text = journals.show(self.root, metric)
                    self.assertEqual(text.splitlines()[-1].split("1111-1111")[1].strip(), expected)
                    nodes = report.build(data, level="intermediate", metric=metric)[1]
                    table, = [n for n in nodes if n[0] == "table" and "Q" in n[1]]
                    self.assertEqual(table[2][0][table[1].index("Q")], expected)
                # A newer SJR with no reported quartile must not borrow 2024's Q1.
                journals.import_scimago("Title;Issn;SJR\nAlpha;11111111;3\n", "2025", store)
                journals.save_store(self.root, store)
                self.assertNotIn("Q1", journals.show(self.root, "sjr"))

    def test_legacy_year_only_quartile_stays_unattributed_after_reimport(self):
        legacy = {"name": "Alpha", "metrics": {"jcr_if": {"2024": 4}, "sjr": {"2024": 2.5}},
                  "quartile": {"2024": "Q4"}}
        project.write_json(journals.store_path(self.root), {"name:alpha": legacy})
        store = journals.load_store(self.root)
        journals.import_jcr("Journal name,2024 JIF,JIF Quartile\nAlpha,4,Q3\n", store)
        journals.save_store(self.root, store)
        self.assertEqual(journals.load_store(self.root)["name:alpha"]["quartile"], {"2024": "Q4"})
        for metric, expected in (("sjr", ""), ("jcr_if", "Q3")):
            text = journals.show(self.root, metric)
            self.assertIn("provider unknown", text)
            self.assertIn("Q4", text)
            data = report.load_run(self.run)
            nodes = report.build(data, level="intermediate", metric=metric)[1]
            table, = [n for n in nodes if n[0] == "table" and "Q" in n[1]]
            self.assertEqual(table[1][-1], "Legacy Q (provider unknown)")
            self.assertEqual(table[2][0][-2:], [expected, "Q4"])

    def test_bad_quartile_series_cannot_be_overwritten_by_a_new_import(self):
        path = journals.store_path(self.root)
        for bad in ([], {"sjr": "Q1"}, {"sjr": {"2024": 1}}):
            with self.subTest(bad=bad):
                project.write_json(path, {"name:alpha": {"name": "Alpha", "quartiles": bad}})
                before = path.read_bytes()
                with self.assertRaisesRegex(ValueError, "metrics.json"):
                    journals.save_store(self.root, {})
                self.assertEqual(path.read_bytes(), before)

    def test_report_filter_sort_and_display_use_the_same_metric(self):
        project.write_json(self.root / "project.json", {"defaults": {"metric": "jcr_if"}})
        store = {}
        for metric, csv in (("jcr_if", "Alpha,1\nBeta,6\nGamma,8"),
                            ("openalex_2yr", "Alpha,9\nBeta,7\nGamma,1")):
            journals.import_csv("name,value\n" + csv, metric, "2024", store, "name", "value")
        journals.save_store(self.root, store)
        for selection in (["--project"], [str(self.run)]):
            for flags, metric, expected in (([], "JCR Impact Factor", [("Paper Gamma", "8"), ("Paper Beta", "6")]),
                                            (["--metric", "openalex_2yr"], "OpenAlex 2-yr mean citedness",
                                             [("Paper Alpha", "9"), ("Paper Beta", "7")])):
                with self.subTest(selection=selection, flags=flags):
                    out = self.root / "preview"
                    result = subprocess.run([sys.executable, str(ROOT / "report.py"), *selection,
                                             "--outdir", str(self.root), "--out", str(out),
                                             "--lang", "en", "--min-metric", "5", "--sort", "metric",
                                             *flags], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    text = (out / "report.md").read_text(encoding="utf-8")
                    self.assertIn(f"| {metric} |", text)
                    rows = [line.strip("| ").split(" | ") for line in text.splitlines()
                            if line.startswith("| Paper ")]
                    self.assertEqual([(r[0], r[-1]) for r in rows],
                                     [(name, value + " (2024)") for name, value in expected])


if __name__ == "__main__":
    unittest.main()
