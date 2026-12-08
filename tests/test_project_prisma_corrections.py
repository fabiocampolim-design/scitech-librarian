# SPDX-License-Identifier: Apache-2.0
"""Offline acquisitions, report views and stage conservation through public entry points."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import project
import report


class ReportPopulationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def archive(self, letters="aabcd", *, stamp="20260401T100000", meta=None, hits=1500, junk=True, query="alpha"):
        run = self.root / "runs" / stamp

        def paper(key):
            row = {"title": "Paper " + key, "doi": "10.1234/" + key, "backend": "ads", "block": "A"}
            if key == "a":
                row.update(year="2024", cited_by=5, is_oa=True)
            return row

        rows = [paper(k) for k in letters]
        for path, value in {"counts": {"A": {"ads": hits}}, "records/A_ads": rows, "all_records": rows,
                            "queries": {"A": {"ads": query}}, "meta": meta or {},
                            "junk": [paper("z")] if junk else []}.items():
            project.write_json(run / (path + ".json"), value)
        return run

    def manual(self, letters, method, **options):
        file = self.root / (method + ".json")
        file.write_text(json.dumps([{"title": "Paper " + k, "doi": "10.1234/" + k} for k in letters]))
        return project.ingest(self.root, [file], name=method, block="A", method=method, **options)

    def cli(self, program, *args):
        return subprocess.run([sys.executable, program.__file__, *args, "--outdir", str(self.root)],
                              capture_output=True, text=True)

    def flow(self, d):
        return report.prisma_numbers(d, report.stats(d))

    def test_probe_with_other_route_and_independent_database_decisions(self):
        probe = self.archive("", hits=25, meta={"counts_only": True}, junk=False)
        self.manual("c", "citation")

        def decide(*args):
            result = self.cli(project, *args, "--who", "Reader", "--reason", "Read the report")
            self.assertEqual(result.returncode, 0, result.stderr)

        decide("screen", "10.1234/c", "fulltext", "include")
        decide("link-study", "Study", "10.1234/c")
        for acquired in (0, 1):
            if acquired:
                self.archive("d", stamp="20260501T100000", hits=1, junk=False)
                decide("screen", "10.1234/d", "title", "exclude")
            with self.subTest(acquired=acquired):
                flow = self.flow(report.load_project(self.root))
                self.assertEqual((flow["db_acquired"], flow["other_assessed"]), (acquired, 1))
                for field in ("to_screen", "screened", "reports_included", "studies_included"):
                    self.assertIsNone(flow[field], field)
        project.write_json(probe / "counts.json", {"A": {"ads": 0}})
        flow = self.flow(report.load_project(self.root))
        self.assertEqual([flow[k] for k in ("to_screen", "screened", "reports_included", "studies_included")], [1, 1, 1, 1])

    def test_zero_included_reports_withholds_positive_studies_from_form_and_aggregate(self):
        run = self.archive("a", hits=1, junk=False)
        form = {"reports_assessed": 1, "reports_included": 0, "studies_included": 2}
        path = run / "prisma.json"
        project.write_json(path, form)
        original = path.read_bytes()
        for field, count in form.items():
            result = self.cli(project, "aggregate", field, str(count), "--who", "Reader", "--reason", "Checked reports")
            self.assertEqual(result.returncode, 0, result.stderr)
        project_form = self.root / "screening.json"
        project.write_json(project_form, dict(form, reports_included=1, members=["runs/" + run.name]))
        project_original = project_form.read_bytes()
        result = self.cli(project, "reconcile", "reports_included", "--use", "aggregate",
                          "--who", "Reader", "--reason", "Checked the aggregate against the review log")
        self.assertEqual(result.returncode, 0, result.stderr)
        for data in (report.load_run(run), report.load_project(self.root)):
            with self.subTest(project=bool(data["project"])):
                before = set(self.root.glob("audit/reports/*/snapshot.json"))
                report.write_reports(d=data, formats=["txt"], quiet=True)
                receipt, = set(self.root.glob("audit/reports/*/snapshot.json")) - before
                frozen = json.loads(receipt.read_bytes())
                self.assertEqual((frozen["flow"]["reports_included"], frozen["flow"]["studies_included"]), (0, None))
                self.assertIn("studies_included", " ".join(report.diagnostics(data)))
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(project_form.read_bytes(), project_original)

    def test_filtered_flow_and_receipt_keep_acquisition_and_scoped_form(self):
        run = self.archive()
        project.write_json(run / "prisma.json", {"records_screened": 4, "records_excluded": 3})
        d = report.apply_filters(report.load_run(run), year_from=2020, oa_only=True, min_citations=0)
        flow = self.flow(d)
        self.assertEqual([flow.get(k) for k in ("identified", "db_acquired", "db_unacquired", "automation_removed",
                                                "db_duplicates_removed", "to_screen", "screened", "excluded")],
                         [1500, 6, 1494, 1, 1, 4, 4, 3])
        boxes = dict(report._flow_boxes(flow))
        for line in ("Database records acquired (n = 6)", "Database hits not acquired (n = 1,494)"):
            self.assertIn(line, boxes["id-left"])
        self.assertIn("(n = 1,500)", boxes["id-left"])
        self.assertIn("automation tools (venue filter) (n = 1)", boxes["id-right"])
        self.assertIn("duplicates removed (n = 1)", boxes["id-right"])
        self.assertIn("Unique acquired records (n = 4)", boxes["sc-left"])
        self.assertEqual(boxes["sc-right2"], ["Reports not retrieved (n = --)"])
        self.assertIsNone(flow["not_retrieved"])
        report.write_reports(d=d, formats=["txt"], quiet=True)
        snap = json.loads(next(self.root.glob("audit/reports/*/snapshot.json")).read_text())
        stats = snap["statistics"]
        self.assertEqual((stats["n_displayed"], stats["n_display_removed"]), (1, 3))
        self.assertEqual(stats["display_missing"], {"year": 3, "citations": 3, "oa": 3})
        self.assertEqual([r["title"] for r in d["unique"]], ["Paper a"])

    def test_count_only_and_estimate_preserve_acquisition_uncertainty(self):
        run = self.archive("", hits=10, junk=False, meta={"counts_only": True})
        flow = self.flow(report.load_run(run))
        self.assertIsNone(flow["to_screen"])
        self.assertEqual(flow["db_acquired"], 0)
        run = self.archive("a", junk=False, meta={"acquisition": {"A": {"ads": {
            "reported_hits": 1500, "hit_count_kind": "estimate", "stop_reason": "exhausted"}}}})
        d = report.load_run(run)
        flow = self.flow(d)
        self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unacquired"]), (1500, 1, None))
        self.assertIn("estimate", " ".join(report.diagnostics(d)).lower())

    def test_two_routes_summary_diagram_and_receipt(self):
        self.manual("aab", "database", reported_hits=1000)
        self.manual("bcc", "citation")
        d = report.load_project(self.root)
        nodes = report.build(d)[1]
        summary, = [n for n in nodes if n[0] == "table" and "Database hits" in n[1]]
        self.assertEqual(dict(zip(summary[1][-4:], summary[2][-1][-4:])),
                         {"Database hits": "1,000", "Other-method records": "3", "Retrieved": "6", "Unique": "3"})
        self.assertNotIn("1,003", str(summary))
        stage = dict(next(n[2] for n in nodes if n[:2] == ("table", ["Stage", "n"])))
        for label, expected in (("Database records acquired", "3"), ("Duplicates within databases", "1"),
                                ("Duplicates within other methods", "1"),
                                ("Other-method records also found in databases", "1"), ("Duplicates across all routes", "3")):
            self.assertEqual(stage[label], expected)
        report.write_reports(d=d, formats=["txt"], quiet=True)
        snap = json.loads(next(self.root.glob("audit/reports/*/snapshot.json")).read_text())
        self.assertEqual(snap["statistics"]["db_identified"], {"manual:database": 1000})
        self.assertEqual(snap["statistics"]["other_by"], {"citation": 3})

    def test_stage_bounds_preserve_form_and_multiple_studies(self):
        run = self.archive("abcde", hits=5, junk=False)
        good = {"records_screened": 5, "records_excluded": 4, "reports_sought": 1,
                "reports_assessed": 1, "reports_included": 1, "studies_included": 2}
        for patch, field in (({}, None), ({"reports_sought": 2}, "sought"), ({"other_sought": 20}, "other_sought"),
                             ({"excluded_reasons": {"ineligible": 1}}, "reports_included"),
                             ({"reports_sought": 10, "reports_assessed": 8}, "assessed")):
            with self.subTest(patch=patch):
                form = dict(good, **patch)
                project.write_json(run / "prisma.json", form)
                d = report.load_run(run)
                flow = self.flow(d)
                if field:
                    self.assertIsNone(flow[field])
                    self.assertTrue(report.diagnostics(d))
                else:
                    self.assertEqual(flow["studies_included"], 2)
                    self.assertFalse(report.diagnostics(d))
                self.assertEqual(d["prisma"], form)

    def test_ledger_zero_exclusions_unknown_studies_and_other_title_stage(self):
        self.manual("a", "database", reported_hits=1)
        self.manual("b", "citation")
        for key, stage, decision in (("a", "title", "include"), ("a", "fulltext", "include"), ("b", "title", "exclude")):
            result = self.cli(project, "screen", "10.1234/" + key, stage, decision, "--who", "Reader", "--reason", "Reviewed")
            self.assertEqual(result.returncode, 0, result.stderr)
        d = report.load_project(self.root)
        flow = self.flow(d)
        boxes = dict(report._flow_boxes(flow))
        self.assertEqual(boxes["sc-right3"][-1], "(n = 0)")
        self.assertIn("Excluded at title screening (n = 1)", str(boxes.get("ot-screen")))
        self.assertEqual((flow["other_sought"], flow["other_assessed"], flow["studies_included"]), (0, 0, None))
        self.assertIn("study links", str(report.build(d)[1]).lower())

    def test_invalid_report_controls_never_publish_receipt(self):
        run = self.archive()
        for opts in (["--since", "2026-2-01"], ["--until", "2026-02-30"], ["--since", "2027-01-01", "--until", "2020-01-01"],
                     ["--metric", "absent"], ["--min-metric", "nan"], ["--min-metric", "inf"], ["--min-metric", "-1"],
                     ["--top", "-1"], ["--year-from", "2022", "--year-to", "2021"], ["--min-citations", "-1"]):
            with self.subTest(opts=opts):
                before = list(self.root.glob("audit/reports/*/receipt.json"))
                self.assertEqual(self.cli(report, "--project", *opts).returncode, 2)
                self.assertEqual(list(self.root.glob("audit/reports/*/receipt.json")), before)
        self.assertEqual(self.cli(report, str(run), "--since", "2026-01-01").returncode, 2)
        self.assertEqual(sum(n[0:2] == ("h", 4) for n in report.build(report.load_run(run), "full", top=0)[1]), 4)

    def test_dated_queries_local_filter_and_retry_advice(self):
        self.archive(query="first version")
        run = self.archive(stamp="20260402T100000", query="second version")
        project.write_json(run / "errors.json", {"A": {"ads": {"kind": "network", "message": "timeout"}}})
        d = report.load_project(self.root)
        nodes = report.build(d)[1]
        for q, date in (("first version", "2026-04-01"), ("second version", "2026-04-02")):
            self.assertTrue(any(q in str(row) and date in str(row) for n in nodes if n[0] == "table" for row in n[2]))
        items = {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}
        self.assertEqual(items["10"], "not recorded")
        self.assertIn("--retry-of " + run.name, " ".join(report.suggest(d, report.stats(d))))
        for lang in ("pt-BR", "es", "de", "fr"):
            text = str(report.build(d, "full", lang=lang)[1])
            self.assertNotIn("2026-04-01 to 2026-04-02", text)
            self.assertNotIn(" cited.", text)

    def test_manual_platform_search_date_query_and_ambiguous_blocks(self):
        file = self.root / "batch.csv"
        file.write_text("title,doi,block\nPaper A,10.1234/a,B\nPaper B,10.1234/b,C\n")
        result = self.cli(project, "ingest", str(file), "--method", "database", "--name", "Index", "--reported-hits", "7",
                          "--platform", "Archive X", "--search-query", "term AND filter", "--search-date", "2099-01-01")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("future", (result.stderr + result.stdout).lower())
        d = report.load_project(self.root)
        items = {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}
        self.assertIn("Archive X", items["1"])
        self.assertIn("term AND filter", items["8"])
        self.assertIn("2099-01-01", items["13"])
        self.assertEqual(report.stats(d)["n_identified"], 7)
        self.assertIn("allocation", " ".join(report.diagnostics(d)).lower())
        scoped = report.apply_filters(report.load_project(self.root), blocks=["B"])
        self.assertIsNone(report.stats(scoped)["n_identified"])
        items = {k: v for k, _, v in report._prisma_s_rows(scoped, report.stats(scoped))}
        self.assertEqual([items[k] for k in ("1", "8", "13")], ["not recorded"] * 3)
        nodes = report.build(scoped)[1]
        context = next(i for i, node in enumerate(nodes) if node[0] == "p" and "different block" in node[1])
        self.assertEqual(nodes[context + 1][2][0][1:], ["Archive X", "2099-01-01", "term AND filter"])
        count_block = report.apply_filters(report.load_project(self.root), blocks=["MANUAL"])
        self.assertIsNone(self.flow(count_block)["db_unacquired"])

    def test_diff_uses_the_same_pilot_history_for_project_and_single_run(self):
        self.archive("a", stamp="20260101T100000", meta={"exploratory": True}, junk=False)
        run = self.archive("ab", stamp="20260301T100000", junk=False)
        for bounded in (False, True):
            for single in (False, True):
                with self.subTest(single=single, bounded=bounded):
                    d = report.load_run(run) if single else report.load_project(self.root, latest=True)
                    report.apply_filters(d, diff=True, since="2026-01-01" if bounded else "")
                    self.assertEqual([r["title"] for r in d["unique"]], ["Paper b"])
                    self.assertEqual(self.flow(d)["db_acquired"], 2)

    def test_unknown_active_other_method_total_is_explicit_in_checklist(self):
        src = self.manual("a", "citation")
        (self.root / "manual" / src["import_id"] / "records.json").write_text("[")
        self.archive("b", hits=1, junk=False)
        d = report.load_project(self.root)
        items = {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}
        self.assertIn("-- via other methods", items["15"])

    def test_excluded_first_discovery_and_direct_pilot_report(self):
        first = self.archive("a", meta={"exploratory": True}, stamp="20260101T100000", junk=False)
        self.archive("a", stamp="20260201T100000", junk=False)
        for pilot in (True, False):
            if not pilot:
                project.write_json(first / "meta.json", {"exploratory": False})
                project.write_json(self.root / "project.json", {"exclude": [first.name]})
            for since in ("", "0001-01-01"):
                direct = report.apply_filters(report.load_run(first), diff=True, since=since)
                self.assertEqual([r["title"] for r in direct["unique"]], ["Paper a"])
                formal = report.apply_filters(report.load_project(self.root), diff=True, since=since)
                self.assertEqual(formal["unique"], [])
                self.assertEqual(formal["acquired_unique"][0]["first_seen"][:10], "2026-01-01")

    def test_same_source_label_across_routes_keeps_database_hits_in_each_column(self):
        for method, letters in (("database", "aab"), ("citation", "bca")):
            file = self.root / (method + ".json")
            file.write_text(json.dumps([{"title": x, "doi": "10.1234/" + x} for x in letters]))
            project.ingest(self.root, [file], name="same", method=method, block="A",
                           **({"reported_hits": 1000} if method == "database" else {}))
        d = report.load_project(self.root)
        self.assertEqual(report.stats(d)["identified"], {"manual:same": 1000})
        summary = next(n for n in report.build(d)[1] if n[0] == "table" and "Database hits" in n[1])
        self.assertEqual(summary[2][0], ["A", "1,000", "1,000", "3", "6", "3"])

    def test_blank_reason_maps_do_not_change_signed_form_reconciliation(self):
        src = self.manual("ab", "database", reported_hits=2)
        form = dict(report.PRISMA_TEMPLATE, members=["manual/" + src["import_id"]], records_excluded=1)
        project.write_json(self.root / "screening.json", form)
        for args in (("aggregate", "records_excluded", "0"), ("reconcile", "records_excluded", "--use", "form")):
            result = self.cli(project, *args, "--who", "Reader", "--reason", "Verified log")
            self.assertEqual(result.returncode, 0, result.stderr)
        flow = self.flow(report.load_project(self.root))
        self.assertEqual(flow["excluded"], 1)
        self.assertIsNone(flow["fulltext_excluded"])

    def test_received_page_excess_stays_in_acquisition_diagnostics(self):
        run = self.archive("ab", hits=6, junk=False, meta={"acquisition": {"A": {"ads": {
            "reported_hits": 6, "requested_limit": 2, "retrieved": 2, "retained": 2, "stop_reason": "requested_limit"}}}})
        project.write_json(run / "pages/A_ads/000001.json", {
            "block": "A", "backend": "ads", "page": 1, "received": 4, "rows": [{"title": "a"}, {"title": "b"}]})
        for d in (report.load_run(run), report.load_project(self.root)):
            flow = self.flow(d)
            self.assertEqual((flow["db_acquired"], flow["db_unacquired"], flow["excluded"]), (2, 4, None))
            self.assertIn("4 entries received, 2 rows acquired", " ".join(report.diagnostics(d)))

    def test_contradictory_call_cannot_be_offset_against_an_independent_count(self):
        run = self.archive("a", hits=0, junk=False)
        self.archive("a", hits=100, junk=False, stamp="20260502T100000")
        d = report.load_project(self.root)
        self.assertIn(run.name, " ".join(report.diagnostics(d)))
        self.assertEqual(self.flow(d)["identified"], 100)
        self.assertIsNone(self.flow(d)["db_unacquired"])

    def test_metric_without_observations_preserves_selected_population(self):
        run = self.archive("ab", hits=100, junk=False)
        d = report.apply_filters(report.load_run(run), metric="openalex_2yr", min_metric=0)
        stats = report.stats(d)
        self.assertEqual((stats["n_identified"], stats["db_acquired"], stats["n_unique"]), (100, 2, 2))
        self.assertEqual((stats["n_displayed"], stats["n_display_removed"], stats["display_missing"]), (0, 2, {"metric": 2}))

    def test_chained_source_and_display_filters_preserve_both_populations(self):
        run = self.archive("ab", hits=50, junk=False)
        project.write_json(run / "counts.json", {"A": {"ads": 50}, "B": {"openalex": 20}})
        project.write_json(run / "records/B_openalex.json", [
            {"title": "Paper c", "doi": "10.1234/c", "backend": "openalex", "block": "B", "year": "2025"}])
        for d in (report.load_project(self.root), report.load_run(run)):
            report.apply_filters(d, year_from=2020)
            report.apply_filters(d, min_citations=0)
            self.assertEqual([r["title"] for r in d["unique"]], ["Paper a"])
            self.assertEqual(report.stats(d)["display_missing"], {"year": 1, "citations": 2})
            report.apply_filters(d, backends=["ads"])
            stats = report.stats(d)
            self.assertEqual((stats["n_identified"], stats["n_unique"], stats["n_displayed"], stats["n_display_removed"]),
                             (50, 2, 1, 1))
            self.assertEqual(stats["display_missing"], {"year": 1, "citations": 1})
            report.apply_filters(d, blocks=["B"])
            self.assertEqual(self.flow(d)["db_acquired"], 0)

    def test_chained_manual_block_selectors_cannot_restore_an_omitted_source(self):
        self.manual("a", "database", reported_hits=2)
        self.manual("b", "citation")
        d = report.apply_filters(report.load_project(self.root), backends=["manual:database"])
        report.apply_filters(d, blocks=["A"])
        self.assertEqual([r["title"] for r in d["unique"]], ["Paper a"])
        self.assertEqual(self.flow(d)["other"], 0)

    def test_export_surplus_does_not_hide_missing_metadata_from_another_search(self):
        self.manual("aab", "database", reported_hits=2)
        self.manual("c", "database", reported_hits=30)
        d = report.load_project(self.root)
        self.assertEqual(self.flow(d)["identified"], 32)
        self.assertIsNone(self.flow(d)["db_unacquired"])
        self.assertIn("3 acquired", " ".join(report.diagnostics(d)))

    def test_independent_run_surplus_does_not_reduce_another_runs_gap(self):
        self.archive("ab", hits=1, junk=False)
        self.archive("c", hits=30, junk=False, stamp="20260503T100000")
        d = report.load_project(self.root)
        self.assertEqual(self.flow(d)["identified"], 31)
        self.assertIsNone(self.flow(d)["db_unacquired"])

    def test_filtered_suggestions_use_selected_provider_counts(self):
        run = self.archive("a", hits=1, junk=False)
        project.write_json(run / "counts.json", {"A": {"ads": 1, "openalex": 9000}})
        data = report.apply_filters(report.load_run(run), backends=["ads"])
        advice = " ".join(report.suggest(data, report.stats(data)))
        self.assertNotIn("openalex", advice)
        self.assertIn("1 reported hits", advice)

    def test_no_acquisition_does_not_support_positive_included_reports(self):
        project.write_json(self.root / "screening.json", {"reports_included": 1})
        data = report.load_project(self.root)
        self.assertIsNone(self.flow(data)["reports_included"])
        self.assertIn("reports_included=1", " ".join(report.diagnostics(data)))

    def test_attributed_study_total_can_exceed_included_publications(self):
        self.manual("a", "database", reported_hits=1)
        for field, count in (("reports_assessed", "1"), ("reports_included", "1"), ("studies_included", "2")):
            result = self.cli(project, "aggregate", field, count, "--who", "Reader", "--reason", "Verified trial reports")
            self.assertEqual(result.returncode, 0, result.stderr)
        flow = self.flow(report.load_project(self.root))
        self.assertEqual((flow["reports_included"], flow["studies_included"]), (1, 2))

    def test_retry_family_surplus_is_checked_before_independent_searches(self):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        rows = [fixtures.article(n) for n in range(4)]
        first = archive.attempt(fixtures.FIRST, {"A": (2, rows[:2])}, partial=True)
        project.write_json(first / "errors.json", {})
        archive.attempt(fixtures.SECOND, {"A": (2, rows[1:3])}, parent=fixtures.FIRST)
        archive.attempt(fixtures.THIRD, {"B": (30, rows[3:])})
        d = report.load_project(self.root)
        flow = self.flow(d)
        self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unacquired"]), (32, 4, None))
        notes = " ".join(report.diagnostics(d))
        self.assertIn(fixtures.FIRST + " / A / openalex", notes)
        self.assertIn("2 reported hits, 3 acquired", notes)
        only_b = report.apply_filters(d, blocks=["B"])
        self.assertEqual(self.flow(only_b)["db_unacquired"], 29)
        self.assertNotIn("2 reported hits, 3 acquired", " ".join(report.diagnostics(only_b)))

    def test_aliased_retry_calls_keep_original_coverage_and_estimate_evidence(self):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        rows = [fixtures.article(n) for n in range(3)]
        first = archive.attempt(fixtures.FIRST, {"A": (2, rows[:2]), "C": (8, [])}, partial=True)
        project.write_json(first / "errors.json", {})
        second = archive.attempt(fixtures.SECOND, {"A": (2, rows[1:]), "C": (8, [])}, parent=fixtures.FIRST)
        project.save_project(self.root, dict(project.load_project(self.root), block_aliases={"A": "C"}),
                             who="Reviewer", reason="Renamed query block")

        def selected():
            return report.apply_filters(report.load_project(self.root), blocks=["C"])
        d = selected()
        self.assertEqual((self.flow(d)["identified"], self.flow(d)["db_acquired"]), (10, 3))
        self.assertIsNone(self.flow(d)["db_unacquired"])
        self.assertIn(fixtures.FIRST + " / A / openalex: 2 reported hits, 3 acquired", " ".join(report.diagnostics(d)))
        for run in (first, second):
            meta = json.loads((run / "meta.json").read_text())
            meta["acquisition"] = {"A": {"openalex": {"hit_count_kind": "estimate"}}}
            project.write_json(run / "meta.json", meta)
        d = selected()
        self.assertIsNone(self.flow(d)["db_unacquired"])
        self.assertIn("reported hits are an estimate", " ".join(report.diagnostics(d)))
        self.assertNotIn("2 reported hits, 3 acquired", " ".join(report.diagnostics(d)))

    def test_known_database_subtotal_excludes_other_route_with_identical_label(self):
        for n, (method, hits, rows) in enumerate((("database", 1000, "a"), ("database", None, "b"),
                                                  ("citation", None, "cde"))):
            file = self.root / f"batch{n}.json"
            file.write_text(json.dumps([{"doi": "10.1234/" + x, "title": x} for x in rows]))
            project.ingest(self.root, [file], "shared", block="A", method=method,
                           **({"reported_hits": hits} if hits is not None else {}))
        data = report.load_project(self.root)
        summary = next(n for n in report.build(data)[1] if n[0] == "table" and "Database hits" in n[1])
        self.assertEqual(summary[2][0], ["A", "Incomplete (1,000 known)", "--", "3", "5", "5"])

    def test_narrowing_recalculates_display_criteria_with_scoped_metadata(self):
        run = self.archive("a", hits=1, junk=False)
        for backend, year in (("ads", "2010"), ("crossref", "2025")):
            project.write_json(run / f"records/A_{backend}.json", [dict(
                doi="10.1234/a", title="Shared paper", backend=backend, block="A", year=year)])
        project.write_json(run / "counts.json", {"A": {"ads": 1, "crossref": 1}})
        for loader in (lambda: report.load_run(run), lambda: report.load_project(self.root)):
            full = loader()
            self.assertEqual(report.apply_filters(full, year_from=2020)["unique"], [])
            chained = report.apply_filters(full, backends=["crossref"])
            together = report.apply_filters(loader(), year_from=2020, backends=["crossref"])
            self.assertEqual([r["year"] for r in together["unique"]], ["2025"])
            self.assertEqual(chained["unique"], together["unique"])
            self.assertEqual(report.stats(chained)["n_display_removed"], 0)

    def test_counts_only_bound_follows_selected_calls_in_mixed_project(self):
        first = self.archive("", meta={"counts_only": True}, hits=25, junk=False)
        second = self.archive("", meta={"counts_only": False}, hits=0, junk=False, stamp="20260501T100000")
        project.write_json(second / "counts.json", {"B": {"ads": 0}})
        project.write_json(second / "queries.json", {"B": {"ads": "beta"}})
        for hits, selected, expected in ((25, "A", None), (0, "A", 0), (25, "B", 0)):
            project.write_json(first / "counts.json", {"A": {"ads": hits}})
            d = report.apply_filters(report.load_project(self.root), blocks=[selected])
            flow = self.flow(d)
            self.assertEqual(flow["to_screen"], expected)
            if expected is None:
                self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unacquired"]), (25, 0, 25))
                # Test the evidence bound independently of a differently scoped stored form.
                d.update(prisma={"records_screened": 2}, screening_scoped=False)
                self.assertEqual(self.flow(d)["screened"], 2)

    def test_scoped_checklist_uses_only_contributing_searches_and_supported_form(self):
        file = self.root / "batch.csv"
        file.write_text("title,doi\nPaper,10.1234/a\n")
        for block, date in (("X", "2020-01-01"), ("Y", "2021-02-02")):
            project.ingest(self.root, [file], "index", block=block, method="database", reported_hits=6,
                           platform=block + "-platform", search_query=block + "-strategy", search_date=date)
        self.archive("z", hits=1, junk=False)
        project.write_json(self.root / "screening.json", {"search_filters": "study-design-filter"})
        d = report.load_project(self.root)
        def checklist(d):
            return {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}
        self.assertEqual(checklist(d)["10"], "study-design-filter")
        d = report.apply_filters(d, blocks=["X"])
        items = checklist(d)
        self.assertIn("X-platform", items["1"])
        self.assertNotIn("Y-platform", items["1"])
        self.assertIn("X-strategy", items["8"])
        self.assertNotIn("Y-strategy", items["8"])
        self.assertIn("2020-01-01", items["13"])
        self.assertNotIn("2021-02-02", items["13"])
        self.assertNotIn("2026-04-01", items["13"])
        self.assertNotIn("ads", items["1"])
        self.assertEqual(items["10"], "not recorded")
        nodes = report.build(d)[1]
        context = next(i for i, node in enumerate(nodes) if node[0] == "p" and "Archived form context" in node[1])
        self.assertEqual(nodes[context + 1][2], [["Search filters", "study-design-filter"]])

    def test_expansion_advice_requires_approval_on_ads_and_an_independent_search(self):
        run = self.archive("", hits=0, junk=False)
        d = report.load_run(run)
        advice = next(line for line in report.suggest(d, report.stats(d)) if "Block A:" in line)
        self.assertIn("researcher approval", advice)
        self.assertIn("independent search", advice)
        self.assertNotIn("--retry-of", advice)

    def test_reconciled_counts_only_zero_rejects_saved_screening_and_preserves_failure(self):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        first = archive.attempt(fixtures.FIRST, {"Q": ("ERR", [])}, partial=True)
        second = archive.attempt(fixtures.SECOND, {"Q": (0, [])}, parent=fixtures.FIRST)
        for run in (first, second):
            meta = json.loads((run / "meta.json").read_text())
            project.write_json(run / "meta.json", dict(meta, counts_only=True))
        form = {"members": ["runs/" + run.name for run in (first, second)], "records_screened": 1}
        project.write_json(self.root / "screening.json", form)
        d = report.load_project(self.root)
        flow = self.flow(d)
        self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unacquired"], flow["to_screen"],
                          flow["screened"]), (0, 0, 0, 0, None))
        notes = " ".join(report.diagnostics(d))
        self.assertIn("records_screened=1 > database_records_available=0", notes)
        self.assertIn(fixtures.FIRST + " / Q / openalex: page download interrupted", notes)
        self.assertEqual(json.loads((self.root / "screening.json").read_text()), form)
        # An independent full acquisition in the same block/provider pair does not change the zero probe.
        archive.attempt(fixtures.THIRD, {"Q": (5, [])})
        self.assertEqual(self.flow(report.load_project(self.root))["to_screen"], 0)
        project.write_json(second / "counts.json", {"Q": {"openalex": "ERR"}})
        self.assertIsNone(self.flow(report.load_project(self.root))["to_screen"])

    def test_matching_manual_named_automatic_provider_remains_unknown_when_damaged(self):
        run = self.root / "runs/20260101T120000"
        provider = "manual:index"
        for file, value in (("blocks", {"A": {}}), ("backends", {provider: {}}),
                            ("queries", {"A": {provider: "observed query"}}), ("counts", {"A": {provider: 1}})):
            project.write_json(run / (file + ".json"), value)
        (run / "meta.json").write_bytes(b"[")
        for corroborated in (True, False):
            if not corroborated:
                (run / "queries.json").unlink()
            data = report.apply_filters(report.load_project(self.root), backends=[provider])
            member, = data["members"]
            self.assertEqual(member["archived_call_scope"], [["A", provider]] if corroborated else None)
            stats = report.stats(data)
            with self.subTest(corroborated=corroborated):
                for field in ("n_identified", "n_retrieved", "db_acquired", "db_unique", "n_unique"):
                    self.assertIsNone(stats[field], field)

    def test_damaged_manifest_preserves_settings_uncertainty_in_its_possible_scope(self):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        first = archive.attempt(fixtures.FIRST, {"A": (2, [])})
        second = archive.attempt(fixtures.SECOND, {"B": (0, [])}, backend="ads")
        (second / "meta.json").write_text("[")

        def checklist(**selection):
            d = report.apply_filters(report.load_project(self.root), **selection)
            return {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}

        items = checklist()
        self.assertIn(first.name + ": record download capped at 600", items["9"])
        self.assertIn(second.name + ": not recorded", items["9"])
        self.assertIn("2 selected run archive(s)", items["12"])
        self.assertIn(second.name, items["12"])
        for selection in ({"blocks": ["A"]}, {"backends": ["openalex"]}):
            items = checklist(**selection)
            self.assertNotIn(second.name, items["9"] + items["12"])
            self.assertIn("capped at 600", items["9"])
            self.assertIn("1 run(s) combined", items["12"])
        filtered = report.apply_filters(report.load_project(self.root), backends=["openalex"])
        report.write_reports(d=filtered, formats=["txt"], quiet=True)
        snap = json.loads(next(self.root.glob("audit/reports/*/snapshot.json")).read_text())
        frozen = json.loads((self.root / "audit/blobs" / snap["inputs_sha256"]).read_text())
        self.assertEqual(frozen["acquisitions"]["runs/" + second.name]["archived_call_scope"], [["B", "ads"]])
        items = checklist(blocks=["B"])
        self.assertIn(second.name + ": not recorded", items["9"])
        self.assertIn("1 selected run archive(s)", items["12"])
        # Conflicting or absent evidence cannot prove that the damaged run is disjoint.
        for raw in ('{"C":{"ads":"query"}}', '[', '{}'):
            (second / "queries.json").write_text(raw)
            items = checklist(blocks=["A"])
            self.assertIn(second.name + ": not recorded", items["9"])
            self.assertIn("2 selected run archive(s)", items["12"])
        (second / "queries.json").unlink()
        self.assertIn(second.name, checklist(blocks=["A"])["9"])
        self.assertEqual((second / "meta.json").read_text(), "[")
        # Readable scope declarations can disagree even if another manifest field is damaged.
        project.write_json(second / "queries.json", {"B": {"ads": "stellar"}})
        project.write_json(second / "meta.json", {"blocks": ["A"], "backends": ["ads"], "archive_version": 2,
                                                   "junk_count": 0, "exploratory": "uncertain"})
        self.assertIn(second.name, checklist(blocks=["A"])["9"])
        d = report.load_project(self.root, member_refs=["runs/" + first.name])
        self.assertNotIn(second.name, str(report._prisma_s_rows(d, report.stats(d))))

    def test_oa_enrichment_advice_preserves_partial_retry_identity(self):
        import librarian
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        run = archive.attempt(fixtures.FIRST, {"Q": (5, [fixtures.article(1)])}, partial=True)
        meta = json.loads((run / "meta.json").read_text())
        updated = dict(meta, pdfs=True, pdf_blocks=["Q"])
        self.assertEqual(librarian.retry_lineage(run.parent, run.name,
                         queries=json.loads((run / "queries.json").read_text()),
                         definitions=json.loads((run / "backends.json").read_text()),
                         settings=librarian.retry_settings(updated)), (run.name, False))
        for data in (report.load_run(run), report.load_project(self.root)):
            advice = report.suggest(data, report.stats(data))
            self.assertTrue(any("--retry-of " + run.name in line for line in advice))
            oa = next(line for line in advice if "--pdfs" in line)
            self.assertNotIn("independent search", oa)
            self.assertIn("project.py oa", oa)
            self.assertIn("retry", oa)

    def test_damaged_scope_checks_full_declarations_and_partial_call_evidence(self):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        healthy = archive.attempt(fixtures.FIRST, {"A": (2, [])})
        damaged = archive.attempt(fixtures.SECOND, {"B": (0, []), "C": (0, [])}, backend="ads")
        bad_meta = dict(json.loads((damaged / "meta.json").read_text()), exploratory="uncertain")
        unreadable = "["
        state = {"status": "complete"}
        call = {"reported_hits": 0, "retrieved": 0}
        attempt_a = {"A": {"ads": call}}
        cases = [
            ("state selection", "state.json", dict(state, blocks=["A"], backends=["ads"])),
            ("manifest summary", "meta.json", dict(bad_meta, acquisition=attempt_a)),
            ("saved summary", "acquisition.json", attempt_a),
            ("failed call", "errors.json", {"A": {"ads": {"kind": "network"}}}),
            ("state query selection", "state.json", dict(state, inputs={"queries": {"A": {"ads": "x"}}})),
            ("incomplete full selection", "state.json", dict(state, blocks=["B"])),
            ("state input blocks", "state.json", dict(state, inputs={"blocks": {"A": {}}})),
            ("state input providers", "state.json", dict(state, inputs={"backends": {"crossref": {}}})),
            ("malformed state input matrix", "state.json", dict(state, inputs={"queries": {"B": ["ads"]}})),
            ("state last call", "state.json", dict(state, last_started=["A", "ads"])),
            ("manifest last call", "meta.json", dict(bad_meta, last_started=["A", "ads"])),
            ("state backend limits", "state.json", dict(state, effective_limits={"crossref": 6})),
            ("saved record index", "meta.json", dict(bad_meta, record_files={"A_ads.json": 0})),
            ("manifest backend configuration", "meta.json", dict(bad_meta, backend_config={"crossref": {}})),
            ("malformed attempt map", "acquisition.json", {"B": ["ads"]}),
            ("record file", "records/A_ads.json", []),
            ("per-call export name", "ris/A_ads.ris", []),
            ("checkpoint directory", "pages/A_ads/000001.json", {"block": "A", "backend": "ads", "rows": []}),
            ("checkpoint declaration", "pages/B_ads/000001.json", {"block": "A", "backend": "ads", "rows": []}),
            ("record declaration", "records/B_ads.json", [{"title": "X", "block": "A", "backend": "ads"}]),
            ("removed record", "junk.json", [{"title": "X", "block": "A", "backend": "ads"}]),
            ("OA target subset", "oa.json", {"blocks": ["A"]}),
            ("checkpoint row scope", "pages/B_ads/000001.json", {
                "block": "B", "backend": "ads", "rows": [{"block": "A", "backend": "ads"}]}),
            ("combined record blocks", "all_records.json", [{"title": "X", "block": "B", "blocks": ["B", "A"]}]),
        ]
        (damaged / "meta.json").write_text(unreadable)

        def selected():
            d = report.apply_filters(report.load_project(self.root), blocks=["A"])
            return d, {k: v for k, _, v in report._prisma_s_rows(d, report.stats(d))}

        for name, filename, value in cases:
            with self.subTest(projection=name):
                path = damaged / filename
                before = path.read_bytes() if path.exists() else None
                project.write_json(path, value)
                evidence = path.read_bytes()
                try:
                    d, items = selected()
                    self.assertIn(damaged.name + ": not recorded", items["9"])
                    self.assertIn(healthy.name + ": record download capped at 600", items["9"])
                    self.assertIn("2 selected run archive(s)", items["12"])
                    self.assertIn(damaged.name, items["12"])
                    member = next(m for m in d["members"] if m["id"] == damaged.name)
                    self.assertIsNone(member["archived_call_scope"])
                    if name == "state selection":
                        report.write_reports(d=d, formats=["txt"], quiet=True)
                        snap = json.loads(next(self.root.glob("audit/reports/*/snapshot.json")).read_text())
                        frozen = json.loads((self.root / "audit/blobs" / snap["inputs_sha256"]).read_text())
                        self.assertIsNone(frozen["acquisitions"]["runs/" + damaged.name]["archived_call_scope"])
                    self.assertEqual(path.read_bytes(), evidence)
                finally:
                    if before is None:
                        path.unlink()
                        if path.parent.parent == damaged / "pages":
                            path.parent.rmdir()
                    else:
                        path.write_bytes(before)
        # Checkpoints report attempted calls only. They can lack another planned call.
        inputs = {key: json.loads((damaged / (key + ".json")).read_text()) for key in ("blocks", "backends", "queries")}
        project.write_json(damaged / "state.json", dict(state, blocks=["C", "B"], backends=["ads"],
                           inputs=inputs, last_started=["B", "ads"], effective_limits={"ads": 600}))
        project.write_json(damaged / "pages/B_ads/000001.json", {
            "block": "B", "backend": "ads", "rows": [], "response": {"block": "A", "backend": "crossref"}})
        project.write_json(damaged / "acquisition.json", {"B": {"ads": call}})
        project.write_json(damaged / "errors.json", {"C": {}})
        project.write_json(damaged / "meta.json", dict(bad_meta, acquisition={"C": {"ads": call}}))
        _, items = selected()
        self.assertNotIn(damaged.name, items["9"] + items["12"])
        self.assertIn("1 run(s) combined", items["12"])

    def damaged_ads_and_healthy_crossref(self, *, legacy=False):
        import test_project_retries as fixtures
        archive = fixtures.ProjectRetryTests()
        archive.out = self.root
        healthy = archive.attempt(fixtures.FIRST, {"B": (7, [fixtures.article(1)])}, backend="crossref")
        name = "20260102T120000-archive@lab" if legacy else fixtures.SECOND
        damaged = archive.attempt(name, {"B": (1, [fixtures.article(2)])}, backend="ads")
        if legacy:
            (damaged / "state.json").unlink()
            (damaged / "meta.json").unlink()
            self.assertIn(name, [member["id"] for member in project.run_members(self.root)])
        (damaged / "meta.json").write_bytes(b"[")
        return healthy, damaged

    def assert_crossref_draft(self, healthy, damaged, *, certified):
        data = report.apply_filters(report.load_project(self.root), backends=["crossref"])
        stats = report.stats(data)
        items = {k: v for k, _, v in report._prisma_s_rows(data, stats)}
        cap = "record download capped at 600 per block and backend, in provider order"
        if certified:
            self.assertEqual((items["9"], items["12"]), (cap, "1 run(s) combined; see Timeline"))
        else:
            self.assertEqual(items["9"], f"{healthy.name}: {cap}; {damaged.name}: not recorded")
            self.assertEqual(items["12"], f"2 selected run archive(s). Settings unverified for {damaged.name}.")
        self.assertEqual((stats["identified"], stats["retrieved"]), ({"crossref": 7}, {"crossref": 1}))
        self.assertEqual([r["doi"] for r in data["unique"]], ["10.1234/1"])
        fields = ("n_identified", "n_retrieved", "n_unique", "db_acquired", "db_unique", "n_junk")
        expected = (7, 1, 1, 1, 1, 0) if certified else (None,) * len(fields)
        self.assertEqual(tuple(stats[field] for field in fields), expected)
        receipts = self.root / "audit/reports"
        previous = set(receipts.glob("*/snapshot.json"))
        report.write_reports(d=data, formats=["txt"], quiet=True)
        receipt, = set(receipts.glob("*/snapshot.json")) - previous
        snapshot = json.loads(receipt.read_text())
        inputs = json.loads((self.root / "audit/blobs" / snapshot["inputs_sha256"]).read_text())
        flow = snapshot["flow"]
        self.assertEqual(tuple(flow[k] for k in ("identified", "retrieved", "all_unique", "db_acquired",
                                                 "db_unique", "automation_removed")), expected)
        scope = inputs["acquisitions"]["runs/" + damaged.name]["archived_call_scope"]
        self.assertEqual(scope, [["B", "ads"]] if certified else None)
        self.assertEqual((damaged / "meta.json").read_bytes(), b"[")

    def check_secondary_provider_scope(self, *, legacy):
        healthy, damaged = self.damaged_ads_and_healthy_crossref(legacy=legacy)
        ads, = json.loads((damaged / "records/B_ads.json").read_text())
        ads["member"] = damaged.name
        combined = damaged / "all_records.json"
        similar_member = "earlier-" + damaged.name
        for label, sources, certified in (
                ("ADS only", [ads], True),
                ("earlier project discovery", [ads, dict(ads, backend="crossref", member=healthy.name)], True),
                ("other archive ending in this ID", [ads, dict(ads, backend="crossref", member=similar_member)], True),
                ("unattributed legacy tag", [ads, dict(ads, found_by=["crossref"])], True),
                ("same-run secondary source", [ads, dict(ads, backend="crossref")], False),
                ("secondary provider containing @", [ads, dict(ads, backend="ads@mirror")], False)):
            with self.subTest(label=label):
                row, = project.merge(sources)
                self.assertEqual((row["backend"], row["blocks"]), ("ads", ["B"]))
                if not certified:
                    self.assertEqual(row["found_by"],
                                     ["ads@" + damaged.name, sources[1]["backend"] + "@" + damaged.name])
                project.write_json(combined, [row])
                original = combined.read_bytes()
                self.assert_crossref_draft(healthy, damaged, certified=certified)
                self.assertEqual(combined.read_bytes(), original)

    def test_damaged_scope_checks_secondary_providers_from_this_run(self):
        self.check_secondary_provider_scope(legacy=False)

    def test_damaged_legacy_scope_matches_the_complete_member_id(self):
        self.check_secondary_provider_scope(legacy=True)

    def test_undecodable_checkpoint_preserves_draft_and_scope_uncertainty(self):
        healthy, damaged = self.damaged_ads_and_healthy_crossref()
        checkpoint = damaged / "pages/B_ads/000001.json"
        checkpoint.parent.mkdir(parents=True)
        header = b'{"block":"B","backend":"ads","rows":[],"response":'
        nested = header + b"[" * 1100 + b"]" * 1100 + b"}"
        # The same valid raw response exceeds the 3.9 JSON decoder's recursion limit
        # but remains readable on interpreters with a higher decoding limit.
        try:
            json.loads(nested)
            decodable = True
        except RecursionError:
            decodable = False
        for raw, certified in ((header + b"[]}", True), (nested, decodable), (header + b"[", False)):
            with self.subTest(size=len(raw), certified=certified):
                checkpoint.write_bytes(raw)
                self.assert_crossref_draft(healthy, damaged, certified=certified)
                self.assertEqual(checkpoint.read_bytes(), raw)
