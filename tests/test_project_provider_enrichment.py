# SPDX-License-Identifier: Apache-2.0
"""Offline acquisition across providers and DOI-based open-access enrichment."""
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import report

DOI = "10.5555/example.article"
TITLE = "Example indexed reference"
ATOM = f"""<feed xmlns="http://www.w3.org/2005/Atom"
 xmlns:a="http://arxiv.org/schemas/atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">
 <o:totalResults>1</o:totalResults><entry><id>https://example.org/records/1</id>
 <title>{TITLE}</title><a:doi>{DOI}</a:doi></entry></feed>"""


class ProviderEnrichmentTests(unittest.TestCase):
    def test_one_reference_across_five_databases_and_unpaywall(self):
        payloads = {
            "api.elsevier.com": {"search-results": {"opensearch:totalResults": "1",
                "entry": [{"dc:title": TITLE, "prism:doi": DOI.upper()}]}},
            "api.openalex.org": {"meta": {"count": 1}, "results": [{"display_name": TITLE, "doi": DOI}]},
            "api.clarivate.com": {"metadata": {"total": 1}, "hits": [{"title": TITLE, "identifiers": {"doi": DOI}}]},
            "api.adsabs.harvard.edu": {"response": {"numFound": 1, "docs": [{"title": [TITLE], "doi": [DOI]}]}},
            "export.arxiv.org": ATOM,
            "api.unpaywall.org": {"is_oa": True, "best_oa_location": None},
        }
        calls = []
        def transport(url, *args, **kwargs):
            host = urlsplit(url).hostname
            calls.append(host)
            value = payloads[host]
            if host == "api.unpaywall.org":
                self.assertEqual(parse_qs(urlsplit(url).query)["email"], ["pilot+test@example.org"])
            return (value if isinstance(value, str) else json.dumps(value)).encode()
        with tempfile.TemporaryDirectory() as temp:
            query = Path(temp) / "search.json"
            query.write_text(json.dumps({"DEMO": {"title": "Offline fixture", "groups": [["example"]]}}),
                             encoding="utf-8")
            argv = ["librarian.py", "--queries", str(query), "--outdir", temp,
                    "--backends", "scopus", "openalex", "wos", "ads", "arxiv",
                    "--limit", "1", "--pdfs", "--no-report"]
            credentials = dict.fromkeys(("SCOPUS_API_KEY", "OPENALEX_API_KEY", "WOS_STARTER_KEY", "ADS_TOKEN"), "offline")
            with patch.object(sys, "argv", argv), patch.dict(os.environ, credentials), \
                    patch.object(librarian, "CONTACT", "pilot+test@example.org"), \
                    patch.object(librarian, "_get", side_effect=transport), \
                    patch.object(librarian.time, "sleep"), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                status = librarian.main()
            self.assertCountEqual(calls, payloads.keys())
            self.assertEqual(status, 0)
            run, = (Path(temp) / "runs").iterdir()
            records = json.loads((run / "all_records.json").read_text())
            self.assertEqual(len(records), 1)
            self.assertEqual(len(records[0]["found_by"]), 5)
            self.assertTrue(records[0]["is_oa"])
            for path in (run / "records").glob("*.json"):
                self.assertTrue(json.loads(path.read_text())[0]["is_oa"])
            self.assertEqual(json.loads((run / "oa.json").read_text())["open"], 1)
            # A project OA pass can add the same record fields after acquisition.
            data = report.load_run(run)
            data["meta"]["pdfs"] = False
            rendered = report.render_md(*report.build(data))
            self.assertIn("| Open-access lookup | status saved in references |", rendered)

    def test_legacy_cache_avoids_second_lookup_for_doi_spelling(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cache.json"
            path.write_text(json.dumps({DOI.upper(): {"is_oa": True}}))
            with patch.object(librarian, "CONTACT", "pilot@example.org"), \
                    patch.object(librarian, "unpaywall") as lookup:
                result = librarian.unpaywall_cached([DOI], path, sleep=0)
            lookup.assert_not_called()
            self.assertTrue(result[DOI]["is_oa"])

    def test_unpaywall_missing_status_is_unknown_and_retryable(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cache.json"
            errors = {}
            with patch.object(librarian, "CONTACT", "pilot@example.org"), \
                    patch.object(librarian, "_json", return_value={"message": "error"}):
                cache = librarian.unpaywall_cached([DOI], path, sleep=0, errors=errors)
            self.assertNotIn(DOI, cache)
            self.assertEqual(errors[DOI]["kind"], "response")
