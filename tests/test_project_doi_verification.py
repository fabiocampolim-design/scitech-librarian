# SPDX-License-Identifier: Apache-2.0
"""Dated, read-only DOI and publication-status observations; no live requests."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from xml.etree import ElementTree
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import doi_verification
import librarian
import project
import report


def work(doi="10.5555/one", **kw):
    return dict({"DOI": doi, "title": ["Exact paper"], "issued": {"date-parts": [[2025]]},
                 "author": [{"family": "Researcher", "given": "A"}], "type": "journal-article"}, **kw)


class DoiVerificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"
        self.file = self.root / "papers.json"
        self.file.write_text(json.dumps([{"title": "Exact paper", "doi": "10.5555/one", "year": "2025",
                                         "authors": ["Researcher, A"]}]))
        self.source = project.ingest(self.out, [self.file], method="database", reported_hits=12)
        for name in ("create_connection", "getaddrinfo"):
            guard = patch.object(socket, name, side_effect=AssertionError("external network forbidden"))
            guard.start()
            self.addCleanup(guard.stop)
        env = patch.dict(os.environ, OPENALEX_API_KEY="fake-private-key", CONTACT_EMAIL="",
                         OPENALEX_CONTACT_EMAIL="", CROSSREF_CONTACT_EMAIL="")
        env.start()
        self.addCleanup(env.stop)
        pause = patch("doi_verification.time.sleep")
        pause.start()
        self.addCleanup(pause.stop)

    def verify(self, response, **kw):
        calls = []
        def get(url, **options):
            calls.append(url)
            return json.dumps(response(url, parse_qs(urlsplit(url).query))).encode()
        with patch.object(librarian, "_get", side_effect=get):
            result = doi_verification.verify(self.out, ["crossref", "openalex"],
                                             who="Reviewer", reason="Check publication metadata", **kw)
        return result, calls

    def complete(self, url, q):
        if "openalex.org" in url:
            return {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.5555/one",
                    "display_name": "Exact paper", "publication_year": 2025, "is_retracted": False}
        if "filter" in q:
            return {"message": {"total-results": 0, "items": [], "next-cursor": "empty"}}
        return {"message": work()}

    def test_verification_summary_masks_configured_secret_with_markdown_punctuation(self):
        token = "synthetic*observation"
        row = {"title": "Study " + token, "authors": ["Author"], "year": "2025"}
        self.file.write_text(json.dumps([row]))
        member = project.ingest(self.out, [self.file])["import_id"]
        with patch.dict(os.environ, OPENALEX_API_KEY=token):
            result, calls = self.verify(self.complete, member_ids=[member])
        self.assertEqual(calls, [])
        folder = self.out / "verification" / result["id"]
        summary = (folder / "report.md").read_text(encoding="utf-8")
        self.assertNotIn("synthetic", summary)
        self.assertIn("redacted", summary)

    @unittest.skipUnless(shutil.which("pandoc"), "optional GFM consumer")
    def test_missing_doi_summary_cells_preserve_literal_record_key(self):
        row = {"title": "Methods A | B `test` <i>tag</i>", "authors": ["Author"], "year": "2025"}
        self.file.write_text(json.dumps([row]))
        member = project.ingest(self.out, [self.file])["import_id"]
        result, calls = self.verify(self.complete, member_ids=[member])
        self.assertEqual(calls, [])
        folder = self.out / "verification" / result["id"]
        saved, = json.loads((folder / "artifact.json").read_bytes())["records"]
        self.assertEqual(saved["key"], project.rec_key(row))
        rendered = subprocess.run(["pandoc", "-f", "gfm", "-t", "html", "--wrap=none", str(folder / "report.md")],
                                  text=True, check=True, capture_output=True)
        body = ElementTree.fromstring("<root>" + rendered.stdout + "</root>").find(".//tbody")
        cells = body.findall("./tr/td")
        self.assertEqual(["".join(c.itertext()) for c in cells], [saved["key"], "", "missing_doi", "unknown"])
        self.assertFalse(any(list(c) for c in cells))

    def test_complete_observations_keep_sources_and_authoritative_data_unchanged(self):
        before = {p: p.read_bytes() for p in (self.out / "manual").rglob("*") if p.is_file()}
        d = report.load_project(self.out)
        flow = report.prisma_numbers(d, report.stats(d))
        result, calls = self.verify(self.complete)
        self.assertEqual(result["status"], "complete")
        row, = result["records"]
        self.assertEqual(row["publication_status"], "no_notice_observed")
        self.assertIs(row["observations"]["openalex"]["is_retracted"], False)
        self.assertEqual(len(calls), 3)
        self.assertEqual(before, {p: p.read_bytes() for p in (self.out / "manual").rglob("*") if p.is_file()})
        d = report.load_project(self.out)
        self.assertEqual(report.prisma_numbers(d, report.stats(d)), flow)
        folder = self.out / "verification" / result["id"]
        self.assertEqual(len(list((folder / "pages").glob("*.json"))), 3)
        self.assertTrue((folder / "report.md").is_file())

    def test_incoming_notices_and_provider_flags_are_independent_observations(self):
        def response(url, q):
            if "filter" in q:
                notice = work("10.5555/notice", **{"update-to": [{"DOI": "10.5555/one", "type": "retraction"}]})
                return {"message": {"total-results": 1, "items": [notice], "next-cursor": "last"}}
            return self.complete(url, q)
        result, _ = self.verify(response)
        row, = result["records"]
        self.assertEqual(row["publication_status"], "retraction_reported")
        self.assertIs(row["observations"]["openalex"]["is_retracted"], False)
        self.assertEqual(row["observations"]["crossref"]["notices"][0]["types"], ["retraction"])

    def test_notice_paging_failure_retains_usable_notices_and_unknown_coverage(self):
        def response(url, q):
            if "filter" in q:
                if q["cursor"] != ["*"]:
                    raise librarian.BackendError("failed fake-private-key", kind="network")
                notice = work("10.5555/correction", **{"update-to": [{"DOI": "10.5555/one", "type": "correction"}]})
                return {"message": {"total-results": 2, "items": [notice], "next-cursor": "next"}}
            return self.complete(url, q)
        result, _ = self.verify(response)
        row, = result["records"]
        obs = row["observations"]["crossref"]
        self.assertEqual((obs["notices_status"], len(obs["notices"]), obs["notices_reported"]), ("partial", 1, 2))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(row["publication_status"], "status_updates_reported")
        self.assertNotIn("fake-private-key", json.dumps(result))

    def test_failure_unknown_and_false_do_not_become_clean_status(self):
        def response(url, q):
            if "filter" in q:
                raise OSError("notices unavailable")
            if "openalex.org" in url:
                value = self.complete(url, q)
                value.pop("is_retracted")
                return value
            return self.complete(url, q)
        result, _ = self.verify(response)
        row, = result["records"]
        self.assertEqual(row["publication_status"], "unknown")
        self.assertIsNone(row["observations"]["openalex"]["is_retracted"])
        self.assertEqual(result["status"], "partial")

    def test_title_candidates_require_review_and_never_assign_a_doi(self):
        file = self.root / "no-doi.json"
        file.write_text(json.dumps([{"title": "Exact paper", "year": "2025", "authors": ["A"]}]))
        src = project.ingest(self.out, [file])
        with patch.object(librarian, "_get", return_value=json.dumps({"message": {"items": [work()], "total-results": 1}}).encode()):
            result = doi_verification.verify(self.out, ["crossref"], member_ids=[src["import_id"]], find_candidates=True)
        row, = result["records"]
        self.assertEqual(row["status"], "requires_review")
        self.assertEqual(row["candidates"][0]["doi"], "10.5555/one")
        self.assertEqual(row["doi"], "")
        member, = [m for m in project.members(self.out) if m["id"] == src["import_id"]]
        self.assertEqual(project.member_records(member)[0]["doi"], "")

    def test_invalid_identity_malformed_rows_and_unknown_totals_are_visible(self):
        def response(url, q):
            if "openalex.org" in url:
                return dict(self.complete(url, q), doi="https://doi.org/10.5555/other")
            if "filter" in q:
                return {"message": {"items": [{}], "next-cursor": None}}
            return {"message": work("10.5555/other")}
        result, _ = self.verify(response)
        row, = result["records"]
        self.assertEqual(row["publication_status"], "unknown")
        self.assertEqual(result["status"], "partial")
        self.assertTrue(row["observations"]["crossref"]["errors"])

    def test_repeated_notice_pages_stop_and_caps_do_not_imply_absence(self):
        def response(url, q):
            if "filter" in q:
                notice = work("10.5555/notice", **{"update-to": [{"DOI": "10.5555/one", "type": "correction"}]})
                return {"message": {"total-results": 200, "items": [notice], "next-cursor": "next"}}
            return self.complete(url, q)
        result, calls = self.verify(response)
        obs = result["records"][0]["observations"]["crossref"]
        self.assertEqual(obs["notices_status"], "partial")
        self.assertEqual(len(obs["notices"]), 1)
        self.assertLess(len(calls), 6)

    def test_explicit_scope_input_validation_and_missing_doi_never_expand_sources(self):
        for backends, kw in (([], {}), (["ads"], {}), (["openalex"], {"find_candidates": True}),
                             (["crossref"], {"limit": 0}), (["crossref"], {"member_ids": ["absent"]})):
            with self.subTest(backends=backends, kw=kw), patch.object(librarian, "_get") as get:
                with self.assertRaises(ValueError):
                    doi_verification.verify(self.out, backends, **kw)
                get.assert_not_called()

    def test_history_copied_artifacts_and_interruptions_retain_observations(self):
        def response(url, q):
            if "filter" in q:
                raise KeyboardInterrupt()
            return self.complete(url, q)
        with self.assertRaises(KeyboardInterrupt):
            self.verify(response)
        folder, = (self.out / "verification").glob("verify-*")
        saved = json.loads((folder / "artifact.json").read_text())
        self.assertEqual(saved["status"], "running")
        self.assertEqual(saved["records"][0]["observations"]["crossref"]["metadata_status"], "resolved")
        moved = shutil.copytree(self.out, self.root / "moved")
        events = project.history_entries(moved, project.load_project(moved), {})
        self.assertTrue(any(e["action"].startswith("doi_verification") and e["who"] == "Reviewer" for e in events))

    def test_metadata_failure_keeps_completed_notice_lookup_independent(self):
        def response(url, q):
            if "crossref.org/works/" in url:
                raise librarian.BackendError("not indexed here", code=404)
            return self.complete(url, q)
        result, _ = self.verify(response)
        observation = result["records"][0]["observations"]["crossref"]
        self.assertEqual(observation["metadata_status"], "unknown")
        self.assertEqual(observation["notices_status"], "complete")
        self.assertEqual(result["records"][0]["publication_status"], "unknown")

    def test_oversized_notice_page_and_negative_total_keep_usable_evidence_partial(self):
        def response(url, q):
            if "filter" in q:
                notices = [work("10.5555/notice" + str(i), **{"update-to": [{"DOI": "10.5555/one", "type": "correction"}]})
                           for i in range(3)]
                return {"message": {"total-results": -1, "items": notices, "next-cursor": None}}
            return self.complete(url, q)
        with patch.object(doi_verification, "PAGE_SIZE", 2):
            result, _ = self.verify(response, notice_limit=5)
        observation = result["records"][0]["observations"]["crossref"]
        self.assertEqual(len(observation["notices"]), 3)
        self.assertIsNone(observation["notices_reported"])
        self.assertEqual(result["status"], "partial")

    def test_verification_output_symlink_is_rejected_before_network(self):
        outside = self.root / "outside"
        outside.mkdir()
        try:
            (self.out / "verification").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with patch.object(librarian, "_get") as get:
            with self.assertRaisesRegex(ValueError, "symlink"):
                doi_verification.verify(self.out, ["crossref"])
            get.assert_not_called()
        self.assertEqual(list(outside.iterdir()), [])

    def test_combined_publication_status_stays_unknown_when_one_requested_check_fails(self):
        for failure in (OSError("OpenAlex unavailable"), {"doi": "https://doi.org/10.5555/one"}):
            def response(url, q):
                if "openalex.org" in url:
                    if isinstance(failure, Exception):
                        raise failure
                    return failure
                return self.complete(url, q)
            result, _ = self.verify(response)
            row, = result["records"]
            self.assertEqual(row["publication_status"], "unknown")
            self.assertEqual(row["observations"]["crossref"]["notices_status"], "complete")

    def test_same_crossref_author_components_are_not_a_false_discrepancy(self):
        raw = work(author=[{"given": "Ana", "family": "Costa"}, {"given": "Li", "family": "Chen"}])
        saved = librarian._json_record(raw, librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        metadata = doi_verification._metadata(raw, "crossref")
        self.assertNotIn("authors", doi_verification._differences(saved, metadata))
        # Both ordinary renderings follow the explicit provider components.
        saved["authors"] = ["Costa, Ana", "Chen, Li"]
        self.assertNotIn("authors", doi_verification._differences(saved, metadata))
        saved["authors"].reverse()
        self.assertIn("authors", doi_verification._differences(saved, metadata))


if __name__ == "__main__":
    unittest.main()
