# SPDX-License-Identifier: Apache-2.0
"""IEEE metadata acquisition through the shared, offline search workflow."""
import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import test_project_acquisition as acquisition

librarian, report = acquisition.librarian, acquisition.report
read = acquisition.read


def article(n, **fields):
    return dict({"article_number": str(n), "title": f"IEEE fixture {n}",
                 "publication_year": "2026", "doi": f"10.5555/ieee.{n}"}, **fields)


def page(total, *rows):
    return {"total_records": total, "articles": list(rows)}


class IEEEBackendTests(unittest.TestCase):
    search = acquisition.AcquisitionTests.search

    def setUp(self):
        acquisition.AcquisitionTests.setUp(self)
        self.args[self.args.index("ads")] = "ieee"
        key = patch.dict(os.environ, IEEE_API_KEY="fixture/ieee+private")
        key.start()
        self.addCleanup(key.stop)
        self.assertIn("ieee", librarian.BACKENDS, "IEEE must be selectable as a built-in backend")

    def test_boolean_query_and_complete_bibliographic_fields(self):
        self.queries.write_text(json.dumps({"A": {"groups": [["magnetic sensor", "pickup"], ["noise"]]}}))
        authors = [f"Author {i}" for i in range(16)]
        row = article(1, publication_title="IEEE Example Journal", issn="1234-5678",
                      authors={"authors": [{"full_name": name, "author_order": i + 1}
                                            for i, name in enumerate(authors)]},
                      abstract="Full screening abstract.", html_url="https://example.org/ieee/1")
        calls = []
        def response(url, headers):
            calls.append(parse_qs(urlsplit(url).query))
            return page(1, row)
        status, output = self.search(response)
        self.assertEqual(status, 0, output)
        self.assertEqual(calls[0]["querytext"], ['("magnetic sensor" OR pickup) AND (noise)'])
        self.assertEqual(calls[0]["apikey"], ["fixture/ieee+private"])
        run, = (self.out / "runs").iterdir()
        record, = read(run / "records/A_ieee.json")
        self.assertEqual((record["authors"], record["provider_record_id"]), (authors, "1"))
        self.assertEqual((record["journal"], record["issn"], record["abstract"]),
                         ("IEEE Example Journal", "1234-5678", "Full screening abstract."))
        self.assertEqual((record["url"], record["cited_by"]), ("https://example.org/ieee/1", None))
        self.assertEqual(read(run / "queries.json")["A"]["ieee"], calls[0]["querytext"][0])
        self.assertEqual(read(run / "backends.json")["ieee"]["auth"]["env"], "IEEE_API_KEY")
        self.assertEqual(read(run / "meta.json")["acquisition"]["A"]["ieee"]["ordering"],
                         "article_number asc")
        self.assertIn("article_number asc", report.render_md(*report.build(report.load_run(run), "full")))

    def test_one_based_paging_respects_caps_at_page_boundaries(self):
        for limit, expected in ((1, [(1, 1)]), (200, [(1, 200)]),
                                (201, [(1, 200), (201, 1)]), (203, [(1, 200), (201, 3)])):
            with self.subTest(limit=limit):
                calls = []
                def response(url, headers):
                    params = parse_qs(urlsplit(url).query)
                    start, size = int(params["start_record"][0]), int(params["max_records"][0])
                    calls.append((start, size))
                    return page(203, *(article(i) for i in range(start, min(start + size, 204))))
                args = self.args.copy()
                args[args.index("--limit") + 1] = str(limit)
                before = set((self.out / "runs").glob("*"))
                status, output = self.search(response, args)
                self.assertEqual(status, 0, output)
                run, = set((self.out / "runs").iterdir()) - before
                self.assertEqual(calls, expected)
                self.assertEqual(len(read(run / "all_records.json")), limit)
                self.assertEqual(len(list((run / "pages/A_ieee").glob("*.json"))), len(expected))
                data = report.load_run(run)
                flow = report.prisma_numbers(data, report.stats(data))
                self.assertEqual((flow["identified"], flow["retrieved"], flow["to_screen"]),
                                 (203, limit, limit))

    def test_counts_only_requests_one_record_without_adding_retrievals(self):
        calls = []
        def response(url, headers):
            calls.append(parse_qs(urlsplit(url).query))
            return page(37, article(1))
        status, output = self.search(response, self.args + ["--counts-only"])
        self.assertEqual(status, 0, output)
        self.assertEqual([(c["start_record"], c["max_records"]) for c in calls], [(["1"], ["1"])])
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "counts.json")["A"]["ieee"], 37)
        self.assertEqual(read(run / "all_records.json"), [])

    def test_missing_required_query_key_stops_before_contact(self):
        with patch.dict(os.environ, IEEE_API_KEY=""):
            status, output = self.search([])
        self.assertEqual(status, 1, output)
        run, = (self.out / "runs").iterdir()
        error = read(run / "errors.json")["A"]["ieee"]
        self.assertEqual(error["kind"], "config")
        self.assertIn("IEEE_API_KEY", error["message"])
        self.assertEqual(read(run / "counts.json")["A"]["ieee"], "ERR")

    def test_inactive_key_is_an_auth_failure_without_retry_or_credential_echo(self):
        key = os.environ["IEEE_API_KEY"]
        failure = HTTPError("https://example.org/", 403, "Forbidden", {},
                            io.BytesIO(f"Developer Inactive: {key}".encode()))
        with patch.object(librarian, "_open_http", side_effect=failure) as transport:
            with self.assertRaises(librarian.BackendError) as caught:
                librarian.BACKENDS["ieee"][0]("(stars)", 1)
        self.assertEqual((caught.exception.kind, caught.exception.code), ("auth", 403))
        self.assertNotIn(key, str(caught.exception))
        self.assertEqual(transport.call_count, 1)

    def test_later_failure_keeps_first_page_and_redacts_saved_evidence(self):
        key = os.environ["IEEE_API_KEY"]
        row = article(1, abstract=f"Credential echo {key}",
                      html_url=f"https://example.org/article?apikey={key}")
        rows = [row, *(article(i) for i in range(2, 201))]
        status, output = self.search([page(350, *rows), librarian.BackendError(
            f"Provider refused {key}", kind="auth", code=403)])
        self.assertEqual(status, 1, output)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        data = report.load_run(run)
        flow = report.prisma_numbers(data, report.stats(data))
        self.assertEqual((flow["identified"], flow["retrieved"], flow["to_screen"]), (350, 200, 200))
        self.assertEqual(read(run / "errors.json")["A"]["ieee"]["code"], 403)
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotIn(key.encode(), path.read_bytes(), str(path))

    def test_empty_ieee_row_marks_partial_but_keeps_valid_record(self):
        status, output = self.search([page(2, {}, article(1))])
        self.assertEqual(status, 1, output)
        run, = (self.out / "runs").iterdir()
        self.assertIn("row 1", read(run / "errors.json")["A"]["ieee"]["message"])
        self.assertEqual(len(read(run / "all_records.json")), 1)
        self.assertEqual(read(run / "counts.json")["A"]["ieee"], 2)

    def test_search_does_not_add_ieee_to_existing_project_approval(self):
        manifest = self.out / "project.json"
        original = '{"name":"Existing study","approved_backends":["ads"]}'
        manifest.write_text(original, encoding="utf-8")
        status, output = self.search([page(0)])
        self.assertEqual(status, 0, output)
        self.assertEqual(manifest.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
