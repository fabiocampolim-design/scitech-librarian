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

if __package__:
    from .report_assertions import diagnostic_text
else:
    from report_assertions import diagnostic_text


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
            save(file, {"records_screened": 1, "studies_included": 1})
        for data in (report.load_project(self.root, since="2026-02-01"),
                     report.apply_filters(report.load_run(run), blocks=["Z"])):
            numbers = report.prisma_numbers(data, report.stats(data))
            self.assertIsNone(numbers["screened"])
            self.assertIsNone(numbers["studies_included"])
        full = report.load_project(self.root)
        self.assertEqual(1, report.prisma_numbers(full, report.stats(full))["screened"])

    def test_project_screening_form_follows_the_confirmed_archives(self):
        first = self.archive("20260101T000000", {"A": {"ads": 1}}, paper("A", "ads"))
        excluded = self.archive("20260201T000000", {"A": {"ads": 1}}, paper("A", "ads"))
        extra = self.root / "papers.csv"
        extra.write_text("title,doi\nSecond paper,10.1234/second\n", encoding="utf-8")
        imported = project.ingest(self.root, [extra], method="database")
        save(self.root / "project.json", {"exclude": [excluded.name]})
        dest = self.root / "draft"
        path = self.root / "screening.json"

        def draft(*options):
            result = self.cli("--project", "--out", dest, *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            return (dest / "report.md").read_text(encoding="utf-8")

        draft()
        form = json.loads(path.read_text(encoding="utf-8"))
        expected = [f"runs/{first.name}", "manual/" + imported["import_id"]]
        self.assertCountEqual(form["members"], expected)
        save(path, dict(form, members=expected, records_screened=2, records_excluded=0))
        confirmed = path.read_bytes()
        for options in ((), ("--since", "0001-01-01"), ("--diff",)):
            md = draft(*options)
            self.assertIn("| Records screened | 2 |", md)
            self.assertIn("| Records excluded at screening | 0 |", md)
        for options in (("--sources", "auto"), ("--latest",), ("--blocks", "A"),
                        ("--records", str(extra))):
            self.assertIn("| Records screened | -- |", draft(*options))
        save(self.root / "project.json", {"exclude": []})
        self.assertIn("| Records screened | -- |", draft())  # The added member has the same paper.
        save(self.root / "project.json", {"exclude": [excluded.name]})
        self.assertIn("| Records screened | 2 |", draft())
        project.ingest(self.root, [extra], method="database")
        self.assertIn("| Records screened | -- |", draft())
        self.assertEqual(path.read_bytes(), confirmed)

    def test_legacy_unconfirmed_and_invalid_project_screening_scopes(self):
        run = self.archive("20260101T000000", {"A": {"ads": 1}}, paper("A", "ads"))
        other = self.archive("20260201T000000", {"A": {"ads": 1}}, paper("A", "ads"))
        save(self.root / "project.json", {"exclude": [other.name]})
        path = self.root / "screening.json"
        dest = self.root / "draft"
        result = self.cli("--project", "--year-from", "2025", "--out", dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(path.read_text())["members"], ["runs/" + run.name])
        for scope in ({}, {"members": None}, {"members": []}, {"members": ["manual/" + run.name]},
                      {"members": ["runs/" + run.name] * 2}, {"members": run.name}, {"members": [1]}):
            with self.subTest(scope=scope):
                save(path, dict(scope, records_screened=1))
                data = report.load_project(self.root)
                self.assertIsNone(report.prisma_numbers(data, report.stats(data))["screened"])
        self.assertIn("members", " ".join(report.diagnostics(data)))
        save(path, {"members": ["runs/" + run.name], "records_screened": 1})
        for options in ({"latest": True}, {"sources": "auto"}, {"until": "2026-01-31"}):
            data = report.load_project(self.root, **options)
            self.assertEqual(report.prisma_numbers(data, report.stats(data))["screened"], 1)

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

    def test_older_zero_hit_run_warns_without_changing_archive_or_blending_block_aliases(self):
        run = self.archive("20260101T000000", {"A": {"ads": 0}, "B": {"ads": 1}, "C": {"ads": 0}},
                           paper("B", "ads"))
        save(run / "junk.json", [paper("C", "ads")])
        before = {f: f.read_bytes() for f in run.rglob("*.json")}
        settings = project.load_project(self.root)
        settings["block_aliases"] = {"A": "Merged", "B": "Merged", "C": "Renamed"}
        project.save_project(self.root, settings, who="Reviewer", reason="Update fixture settings")
        for data, block in ((report.load_run(run), "C"), (report.load_project(self.root), "Renamed")):
            errors = report.stats(data)["errors"]
            self.assertEqual(errors, [(block, "ads")])
            self.assertIn("0 hits", " ".join(report.diagnostics(data)))
        self.assertEqual(before, {f: f.read_bytes() for f in run.rglob("*.json")})

    def test_older_empty_provider_record_is_flagged_and_omitted_on_reread(self):
        blank = {"block": "A", "backend": "openalex", "authors": [" "], "cited_by": 5}
        sparse = {"block": "B", "backend": "openalex", "doi": "10.1234/sparse"}
        run = self.archive("20260101T000000", {"A": {"openalex": 1}, "B": {"openalex": 1}}, blank, sparse)
        before = {f: f.read_bytes() for f in run.rglob("*.json")}
        for data in (report.load_run(run), report.load_project(self.root)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (2, 1, 1))
            self.assertEqual([r["doi"] for r in data["unique"]], ["10.1234/sparse"])
            self.assertIn("no bibliographic fields", " ".join(report.diagnostics(data)))
        self.assertEqual(before, {f: f.read_bytes() for f in run.rglob("*.json")})

    def test_malformed_search_metadata_is_identified_in_a_project_draft(self):
        self.root = self.root / "review_[evidence]_"
        run = self.archive("20260101T000000", {"Q": {"ads": 4}})
        save(run / "meta.json", {"blocks": "wrong", "backends": ["ads"]})
        result = self.cli(run)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(str(run / "meta.json"), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        draft = self.cli("--project")
        self.assertEqual(0, draft.returncode, draft.stderr)
        text = next(self.root.glob("reports/*/report.md")).read_text(encoding="utf-8")
        self.assertIn(str(run / "meta.json"), diagnostic_text(text))

    def test_old_negative_citations_read_as_unknown_without_modifying_archives(self):
        bad = dict(paper("A", "ads"), cited_by=-1)
        known = dict(paper("B", "wos"), cited_by=0)
        run = self.archive("20260101T000000", {"A": {"ads": 2}, "B": {"wos": 1}}, bad, known)
        save(run / "junk.json", [dict(paper("A", "ads"), title="Filtered", cited_by=-2)])
        save(run / "all_records.json", [bad])
        before = {f: f.read_bytes() for f in run.rglob("*.json")}
        for data in (report.load_run(run), report.load_project(self.root)):
            self.assertEqual(data["unique"][0]["cited_by"], 0)
            self.assertIsNone(data["junk"][0]["cited_by"])
            self.assertIn("negative citation", " ".join(report.diagnostics(data)).lower())
            report.apply_filters(data, backends=["ads"])
            self.assertIsNone(data["unique"][0]["cited_by"])
        with patch.multiple(report, _project=None, _lib=None):
            standalone = report.load_run(run)
            self.assertIsNone(standalone["unique"][0]["cited_by"])
            self.assertIn("negative citation", " ".join(report.diagnostics(standalone)).lower())
        self.assertEqual(before, {f: f.read_bytes() for f in run.rglob("*.json")})

    def test_old_complete_replay_is_reconciled_from_pages_without_editing_archive(self):
        run = self.archive("20260101T000000", {"A": {"scopus": 6}})
        entries = [{"dc:title": "Paper", "eid": "one"}, {"dc:title": "Venue filtered", "eid": "two"}]
        rows = [dict(title=entries[i % 2]["dc:title"], block="A", backend="scopus",
                     occurrence_id=f"{run.name}/A_scopus/{i}") for i in range(4)]
        rows += [dict(title=f"Later {i}", block="A", backend="scopus",
                      occurrence_id=f"{run.name}/A_scopus/{i}") for i in (4, 5)]
        save(run / "records/A_scopus.json", [rows[i] for i in (0, 2, 4, 5)])
        save(run / "junk.json", [rows[1], rows[3]])
        save(run / "all_records.json", [rows[i] for i in (0, 2, 4, 5)])
        save(run / "meta.json", {"acquisition": {"A": {"scopus": {"requested_limit": 6, "retrieved": 6,
             "retained": 4, "reported_hits": 6, "stop_reason": "reported_total_reached"}}}})
        save(run / "backends.json", {"scopus": {"parse": {"items": "search-results.entry"}}})
        later = [{"dc:title": "Later 4"}, {"dc:title": "Later 5"}]
        for number, items in enumerate([entries, entries, later], 1):
            save(run / "pages/A_scopus" / f"{number:06d}.json", {
                "page": number, "block": "A", "backend": "scopus",
                "response": {"search-results": {"entry": items, "offset": number}}})
        before = {f: f.read_bytes() for f in run.rglob("*.json")}
        for data in (report.load_run(run), report.load_project(self.root)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (6, 4, 3))
            self.assertEqual(len(data["junk"]), 1)
            self.assertIn("page 1", " ".join(report.diagnostics(data)).lower())
            call = stats["acquisitions"][0][-1]
            self.assertEqual((call["retrieved"], call["retained"]), (4, 3))
        self.assertEqual(before, {f: f.read_bytes() for f in run.rglob("*.json")})
        # Contradictory parsed evidence requires individual review.
        changed = dict(rows[2], title="Different paper")
        save(run / "records/A_scopus.json", [rows[0], changed, rows[4], rows[5]])
        data = report.load_run(run)
        self.assertEqual(report.stats(data)["n_retrieved"], 6)
        self.assertIn("verify", " ".join(report.diagnostics(data)).lower())

    def test_damaged_history_is_reported_without_speculative_discoveries(self):
        self.root = self.root / "review_[evidence]_"
        run = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        self.archive("20260201T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        bad = run / "records" / "Q_ads.json"
        bad.write_text("[", encoding="utf-8")
        result = self.cli("--project", "--diff", "--since", "2026-02-01")
        self.assertEqual(0, result.returncode, result.stderr)
        text = next(self.root.glob("reports/*/report.md")).read_text(encoding="utf-8")
        self.assertIn(str(bad), diagnostic_text(text))
        self.assertIn("| Total | 1 | 1 | 1 | 1 | -- |", text)
        self.assertEqual("[", bad.read_text())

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

    def test_mixed_flow_reconciles_duplicates_in_each_route_and_across_routes(self):
        self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        src = self.root / "cited.csv"
        src.write_text("title,doi\nShared,10.1234/shared\nNew,10.1234/y\nNew,10.1234/y\n")
        project.ingest(self.root, [src], "reference list", method="citation")
        data = report.load_project(self.root)
        md = report.render_md(*report.build(data))
        for label, count in (("Unique records across all routes", 2),
                             ("Database records available for screening", 1),
                             ("Duplicates within other methods", 1),
                             ("Other-method records also found in databases", 1),
                             ("Unique records found only by other methods", 1)):
            self.assertIn(f"| {label} | {count} |", md)
        pn = report.prisma_numbers(data, report.stats(data))
        self.assertIsNone(pn["screened"])
        self.assertIn("Also found in databases (n = 1)", report._ascii_flow(pn))

    def test_inconsistent_screening_form_keeps_verifiable_stages(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 3}}, paper("Q", "ads"))
        save(run / "prisma.json", {"records_screened": 1, "records_excluded": 9})
        data = report.load_run(run)
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["excluded"])
        md = report.render_md(*report.build(data))
        self.assertIn("records_excluded=9", md)
        self.assertIn("records_screened=1", md)
        self.assertEqual(9, json.loads((run / "prisma.json").read_text())["records_excluded"])
        for prefix in ("reports_", "other_"):
            save(run / "prisma.json", {prefix + "sought": 5, prefix + "not_retrieved": 4,
                                       prefix + "assessed": 2})
            data = report.load_run(run)
            numbers = report.prisma_numbers(data, report.stats(data))
            self.assertIsNone(numbers["assessed" if prefix == "reports_" else "other_assessed"])
            self.assertIn(prefix + "not_retrieved=4", " ".join(report.diagnostics(data)))

    def test_cli_flags_overscreening_and_excess_included_reports_without_changing_forms(self):
        second = dict(paper("Q", "ads"), doi="10.1234/second")
        run = self.archive("20260101T000000", {"Q": {"ads": 37, "scopus": 7}},
                           second, paper("Q", "scopus"))
        form = {"records_screened": 29, "records_excluded": 1, "reports_assessed": 1,
                "reports_included": 10, "studies_included": 1}
        for args, path in (([run], run / "prisma.json"), (["--project"], self.root / "screening.json")):
            with self.subTest(path=path.name):
                save(path, form)
                original = path.read_bytes()
                out = self.root / path.stem
                proc = self.cli(*args, "--out", out, "--level", "full")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                md = (out / "report.md").read_text(encoding="utf-8")
                self.assertIn("records_screened=29", md)
                self.assertIn("reports_included=10", md)
                self.assertIn("| Records to screen (unique) | 2 |", md)
                self.assertIn("| Records screened | -- |", md)
                self.assertIn("| Reports of included studies | -- |", md)
                self.assertIn("| Records excluded at screening | 1 |", md)
                self.assertIn("| Reports assessed for eligibility | 1 |", md)
                self.assertIn("| Studies included | 1 |", md)
                self.assertEqual(path.read_bytes(), original)

    def test_mixed_routes_use_database_population_and_all_recorded_assessments(self):
        self.archive("20260101T000000", {"Q": {"ads": 21, "scopus": 13}},
                     paper("Q", "ads"), paper("Q", "scopus"))
        export = self.root / "citations.csv"
        export.write_bytes(b"title,doi\nTwo,10.1234/2\nThree,10.1234/3\n")
        project.ingest(self.root, [export], "citations", method="citation")
        for other_assessed, included, expected in ((2, 3, 3), (2, 4, None), (0, 2, None),
                                                  (None, 2, 2)):
            with self.subTest(other_assessed=other_assessed, included=included):
                save(self.root / "screening.json",
                     {"records_screened": 2, "reports_assessed": 1,
                      "other_assessed": other_assessed, "reports_included": included})
                data = report.load_project(self.root)
                numbers = report.prisma_numbers(data, report.stats(data))
                self.assertEqual(numbers["to_screen"], 1)
                self.assertIsNone(numbers["screened"])
                self.assertEqual(numbers["reports_included"], expected)

    def test_screening_exclusions_cannot_exceed_an_empty_database_population(self):
        src = self.root / "cited.csv"
        src.write_bytes(b"title,doi\nOne,10.1234/one\n")
        project.ingest(self.root, [src], "citations", method="citation")
        save(self.root / "screening.json", {"records_screened": 1, "records_excluded": 1,
                                           "other_assessed": 1, "reports_included": 2})
        data = report.load_project(self.root)
        numbers = report.prisma_numbers(data, report.stats(data))
        self.assertEqual(numbers["to_screen"], 0)
        self.assertIsNone(numbers["excluded"])
        self.assertIsNone(numbers["reports_included"])
        self.assertEqual(numbers["other_assessed"], 1)

    def test_unreadable_database_records_do_not_supply_a_zero_screening_bound(self):
        export = self.root / "export.csv"
        export.write_bytes(b"title,doi\nPaper,10.1234/shared\n")
        src = project.ingest(self.root, [export], "database", method="database")
        (self.root / "manual" / src["import_id"] / "records.json").write_text("[", encoding="utf-8")
        save(self.root / "screening.json", {"records_screened": 1})
        data = report.load_project(self.root)
        numbers = report.prisma_numbers(data, report.stats(data))
        self.assertIsNone(numbers["to_screen"])
        self.assertEqual(numbers["screened"], 1)

    def test_project_summarizes_actual_search_modes(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 12}})
        save(run / "meta.json", {"counts_only": True, "limit": 20})
        md = report.render_md(*report.build(report.load_project(self.root)))
        self.assertIn("| Mode | counts only (no records fetched) |", md)
        other = self.archive("20260201T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        save(other / "meta.json", {"counts_only": False, "limit": 10})
        md = report.render_md(*report.build(report.load_project(self.root)))
        self.assertIn("Mixed acquisition settings", md)

    def test_same_named_supplemental_files_keep_both_papers_and_method(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 1}}, paper("Q", "ads"))
        files = [self.root / name / "export.csv" for name in ("one", "two")]
        for path in files:
            path.parent.mkdir()
            path.write_text(f"title,doi\nExtra {path.parent.name},10.1111/{path.parent.name}\n")
        for scope in ([run], ["--project"]):
            out = self.root / ("single" if scope == [run] else "project")
            result = self.cli(*scope, "--records", *files, "--out", out, "--level", "intermediate")
            self.assertEqual(result.returncode, 0, result.stderr)
            md = (out / "report.md").read_text()
            self.assertIn("Extra one", md)
            self.assertIn("Extra two", md)
            self.assertIn("| Records identified via other methods | 2 |", md)
            self.assertIn("| Records identified from databases | 1 |", md)

    def test_archived_cap_survives_venue_removal(self):
        run = self.archive("20260101T000000", {"Q": {"ads": 12}})
        save(run / "junk.json", [paper("Q", "ads")])
        save(run / "meta.json", {"limit": 1, "acquisition": {"Q": {"ads": {
            "reported_hits": 12, "retrieved": 1, "effective_limit": 1, "requested_limit": 1,
            "ordering": "provider default", "stop_reason": "requested_limit"}}}})
        for d in (report.load_run(run), report.load_project(self.root)):
            self.assertIn(("Q", "ads", 12), report.stats(d)["capped"])
            self.assertIn("requested_limit", report.render_md(*report.build(d)))

    def test_builtin_pdf_supplies_original_scientific_text(self):
        pdf = self.root / "paper.pdf"
        report._pdf_builtin("β and Δ", pdf)
        self.assertEqual("β and Δ", pdf.with_suffix(".txt").read_text(encoding="utf-8"))
        self.assertIn(b"U+03B2", pdf.read_bytes())
        self.assertIn(b"paper.txt", pdf.read_bytes())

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
