# SPDX-License-Identifier: Apache-2.0
"""Offline regression cases for archive reporting and PRISMA populations."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project
import report


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def paper(block, backend):
    return {"title": "Shared paper", "doi": "10.1234/shared", "block": block, "backend": backend}


class ReportingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def archive(self, ident, counts, *rows):
        run = self.root / "runs" / ident
        save(run / "counts.json", counts)
        for row in rows:
            save(run / "records" / (row["block"] + "_" + row["backend"] + ".json"), [row])
        save(run / "all_records.json", project.merge(rows))
        return run

    def cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "report.py"), "--outdir", str(self.root),
                               "--quiet", *map(str, args)], capture_output=True, text=True)

    def test_unknown_and_scoped_screening(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        data = report.load_project(self.root)
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["screened"])
        for file in (self.root / "screening.json", run / "prisma.json"):
            save(file, {"records_screened": 3, "studies_included": 1})
        for data in (report.load_project(self.root, since="2026-02-01"),
                     report.apply_filters(report.load_run(run), blocks=["Z"])):
            numbers = report.prisma_numbers(data, report.stats(data))
            self.assertIsNone(numbers["screened"])
            self.assertIsNone(numbers["studies_included"])
        full = report.load_project(self.root)
        self.assertEqual(3, report.prisma_numbers(full, report.stats(full))["screened"])

    def test_single_run_requires_one_occurrence_matching_both_filters(self):
        run = self.archive("20260101T000000", {"A": {"ads": 1}, "B": {"scopus": 1}},
                           paper("A", "ads"), paper("B", "scopus"))
        save(run / "junk.json", [paper("A", "ads")])
        d = report.apply_filters(report.load_run(run), blocks=["A"], backends=["scopus"])
        pn = report.prisma_numbers(d, report.stats(d))
        self.assertEqual((0, 0, 0), (pn["retrieved"], pn["automation_removed"], pn["to_screen"]))

    def test_failed_search_retains_run_diagnostic_and_unknown_total(self):
        self.archive("20260101T000000", {"Q": {"ads": 1}})
        bad = self.archive("20260201T000000", {"Q": {"ads": "ERR"}})
        save(bad / "errors.json", {"Q": {"ads": {"kind": "network", "message": "Fixture timeout"}}})
        data = report.load_project(self.root)
        md = report.render_md(*report.build(data))
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["identified"])
        self.assertIn("Fixture timeout", md)
        self.assertIn(bad.name, "\n".join(report.diagnostics(data)))
        self.assertRegex(md, r"\| Q \| 1 \| Incomplete")

    def test_partial_retrieval_preserves_measured_hit_count(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 350}}, paper("Q", "ads"))
        save(run / "errors.json", {"Q": {"ads": {"kind": "network", "message": "page two failed",
                                                "page": 2, "retrieved": 1}}})
        self.assertIn("350 (partial retrieval)", report.render_md(*report.build(report.load_project(self.root))))
        for d in (report.load_run(run), report.load_project(self.root)):
            self.assertEqual(350, report.stats(d)["n_identified"])
            self.assertIn("page two failed", "\n".join(report.diagnostics(d)))

    def test_same_files_do_not_require_an_additional_import(self):
        a, b = self.root / "a.csv", self.root / "b.csv"
        a.write_bytes(b"title,doi\nOne,10.1234/a\n")
        b.write_bytes(a.read_bytes())
        project.ingest(self.root, [a, b], "export", method="database")
        self.assertEqual(1, report.stats(report.load_project(self.root))["n_fetched"])

    def test_recorded_manual_hits_count_once_per_search(self):
        a, b = self.root / "a.csv", self.root / "b.csv"
        a.write_bytes(b"title,doi\nOne,10.1234/a\n")
        b.write_bytes(b"title,doi\nTwo,10.1234/b\n")
        first = project.ingest(self.root, [a], "wos", block="Q", method="database",
                               reported_hits=37, search_date="2026-01-01")
        project.ingest(self.root, [b], "wos", block="Q", method="database",
                       same_search_as=first["import_id"], reported_hits=37, search_date="2026-01-01")
        d = report.load_project(self.root)
        s = report.stats(d)
        self.assertEqual((37, 2, 2), (s["n_identified"], s["n_fetched"], s["n_unique"]))
        d = report.apply_filters(d, blocks=["Q"], backends=["manual:wos"])
        self.assertEqual(37, report.stats(d)["n_identified"])

    def test_zero_hit_search_without_export_remains_distinct_from_missing_hit_count(self):
        project.ingest(self.root, [], "wos", block="A", method="database", reported_hits=0)
        export = self.root / "b.csv"
        export.write_bytes(b"title,doi\nPaper,10.1234/p\n")
        project.ingest(self.root, [export], "wos", block="B", method="database", reported_hits=None)
        data = report.load_project(self.root)
        self.assertIsNone(report.stats(data)["n_identified"])
        report.apply_filters(data, blocks=["A"])
        self.assertEqual(0, report.stats(data)["n_identified"])

    def test_malformed_search_metadata_names_input_before_writing_a_report(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 4}})
        save(run / "meta.json", {"blocks": "wrong", "backends": ["ads"]})
        for args in ((run,), ("--project",)):
            result = self.cli(*args)
            self.assertNotEqual(0, result.returncode)
            self.assertIn(str(run / "meta.json"), result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_damaged_history_aborts_report_before_writing(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        self.archive("20260201T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        bad = run / "records" / "Q_ads.json"
        bad.write_text("[", encoding="utf-8")
        result = self.cli("--project", "--diff", "--since", "2026-02-01")
        self.assertNotEqual(0, result.returncode)
        self.assertIn(str(bad), result.stderr)
        self.assertEqual("[", bad.read_text())
        self.assertFalse(list(self.root.glob("reports/*/report.md")))

    def test_running_archive_cannot_publish(self):
        old = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        new = self.archive("20260201T000000", {"Q": {"ads": 2}}, paper("Q", "ads"))
        save(new / "state.json", {"status": "running"})
        self.assertEqual(0, self.cli("--latest").returncode)
        self.assertTrue((old / "report.md").exists())
        self.assertNotEqual(0, self.cli(new).returncode)
        self.assertFalse((new / "report.md").exists())

    def test_same_second_reports_have_separate_outputs(self):
        self.archive("20260101T000000", {"Q": {"ads": 0}})
        for lang in ("fr", "de"):
            with patch.object(report.time, "strftime", return_value="20261130T120000"), patch.object(
                    sys, "argv", ["report.py", "--quiet", "--outdir", str(self.root),
                                  "--project", "--lang", lang]):
                self.assertEqual(0, report.main())
        self.assertEqual(2, len(list(self.root.glob("reports/*/report.md"))))

    def test_mixed_flow_keeps_identification_routes_parallel(self):
        self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        src = self.root / "one.csv"
        src.write_bytes(b"title,doi\nShared paper,10.1234/shared\n")
        project.ingest(self.root, [src], "citation", method="citation")
        d = report.load_project(self.root)
        pn = report.prisma_numbers(d, report.stats(d))
        self.assertEqual(1, pn["duplicates_removed"])
        self.assertEqual(0, pn["db_duplicates_removed"])
        svg = report._svg_flow(pn)
        self.assertIn('data-from="ot-assessed" data-to="in-left"', svg)
        self.assertNotIn('data-from="ot-assessed" data-to="sc-left"', svg)
        self.assertIn("(ot-assessed.south) |- (inc.east)", report._tikz_flow(pn))
        ascii_flow = report._ascii_flow(pn)
        self.assertIn("IDENTIFICATION VIA OTHER METHODS", ascii_flow.splitlines()[0])
        self.assertEqual(1, ascii_flow.count("Studies included"))

    def test_missing_provider_counts_are_unknown_in_single_run(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 4}})
        save(run / "meta.json", {"blocks": ["Q"], "backends": ["ads", "scopus"]})
        d = report.load_run(run)
        self.assertIsNone(report.stats(d)["n_identified"])
        self.assertTrue(any("scopus" in warning for warning in report.diagnostics(d)))

    def test_ambiguous_records_are_identifiable_in_the_report(self):
        r = {"title": "Duplicate?", "block": "Q", "backend": "ads"}
        run = self.archive("20260101T000000", {"Q": {"ads": 2}}, r)
        save(run / "records" / "Q_ads.json", [r, r])
        d = report.load_run(run)
        s = report.stats(d)
        self.assertEqual((2, 0), (s["n_unique"], s["n_dupes"]))
        self.assertIn("Duplicate?", "\n".join(report.diagnostics(d)))

    def test_partial_oa_diagnostics_survive_oa_only_view(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        save(run / "state.json", {"status": "partial"})
        save(run / "meta.json", {"archive_version": 2, "record_files": {"Q_ads.json": 1},
                                 "junk_count": 0, "pdfs": True})
        for filename in ("errors.json", "blocks.json", "queries.json"):
            save(run / filename, {"Q": {}})
        save(run / "oa.json", {"dois": 1, "resolved": 0, "open": 0, "unresolved": {
            "10.1234/shared": {"kind": "network", "code": 503}}})
        for d in (report.load_run(run), report.load_project(self.root)):
            report.apply_filters(d, oa_only=True)
            self.assertFalse(d["unique"])
            md = report.render_md(*report.build(d))
            if not d["project"]:
                self.assertIn("| Interrupted | no |", md)
                self.assertIn("| Run status | Partial |", md)
            self.assertIn("oa.json", md)
            self.assertIn("1 unresolved", md)
            self.assertIn("503", md)

    def test_retrieval_summary_counts_rows_before_venue_removals(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 24}}, paper("Q", "ads"))
        save(run / "junk.json", [dict(paper("Q", "ads"), doi="10.1234/j", title="Removed")])
        for d in (report.load_run(run), report.load_project(self.root)):
            md = report.render_md(*report.build(d))
            self.assertIn("| Q | 24 | 24 | 2 | 1 |", md)

    def test_other_methods_reach_inclusion_directly(self):
        src = self.root / "one.csv"
        src.write_bytes(b"title,doi\nOne,10.1234/a\n")
        project.ingest(self.root, [src], "citation", method="citation")
        data = report.load_project(self.root)
        pn = report.prisma_numbers(data, report.stats(data))
        for diagram in (report._ascii_flow(pn), report._svg_flow(pn), report._tikz_flow(pn)):
            self.assertIn("Studies included", diagram)
            self.assertIn("citation", diagram)
            self.assertNotIn("Records screened", diagram)

if __name__ == "__main__":
    unittest.main()
