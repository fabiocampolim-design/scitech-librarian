# SPDX-License-Identifier: Apache-2.0
"""Known print/electronic journal identifiers recover available Scopus metrics."""
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journals
import project


class JournalIdentifierTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        run = self.root / "runs" / "20260401T000000"
        rows = [{"title": "An article", "doi": "10.1234/article", "journal": "Sample Journal",
                 "issn": "0959-8138", "backend": "crossref", "block": "A"}]
        project.write_json(run / "records" / "A_crossref.json", rows)
        project.write_json(run / "all_records.json", rows)
        project.write_json(run / "counts.json", {"A": {"crossref": 1}})
        self.available = {
            "dc:title": "Sample Journal", "prism:issn": "0007-1447", "prism:eIssn": "1756-1833",
            "source-id": "51748", "SJRList": {"SJR": [{"@year": "2025", "$": "2.5"}]},
            "SNIPList": {"SNIP": [{"@year": "2025", "$": "3.5"}]}}

    def fetch_with_first_outcome(self, first, *, second=None):
        if second is None:
            second = self.available
        self.request_paths = []

        def transport(url, headers=None):
            self.request_paths.append(urlsplit(url).path)
            if urlsplit(url).hostname == "api.openalex.org":
                data = {"results": [{"id": "https://openalex.org/S1", "display_name": "Sample Journal",
                                     "issn": ["0959-8138", "1756-1833"], "summary_stats": {}}]}
            elif urlsplit(url).path.endswith("/0959-8138"):
                if isinstance(first, Exception):
                    raise first
                data = {"serial-metadata-response": {"entry": [first] if first else []}}
            elif urlsplit(url).path.endswith("/1756-1833"):
                if isinstance(second, Exception):
                    raise second
                data = {"serial-metadata-response": {"entry": [second] if second else []}}
            else:
                raise AssertionError("Unexpected lookup: " + url)
            return json.dumps(data).encode()

        with patch.dict(os.environ, {"SCOPUS_API_KEY": "fixture-key"}, clear=True), \
                patch.object(journals.librarian, "_get", side_effect=transport), \
                patch.object(journals.time, "sleep"):
            stats = journals.fetch(self.root, ["openalex", "scopus"], who="Reviewer",
                                   reason="Verify known journal identifiers")
        entry, = journals.load_store(self.root).values()
        return stats, entry

    def test_404_for_print_issn_recovers_metrics_from_known_electronic_issn(self):
        missing = journals.librarian.BackendError("HTTP 404: RESOURCE_NOT_FOUND", code=404)
        stats, entry = self.fetch_with_first_outcome(missing)
        self.assertEqual(stats["scopus"], 1)
        self.assertEqual(entry["metrics"]["scopus_sjr"]["2025"], 2.5)
        self.assertEqual(entry["metrics"]["snip"]["2025"], 3.5)
        self.assertTrue(entry["fetched"]["scopus"])

    def test_empty_print_issn_result_recovers_metrics_from_known_electronic_issn(self):
        stats, entry = self.fetch_with_first_outcome(None)
        self.assertEqual(stats["scopus"], 1)
        self.assertEqual(entry["metrics"]["scopus_sjr"]["2025"], 2.5)

    def test_successful_first_identifier_does_not_fetch_another(self):
        stats, entry = self.fetch_with_first_outcome(
            self.available, second=AssertionError("Already matched; no second lookup allowed"))
        self.assertEqual(stats["scopus"], 1)
        self.assertEqual(entry["metrics"]["scopus_sjr"]["2025"], 2.5)

    def test_auth_rate_and_network_errors_are_not_retried_as_other_identifiers(self):
        for code, kind in ((403, "auth"), (429, "rate"), (None, "network")):
            with self.subTest(code=code):
                error = journals.librarian.BackendError("Unavailable provider", code=code, kind=kind)
                with self.assertLogs("journals", level="WARNING") as captured:
                    stats, entry = self.fetch_with_first_outcome(error)
                self.assertEqual(stats["scopus"], 0)
                self.assertNotIn("scopus_sjr", entry["metrics"])
                self.assertFalse(entry["fetched"].get("scopus"))
                self.assertIn("Unavailable provider", " ".join(captured.output))

    def test_exhausted_known_identifiers_do_not_guess_a_match_by_title(self):
        missing = journals.librarian.BackendError("HTTP 404: RESOURCE_NOT_FOUND", code=404)
        with self.assertLogs("journals", level="DEBUG") as captured:
            stats, entry = self.fetch_with_first_outcome(missing, second={})
        self.assertFalse(any(record.levelno >= logging.WARNING for record in captured.records))
        self.assertEqual(stats["scopus"], 0)
        self.assertNotIn("scopus_sjr", entry["metrics"])
        self.assertFalse(entry["fetched"].get("scopus"))
        self.assertEqual(self.request_paths, ["/sources", "/content/serial/title/issn/0959-8138",
                                              "/content/serial/title/issn/1756-1833"])

    def test_journal_without_an_issn_retains_exact_title_lookup(self):
        run = self.root / "runs" / "20260401T000000"
        rows = [{"title": "An article", "doi": "10.1234/article", "journal": "Sample Journal",
                 "backend": "crossref", "block": "A"}]
        project.write_json(run / "records" / "A_crossref.json", rows)
        project.write_json(run / "all_records.json", rows)
        requests = []

        def transport(url, headers=None):
            requests.append(url)
            return json.dumps({"serial-metadata-response": {"entry": [
                {"dc:title": "Different Journal"}, self.available]}}).encode()

        with patch.dict(os.environ, {"SCOPUS_API_KEY": "fixture-key"}, clear=True), \
                patch.object(journals.librarian, "_get", side_effect=transport), \
                patch.object(journals.time, "sleep"):
            stats = journals.fetch(self.root, ["scopus"])
        entry, = journals.load_store(self.root).values()
        self.assertEqual(stats["scopus"], 1)
        self.assertEqual(entry["metrics"]["scopus_sjr"]["2025"], 2.5)
        self.assertEqual(len(requests), 1)
        self.assertEqual(urlsplit(requests[0]).hostname, "api.elsevier.com")
        self.assertEqual(urlsplit(requests[0]).path, "/content/serial/title")
        self.assertEqual(parse_qs(urlsplit(requests[0]).query),
                         {"view": ["CITESCORE"], "count": ["5"], "title": ["Sample Journal"]})


if __name__ == "__main__":
    unittest.main()
