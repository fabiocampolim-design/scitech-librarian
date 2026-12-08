# SPDX-License-Identifier: Apache-2.0
"""Exercise the public review commands and the figures seen by a report reader."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project
import report


class ReviewDecisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def add(self, records, name="database", **options):
        path = self.root / (name + ".json")
        path.write_text(json.dumps(records), encoding="utf-8")
        if "method" not in options:
            options["method"] = "database"
        return project.ingest(self.root, [path], name, **options)["import_id"]

    def cli(self, *args, who="Reviewer", reason="Read the paper", success=True):
        argv = ["project.py", *args, "--outdir", str(self.root)]
        if who:
            argv.extend(["--who", who, "--reason", reason])
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output), redirect_stderr(output):
            try:
                code = project.main()
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code == 0, success, output.getvalue())
        return output.getvalue()

    def figures(self, **filters):
        data = report.load_project(self.root)
        if filters:
            report.apply_filters(data, **filters)
        return report.prisma_numbers(data, report.stats(data))

    def pair(self):
        return self.add([{"title": "Initial report", "doi": "10.5555/a", "year": "2020"},
                         {"title": "Follow-up", "doi": "10.5555/b", "year": "2025"}])

    def test_delegate_needs_a_current_grant_and_revocation_preserves_completed_work(self):
        self.add([{"title": "Initial report", "doi": "10.5555/a"}])
        denied = self.cli("screen", "10.5555/a", "title", "include", "--agent", who="Assistant",
                          success=False)
        self.assertIn("authoriz", denied.lower())
        self.assertIsNone(self.figures()["screened"])
        self.cli("authorize", "Assistant", reason="Screen this project on my behalf")
        self.cli("screen", "10.5555/a", "title", "include", "--agent", who="Assistant")
        self.cli("revoke", "Assistant", reason="Hand the remaining stages to a human")
        self.cli("screen", "10.5555/a", "fulltext", "include", "--agent", who="Assistant", success=False)
        self.cli("screen", "10.5555/a", "fulltext", "include", who="Assistant", success=False)
        self.cli("authorize", "Assistant", who="Assistant", success=False)
        self.assertEqual(self.figures()["screened"], 1)
        self.assertIsNone(self.figures()["reports_included"])
        self.cli("screen", "10.5555/a", "fulltext", "include", who="Second reviewer")
        self.assertEqual(self.figures()["reports_included"], 1)
        ledger = json.dumps(project.load_project(self.root)["history"])
        for text in ("Reviewer", "Assistant", "Second reviewer", "on my behalf", "remaining stages"):
            self.assertIn(text, ledger)

    def test_agent_cannot_grant_review_authority_and_unknown_record_cannot_be_finalized(self):
        self.pair()
        self.cli("authorize", "Self", who="Self", success=False)
        self.cli("authorize", "Assistant")
        self.cli("authorize", "Another agent", "--agent", who="Assistant", success=False)
        self.cli("screen", "no-such-reference", "title", "include", success=False)
        self.cli("screen", "10.5555/a", "fulltext", "include", success=False)
        self.assertIsNone(self.figures()["screened"])

    def test_new_reviewer_sees_attribution_of_the_decision_they_corrected(self):
        self.add([{"title": "Initial report", "doi": "10.5555/a"}])
        self.cli("screen", "10.5555/a", "title", "exclude", who="First reviewer", reason="Outside date range")
        message = self.cli("screen", "10.5555/a", "title", "include", who="Second reviewer",
                           reason="Verified publication date")
        self.assertIn("First reviewer", message)
        self.assertEqual(self.figures()["excluded"], 0)
        history = project.load_project(self.root)["history"]
        earlier, = [event for event in history if event.get("reason") == "Outside date range"]
        correction, = [event for event in history if event.get("reason") == "Verified publication date"]
        self.assertEqual(correction["supersedes"], earlier["id"])

    def test_partial_stage_only_supplies_known_totals_for_a_completed_population(self):
        self.pair()
        self.cli("screen", "10.5555/a", "title", "exclude", reason="Wrong population")
        self.assertIsNone(self.figures()["excluded"])
        older = self.figures(year_to=2020)
        self.assertEqual((older["screened"], older["excluded"]), (None, None))
        self.assertIsNone(self.figures(year_from=2025)["screened"])
        self.cli("screen", "10.5555/b", "title", "include")
        self.cli("screen", "10.5555/b", "fulltext", "exclude", reason="Wrong intervention")
        final = self.figures()
        self.assertEqual((final["screened"], final["excluded"], final["assessed"]), (2, 1, 1))
        self.assertEqual(final["excluded_reasons"], {"Wrong intervention": 1})
        self.assertEqual(final["reports_included"], 0)

    def test_full_text_not_retrieved_and_other_method_have_distinct_flows(self):
        self.add([{"title": "Inaccessible", "doi": "10.5555/a"}])
        self.add([{"title": "From colleague", "doi": "10.5555/b"}], "colleague", method="expert")
        self.cli("screen", "10.5555/a", "title", "include")
        self.cli("screen", "10.5555/a", "fulltext", "not-retrieved")
        self.cli("screen", "10.5555/b", "fulltext", "include")
        final = self.figures()
        self.assertEqual((final["screened"], final["sought"], final["not_retrieved"], final["assessed"]),
                         (1, 1, 1, 0))
        self.assertEqual((final["other_sought"], final["other_not_retrieved"], final["other_assessed"]),
                         (1, 0, 1))
        self.assertEqual(final["reports_included"], 1)

    def test_passing_title_screening_does_not_establish_full_text_was_sought(self):
        self.add([{"title": "Initial report", "doi": "10.5555/a"}])
        self.cli("screen", "10.5555/a", "title", "include")
        self.assertIsNone(self.figures()["sought"])
        self.cli("screen", "10.5555/a", "fulltext", "sought")
        pending = self.figures()
        self.assertEqual(pending["sought"], 1)
        self.assertIsNone(pending["assessed"])
        self.assertIsNone(pending["reports_included"])
        self.cli("screen", "10.5555/a", "fulltext", "include")
        self.assertEqual(self.figures()["assessed"], 1)

    def test_publications_in_one_confirmed_study_remain_separately_citable(self):
        self.pair()
        for key in ("10.5555/a", "10.5555/b"):
            self.cli("screen", key, "title", "include")
            self.cli("screen", key, "fulltext", "include")
        self.assertIsNone(self.figures()["studies_included"])
        self.cli("link-study", "trial-A", "10.5555/a", "10.5555/b", reason="Verified trial registration")
        final = self.figures()
        self.assertEqual((final["reports_included"], final["studies_included"], final["duplicates_removed"]),
                         (2, 1, 0))
        self.cli("unlink-study", "10.5555/b", reason="Registration requires rechecking")
        self.assertIsNone(self.figures()["studies_included"])
        self.assertEqual(self.figures()["reports_included"], 2)

    def test_ambiguous_duplicate_requires_confirmation_and_preserves_both_originals(self):
        ident = self.add([{"title": "Shared title"}, {"title": "Shared title"}])
        file = self.root / "manual" / ident / "records.json"
        original = file.read_bytes()
        unique = report.load_project(self.root)["unique"]
        left, right = [project.rec_key(row) for row in unique]
        listing = self.cli("records", who=None)
        for key in (left, right):
            self.assertIn(key, listing)
        self.assertEqual(self.figures()["duplicates_removed"], 0)
        self.cli("confirm-duplicate", left, right, reason="Compared both title pages")
        final = self.figures()
        self.assertEqual((final["retrieved"], final["all_unique"], final["db_duplicates_removed"]), (2, 1, 1))
        self.assertEqual(len(report.load_project(self.root)["unique"]), 1)
        self.cli("revoke-duplicate", right, left, reason="Different editions")
        self.assertEqual(self.figures()["all_unique"], 2)
        self.assertEqual(file.read_bytes(), original)

    def test_transitive_duplicate_confirmation_respects_a_reviewers_rejected_pair(self):
        self.add([{"title": "Shared title"}] * 3)
        a, b, c = [project.rec_key(row) for row in report.load_project(self.root)["unique"]]
        self.cli("reject-duplicate", a, c, reason="Different populations")
        self.cli("confirm-duplicate", a, b)
        self.cli("confirm-duplicate", b, c, success=False)
        self.assertEqual(self.figures()["all_unique"], 2)
        self.cli("confirm-duplicate", c, a, reason="Checked source and corrected the prior rejection")
        self.assertEqual(self.figures()["all_unique"], 1)
        self.cli("reject-duplicate", b, c, success=False)

    def test_reconciliation_expires_even_if_new_supporting_decision_has_same_outcome(self):
        self.pair()
        self.cli("aggregate", "records_excluded", "0", reason="Original screening tally")
        self.cli("screen", "10.5555/a", "title", "exclude", reason="Ineligible population")
        self.cli("screen", "10.5555/b", "title", "include")
        draft = report.load_project(self.root)
        self.assertIsNone(report.prisma_numbers(draft, report.stats(draft))["excluded"])
        diagnostic = " ".join(report.diagnostics(draft))
        for value in ("records_excluded", "0", "1"):
            self.assertIn(value, diagnostic)
        self.cli("reconcile", "records_excluded", "--use", "records", reason="Checked original log")
        self.assertEqual(self.figures()["excluded"], 1)
        self.cli("screen", "10.5555/a", "title", "exclude", reason="Corrected explanation")
        self.assertIsNone(self.figures()["excluded"])
        self.cli("reconcile", "records_excluded", "--use", "aggregate", reason="Use the adjudicated tally")
        self.assertEqual(self.figures()["excluded"], 0)

    def test_existing_form_can_be_reconciled_and_is_preserved_byte_for_byte(self):
        ident = self.pair()
        path = self.root / "screening.json"
        original = json.dumps({"members": ["manual/" + ident], "records_excluded": 0}).encode()
        path.write_bytes(original)
        self.cli("screen", "10.5555/a", "title", "exclude")
        self.cli("screen", "10.5555/b", "title", "include")
        self.assertIsNone(self.figures()["excluded"])
        self.cli("reconcile", "records_excluded", "--use", "form", reason="Signed screening worksheet")
        self.assertEqual(self.figures()["excluded"], 0)
        self.assertEqual(path.read_bytes(), original)

    def test_new_duplicate_confirmation_invalidates_the_prior_reconciliation(self):
        self.add([{"title": "Shared title"}, {"title": "Shared title"}])
        keys = [project.rec_key(row) for row in report.load_project(self.root)["unique"]]
        self.cli("confirm-duplicate", *keys)
        self.cli("screen", keys[0], "title", "exclude")
        self.cli("aggregate", "records_excluded", "0")
        self.cli("reconcile", "records_excluded", "--use", "records")
        self.assertEqual(self.figures()["excluded"], 1)
        self.cli("revoke-duplicate", *keys)
        self.cli("confirm-duplicate", *keys, reason="Independent corroboration")
        self.assertIsNone(self.figures()["excluded"])

    def test_aggregate_population_excludes_pilots_and_does_not_expand_to_new_members(self):
        ident = self.pair()
        self.add([{"title": "Pilot"}], "pilot", exploratory=True)
        self.cli("aggregate", "records_screened", "2", "--members", "manual/" + ident)
        self.assertEqual(self.figures()["screened"], 2)
        self.assertEqual(self.figures(year_to=2020)["screened"], 2)
        self.add([{"title": "New batch"}], "more")
        self.assertIsNone(self.figures()["screened"])

    def test_damaged_other_route_leaves_completed_database_screening_available(self):
        self.add([{"title": "Database paper", "doi": "10.5555/a"}])
        other = self.add([{"title": "Expert suggestion", "doi": "10.5555/b"}], "expert", method="expert")
        self.cli("screen", "10.5555/a", "title", "exclude")
        (self.root / "manual" / other / "records.json").write_text("{", encoding="utf-8")
        numbers = self.figures()
        self.assertEqual((numbers["screened"], numbers["excluded"]), (1, 1))
        self.assertIsNone(numbers["reports_included"])

    def test_invalid_review_evidence_is_identified_without_discarding_retrieved_rows(self):
        self.pair()
        self.cli("authorize", "Assistant")
        self.cli("screen", "10.5555/a", "title", "include", "--agent", who="Assistant")
        path = self.root / "project.json"
        manifest = json.loads(path.read_bytes())
        event = manifest["history"][-1]
        event["evidence"]["authority"] = "missing authorization event"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        saved = path.read_bytes()
        self.cli("screen", "10.5555/b", "title", "exclude", success=False)
        draft = report.load_project(self.root)
        problem = " ".join(report.diagnostics(draft))
        self.assertIn(event["id"], problem)
        self.assertEqual(report.stats(draft)["n_retrieved"], 2)
        self.assertIsNone(report.prisma_numbers(draft, report.stats(draft))["screened"])
        self.assertEqual(path.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
