# SPDX-License-Identifier: Apache-2.0
"""Decision and archive corrections through the reviewer-facing commands."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project
import report


class ReviewCorrections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "review"
        self.a, self.b = "10.5555/a", "10.5555/b"

    def cli(self, *args, app=project, rc=0, root=True):
        argv = [app.__name__, *args, "--who", "Reader", "--reason", "Verified the evidence"]
        if root:
            argv.extend(["--outdir", str(self.data)])
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output), redirect_stderr(output):
            try:
                status = app.main()
            except KeyboardInterrupt:
                self.fail("CLI leaked KeyboardInterrupt")
            except SystemExit as error:
                status = error.code
        self.assertEqual(status, rc, output.getvalue())
        return output.getvalue()

    def add(self, titles=("A", "B"), **options):
        f = self.root / "export.json"
        f.write_text(json.dumps([{"title": t, "doi": "10.5555/" + t.lower()} for t in titles]))
        options.setdefault("method", "database")
        return project.ingest(self.data, [f], who="Reader", reason="Reviewed export", **options)["import_id"]

    def history(self):
        return project.load_project(self.data)["history"]

    def draft(self):
        d = report.load_project(self.data)
        return report.prisma_numbers(d, report.stats(d)), "\n".join(report.diagnostics(d))

    def test_split_never_revives_superseded_decision(self):
        self.add()
        self.cli("screen", self.a, "title", "include")
        self.cli("confirm-duplicate", self.a, self.b)
        self.cli("screen", self.a, "title", "exclude")
        group = self.history()[-1]["id"]
        self.cli("revoke-duplicate", self.a, self.b)
        self.cli("screen", self.a, "fulltext", "include", rc=2)
        flow, notes = self.draft()
        self.assertIsNone(flow["screened"])
        self.assertIn(group, notes)
        self.assertIn("re-review", notes)
        self.cli("screen", self.b, "title", "exclude")
        self.assertIn(group, self.draft()[1])
        self.cli("screen", self.a, "title", "include")
        self.assertNotIn(group, self.draft()[1])

    def test_cross_key_correction_records_each_prior_decision(self):
        self.add()
        self.cli("screen", self.a, "title", "include")
        first = self.history()[-1]
        self.cli("screen", self.b, "title", "exclude")
        second = self.history()[-1]
        self.cli("confirm-duplicate", self.a, self.b)
        message = self.cli("screen", self.a, "title", "exclude")
        revised = self.history()[-1]
        for event in (first, second):
            self.assertIn(event["id"], message)
        self.assertEqual(revised["evidence"]["prior_decisions"],
                         [{"id": e["id"], "value": e["after"]} for e in (first, second)])
        self.assertEqual((revised["supersedes"], revised["before"]), (second["id"], "exclude"))
        self.cli("screen", self.b, "title", "include")
        self.assertEqual(self.history()[-1]["supersedes"], revised["id"])

    def test_contradictory_duplicate_path_identifies_the_rejection_and_its_confirmations(self):
        self.add(("A", "B", "C"))
        c = "10.5555/c"
        self.cli("reject-duplicate", self.a, c)
        rejection = self.history()[-1]
        path = self.data / "project.json"
        data = json.loads(path.read_bytes())
        data["history"].pop()
        project.write_json(path, data)
        self.cli("confirm-duplicate", self.a, self.b)
        self.cli("confirm-duplicate", self.b, c)
        path = self.data / "project.json"
        data = json.loads(path.read_bytes())
        confirmations = data["history"][-2:]
        data["history"] = [entry for entry in data["history"] if entry["action"] != "duplicate"]
        data["history"].extend([*confirmations, rejection])
        project.write_json(path, data)
        for text in (self.cli("history", rc=2), self.draft()[1]):
            for entry in [rejection, *confirmations]:
                self.assertIn(entry["id"], text)
            self.assertIn(f"history[{len(data['history']) - 1}]", text)

    def test_sparse_superseded_import_needs_confirmed_correspondence(self):
        f = self.root / "export.json"
        f.write_text('[{"title":"Announcement"}]')
        source = project.ingest(self.data, [f], method="database")["import_id"]
        old = project.rec_key(report.load_project(self.data)["unique"][0])
        self.cli("screen", old, "title", "exclude")
        event = self.history()[-1]["id"]
        f.write_bytes(f.read_bytes() + b"\n")
        updated = project.ingest(self.data, [f], supersedes=source, who="Reader", reason="Verified export")["import_id"]
        for text in (project.status(self.data), self.draft()[1]):
            self.assertIn("exclude manual/" + source, text)
            self.assertIn(updated, text)
        self.cli("exclude", source)
        new = project.rec_key(report.load_project(self.data)["unique"][0])
        self.assertNotEqual(old, new)
        flow, notes = self.draft()
        self.assertIsNone(flow["screened"])
        self.assertIn(old, notes)
        self.assertIn(event, notes)
        self.cli("confirm-duplicate", "occurrence:invented", new, rc=2)
        self.cli("confirm-duplicate", old, new)
        self.assertEqual(self.history()[-1]["evidence"]["members"], sorted(["manual/" + k for k in (source, updated)]))
        self.assertEqual(self.draft()[0]["excluded"], 1)
        self.cli("revoke-duplicate", old, new)
        self.assertIn(event, self.draft()[1])

    def test_other_method_title_exclusions_show_stage_key_and_reason(self):
        self.add(method="expert")
        self.cli("screen", self.a, "title", "exclude")
        self.cli("screen", self.b, "fulltext", "include")
        flow, notes = self.draft()
        self.assertEqual((flow["other"], flow["other_assessed"], flow["other_excluded_reasons"]), (2, 1, {}))
        for text in ("Other methods", "title", self.a, "Verified the evidence"):
            self.assertIn(text, notes)

    def test_member_commands_resolve_qualified_names_and_refuse_ambiguous_or_unknown(self):
        source = self.add(reported_hits=9)
        run = self.data / "runs" / source
        run.mkdir(parents=True)
        (run / "counts.json").write_text('{"A":{"ads":4}}')
        self.cli("init", "--name", "Review")
        for args in (("exclude", source), ("include", "missing"), ("label", "missing", "wrong")):
            before = (self.data / "project.json").read_bytes()
            self.cli(*args, rc=2)
            self.assertEqual((self.data / "project.json").read_bytes(), before)
        self.cli("label", "runs/" + source, "legacy")
        self.cli("exclude", "manual/" + source)
        self.assertEqual(self.draft()[0]["identified"], 4)
        self.assertEqual([m["label"] for m in project.members(self.data)], ["legacy"])
        self.cli("include", "manual/" + source)
        self.cli("exclude", "runs/" + source)
        self.assertEqual(self.draft()[0]["identified"], 9)

    def test_bad_legacy_exclusion_cannot_withhold_screening(self):
        self.add()
        project.write_json(self.data / "screening.json", {"records_screened": 2})
        project.write_json(self.data / "project.json", {"exclude": ["misspelt"]})
        flow, notes = self.draft()
        self.assertEqual(flow["screened"], 2)
        self.assertIn("misspelt", notes)

    def test_alias_chain_covers_counts_queries_and_records_and_rejects_cycles(self):
        run = self.data / "runs" / "old"
        project.write_json(run / "counts.json", {"OLD": {"ads": 3}})
        project.write_json(run / "queries.json", {"OLD": {"ads": "needle"}})
        project.write_json(run / "records" / "OLD_ads.json", [{"title": "A"}])
        self.cli("alias", "OLD", "MID")
        self.cli("alias", "MID", "NEW")
        d = report.load_project(self.data)
        self.assertEqual(d["counts"], {"NEW": {"ads": 3}})
        self.assertEqual(d["queries"], {"NEW": {"ads": "needle"}})
        self.assertEqual([r["block"] for r in d["unique"]], ["NEW"])
        path = self.data / "project.json"
        old = path.read_bytes()
        self.cli("alias", "NEW", "OLD", rc=2)
        self.assertEqual(path.read_bytes(), old)
        p = json.loads(old)
        p["block_aliases"]["NEW"] = "OLD"
        project.write_json(path, p)
        self.assertIn("cycle", self.draft()[1].lower())

    def test_linked_export_inherits_metadata_without_new_observation(self):
        one = self.add(("A",), name="Search platform", block="Q", reported_hits=7, search_date="2024-01-02")
        two = self.add(("B",), same_search_as=one)
        src = json.loads((self.data / "manual" / two / "source.json").read_bytes())
        self.assertEqual((src["display_name"], src["block"], src.get("search_date")), ("Search platform", "Q", "2024-01-02"))
        self.assertIsNone(src.get("reported_hits"))
        self.assertEqual(self.draft()[0]["identified_by"], {"manual:Search-platform": 7})
        self.add(("A",), name="Search platform", reported_hits=7)
        flow, _ = self.draft()
        self.assertEqual((flow["identified"], flow["retrieved"], flow["all_unique"]), (14, 3, 2))

    def test_form_member_drift_names_added_and_removed_members(self):
        first = self.add(("A",))
        form = self.data / "screening.json"
        project.write_json(form, {"members": ["manual/" + first], "records_screened": 1})
        before = form.read_bytes()
        self.cli("exclude", first)
        second = self.add(("B",))
        flow, notes = self.draft()
        self.assertIsNone(flow["screened"])
        for part in ("screening.json", first, second):
            self.assertIn(part, notes)
        self.assertEqual(form.read_bytes(), before)

    def test_verification_under_default_symlink_and_append_only_annotations(self):
        self.data.mkdir()
        path = self.data / "screening.json"
        path.write_bytes(b'{}')
        try:
            (self.root / "lit").symlink_to(self.data, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.root)
        self.cli("verify-evidence", "screening.json", root=False)
        verification = self.history()[-1]
        self.assertEqual(verification["after"], hashlib.sha256(b'{}').hexdigest())
        self.cli("verify-evidence", "../elsewhere", rc=2, root=False)
        for note in ("Source exported", "Date verified"):
            self.cli("clarify", verification["id"], note)
        annotations = self.history()[-2:]
        self.assertEqual([e["supersedes"] for e in annotations], [None, None])
        self.assertEqual([e["after"] for e in annotations], ["Source exported", "Date verified"])

    def test_damaged_event_identifies_position_and_id(self):
        self.cli("init", "--name", "Sample")
        path = self.data / "project.json"
        p = json.loads(path.read_bytes())
        event = p["history"][0]
        del event["after"]
        project.write_json(path, p)
        for text in (self.cli("history", rc=2), self.draft()[1]):
            self.assertIn(event["id"], text)
            self.assertIn("history[0]", text)

    def test_files_and_inbox_refused_before_claim(self):
        self.add(("A",))
        inbox = self.data / "inbox"
        inbox.mkdir()
        item = inbox / "fresh.json"
        item.write_text('[{"title":"B"}]')
        prior = project.members(self.data)
        self.cli("ingest", str(self.root / "export.json"), "--inbox", rc=2)
        self.assertTrue(item.exists())
        self.assertEqual(project.members(self.data), prior)

    def test_empty_read_only_destination_is_never_created(self):
        for app, args in ((project, ["status"]), (project, ["history"]), (project, ["records"]),
                          (report, ["--project"]), (report, ["--latest"])):
            self.cli(*args, app=app, rc=2)
            self.assertFalse(self.data.exists())
        self.add(("A",), reported_hits=3)
        self.assertFalse((self.data / "project.json").exists())
        self.cli("--project", app=report)
        self.assertEqual(self.draft()[0]["identified"], 3)

    def test_pending_and_progress_use_normalized_doi_operands(self):
        self.add()
        self.cli("screen", "HTTPS://DOI.ORG/10.5555/A", "title", "exclude")
        listing = self.cli("records", "--pending")
        self.assertNotIn(self.a, listing)
        self.assertIn(self.b, listing)
        self.assertIn("pending", listing)
        self.assertIn("1/2", project.status(self.data))
        self.cli("screen", "10.5555/B", "title", "include")
        self.assertIn(self.b, self.cli("records", "--pending"))
        self.cli("screen", self.b, "fulltext", "include")
        self.assertNotIn(self.b, self.cli("records", "--pending"))

    def test_status_uses_generated_project_receipt_and_distinct_acquisition_counts(self):
        run = self.data / "runs" / "legacy"
        project.write_json(run / "counts.json", {"A": {"ads": 9}})
        project.write_json(run / "records" / "A_ads.json", [{"title": "A"}])
        project.write_json(run / "junk.json", [{"title": "B", "backend": "ads", "block": "A"}])
        self.cli("--project", app=report)
        receipt, = (self.data / "audit" / "reports").glob("*/receipt.json")
        self.cli("--replay", receipt.parent.name, app=report)
        text = project.status(self.data)
        self.assertNotIn("replay-", text)
        self.assertIn(receipt.parent.name, text)
        self.assertIn("reported=9 retrieved=2 retained=1", text)

    def test_approval_checks_default_and_explicit_provider_catalogs(self):
        self.cli("init", "--name", "Catalog", "--backends", "openalex")
        before = (self.data / "project.json").read_bytes()
        self.cli("approve-backends", "typo", rc=2)
        self.assertEqual((self.data / "project.json").read_bytes(), before)
        overlay = self.root / "overlay.json"
        overlay.write_text('{"local":{"driver":"arxiv"}, "openalex":{"disabled":true}}')
        self.cli("approve-backends", "local", "--backends-file", str(overlay))
        self.assertEqual(project.load_project(self.data)["approved_backends"], ["local"])
        self.cli("approve-backends", "openalex", "--backends-file", str(overlay), rc=2)

    def test_interrupted_ingest_reports_status_without_publishing_member(self):
        f = self.root / "export.json"
        f.write_text('[{"title":"A"}]')
        with patch.object(project, "_import_input", side_effect=KeyboardInterrupt):
            text = self.cli("ingest", str(f), rc=130)
        self.assertIn("interrupt", text.lower())
        self.assertEqual(project.members(self.data), [])

    def test_migrating_a_legacy_member_setting_keeps_its_correction_chain(self):
        source = self.add()
        path = self.data / "project.json"
        project.write_json(path, {"exclude": [source], "labels": {source: "draft"}})
        self.cli("include", "manual/" + source)
        self.cli("label", source, "reviewed")
        timeline = json.loads(self.cli("history", "--json"))
        for action in ("exclude", "label"):
            rows = [e for e in timeline if e["action"] == action]
            self.assertEqual(len(rows), 2)
            old, new = rows
            self.assertEqual((new["supersedes"], new["before"]), (old["id"], old["after"]))
            self.assertEqual(new["target"], "manual/" + source)

    def test_form_drift_is_not_reported_as_removed_members_for_a_display_filter(self):
        source = self.add()
        project.write_json(self.data / "screening.json", {"members": ["manual/" + source], "records_screened": 2})
        data = report.apply_filters(report.load_project(self.data), year_from=2000)
        self.assertFalse(any("Only in form:" in note for note in report.diagnostics(data)))

    def test_pending_wos_workspace_and_standalone_run_do_not_create_unrelated_log_roots(self):
        project.write_json(self.data / "manual_wos" / "counts.json", {"Q": 4})
        self.cli("status")
        (self.data / "manual_wos" / "counts.json").unlink()
        (self.data / "manual_wos" / "CHECKLIST.md").write_text("Q")
        self.cli("status")
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.root)
        run = self.root / "standalone"
        project.write_json(run / "counts.json", {"Q": {"ads": 4}})
        self.cli(str(run), app=report, root=False)
        self.assertFalse((self.root / "lit").exists())
        self.cli(str(self.root / "unknown-run"), app=report, rc=2, root=False)
        self.assertFalse((self.root / "lit").exists())

    def test_unknown_manual_directory_is_not_a_member(self):
        self.add()
        path = self.data / "manual" / "notes"
        path.mkdir()
        (path / "notes.txt").write_text("notes")
        self.cli("exclude", "notes", rc=2)

    def test_other_method_title_exclusion_identifies_method(self):
        self.add(method="expert")
        self.cli("screen", self.a, "title", "exclude")
        self.assertTrue(any("expert" in line and self.a in line and "title" in line
                            for line in self.draft()[1].splitlines()))

    def test_invalid_project_event_payload_names_index_and_id(self):
        self.add()
        self.cli("screen", self.a, "title", "exclude")
        path = self.data / "project.json"
        settings = json.loads(path.read_bytes())
        event = settings["history"][0]
        event["evidence"]["authority"] = "incorrect"
        project.write_json(path, settings)
        message = self.cli("records", rc=2)
        self.assertIn("history[0]", message)
        self.assertIn(event["id"], message)

    def test_aggregate_accepts_a_unique_bare_member_but_rejects_repeated_equivalent_refs(self):
        source = self.add()
        ref = "manual/" + source
        self.cli("aggregate", "records_screened", "1", "--members", source)
        event = self.history()[-1]
        self.assertEqual(event["evidence"]["members"], [ref])
        self.cli("aggregate", "records_screened", "2", "--members", source, ref, rc=2)
        self.assertEqual(self.history()[-1], event)

    def test_malformed_correction_relationship_is_a_draft_diagnostic(self):
        source = self.add()
        path = self.data / "manual" / source / "source.json"
        manifest = json.loads(path.read_bytes())
        manifest["supersedes"] = [source]
        project.write_json(path, manifest)
        notes = self.draft()[1]
        self.assertIn(source, notes)
        self.assertIn("supersedes", notes)
        self.assertEqual(json.loads(path.read_bytes()), manifest)

    def test_changed_files_are_needed_to_confirm_but_not_withdraw_a_historical_match(self):
        file = self.root / "export.json"
        file.write_text('[{"title":"Index"}]')
        old = project.ingest(self.data, [file], method="database")["import_id"]
        key = project.rec_key(report.load_project(self.data)["unique"][0])
        self.cli("screen", key, "title", "include")
        file.write_bytes(file.read_bytes() + b"\n")
        project.ingest(self.data, [file], supersedes=old, who="Reader", reason="Correction")
        self.cli("exclude", old)
        new = project.rec_key(report.load_project(self.data)["unique"][0])
        unrelated = self.add(("Different",))
        self.cli("confirm-duplicate", key, "10.5555/different", rc=2)
        self.cli("confirm-duplicate", key, new)
        original = self.data / "manual" / old / "originals" / "1" / file.name
        original.write_bytes(b'damaged')
        self.cli("revoke-duplicate", key, new)
        self.cli("confirm-duplicate", key, new, rc=2)
        self.assertIn(unrelated, [m["id"] for m in project.members(self.data)])

    def test_project_report_filter_does_not_create_a_correction_orphan(self):
        file = self.root / "export.json"
        file.write_text('[{"title":"Index","year":"2010"}]')
        old = project.ingest(self.data, [file], method="database")["import_id"]
        key = project.rec_key(report.load_project(self.data)["unique"][0])
        self.cli("screen", key, "title", "include")
        project.ingest(self.data, [file], supersedes=old, who="Reader", reason="Correction")
        self.cli("exclude", old)
        data = report.apply_filters(report.load_project(self.data), year_from=2020)
        self.assertFalse(any("no selected target" in note for note in report.diagnostics(data)))

    def test_new_screening_after_a_split_cannot_erase_a_stage_still_needing_review(self):
        self.add()
        self.cli("screen", self.a, "title", "include")
        self.cli("confirm-duplicate", self.a, self.b)
        self.cli("screen", self.b, "title", "exclude")
        # A legacy cross-key correction saved the full cluster but omitted its prior link.
        path = self.data / "project.json"
        settings = json.loads(path.read_bytes())
        revised = settings["history"][-1]
        revised["evidence"].pop("prior_decisions", None)
        revised["before"] = revised["supersedes"] = None
        project.write_json(path, settings)
        self.cli("revoke-duplicate", self.a, self.b)
        self.cli("screen", self.a, "fulltext", "include", rc=2)
        self.assertIn(revised["id"], self.draft()[1])

    def test_status_reports_verified_retry_links_and_keeps_failed_attempts_partial(self):
        if __package__:
            from .test_project_retries import FIRST, SECOND, ProjectRetryTests, article
        else:
            from test_project_retries import FIRST, SECOND, ProjectRetryTests, article
        fixture = ProjectRetryTests()
        fixture.out = self.data
        fixture.attempt(FIRST, {"Q": (9, [article(1)])}, partial=True)
        fixture.attempt(SECOND, {"Q": (9, [article(1), article(2)])}, parent=FIRST)
        text = project.status(self.data)
        original, retry = (next(line for line in text.splitlines() if line.startswith("runs/" + key))
                           for key in (FIRST, SECOND))
        for value in ("partial", "reported=9 retrieved=1 retained=1", "retried_by=" + SECOND):
            self.assertIn(value, original)
        for value in ("complete", "reported=9 retrieved=2 retained=2", "retry_of=" + FIRST):
            self.assertIn(value, retry)
        self.assertIn("page download interrupted", text)
        path = self.data / "runs" / SECOND / "queries.json"
        project.write_json(path, {"Q": {"openalex": "another query"}})
        text = project.status(self.data)
        self.assertIn("Invalid retry link", text)
        self.assertNotIn("retried_by=" + SECOND, text)

    def test_python_settings_writer_refuses_invalid_new_decisions(self):
        self.add()
        self.cli("init", "--name", "Project")
        path = self.data / "project.json"
        before = path.read_bytes()
        for key, value in (("labels", {"missing": "draft"}), ("exclude", ["missing"]),
                           ("block_aliases", {"A": "B", "B": "A"}), ("approved_backends", ["mistyped"])):
            settings = project.load_project(self.data)
            settings[key] = value
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    project.save_project(self.data, settings, who="Reader", reason="Verified evidence")
                self.assertEqual(path.read_bytes(), before)

    def test_failed_import_workspace_allows_status_but_no_empty_report(self):
        f = self.root / "bad.csv"
        f.write_text("title,Times Cited\nA,-1\n")
        self.cli("ingest", str(f), rc=2)
        message = self.cli("status")
        self.assertIn("No published archives", message)
        self.assertNotIn("database hits=0", message)
        self.cli("--project", app=report, rc=2)
        self.assertFalse((self.data / "audit" / "reports").exists())

    def test_status_separates_all_member_acquisition_observations_from_formal_unique_total(self):
        self.add(("A", "A"), reported_hits=7)
        self.add(("B",), reported_hits=4, exploratory=True)
        self.assertIn("Formal project: database hits=7 retrieved=2 unique=1", project.status(self.data))

    def test_legacy_scalar_correction_keeps_split_obligation_for_other_member(self):
        self.add()
        self.cli("screen", self.a, "title", "include")
        self.cli("confirm-duplicate", self.a, self.b)
        self.cli("screen", self.a, "title", "exclude")
        group = self.history()[-1]
        self.cli("revoke-duplicate", self.a, self.b)
        self.cli("screen", self.a, "title", "include")
        path = self.data / "project.json"
        settings = json.loads(path.read_bytes())
        for event in settings["history"]:
            if event["action"] == "screen-title":
                event["evidence"].pop("prior_decisions", None)
        settings["history"][-1].update(before="exclude", supersedes=group["id"])
        project.write_json(path, settings)
        self.cli("history")
        self.cli("screen", self.b, "fulltext", "include", rc=2)
        flow, notes = self.draft()
        self.assertIsNone(flow["screened"])
        self.assertTrue(any(group["id"] in note and self.b in note and "re-review" in note
                            for note in notes.splitlines()), notes)
        self.cli("screen", self.b, "title", "include")
        self.assertNotIn(group["id"], self.draft()[1])

    def test_api_member_updates_are_portable_before_later_id_collision(self):
        source = self.add(reported_hits=7)
        ref = "manual/" + source
        path = self.data / "project.json"
        project.write_json(path, {"labels": {source: "old"}})
        settings = project.load_project(self.data)
        settings["labels"][source] = "revised"
        settings["exclude"] = [source]
        project.save_project(self.data, settings, who="Reader", reason="Checked source")
        saved = json.loads(path.read_bytes())
        self.assertEqual((saved["labels"], saved["exclude"]), ({ref: "revised"}, [ref]))
        self.assertEqual((settings["labels"], settings["exclude"]), (saved["labels"], saved["exclude"]))
        old, new = [e for e in saved["history"] if e["action"] == "label"]
        self.assertEqual((old["target"], new["target"], new["supersedes"], new["before"]),
                         (source, ref, old["id"], "old"))
        self.assertEqual([e["target"] for e in saved["history"] if e["action"] == "exclude"], [ref])
        project.write_json(self.data / "runs" / source / "counts.json", {"A": {"ads": 3}})
        self.assertEqual(self.draft()[0]["identified"], 3)
        included, = project.members(self.data)
        self.assertEqual((included["kind"], included["label"]), ("run", ""))
        self.cli("include", ref)
        restored = {m["kind"]: m["label"] for m in project.members(self.data)}
        self.assertEqual(restored, {"manual": "revised", "run": ""})

    def test_unknown_legacy_database_pair_remains_unknown_beside_observed_counts(self):
        self.add(("Referral",), method="expert")
        self.assertEqual(self.draft()[0]["identified"], 0)
        run = self.data / "runs" / "legacy"
        counts = run / "counts.json"
        project.write_json(counts, {})
        project.write_json(run / "records" / "Q_ads.json", [{"title": "A"}])
        single = report.stats(report.load_run(run))
        self.assertEqual((single["db_identified"], single["n_identified"], single["n_unique"]), ({"ads": None}, None, 1))
        flow, _ = self.draft()
        self.assertEqual((flow["identified"], flow["retrieved"], flow["all_unique"]), (None, 2, 2))
        status = project.status(self.data)
        self.assertIn("reported=unknown retrieved=1 retained=1", status)
        self.assertIn("Formal project: database hits=unknown retrieved=2 unique=2", status)
        self.assertEqual(json.loads(counts.read_bytes()), {})
        project.write_json(counts, {"R": {"ads": 3}})
        self.assertIsNone(self.draft()[0]["identified"])
        project.write_json(counts, {"Q": {"ads": 0}})
        flow, notes = self.draft()
        self.assertEqual(flow["identified"], 0)
        self.assertIn("0 hits", notes)

    def test_secondary_legacy_batch_links_default_to_the_archived_search_root(self):
        root = self.add(("A",), name="Search platform", block="Q", search_date="2024-01-02", reported_hits=9)
        legacy = self.add(("B",), same_search_as=root, name="batch-two", block="MANUAL")
        file = self.data / "manual" / legacy / "source.json"
        manifest = json.loads(file.read_bytes())
        del manifest["search_date"]
        project.write_json(file, manifest)
        before = file.read_bytes()
        third = self.add(("C",), same_search_as=legacy)
        fourth = self.add(("D",), same_search_as=legacy, name="Override", block="D", search_date="2025-06-12")
        for ident, expected in ((third, ("Search platform", "Q", "2024-01-02")),
                                (fourth, ("Override", "D", "2025-06-12"))):
            src = json.loads((self.data / "manual" / ident / "source.json").read_bytes())
            self.assertEqual((src["display_name"], src["block"], src.get("search_date")), expected)
            self.assertEqual((src["search_id"], src["same_search_as"], src.get("reported_hits")), (root, legacy, None))
        self.assertEqual(file.read_bytes(), before)

    def test_extra_records_cannot_initialize_a_missing_latest_or_replay_workspace(self):
        extra = self.root / "extra.json"
        extra.write_text('[{"title":"Note"}]')
        for selector in (["--latest"], ["--replay", "d54c2eb1-1959-4fea-b8af-a69f0d91d06a"],
                         ["--project", "--latest"]):
            with self.subTest(selector=selector):
                self.data = self.root / selector[-1].strip("-") / str(len(selector))
                self.cli(*selector, "--records", str(extra), app=report, rc=2)
                self.assertFalse(self.data.exists())
        self.cli("--project", "--records", str(extra), app=report)

    def test_api_qualification_of_unchanged_legacy_value_keeps_the_prior_attribution(self):
        source = self.add()
        ref = "manual/" + source
        project.write_json(self.data / "project.json", {"exclude": [source]})
        settings = project.load_project(self.data)
        settings["exclude"] = [ref]
        project.save_project(self.data, settings, who="Reader", reason="Identify the inspected archive")
        events = [e for e in json.loads(self.cli("history", "--json")) if e["action"] == "exclude"]
        self.assertEqual(len(events), 2)
        prior, new = events
        self.assertEqual((new["target"], new["who"], new["supersedes"], new["before"], new["after"]),
                         (ref, "Reader", prior["id"], True, True))

    def test_search_root_with_only_a_legacy_name_precedes_secondary_display_name(self):
        root = self.add(("A",), name="Platform")
        file = self.data / "manual" / root / "source.json"
        src = json.loads(file.read_bytes())
        del src["display_name"]
        project.write_json(file, src)
        second = self.add(("B",), same_search_as=root, name="batch-two")
        third = self.add(("C",), same_search_as=second)
        saved = json.loads((self.data / "manual" / third / "source.json").read_bytes())
        self.assertEqual(saved["display_name"], "Platform")

    def test_link_to_a_correction_inherits_its_metadata_and_preserves_search_counts(self):
        original = self.add(("A",), name="Mistyped", block="OLD", search_date="2020-01-01", reported_hits=30)
        correction = self.add(("A",), supersedes=original, name="Verified source", block="Q",
                              search_date="2024-02-03", reported_hits=18)
        self.cli("exclude", original)
        parents = [self.data / "manual" / ident / "source.json" for ident in (original, correction)]
        before = [p.read_bytes() for p in parents]
        added = self.add(("B",), same_search_as=correction)
        src = json.loads((self.data / "manual" / added / "source.json").read_bytes())
        self.assertEqual((src["display_name"], src["block"], src.get("search_date")),
                         ("Verified source", "Q", "2024-02-03"))
        self.assertEqual((src["search_id"], src["same_search_as"], src.get("reported_hits")),
                         (original, correction, None))
        flow, _ = self.draft()
        self.assertEqual((flow["identified_by"], flow["retrieved"], flow["all_unique"]),
                         ({"manual:Verified-source": 18}, 2, 2))
        self.assertEqual([p.read_bytes() for p in parents], before)

    def test_only_the_linked_branch_supplies_established_metadata_for_later_batches(self):
        root = self.add(("A",), name="Original", block="OLD", search_date="2020-01-01", reported_hits=30)
        corrected = self.add(("A",), supersedes=root, name="Verified", block="Q", search_date="2024-02-03",
                             reported_hits=18)
        self.add(("A",), supersedes=root, name="Independent correction", block="R", search_date="2025-01-01")
        # The immediate batch has a local export label and date. Neither it nor
        # a sibling correction defines the search cited by its saved link.
        middle = self.add(("B",), same_search_as=corrected, name="batch-two", block="MANUAL",
                          search_date="2025-02-01")
        file = self.data / "manual" / middle / "source.json"
        before = file.read_bytes()
        third = self.add(("C",), same_search_as=middle)
        fourth = self.add(("D",), same_search_as=third)
        custom = self.add(("E",), same_search_as=middle, name="Requested", block="X", search_date="2026-04-01")
        for ident, parent, expected in (
                (third, middle, ("Verified", "Q", "2024-02-03")),
                (fourth, third, ("Verified", "Q", "2024-02-03")),
                (custom, middle, ("Requested", "X", "2026-04-01"))):
            src = json.loads((self.data / "manual" / ident / "source.json").read_bytes())
            self.assertEqual((src["display_name"], src["block"], src.get("search_date")), expected)
            self.assertEqual((src["search_id"], src["same_search_as"], src.get("reported_hits")), (root, parent, None))
        self.assertEqual(file.read_bytes(), before)

    def test_corrected_empty_search_date_is_not_restored_by_a_secondary_export(self):
        root = self.add(("A",), name="Database", block="Q", search_date="2020-01-01", reported_hits=9)
        corrected = self.add(("A",), supersedes=root, search_date="")
        middle = self.add(("B",), same_search_as=corrected, search_date="2025-02-01")
        last = self.add(("C",), same_search_as=middle)
        src = json.loads((self.data / "manual" / last / "source.json").read_bytes())
        self.assertFalse(src.get("search_date"))
        self.assertIsNone(src.get("reported_hits"))

    def test_a_cyclic_batch_chain_is_refused_before_publishing_an_import(self):
        root = self.add(("A",))
        middle = self.add(("B",), same_search_as=root)
        last = self.add(("C",), same_search_as=middle)
        path = self.data / "manual" / middle / "source.json"
        src = json.loads(path.read_bytes())
        src["same_search_as"] = last
        project.write_json(path, src)
        before = list(sorted((self.data / "manual").iterdir()))
        self.cli("ingest", str(self.root / "export.json"), "--same-search-as", last, rc=2)
        self.cli("ingest", "--inbox", "--same-search-as", last, rc=2)
        self.assertFalse((self.data / "inbox").exists())
        self.assertEqual(list(sorted((self.data / "manual").iterdir())), before)

    def test_linked_batch_keeps_an_observed_date_when_ordinary_root_has_none(self):
        root = self.add(("A",), name="Platform", reported_hits=7)
        second = self.add(("B",), same_search_as=root, search_date="2024-03-04")
        last = self.add(("C",), same_search_as=second)
        src = json.loads((self.data / "manual" / last / "source.json").read_bytes())
        self.assertEqual(src.get("search_date"), "2024-03-04")
        self.assertIsNone(src.get("reported_hits"))

    def cli_export(self, title, *options):
        path = self.root / "batch.json"
        path.write_text(json.dumps([{"title": title}]))
        folder = self.data / "manual"
        before = set(folder.glob("*/source.json"))
        self.cli("ingest", str(path), *options)
        new, = set(folder.glob("*/source.json")) - before
        return json.loads(new.read_bytes())

    def test_blank_ordinary_batch_date_yields_to_explicitly_linked_dated_correction(self):
        root = self.cli_export("Root", "--method", "database", "--reported-hits", "11")["import_id"]
        batch = self.cli_export("Batch", "--same-search-as", root, "--reported-hits", "11")
        self.assertEqual(batch["search_date"], "")
        dated = self.cli_export("Correction", "--supersedes", root, "--search-date", "2024-02-03")["import_id"]
        prior = {p: p.read_bytes() for p in (self.data / "manual").glob("*/source.json")}
        for extra, expected in (([], "2024-02-03"), (["--search-date", "2025-05-01"], "2025-05-01"),
                                (["--search-date", ""], "")):
            revision = self.cli_export("Revision", "--same-search-as", dated, "--supersedes", batch["import_id"], *extra)
            self.assertEqual((revision["search_date"], revision["reported_hits"]), (expected, 11))
            self.assertEqual((revision["search_id"], revision["same_search_as"], revision["supersedes"]),
                             (root, dated, batch["import_id"]))
        self.assertEqual({p: p.read_bytes() for p in prior}, prior)

    def test_dual_links_preserve_withdrawal_on_the_selected_search_lineage(self):
        root = self.cli_export("Root", "--method", "database", "--reported-hits", "11",
                               "--search-date", "2020-01-01")["import_id"]
        batch = self.cli_export("Batch", "--same-search-as", root, "--reported-hits", "5")
        withdrawn = self.cli_export("Withdrawal", "--supersedes", root, "--search-date", "")
        local = self.cli_export("Later batch", "--same-search-as", withdrawn["import_id"], "--search-date", "2026-01-01")
        for extra, expected in (([], ""), (["--search-date", "2025-05-01"], "2025-05-01")):
            revision = self.cli_export("Revision", "--same-search-as", local["import_id"],
                                       "--supersedes", batch["import_id"], *extra)
            self.assertEqual((revision["search_date"], revision["reported_hits"]), (expected, 5))
            self.assertEqual((revision["search_id"], revision["same_search_as"], revision["supersedes"]),
                             (root, local["import_id"], batch["import_id"]))

        prior_withdrawal = self.cli_export("Revise withdrawal", "--supersedes", withdrawn["import_id"],
                                           "--same-search-as", root)
        self.assertEqual((prior_withdrawal["search_date"], prior_withdrawal["reported_hits"]), ("", 11))

    def test_dual_links_select_corrected_date_over_prior_batch_date(self):
        root = self.cli_export("Root", "--method", "database", "--reported-hits", "11",
                               "--search-date", "2020-01-01")["import_id"]
        batch = self.cli_export("Batch", "--same-search-as", root, "--reported-hits", "7",
                                "--search-date", "2021-01-01")["import_id"]
        correction = self.cli_export("Correction", "--supersedes", root, "--search-date", "2024-02-03")["import_id"]
        for selected, expected in ((correction, "2024-02-03"), (root, "2021-01-01")):
            revision = self.cli_export("Revision", "--same-search-as", selected, "--supersedes", batch)
            self.assertEqual((revision["search_date"], revision["reported_hits"]), (expected, 7))
            self.assertEqual((revision["search_id"], revision["same_search_as"], revision["supersedes"]),
                             (root, selected, batch))
        plain = self.cli_export("Plain revision", "--supersedes", batch)
        self.assertEqual((plain["search_date"], plain["reported_hits"]), ("2021-01-01", 7))
