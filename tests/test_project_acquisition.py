# SPDX-License-Identifier: Apache-2.0
"""Offline acquisition and crash-safety checks through the search entry point."""
import csv
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import project


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ads_page(total=350):
    return {"response": {"numFound": total, "docs": [
        {"title": ["Paper %s" % i], "bibcode": "ads-%s" % i} for i in range(200)]}}


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        for operation in ("getaddrinfo", "create_connection"):
            guard = patch.object(socket, operation, side_effect=AssertionError("offline acquisition test"))
            guard.start()
            self.addCleanup(guard.stop)
        variables = ("ADS_TOKEN", "OPENALEX_API_KEY", "S2_API_KEY", "CORE_API_KEY", "SCOPUS_API_KEY",
                     "SCOPUS_INSTTOKEN", "WOS_STARTER_KEY", "CONTACT_EMAIL")
        env = patch.dict(os.environ, {name: "" for name in variables})
        env.start()
        self.addCleanup(env.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.queries = self.out / "query.json"
        self.queries.write_text(json.dumps({"A": {"groups": [["stars"]]}}), encoding="utf-8")
        self.args = ["librarian.py", "--queries", str(self.queries), "--outdir", str(self.out),
                     "--no-report", "--backends", "ads", "--limit", "350"]

    def search(self, get, argv=None):
        with patch.object(librarian, "_get", side_effect=AssertionError("unexpected transport")), \
                patch.object(librarian, "_json", side_effect=get), patch.object(librarian.time, "sleep"), \
                patch.dict(os.environ, ADS_TOKEN="synthetic/secret"), patch.object(sys, "argv", argv or self.args), \
                patch.object(librarian, "OUTDIR", self.out), redirect_stdout(io.StringIO()) as stdout, \
                redirect_stderr(io.StringIO()) as stderr:
            try:
                status = librarian.main()
                return status, stdout.getvalue() + stderr.getvalue()
            finally:
                project.close_logging(librarian.logging.getLogger("librarian"))

    def test_ads_requests_and_saves_publication_and_issn(self):
        def offline(url, headers):
            fields = parse_qs(urlsplit(url).query)["fl"][0].split(",")
            metadata = {"title": ["A paper"], "pub": "Journal of Physics",
                        "issn": ["1234-567X", "4321-8765"]}
            return {"response": {"numFound": 1, "docs": [{k: v for k, v in metadata.items() if k in fields}]}}
        status, console = self.search(offline)
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        paper, = read(run / "all_records.json")
        self.assertEqual((paper["journal"], paper["issn"]), ("Journal of Physics", "1234-567X"))

    def test_second_page_failure_keeps_hits_and_records_and_redacts_credentials(self):
        status, console = self.search([ads_page(), librarian.BackendError(
            "HTTP 503 on ?api_key=synthetic%2Fsecret; Authorization: Bearer synthetic/secret; https://example.invalid/?key=overlay-secret", "server", 503)])
        self.assertNotEqual(status, 0)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 350)
        self.assertEqual(len(read(run / "records/A_ads.json")), 200)
        self.assertEqual(len(read(run / "all_records.json")), 200)
        self.assertEqual(read(run / "meta.json")["record_files"], {"A_ads.json": 200})
        err = read(run / "errors.json")["A"]["ads"]
        self.assertEqual((err["page"], err["retrieved"], err["code"]), (2, 200, 503))
        with (self.out / "counts_history.csv").open(encoding="utf-8") as f:
            self.assertEqual(next(csv.DictReader(f))["count"], "350")
        for content in [console] + [f.read_text(encoding="utf-8") for f in self.out.rglob("*.log")]:
            self.assertNotIn("synthetic", content)
        self.assertNotIn("synthetic", str(err))
        self.assertNotIn("overlay-secret", str(err))
        self.assertIn("errors.json", console)

    def test_interrupt_finalizes_partial_archive_and_keeps_provenance(self):
        status, _ = self.search([ads_page(), KeyboardInterrupt()])
        run, = (self.out / "runs").iterdir()
        self.assertEqual(status, 130)
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertTrue(read(run / "meta.json")["interrupted"])
        self.assertEqual(read(run / "backends.json")["ads"]["auth"]["env"], "ADS_TOKEN")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 350)
        self.assertEqual(len(read(run / "records/A_ads.json")), 200)

    def test_bad_oa_cache_preserves_acquisition_and_the_original_cache(self):
        cache = self.out / "unpaywall_cache.json"
        cache.write_text("[", encoding="utf-8")
        page = {"response": {"numFound": 1, "docs": [{"title": ["Example"], "doi": ["10.5555/one"]}]}}
        with patch.object(librarian, "CONTACT", "researcher@example.org"):
            status, console = self.search([page], self.args + ["--pdfs"])
        self.assertEqual(status, 1, console)
        member, = project.run_members(self.out)
        run = member["path"]
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "counts.json"), {"A": {"ads": 1}})
        self.assertEqual(len(project.member_records(member)), 1)
        self.assertEqual(cache.read_text(encoding="utf-8"), "[")
        oa = read(run / "oa.json")
        self.assertEqual(oa["unresolved"]["10.5555/one"]["kind"], "cache")
        self.assertIn(cache.name, oa["error"])
        self.assertIn(cache.name, console)
        self.assertTrue((self.out / "counts_history.csv").is_file())

    def test_interrupt_reading_oa_cache_still_finalizes_the_search(self):
        page = {"response": {"numFound": 1, "docs": [{"title": ["Example"], "doi": ["10.5555/one"]}]}}
        with patch.object(librarian, "CONTACT", "researcher@example.org"), \
                patch.object(librarian, "read_oa_cache", side_effect=KeyboardInterrupt):
            status, console = self.search([page], self.args + ["--pdfs"])
        self.assertEqual(status, 130, console)
        member, = project.run_members(self.out)
        self.assertEqual(read(member["path"] / "oa.json")["unresolved"]["10.5555/one"]["kind"], "interrupted")

    def test_interrupted_acquisition_does_not_start_oa_requests(self):
        page = ads_page()
        page["response"]["docs"][0]["doi"] = ["10.5555/one"]
        with patch.object(librarian, "CONTACT", "researcher@example.org"), \
                patch.object(librarian, "unpaywall", return_value={"is_oa": True}) as oa:
            status, console = self.search([page, KeyboardInterrupt()], self.args + ["--pdfs"])
        self.assertEqual(status, 130, console)
        oa.assert_not_called()
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "oa.json")["unresolved"]["10.5555/one"]["kind"], "interrupted")

    def test_killed_search_keeps_whole_first_page_and_exact_query(self):
        # Exit without unwinding any Python stack, immediately upon requesting page two.
        script = """
import json, os, runpy, sys, urllib.request, io
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
def offline(req, **kw):
    start = parse_qs(urlsplit(req.full_url).query).get('start', ['0'])[0]
    if start != '0':
        os._exit(23)
    docs = [{'title': ['Paper '+str(i)], 'bibcode': 'p'+str(i)} for i in range(200)]
    return io.BytesIO(json.dumps({'response':{'numFound':350,'docs':docs}}).encode())
urllib.request.urlopen = offline
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        proc = subprocess.run([sys.executable, "-c", script, str(ROOT / "librarian.py"), *self.args[1:]],
                              capture_output=True, text=True, env=dict(os.environ, ADS_TOKEN="offline"), timeout=12)
        self.assertEqual(proc.returncode, 23, proc.stderr)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "running")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 350)
        rows = read(run / "records/A_ads.json")
        self.assertEqual([r["title"] for r in rows], ["Paper %s" % i for i in range(200)])
        self.assertIn("stars", read(run / "queries.json")["A"]["ads"])
        self.assertEqual(read(run / "backends.json")["ads"]["parse"]["items"], "response.docs")
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"]["response"]["docs"][-1]["bibcode"], "p199")
        self.assertFalse((self.out / "counts_history.csv").exists())

    def test_missing_total_including_integer_field_preserves_record_and_unknown(self):
        self.args[self.args.index("ads")] = "scopus"
        with patch.dict(os.environ, SCOPUS_API_KEY="offline"):
            status, _ = self.search([{"search-results": {"entry": [{"dc:title": "Saved"}]}}])
        self.assertNotEqual(status, 0)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "counts.json")["A"]["scopus"], "ERR")
        self.assertEqual(read(run / "all_records.json")[0]["title"], "Saved")
        self.assertIn("total", read(run / "errors.json")["A"]["scopus"]["message"].lower())
        self.assertEqual(read(run / "errors.json")["A"]["scopus"]["page"], 1)

    def test_failed_automatic_report_returns_failure_with_final_archive_available(self):
        args = [arg for arg in self.args if arg != "--no-report"]
        with patch("report.write_reports", side_effect=OSError("report target is unavailable")):
            status, console = self.search([{"response": {"numFound": 0, "docs": []}}], args)
        self.assertNotEqual(status, 0)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "complete")
        self.assertIn("report target is unavailable", console)

    def test_omitted_sources_require_explicit_project_approval(self):
        args = self.args[:self.args.index("--backends")]
        status, console = self.search([], args)
        self.assertNotEqual(status, 0)
        self.assertIn("--backends", console)
        self.assertFalse((self.out / "runs").exists())
        (self.out / "project.json").write_text('{"approved_backends":["ads"]}', encoding="utf-8")
        status, console = self.search([{"response": {"numFound": 0, "docs": []}}], args)
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "counts.json"), {"A": {"ads": 0}})
        self.assertEqual(read(run / "state.json")["status"], "complete")

    def test_explicit_missing_overlay_stops_before_search_or_probe(self):
        missing = self.out / "typo.json"
        for mode in ([], ["--selftest"], ["--list"]):
            with self.subTest(mode=mode):
                calls = []
                def offline(url, headers):
                    calls.append(url)
                    return {"response": {"numFound": 0, "docs": []}}
                status, output = self.search(offline, self.args + ["--backends-file", str(missing), *mode])
                self.assertEqual(status, 2, output)
                self.assertIn(str(missing), output)
                self.assertEqual(calls, [])
                self.assertFalse((self.out / "runs").exists())
        with patch.object(librarian, "HERE", self.out), patch.object(librarian, "ROOT", self.out):
            self.assertIn("ads", librarian.load_backends())

    def test_archived_selected_definitions_reproduce_the_custom_request_and_records(self):
        overlay = self.out / "custom.json"
        custom = {
            "syntax": {"term": "always", "group": "TITLE({g})", "group_limit": 1},
            "auth": {"env": "ADS_TOKEN", "header": "Authorization", "value": "Bearer {key}",
                     "extra": [{"env": "LOCAL_PARTNER", "param": "partner", "optional": True}],
                     "static": {"Accept": "application/json"}},
            "request": {"url": "https://example.invalid/papers",
                        "params": {"text": "{q}", "size": "{n}", "sort": "year:desc", "mailto": "{contact}"},
                        "paging": {"style": "offset", "size": 9, "sleep": 0.15}},
            "parse": {"total": {"path": "stats.count", "int": True}, "items": "papers",
                      "fields": {"title": "label", "year": {"path": "date", "first4": True}}},
        }
        overlay.write_text(json.dumps({"local": custom}), encoding="utf-8")
        args = self.args[:self.args.index("--backends")] + ["--backends", "local", "arxiv"]
        requests = []
        def offline(url, headers):
            requests.append((url, headers))
            return {"stats": {"count": 1}, "papers": [{"label": "An archived mapping", "date": "2025-11"}]}

        with patch.multiple(librarian, BACKENDS_CFG=librarian.BACKENDS_CFG, BACKENDS=librarian.BACKENDS,
                            NOKEY=librarian.NOKEY, DEFAULT_EXCLUDE=librarian.DEFAULT_EXCLUDE), \
                patch.object(librarian, "bk_arxiv", lambda query, limit: (0, [])), \
                patch.dict(os.environ, LOCAL_PARTNER="private-partner"), \
                patch.object(librarian, "CONTACT", "researcher@example.invalid"):
            status, output = self.search(offline, args + ["--backends-file", str(overlay)])
            self.assertEqual(status, 0, output)
            run, = (self.out / "runs").iterdir()
            overlay.unlink()
            archive = run / "backends.json"
            self.assertTrue(archive.is_file(), "the run must carry the provider definitions it used")
            definitions = read(archive)
            self.assertEqual(list(definitions), ["local", "arxiv"])
            self.assertEqual(definitions["local"], custom)
            self.assertEqual(definitions["arxiv"]["driver"], "arxiv")
            self.assertEqual(read(run / "meta.json")["backend_config"]["local"]["auth"], "ADS_TOKEN")
            status, output = self.search(offline, args + ["--backends-file", str(archive)])
            self.assertEqual(status, 0, output)
            replay, = set((self.out / "runs").iterdir()) - {run}
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(read(replay / "queries.json")["A"]["local"], 'TITLE("stars")')
        paper, = read(replay / "records/A_local.json")
        self.assertEqual((paper["title"], paper["year"]), ("An archived mapping", "2025"))

    def test_literal_credentials_in_overlay_stay_private_and_redacted_replay_stops(self):
        overlay = self.out / "private.json"
        custom = {
            "auth": {"env": "ADS_TOKEN", "header": "Authorization", "value": "Bearer hard-coded-auth",
                     "static": {"X-Vendor-Account": "private-header"},
                     "hint": "Ask researcher@example.invalid about partner private-header"},
            "request": {"url": "https://person:passphrase@example.invalid/papers?access_token=embedded-private",
                        "params": {"text": "{q}", "client_secret": "private-param", "account": "synthetic/secret",
                                   "mailto": "researcher@example.invalid", "sort": "year"}},
            "parse": {"total": "n", "items": "results", "fields": {"title": "title"}},
        }
        overlay.write_text(json.dumps({"local": custom}), encoding="utf-8")
        args = self.args[:self.args.index("--backends")] + ["--backends", "local", "--backends-file"]
        secrets = ("hard-coded-auth", "private-header", "person:passphrase", "embedded-private",
                   "private-param", "researcher@example.invalid", "synthetic/secret")
        with patch.multiple(librarian, BACKENDS_CFG=librarian.BACKENDS_CFG, BACKENDS=librarian.BACKENDS,
                            NOKEY=librarian.NOKEY, DEFAULT_EXCLUDE=librarian.DEFAULT_EXCLUDE):
            status, output = self.search([{"n": 0, "results": [], "echo": list(secrets)}], args + [str(overlay)])
            self.assertEqual(status, 0, output)
            run, = (self.out / "runs").iterdir()
            archive = run / "backends.json"
            self.assertTrue(archive.is_file(), "expected a credential-free provider definition")
            for path in run.rglob("*"):
                if path.is_file():
                    content = path.read_text(encoding="utf-8")
                    for value in secrets:
                        self.assertNotIn(value, content, str(path))
            self.assertEqual(read(archive)["local"]["request"]["params"]["sort"], "year")
            status, output = self.search([], args + [str(archive), "--selftest"])
            self.assertEqual(status, 2, output)
            self.assertIn("redacted", output.lower())
            status, output = self.search([librarian.BackendError("denied", "auth", 403)], args + [str(overlay)])
            self.assertNotEqual(status, 0)
            self.assertNotIn("private-header", output)

    def test_snapshot_keeps_unexpanded_contact_in_url_and_auth_variable_names(self):
        entry = {"request": {"url": "https://example.invalid/?mailto={contact}"},
                 "auth": {"env": "TOKEN", "header": "X-Authorization", "value": "Bearer {key}",
                          "static": {"Accept-Language": "pt-BR"}}}
        for token in ("a", "key", "contact"):
            with self.subTest(token=token), patch.dict(os.environ, TOKEN=token):
                self.assertEqual(librarian._archived_backend(entry), entry)

    def test_openalex_anonymous_first_page_is_limited_and_insufficient_for_next_cursor(self):
        self.args[self.args.index("ads")] = "openalex"
        def offline(url, headers):
            query = parse_qs(urlsplit(url).query)
            size = int((query.get("per_page") or query.get("per-page"))[0])
            self.assertLessEqual(size, 100)
            self.assertEqual(query["cursor"], ["*"])
            return {"meta": {"count": 300, "next_cursor": "next"}, "results": [
                {"display_name": "P%s" % i} for i in range(size)]}
        with patch.dict(os.environ, OPENALEX_API_KEY=""):
            status, console = self.search(offline)
        self.assertNotEqual(status, 0)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(len(read(run / "records/A_openalex.json")), 100)
        self.assertIn("OPENALEX_API_KEY", console)

    def test_malformed_record_keeps_page_response_valid_rows_and_known_total(self):
        status, _ = self.search([{"response": {"numFound": 3, "docs": [
            {"title": ["Good"]}, {"title": ["Malformed"], "citation_count": "N/A"},
            {"title": ["Third"]}]}}])
        self.assertNotEqual(status, 0)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 3)
        self.assertEqual([r["title"] for r in read(run / "records/A_ads.json")], ["Good", "Third"])
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"]["response"]["docs"][-1]["title"], ["Third"])
        self.assertEqual(read(run / "errors.json")["A"]["ads"]["page"], 1)

    def test_scopus_and_wos_request_sizes_and_coverage(self):
        for backend, env, first, second in (("scopus", "SCOPUS_API_KEY", 25, 30),
                                             ("wos", "WOS_STARTER_KEY", 50, 55)):
            def offline(url, headers):
                q = parse_qs(urlsplit(url).query)
                if backend == "scopus":
                    offset, n = int(q["start"][0]), int(q["count"][0])
                    return {"search-results": {"opensearch:totalResults": str(second),
                            "entry": [{"dc:title": f"Paper {i}"} for i in range(offset, min(second, offset+n))]}}
                n = int(q["limit"][0])
                offset = (int(q["page"][0]) - 1) * n
                return {"metadata": {"total": second}, "hits": [
                        {"title": f"Paper {i}"} for i in range(offset, min(second, offset+n))]}
            with self.subTest(backend=backend), patch.dict(os.environ, {env: "offline"}):
                args = [backend if arg == "ads" else arg for arg in self.args]
                status, output = self.search(offline, args)
                self.assertEqual(status, 0, output)
                run, = [r for r in (self.out / "runs").iterdir() if (r / "records" / f"A_{backend}.json").exists()]
                pages = sorted((run / "pages").rglob("*.json"))
                self.assertEqual(len(pages), 2)
                rows = read(pages[0])["response"]
                self.assertEqual(len(rows["search-results"]["entry"] if backend == "scopus" else rows["hits"]), first)
                records = read(run / "records" / f"A_{backend}.json")
                self.assertEqual([r["title"] for r in records], [f"Paper {i}" for i in range(second)])

    def test_arxiv_paces_consecutive_blocks_and_retains_missing_count(self):
        self.queries.write_text(json.dumps({n: {"groups": [[n]]} for n in ("A", "B")}), encoding="utf-8")
        args = [v if v != "ads" else "arxiv" for v in self.args]
        times = []
        clock = [0.0]
        def transport(*args, **kwargs):
            times.append(clock[0])
            return (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                    b'<title>record</title></entry></feed>')
        def wait(seconds):
            clock[0] += seconds
        with patch.object(librarian, "_get", transport), patch.object(librarian.time, "monotonic", lambda: clock[0]), \
                patch.object(librarian, "_arxiv_last_request", None), patch.object(librarian.time, "sleep", wait), \
                patch.object(sys, "argv", args), patch.object(librarian, "OUTDIR", self.out), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            status = librarian.main()
        self.assertNotEqual(status, 0)
        self.assertEqual(len(times), 2)
        self.assertGreaterEqual(times[1] - times[0], 3)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "counts.json"), {"A": {"arxiv": "ERR"}, "B": {"arxiv": "ERR"}})

    def test_http_failure_redacts_echoed_keys_in_errors_given_to_callers(self):
        url = "https://example.invalid/?api_key=synthetic%2Fsecret"
        payload = io.BytesIO(b"invalid credential: synthetic/secret, header-token echoed")
        failure = HTTPError(url, 401, "Unauthorized", {}, payload)
        with patch.object(librarian.urllib.request, "urlopen", side_effect=failure), self.assertRaises(librarian.BackendError) as err:
            librarian._get(url, {"X-ApiKey": "header-token"})
        self.assertEqual((err.exception.code, err.exception.kind), (401, "auth"))
        self.assertNotIn("synthetic", str(err.exception))
        self.assertNotIn("header-token", str(err.exception))

    def test_arxiv_atom_error_never_counts_as_a_hit_in_counts_only_mode(self):
        payload = b"""<feed xmlns="http://www.w3.org/2005/Atom"
                    xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
                    <opensearch:totalResults>1</opensearch:totalResults>
                    <entry><id>http://arxiv.org/api/errors#bad_search_query</id>
                    <title>Error</title><summary>Invalid query</summary></entry></feed>"""
        with patch.object(librarian, "_get", return_value=payload), patch.object(librarian.time, "sleep"):
            with self.assertRaises(librarian.BackendError) as error:
                librarian.bk_arxiv("q", 0)
        self.assertEqual(error.exception.kind, "query")

    def test_capped_ads_request_asks_only_for_remaining_rows_and_records_stop_reason(self):
        def offline(url, headers):
            q = parse_qs(urlsplit(url).query)
            start, n = int(q["start"][0]), int(q["rows"][0])
            return {"response": {"numFound": 500, "docs": [{"title": [f"P{i}"]} for i in range(start, start + n)]}}
        status, output = self.search(offline)
        self.assertEqual(status, 0, output)
        run, = (self.out / "runs").iterdir()
        last = read(run / "pages/A_ads/000002.json")["response"]["response"]["docs"]
        self.assertEqual(len(last), 150)
        outcome = read(run / "meta.json")["acquisition"]["A"]["ads"]
        self.assertEqual((outcome["stop_reason"], outcome["retrieved"], outcome["requested_limit"]),
                         ("requested_limit", 350, 350))
        self.assertEqual(outcome["ordering"], "provider default")

    def test_selftest_only_contacts_the_named_backend(self):
        contacted = []
        def transport(url, headers):
            contacted.append(urlsplit(url).hostname)
            return {"response": {"numFound": 0}}
        status, output = self.search(transport, self.args + ["--selftest"])
        self.assertEqual(status, 0, output)
        self.assertEqual(contacted, ["api.adsabs.harvard.edu"])

    def test_selftest_uses_only_approved_project_sources_and_explicit_oa(self):
        args = self.args[:self.args.index("--backends")] + ["--selftest"]
        contacted = []
        def offline(url, *args, **kwargs):
            contacted.append(urlsplit(url).hostname)
            return {"response": {"numFound": 0}}
        with patch.object(librarian, "CONTACT", "researcher@example.org"):
            status, console = self.search(offline, args)
            self.assertEqual((status, contacted), (2, []), console)
            self.assertIn("--backends", console)
            (self.out / "project.json").write_text('{"approved_backends":["ads"]}', encoding="utf-8")
            status, console = self.search(offline, args)
            self.assertEqual((status, contacted), (0, ["api.adsabs.harvard.edu"]), console)
            status, console = self.search([librarian.BackendError("timeout", "network")], args)
            self.assertEqual(status, 1, console)

    def test_invalid_groups_stop_before_acquisition_with_the_block_and_file(self):
        for config in ({"groups": ["laser", "optics"]}, {"groups": [[]]}, {"groups": [[" "]]},
                       {"groups": [["stars"]], "arxiv_groups": [-1]},
                       {"groups": [["stars"]], "arxiv_groups": [1]}):
            with self.subTest(config=config):
                self.queries.write_text(json.dumps({"A": config}), encoding="utf-8")
                status, console = self.search([], self.args)
                self.assertEqual(status, 2, console)
                self.assertIn(str(self.queries), console)
                self.assertIn("A", console)
                self.assertFalse((self.out / "runs").is_dir())

    def test_closed_access_diagnostics_explain_vpn_as_one_possible_action(self):
        args = [arg if arg != "ads" else "scopus" for arg in self.args]
        with patch.dict(os.environ, SCOPUS_API_KEY="offline"):
            for mode in ([], ["--selftest"]):
                status, console = self.search([librarian.BackendError("Denied", "auth", 403)], args + mode)
                self.assertNotEqual(status, 0)
                self.assertIn("VPN", console)
                self.assertNotIn("usually means", console)
                self.assertIn("entitlement", console)

    def test_modern_history_rejects_incomplete_block_matrix(self):
        status, console = self.search([{"response": {"numFound": 0, "docs": []}}])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        history = self.out / "counts_history.csv"
        history.unlink()
        for counts in ({}, {"A": {}}):
            with self.subTest(counts=counts):
                (run / "counts.json").write_text(json.dumps(counts), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "missing.*A/ads"):
                    librarian.publish_run_history(run)
                self.assertFalse(history.exists())

    def test_archive_keeps_acquisition_settings_and_build_identity(self):
        self.queries.write_text(json.dumps({b: {"groups": [[b]]} for b in ("A", "B")}), encoding="utf-8")
        status, console = self.search([{"response": {"numFound": 0, "docs": []}}] * 2,
                                      self.args + ["--pdfs", "--pdf-blocks", "A", "--timeout", "17"])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        meta = read(run / "meta.json")
        self.assertEqual((meta["timeout"], meta["pdf_blocks"]), (17, ["A"]))
        self.assertEqual(read(run / "oa.json")["blocks"], ["A"])
        self.assertRegex(meta["source_sha256"], "^[a-f0-9]{64}$")

    def test_runtime_imports_do_not_require_live_overlay_to_read_evidence(self):
        tools = self.out / "tools"
        tools.mkdir()
        for module in ROOT.glob("*.py"):
            shutil.copyfile(module, tools / module.name)
        (self.out / "backends.json").write_text("broken", encoding="utf-8")
        status, console = self.search([{"response": {"numFound": 0, "docs": []}}])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        for cmd in ([str(tools / "project.py"), "status", "--outdir", str(self.out)],
                    [str(tools / "report.py"), str(run), "--format", "md"]):
            result = subprocess.run([sys.executable, *cmd], cwd=self.out, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        script = "import librarian; print(librarian.BACKENDS['ads'])"
        res = subprocess.run([sys.executable, "-c", script], cwd=tools, capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("backends.json", res.stderr)

    def test_ris_exports_full_abstract(self):
        row = librarian._rec("Title", "2020", "10.5555/one", "J", [], "", abstract="A" * 6020)
        ris = self.out / "test.ris"
        librarian.write_ris([row], ris)
        self.assertEqual(project.parse_ris(ris.read_text(encoding="utf-8"))[0]["abstract"], row["abstract"])

    def test_standalone_preserves_ambiguous_title_prefix_matches(self):
        prefix = "a" * 100
        rows = {"response": {"numFound": 2, "docs": [
            {"title": [prefix + suffix], "doi": []} for suffix in [" Spain", " Chile"]]}}
        with patch.dict(sys.modules, {"project": None}):
            status, output = self.search([rows])
        self.assertEqual(status, 0, output)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(len(read(run / "all_records.json")), 2)


if __name__ == "__main__":
    unittest.main()
