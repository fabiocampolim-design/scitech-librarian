# SPDX-License-Identifier: Apache-2.0
"""Offline regressions for journal evidence and guided WoS acquisitions."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journals
import project
import report
import wos_manual as wos


class EnrichmentCorrections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "study"
        self.base = self.out / "manual_wos"
        self.query = self.root / "blocks.json"
        project.write_json(self.query, {"A": {"groups": [["alpha"]]}, "B": {"groups": [["beta"]]}})
        for k in ("BLOCKS", "OUTDIR", "BASE", "QDIR", "RDIR"):
            self.addCleanup(setattr, wos, k, getattr(wos, k))

    def cli(self, main, *args, answers=()):
        stream = io.StringIO()
        with patch.object(sys, "argv", ["cli", *map(str, args), "--outdir", str(self.out)]), \
                patch.object(wos, "to_clipboard", return_value=False), \
                patch("builtins.input", side_effect=answers), redirect_stdout(stream), redirect_stderr(stream):
            try:
                code = main()
            except SystemExit as ex:
                code = ex.code
        return code, stream.getvalue()

    def test_conflict_with_last_journal_keeps_24_independent_results(self):
        venues = [(f"Journal {i:02}", [f"1234-{i:04}"]) for i in range(25)]
        def response(name, ids):
            return {"issn": ids + (["1234-0024"] if name == "Journal 00" else []),
                    "summary_stats": {"h_index": 7}}
        with patch.object(journals, "_venues", return_value=venues), \
                patch.object(journals, "fetch_openalex", side_effect=response), patch.object(journals.time, "sleep"):
            code, msg = self.cli(journals.main, "fetch", "--providers", "openalex")
        self.assertNotEqual(code, 0)
        self.assertIn("1234-0024", msg)
        store = journals.load_store(self.out)
        self.assertEqual(sum("openalex_h" in e["metrics"] for e in store.values()), 24)
        self.assertEqual(store["1234-0024"]["issn"], ["1234-0024"])
        self.assertNotIn("openalex", store["1234-0000"]["fetched"])

    def test_scopus_ownership_conflict_containing_404_is_a_failed_observation(self):
        store = {}
        journals._entry(store, "Alpha", ["0959-8138"])
        journals._entry(store, "Beta", ["1404-1234"])
        journals.save_store(self.out, store)
        response = {"prism:issn": "0959-8138", "prism:eIssn": "1404-1234"}
        with patch.dict(os.environ, {"SCOPUS_API_KEY": "fixture"}, clear=True), \
                patch.object(journals, "_venues", return_value=[("Alpha", ["0959-8138"])]), \
                patch.object(journals, "fetch_scopus", return_value=response), patch.object(journals.time, "sleep"):
            code, msg = self.cli(journals.main, "fetch", "--providers", "scopus")
        self.assertNotEqual(code, 0, msg)
        self.assertIn("1404-1234", msg)
        self.assertEqual(journals.load_store(self.out)["0959-8138"]["issn"], ["0959-8138"])

    def test_ordered_provider_and_bibliographic_identifiers_require_unique_ownership(self):
        store = {}
        alpha = journals._entry(store, "Alpha", ["0959-8138"])
        src = {"prism:issn": "0959-8138", "prism:eIssn": "1756-1833"}
        journals.apply_scopus(alpha, src)
        self.assertEqual(alpha["issn"], ["0959-8138", "1756-1833"])
        self.assertEqual(journals.norm_issn("abc12345678def"), "")
        beta = journals._entry(store, "Beta", ["2434-561X"])
        for field in ({"issn": "1111-1111;1756-1833"},
                      {"issn": "1111-1111", "issns": ["1111-1111", "1756-1833"]}):
            self.assertIs(journals.lookup(store, field), alpha)
        self.assertIsNone(journals.lookup(store, {"issns": [alpha["issn"][0], beta["issn"][0]]}))
        row = {"journal": "Alpha", "issn": "1111-1111", "issns": ["1111-1111", "1756-1833"]}
        self.assertIs(journals.lookup(store, row, journals.report_index(store, [row])), alpha)

    def test_separate_observations_do_not_infer_a_third_edition(self):
        store = {}
        a, b, c = "0959-8138", "1756-1833", "2434-561X"
        entry = journals._entry(store, "Source", [a])
        journals.apply_openalex(entry, {"issn": [a, b]}, "2025")
        journals.apply_scopus(entry, {"prism:issn": a, "prism:eIssn": c})
        self.assertEqual(entry["issn"], [a, b])
        self.assertEqual(entry["identifier_evidence"]["scopus"],
                         [{"prism:issn": [a], "prism:eIssn": [c]}])
        self.assertIsNone(journals.lookup(store, {"issn": c}))
        self.assertIsNone(journals.lookup(store, {"journal": "Source", "issn": "abc09598138def"}))
        with self.assertRaisesRegex(ValueError, "disagree"):
            journals.apply_scopus(entry, {"prism:issn": c})

    def test_metric_import_preserves_competing_identifier_observations(self):
        store = {}
        a, b, c = "0959-8138", "1756-1833", "2434-561X"
        journals.import_jcr("Journal name,ISSN,eISSN,2024 JIF\n"
                           f"Source,{a},{b},1\nSource,{a},{c},2", store)
        entry, = store.values()
        self.assertEqual(entry["issn"], [a, b])
        self.assertEqual(entry["identifier_evidence"]["jcr"],
                         [{"ISSN": [a], "eISSN": [b]}, {"ISSN": [a], "eISSN": [c]}])

    def test_ambiguous_dot_grouping_also_requires_a_convention(self):
        store = {}
        with self.assertRaisesRegex(ValueError, "--number-format"):
            journals.import_csv("name,value\nSource,1.234", "custom", "2025", store, "name", "value")
        self.assertEqual(store, {})

    def test_venues_keep_one_supplied_pair_and_skip_redundant_name_only_lookup(self):
        ids = ["0959-8138", "1756-1833"]
        rows = [{"journal": "Shared", "title": str(n), **fields} for n, fields in enumerate(
            [{}, {"issn": ids[0]}, {"issn": ids[0], "issns": ids}])]
        with patch.object(journals, "members", return_value=[{}]), patch.object(journals, "member_records", return_value=rows):
            self.assertEqual(list(journals._venues(self.out)), [("Shared", ids)])
            rows.append({"journal": "Shared", "issn": ids[0], "issns": [ids[0], "2434-561X"]})
            self.assertCountEqual(list(journals._venues(self.out)), [("Shared", [i]) for i in [*ids, "2434-561X"]])

    def test_damaged_identifier_evidence_stops_import_before_overwriting_store(self):
        path = journals.store_path(self.out)
        project.write_json(path, {"name:source": {"name": "Source", "identifier_evidence": {"jcr": "broken"}}})
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "identifier evidence"):
            journals.load_store(self.out)
        self.assertEqual(path.read_bytes(), before)

    def test_missing_custom_metric_and_unknown_name(self):
        store = {}
        journals.import_csv("name,value\nAlpha,2", "custom", "2025", store, "name", "value")
        journals.save_store(self.out, store)
        with patch.object(journals, "_venues", return_value=[("Alpha", []), ("Beta", [])]):
            output = journals.journal_list(self.out, "custom")
            self.assertIn("1 journals without custom", output)
            self.assertNotIn("Alpha", output)
        for args in (("show", "--metric", "custmo"), ("list", "--missing", "custmo")):
            code, msg = self.cli(journals.main, *args)
            self.assertNotEqual(code, 0)
            self.assertIn("unknown", msg.lower())

    def test_metric_years_reject_malformed_imports_and_diagnose_historical_keys(self):
        for command, csv, args in (("import-scimago", "Title;SJR\nAlpha;7", ["--all"]),
                                   ("import-csv", "name,value\nAlpha,7", ["--provider", "custom",
                                    "--name-col", "name", "--value-col", "value"])):
            path = self.root / "input.csv"
            path.write_text(csv)
            code, msg = self.cli(journals.main, command, path, "--year", "999", *args)
            self.assertNotEqual(code, 0, msg)
            self.assertFalse(journals.store_path(self.out).exists())
        path = journals.store_path(self.out)
        project.write_json(path, {"name:alpha": {"name": "Alpha", "metrics": {"custom": {"999": 7, "2023": 2}}}})
        code, msg = self.cli(journals.main, "show", "--metric", "custom")
        self.assertEqual(code, 0, msg)
        self.assertIn("999", msg)
        self.assertIn("2.00 2023", msg)

    def test_custom_convention_and_typed_quartile_reimport(self):
        path = self.root / "values.csv"
        path.write_text('name,value,Q\nAlpha,"1,234",Q2\n')
        args = ["import-csv", path, "--provider", "jcr_if", "--year", "2024",
                "--name-col", "name", "--value-col", "value"]
        code, msg = self.cli(journals.main, *args)
        self.assertNotEqual(code, 0, msg)
        self.assertIn("--number-format", msg)
        for convention, value in (("decimal-comma", 1.234), ("decimal-point", 1234)):
            code, msg = self.cli(journals.main, *args, "--number-format", convention, "--quartile-col", "Q")
            self.assertEqual(code, 0, msg)
            entry, = journals.load_store(self.out).values()
            self.assertEqual(journals.metric_value(entry, "jcr_if"), (value, "2024"))
        path.write_text("name,value,Q\nAlpha,8,\n")
        for flags, expected in (([], "Q2"), (["--quartile-col", "Q"], "")):
            code, msg = self.cli(journals.main, *args, *flags)
            self.assertEqual(code, 0, msg)
            entry, = journals.load_store(self.out).values()
            self.assertEqual(journals.quartile_values(entry, "jcr_if", "2024")[0], expected)

    def test_short_row_preserves_quartile_even_when_header_names_the_column(self):
        store = {}
        for csv in ("Source,3,Q2", "Source,5"):
            journals.import_csv(f"name,value,Q\n{csv}", "custom", "2025", store, "name", "value", quartile_col="Q")
        entry, = store.values()
        self.assertEqual(journals.quartile_values(entry, "custom", "2025"), ("Q2", ""))

    def test_jcr_skips_bounded_jif_visibly_and_preserves_case(self):
        path = self.root / "jcr.csv"
        path.write_text("Journal name,2023 JIF,2024 JIF,JIF Quartile\nIEEE ACCESS,1,2,Q3\nBETA,0,<0.1,Q4\n")
        code, msg = self.cli(journals.main, "import-jcr", path, "--year", "2024")
        self.assertEqual(code, 0, msg)
        self.assertIn("<0.1", msg)
        entry, = journals.load_store(self.out).values()
        self.assertEqual(entry["name"], "IEEE ACCESS")
        self.assertEqual(journals.quartile_values(entry, "jcr_if", "2024"), ("", ""))

    def test_readonly_commands_reject_typo_without_creating_logs(self):
        for main, args in ((journals.main, ["list"]), (journals.main, ["show"]), (wos.main, ["status"])):
            code, msg = self.cli(main, *args)
            self.assertNotEqual(code, 0, msg)
            self.assertFalse(self.out.exists())

    def test_walk_reprompts_and_keeps_checklist_editions_and_batch_identity(self):
        args = ["--queries", self.query]
        code, msg = self.cli(wos.main, "prep", *args)
        self.assertEqual(code, 0, msg)
        checklist = self.base / "CHECKLIST.md"
        self.assertNotIn("SCI-EXPANDED ✅", checklist.read_text())
        checklist.write_text("Reviewed ☑\n")
        code, msg = self.cli(wos.main, "walk", *args, "--editions", "ESCI", "SSCI",
                             answers=["", "12x", "1,234", "2025-02-30", "2025-02-28", "", "13", ""])
        self.assertEqual(code, 0, msg)
        evidence = json.loads((self.base / "counts.json").read_text())
        self.assertEqual(checklist.read_text(), "Reviewed ☑\n")
        self.assertEqual(evidence["A"]["reported_hits"], 1234)
        self.assertEqual(evidence["A"]["search_date"], "2025-02-28")
        self.assertEqual(evidence["B"]["editions"], ["ESCI", "SSCI"])
        file = self.base / "ris" / "savedrecs.ris"
        file.write_text("TY  - JOUR\nTI  - One\nER  -\n")
        code, msg = self.cli(wos.main, "ingest", "--search-id", evidence["B"]["search_id"])
        self.assertNotEqual(code, 0, msg)
        self.assertFalse(project.members(self.out))
        code, msg = self.cli(wos.main, "ingest", "--search-id", evidence["B"]["search_id"],
                             "--map-ris", "savedrecs.ris", "B")
        self.assertEqual(code, 0, msg)
        member, = project.members(self.out)
        self.assertEqual(member["source"]["editions"], ["ESCI", "SSCI"])
        code, msg = self.cli(wos.main, "status", *args)
        self.assertEqual(code, 0, msg)
        self.assertRegex(msg, r"B\s+13\s+unknown\s+yes\s+yes")
        file.write_text("TY  - JOUR\nTI  - Replacement batch\nER  -\n")
        code, msg = self.cli(wos.main, "status", *args)
        self.assertRegex(msg, r"B\s+13\s+unknown\s+no\s+yes")
        self.assertIn("current bytes unassigned", msg)

    def test_status_distinguishes_file_from_ingested_export(self):
        project.write_json(self.base / "counts.json", {"A": {"reported_hits": 5, "search_id": "session"}})
        path = self.base / "ris/A.ris"
        path.parent.mkdir()
        path.write_text("TY  - JOUR\nTI  - One\nER  -\n")
        code, msg = self.cli(wos.main, "status", "--queries", self.query)
        self.assertEqual(code, 0, msg)
        self.assertRegex(msg, r"RIS file\s+Ingested")
        self.assertRegex(msg, r"yes\s+no\s+session")
        self.assertEqual(self.cli(wos.main, "ingest")[0], 0)
        code, msg = self.cli(wos.main, "status", "--queries", self.query)
        self.assertRegex(msg, r"yes\s+yes\s+session")

    def test_date_scope_for_legacy_pending_session_is_explicitly_unknown(self):
        project.write_json(self.base / "counts.json", {"A": 37})
        d = report.load_project(self.out, since="2025-03-01")
        diagnostics = "\n".join(report.diagnostics(d))
        self.assertIn("37 reported hits", diagnostics)
        self.assertIn("recording date unknown", diagnostics)

    def test_walk_saves_no_invalid_portable_block_filenames(self):
        project.write_json(self.query, {"A": {"groups": [["alpha"]]}, "A?": {"groups": [["beta"]]}})
        code, msg = self.cli(wos.main, "prep", "--queries", self.query)
        self.assertNotEqual(code, 0, msg)
        self.assertFalse((self.base / "queries").exists())

    def test_pending_hits_then_explicit_ingestion_then_exclusion(self):
        project.write_json(self.base / "counts.json", {"A": {"reported_hits": 13, "search_id": "formal",
                           "search_date": "2024-01-01", "recorded_at": "2025-02-01T13:00:00+00:00"}, "B": {"reported_hits": 81, "search_id": "pilot",
                           "exploratory": True}})
        def notes(**options):
            return "\n".join(report.diagnostics(report.load_project(self.out, **options)))
        self.assertIn("13 reported hits", notes())
        self.assertIn("0 retrieved", notes())
        before = report.load_project(self.out)
        report.write_reports(d=before, out_dir=self.root / "pending", formats=["txt"], quiet=True)
        snapshot, = (self.out / "audit/reports").glob("*/snapshot.json")
        receipt = json.loads(snapshot.read_text())
        self.assertEqual(receipt["statistics"]["pending_wos"][0]["reported_hits"], 13)
        self.assertIn("Archived total", (self.root / "pending/report.txt").read_text())
        self.assertIsNone(report.prisma_numbers(before, report.stats(before))["screened"])
        self.assertNotIn("81 reported hits", notes())
        self.assertNotIn("13 reported hits", notes(sources="auto"))
        self.assertIn("2025-02-01 UTC", notes(since="2025-01-01"))
        self.assertIn("13 reported hits", notes(since="2025-01-01"))
        self.assertNotIn("13 reported hits", notes(since="2025-03-01"))
        self.assertNotIn("13 reported hits", notes(latest=True))
        self.assertNotIn("13 reported hits", notes(member_refs=[]))
        for criteria in ({"blocks": ["A"]}, {"backends": ["manual:wos-A"]}, {"year_from": 2026}):
            d = report.apply_filters(report.load_project(self.out), **criteria)
            self.assertIn("13 reported hits", "\n".join(report.diagnostics(d)))
        for criteria in ({"blocks": ["B"]}, {"backends": ["other"]}):
            d = report.apply_filters(report.load_project(self.out), **criteria)
            self.assertNotIn("13 reported hits", "\n".join(report.diagnostics(d)))
        file = self.base / "ris/A.ris"
        file.parent.mkdir()
        file.write_text("TY  - JOUR\nTI  - One\nER  -\n")
        code, msg = self.cli(wos.main, "ingest", "--search-id", "formal")
        self.assertEqual(code, 0, msg)
        d = report.load_project(self.out)
        self.assertNotIn("RIS pending", "\n".join(report.diagnostics(d)))
        s = report.stats(d)
        self.assertEqual((s["n_identified"], s["n_retrieved"], s["n_unique"]), (13, 1, 1))
        member, = d["members"]
        p = project.load_project(self.out)
        p["exclude"] = ["manual/" + member["id"]]
        project.write_json(self.out / "project.json", p)
        self.assertNotIn("13 reported hits", notes())


if __name__ == "__main__":
    unittest.main()
