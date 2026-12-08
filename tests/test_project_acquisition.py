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
import report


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

    def test_exploratory_search_preserves_evidence_outside_formal_totals(self):
        args = self.args.copy()
        args[args.index("--limit") + 1] = "1"
        for purpose, hits, title in ((["--exploratory"], 42, "Pilot paper"), ([], 35, "Formal paper")):
            self.queries.write_text(json.dumps({"A": {"groups": [[title]]}}))
            reply = {"response": {"numFound": hits, "docs": [{"title": [title]}]}}
            status, console = self.search([reply], args + purpose)
            self.assertEqual(status, 0, console)
        archives = list((self.out / "runs").iterdir())
        pilot, = [p for p in archives if read(p / "meta.json").get("exploratory")]
        self.assertEqual(read(pilot / "counts.json")["A"]["ads"], 42)
        self.assertEqual(read(pilot / "all_records.json")[0]["title"], "Pilot paper")
        self.assertEqual(read(pilot / "pages/A_ads/000001.json")["reported_hits"], 42)
        self.assertEqual({int(r["count"]) for r in librarian.read_history(self.out / "counts_history.csv")}, {35, 42})
        self.assertIn("exploratory", report.render_md(*report.build(report.load_run(pilot))).lower())
        self.assertIn("exploratory", project.status(self.out).lower())
        data = report.load_project(self.out)
        flow = report.prisma_numbers(data, report.stats(data))
        self.assertEqual((flow["identified"], flow["retrieved"], flow["to_screen"]), (35, 1, 1))
        self.assertEqual([r["title"] for r in data["unique"]], ["Formal paper"])
        self.assertIn(pilot.name, report.render_md(*report.build(data)))

    def test_retry_preserves_partial_archives_and_links_each_attempt_to_its_parent(self):
        def run_attempt(replies, *extra):
            before = set((self.out / "runs").glob("*"))
            status, console = self.search(replies, self.args + list(extra))
            created, = set((self.out / "runs").iterdir()) - before
            return status, console, created

        first_page = {"response": {"numFound": 3, "docs": [
            {"bibcode": "A1", "title": ["First"], "pub": "Physics"}]}}
        # An interruption on page one still produces a finalized partial archive.
        status, console, root = run_attempt([KeyboardInterrupt()], "--exploratory")
        self.assertEqual(status, 130, console)
        original = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        status, console, second = run_attempt([first_page], "--retry-of", root.name)
        self.assertEqual(status, 1, console)
        status, console, third = run_attempt([{"response": {"numFound": 1, "docs": [
            {"bibcode": "A1", "title": ["First"]}]}}], "--retry-of", second.name)
        self.assertEqual(status, 0, console)
        self.assertEqual({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, original)
        for run, parent in ((root, None), (second, root.name), (third, second.name)):
            meta = read(run / "meta.json")
            self.assertEqual((meta.get("retry_of"), meta.get("search_id")), (parent, root.name))
            self.assertTrue(meta["exploratory"])
        for run in (second, third):
            paper, = read(run / "records/A_ads.json")
            self.assertEqual((paper["member"], paper["provider_record_id"]), (run.name, "A1"))
        status, console = self.search([], self.args + ["--retry-of", third.name])
        self.assertEqual(status, 2, console)
        self.assertEqual(len(list((self.out / "runs").iterdir())), 3)

    def test_incompatible_or_unverifiable_retry_stops_before_creating_archive(self):
        status, console = self.search([KeyboardInterrupt()])
        self.assertEqual(status, 130, console)
        root, = (self.out / "runs").iterdir()
        args = self.args + ["--retry-of", root.name]
        def rejected(argv):
            status, console = self.search([], argv)
            self.assertEqual(status, 2, console)
            self.assertEqual(list(root.parent.iterdir()), [root])
        for extra in (["--counts-only"], ["--keep-junk"], ["--limit", "1"], ["--backends", "core"],
                      ["--exploratory"], ["--retry-of", "../" + root.name], ["--selftest"]):
            with self.subTest(extra=extra):
                rejected(args + extra)
        # Existing finalized archives may predate the linkage fields.
        meta = read(root / "meta.json")
        meta.pop("search_id", None)
        (root / "meta.json").write_text(json.dumps(meta))
        for path, replacement in (
                ("state.json", {"status": "running"}), ("queries.json", {"A": {"ads": "different"}}),
                ("backends.json", {"ads": {}}), ("meta.json", dict(meta, retry_of=root.name)),
                ("meta.json", dict(meta, search_id="unrelated")), ("meta.json", dict(meta, run_id="wrong")),
                ("meta.json", dict(meta, archive_version=999)), ("meta.json", dict(meta, junk_count=-1))):
            with self.subTest(path=path, replacement=replacement):
                source = root / path
                before = source.read_bytes()
                source.write_text(json.dumps(replacement))
                rejected(args)
                source.write_bytes(before)
        status, console = self.search([{"response": {"numFound": 0, "docs": []}}], args)
        self.assertEqual(status, 0, console)

    @unittest.skipIf(os.name == "nt", "POSIX symlinks")
    def test_retry_only_reads_evidence_inside_its_project_archive(self):
        status, console = self.search([KeyboardInterrupt()])
        self.assertEqual(status, 130, console)
        root, = (self.out / "runs").iterdir()
        args = self.args + ["--retry-of", root.name]
        with tempfile.TemporaryDirectory() as elsewhere:
            moved = Path(elsewhere) / root.name
            root.rename(moved)
            root.symlink_to(moved, target_is_directory=True)
            self.assertEqual(self.search([], args)[0], 2)
            root.unlink()
            moved.rename(root)
            local = root / "meta.json"
            external = Path(elsewhere) / local.name
            local.rename(external)
            local.symlink_to(external)
            self.assertEqual(self.search([], args)[0], 2)
        self.assertEqual(list(root.parent.iterdir()), [root])

    def test_provider_record_identity_uses_publication_identifiers_only(self):
        docs = [{"title": ["Work"], "bibcode": "2024A0001", "pub": "Physics", "issn": ["1234-5678"]},
                {"title": ["Unknown ID"], "pub": "Physics", "issn": ["1234-5678"]},
                {"title": ["Redacted ID"], "bibcode": "synthetic/secret"},
                {"title": ["Data"], "pub": "Zenodo", "bibcode": "2025B0002"}]
        status, console = self.search([{"response": {"numFound": 4, "docs": docs}}])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        kept = read(run / "records/A_ads.json")
        self.assertEqual([r.get("provider_record_id") for r in kept], ["2024A0001", None, None])
        self.assertEqual(read(run / "junk.json")[0].get("provider_record_id"), "2025B0002")

    def test_arxiv_identity_across_versions_is_limited_to_article_urls(self):
        ids = ["http://arxiv.org/abs/2201.00001v2", "https://arxiv.org/abs/hep-th/9901001v1",
               "https://arxiv.org/abs/help", "https://example.org/abs/2201.00001", ""]
        entries = "".join(f"<entry><title>A paper</title><id>{url}</id></entry>" for url in ids)
        xml = (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">'
               f'<o:totalResults>5</o:totalResults>{entries}</feed>').encode()
        with patch.object(librarian, "_get", return_value=xml), patch.object(librarian.time, "sleep"):
            _, records = librarian.bk_arxiv("fixture", 5)
        self.assertEqual([r.get("provider_record_id") for r in records],
                         ["2201.00001", "hep-th/9901001", None, None, None])

    def test_linked_retry_works_with_only_the_standalone_search_script(self):
        with patch.dict(sys.modules, {"project": None}):
            status, output = self.search([KeyboardInterrupt()])
            self.assertEqual(status, 130, output)
            parent, = (self.out / "runs").iterdir()
            args = self.args + ["--retry-of", parent.name]
            status, output = self.search([{"response": {"numFound": 0, "docs": []}}], args)
            self.assertEqual(status, 0, output)
        child, = set(parent.parent.iterdir()) - {parent}
        meta = read(child / "meta.json")
        self.assertEqual((meta["run_id"], meta["retry_of"], meta["search_id"]), (child.name, parent.name, parent.name))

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

    def test_provider_credentials_are_redacted_before_records_and_exports_are_written(self):
        docs = [{"title": ["Charge bearer in ε-oxygen: synthetic/secret"],
                 "abstract": "Observation synthetic%2fsecret under pressure.",
                 "author": ["Researcher, Ana", "synthetic/secret"], "pub": "Journal of Physics",
                 "doi": ["10.5555/oxygen"], "year": "2024", "citation_count": 0},
                {"title": ["Filtered synthetic/secret"], "pub": "Zenodo"}]
        status, console = self.search([{"response": {"numFound": 2, "docs": docs}}])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        for path in ("records/A_ads.json", "all_records.json"):
            row, = read(run / path)
            self.assertEqual(row["title"], "Charge bearer in ε-oxygen: [redacted]")
            self.assertEqual(row["abstract"], "Observation [redacted] under pressure.")
            self.assertEqual(row["authors"], ["Researcher, Ana", "[redacted]"])
            self.assertEqual((row["doi"], row["year"], row["cited_by"]), ("10.5555/oxygen", "2024", 0))
        self.assertEqual(read(run / "junk.json")[0]["title"], "Filtered [redacted]")
        for path in ("ris/A_ads.ris", "all_records.ris", "all_records.bib", "all_records.csv",
                     "all_records.csl.json", "pages/A_ads/000001.json"):
            with self.subTest(path=path):
                saved = (run / path).read_text(encoding="utf-8")
                self.assertIn("[redacted]", saved)
                self.assertNotIn("synthetic/secret", saved)
                self.assertNotIn("synthetic%2fsecret", saved.lower())

    def test_openalex_abstract_words_are_private_in_checkpoints_and_exports(self):
        args = ["openalex" if arg == "ads" else arg for arg in self.args]
        work = {"display_name": "Reference", "abstract_inverted_index": {
            "Pressure": [0], "fixture-private-token": [1, 3], "[redacted]": [2]}}
        with patch.dict(os.environ, OPENALEX_API_KEY="fixture-private-token"):
            status, console = self.search([{"meta": {"count": 1}, "results": [work]}], args)
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        page = read(run / "pages/A_openalex/000001.json")
        words = page["response"]["results"][0]["abstract_inverted_index"]
        self.assertNotIn("fixture-private-token", words)
        self.assertEqual(sorted(i for positions in words.values() for i in positions), [0, 1, 2, 3])
        self.assertEqual(read(run / "all_records.json")[0]["abstract"], "Pressure [redacted] [redacted] [redacted]")

    def test_redaction_markers_do_not_identify_papers_or_request_open_access(self):
        docs = [{"title": [f"Paper {value}"], "author": ["Example, A"], "year": "2024",
                 "doi": [f"10.5555/{value}"]} for value in ("synthetic/secret", "synthetic%2Fsecret")]
        with patch.object(librarian, "CONTACT", "test@example.invalid"):
            status, console = self.search([{"response": {"numFound": 2, "docs": docs}}], self.args + ["--pdfs"])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "oa.json")["dois"], 0)
        self.assertEqual([r["doi"] for r in read(run / "all_records.json")], ["", ""])
        self.assertEqual(len(report.load_project(self.out)["unique"]), 2)

    def test_inspire_keeps_doi_less_papers_with_different_later_authors_distinct(self):
        shared = [f"Author, A{i}" for i in range(12)]
        bylines = [shared + ["Costa, Ana"], shared + ["Silva, Rui"]]
        hits = [{"id": i, "metadata": {"titles": [{"title": "Shared title"}],
                                      "earliest_date": "2024-06-15",
                                      "authors": [{"full_name": name} for name in authors]}}
                for i, authors in enumerate(bylines, 1)]
        args = ["inspire" if arg == "ads" else arg for arg in self.args]
        status, console = self.search([{"hits": {"total": 2, "hits": hits}}], args)
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        for data in (report.load_run(run), report.load_project(self.out)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (2, 2, 2))
            self.assertCountEqual([paper["authors"] for paper in data["unique"]], bylines)

    def test_zero_hit_response_keeps_rows_and_finalizes_partial(self):
        reply = {"response": {"numFound": 0, "docs": [
            {"title": ["Retained"], "pub": "Physics"}, {"title": ["Filtered"], "pub": "Zenodo"}]}}
        status, console = self.search([reply])
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 0)
        self.assertEqual(read(run / "all_records.json")[0]["title"], "Retained")
        self.assertEqual(read(run / "junk.json")[0]["title"], "Filtered")
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], reply)
        error = read(run / "errors.json")["A"]["ads"]
        self.assertEqual((error["kind"], error["page"], error["retrieved"]), ("count_mismatch", 1, 2))
        self.assertIn("0 hits", error["message"])
        call = read(run / "meta.json")["acquisition"]["A"]["ads"]
        self.assertEqual((call["reported_hits"], call["retrieved"], call["stop_reason"]), (0, 2, "incomplete"))
        for args in ([str(run)], ["--project"]):
            dest = self.out / "report"
            proc = subprocess.run([sys.executable, str(ROOT / "report.py"), *args, "--outdir", str(self.out),
                                   "--out", str(dest)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("0 hits", (dest / "report.md").read_text(encoding="utf-8"))

    def test_count_probe_preserves_contradictory_sample_without_importing_it(self):
        reply = {"response": {"numFound": 0, "docs": [{"title": ["Sample"]}]}}
        status, console = self.search([reply], self.args + ["--counts-only"])
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "all_records.json"), [])
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], reply)
        self.assertEqual(read(run / "errors.json")["A"]["ads"]["retrieved"], 0)

        file = self.out / "citation.json"
        project.write_json(file, [{"title": "Cited", "doi": "10.5555/cited"}])
        project.ingest(self.out, [file], name="Citation", method="citation", block="A")
        for args in (["screen", "10.5555/cited", "fulltext", "include"], ["link-study", "Study", "10.5555/cited"]):
            result = subprocess.run([sys.executable, str(ROOT / "project.py"), *args, "--outdir", str(self.out),
                                     "--who", "Reviewer", "--reason", "Read citation"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        direct = report.load_run(run)
        for data in (direct, {k: v for k, v in direct.items() if k != "nonempty_or_unknown_probes"},
                     report.load_project(self.out)):
            with self.subTest(project=bool(data["project"]), indexed="nonempty_or_unknown_probes" in data):
                flow = report.prisma_numbers(data, report.stats(data))
                self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unacquired"]), (0, 0, None))
                self.assertIsNone(flow["to_screen"])
                if data["project"]:
                    self.assertEqual(flow["other_assessed"], 1)
                    self.assertIsNone(flow["reports_included"])
                    self.assertIsNone(flow["studies_included"])

        empty = {"response": {"numFound": 0, "docs": []}}
        for extra, expected in (([], None), (["--retry-of", run.name], 0)):
            status, console = self.search([empty], self.args + ["--counts-only", *extra])
            self.assertEqual(status, 0, console)
            data = report.load_project(self.out)
            self.assertEqual(report.stats(data)["db_to_screen"], expected)
            self.assertIn(run.name, " ".join(report.diagnostics(data)))

    def test_damaged_retry_error_map_cannot_certify_an_empty_probe(self):
        args = self.args + ["--counts-only"]
        sample = {"response": {"numFound": 0, "docs": [{"title": ["Sample"]}]}}
        status, console = self.search([sample], args)
        self.assertEqual(status, 1, console)
        parent, = (self.out / "runs").iterdir()
        status, console = self.search([sample], args + ["--retry-of", parent.name])
        self.assertEqual(status, 1, console)
        child, = set((self.out / "runs").iterdir()) - {parent}
        self.assertEqual(read(child / "pages/A_ads/000001.json")["response"], sample)
        self.assertEqual(read(child / "meta.json")["acquisition"]["A"]["ads"]["stop_reason"], "incomplete")
        direct = report.load_run(child)
        direct.pop("nonempty_or_unknown_probes")
        direct["errors"] = {}
        with self.subTest(view="direct model with surviving call outcome"):
            self.assertIsNone(report.stats(direct)["db_to_screen"])

        (child / "errors.json").write_bytes(b"{")
        empty = {"response": {"numFound": 0, "docs": []}}
        for retry_of, expected in ((None, None), (parent.name, None), (child.name, 0)):
            if retry_of:
                status, console = self.search([empty], args + ["--retry-of", retry_of])
                self.assertEqual(status, 0, console)
            with self.subTest(retry_of=retry_of):
                data = report.load_project(self.out)
                flow = report.prisma_numbers(data, report.stats(data))
                self.assertEqual((flow["identified"], flow["db_acquired"], flow["db_unique"]), (0, 0, 0))
                self.assertEqual(flow["to_screen"], expected)
                self.assertIn("errors.json", " ".join(report.diagnostics(data)))

    def test_empty_scopus_result_marker_is_not_a_returned_record(self):
        args = [("scopus" if arg == "ads" else arg) for arg in self.args]
        empty = {"search-results": {"opensearch:totalResults": "0",
                                    "entry": [{"error": "Result set was empty"}]}}
        with patch.dict(os.environ, SCOPUS_API_KEY="offline"):
            for extra in ([], ["--counts-only"]):
                status, console = self.search([empty], args + extra)
                self.assertEqual(status, 0, console)
        for run in (self.out / "runs").iterdir():
            self.assertEqual(read(run / "state.json")["status"], "complete")
            self.assertEqual(read(run / "counts.json")["A"]["scopus"], 0)
            self.assertEqual(read(run / "all_records.json"), [])

    def test_blank_row_number_matches_raw_scopus_page_with_a_marker(self):
        reply = {"search-results": {"opensearch:totalResults": "2",
                                    "entry": [{"error": "Result set was empty"}, {}, {"dc:title": "Valid"}]}}
        args = ["scopus" if arg == "ads" else arg for arg in self.args]
        with patch.dict(os.environ, SCOPUS_API_KEY="offline"):
            status, console = self.search([reply], args)
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertIn("row 2: no bibliographic fields", read(run / "errors.json")["A"]["scopus"]["message"])
        self.assertEqual([r["title"] for r in read(run / "all_records.json")], ["Valid"])

    def test_disputed_zero_is_not_evidence_of_an_outage_or_empty_query(self):
        counts = {"A": {"ads": 0, "scopus": 0, "wos": 3}, "B": {"ads": 9, "scopus": 9, "wos": 3}}
        errors = {"A": {"ads": {"kind": "count_mismatch", "retrieved": 1}}}
        backends = ["ads", "scopus", "wos"]
        findings = librarian.diagnose(counts, errors, backends, ["A", "B"])
        self.assertNotIn("vocabulary", [f["kind"] for f in findings])
        history = [{"timestamp": "20260101T000000", "block": "A", "backend": "ads", "count": "4"}]
        findings = librarian.diagnose(counts, errors, backends, ["A"], history=history,
                                      stamp="20260201T000000")
        self.assertNotIn("regression", [f["kind"] for f in findings])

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

    def test_open_access_enrichment_keeps_private_contact_out_of_new_records(self):
        contact = "private+test@example.invalid"
        link = "https://example.invalid/paper?email=private%2Btest%40example.invalid&lang=en"
        ids = ["10.5555/cached", "10.5555/new"]
        page = {"response": {"numFound": 2, "docs": [{"title": [doi], "doi": [doi]} for doi in ids]}}
        cache = self.out / "unpaywall_cache.json"
        project.write_json(cache, {ids[0]: {"is_oa": True, "oa_url": link}})
        reply = {"is_oa": True, "best_oa_location": {"url": link, "url_for_pdf": "https://example.invalid/pdf"}}
        with patch.object(librarian, "CONTACT", contact):
            status, console = self.search([page, reply], self.args + ["--pdfs"])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        expected = "https://example.invalid/paper?email=[redacted]&lang=en"
        self.assertEqual(read(cache)[ids[1]]["oa_url"], expected)
        for path in ("records/A_ads.json", "all_records.json"):
            self.assertEqual([row["oa_url"] for row in read(run / path)], [expected, expected])
        self.assertEqual(read(cache)[ids[1]]["oa_pdf"], "https://example.invalid/pdf")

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
urllib.request.OpenerDirector.open = lambda self, *a, **kw: offline(*a, **kw)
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
        status, console = self.search([], self.args + ["--retry-of", run.name])
        self.assertEqual(status, 2, console)
        self.assertIn("finalized partial", console)
        self.assertEqual(list(run.parent.iterdir()), [run])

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
        args = self.args[:self.args.index("--backends")] + ["--backends", "local", "arxiv",
                "--credential-host", "ADS_TOKEN=https://example.invalid",
                "--credential-host", "LOCAL_PARTNER=https://example.invalid"]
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
        # Historical archives can still contain userinfo. Inspect their redaction
        # independently of the unambiguous authority required for a new request.
        archived = librarian._archived_backend(custom)
        self.assertNotIn("person:passphrase", json.dumps(archived))
        historical = librarian._safe_response({"echo": "person:passphrase"}, librarian._provider_secrets(custom))
        self.assertNotIn("person:passphrase", json.dumps(historical))
        custom["request"]["url"] = "https://example.invalid/papers?access_token=embedded-private"
        overlay.write_text(json.dumps({"local": custom}), encoding="utf-8")
        args = self.args[:self.args.index("--backends")] + [
            "--backends", "local", "--credential-host", "ADS_TOKEN=https://example.invalid", "--backends-file"]
        secrets = ("hard-coded-auth", "private-header", "embedded-private",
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

    def test_negative_citations_keep_the_paper_and_finish_paging(self):
        first = ads_page(total=201)
        first["response"]["docs"][0].update(citation_count=-1, doi=["10.1234/unknown"])
        second = {"response": {"numFound": 201, "docs": [{"title": ["Last paper"], "citation_count": "0"}]}}
        status, console = self.search([first, second])
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 201)
        self.assertEqual(read(run / "pages/A_ads/000001.json")["response"], first)
        rows = read(run / "records/A_ads.json")
        self.assertEqual(len(rows), 201)
        self.assertIsNone(rows[0]["cited_by"])
        self.assertEqual(rows[0]["reported_cited_by"], -1)
        self.assertIsNone(rows[1]["cited_by"])  # A missing count does not establish zero.
        self.assertEqual(rows[-1]["cited_by"], 0)
        self.assertIn("negative citation", console.lower())
        for args in ([str(run)], ["--project"]):
            dest = self.out / ("run-report" if args == [str(run)] else "project-report")
            proc = subprocess.run([sys.executable, str(ROOT / "report.py"), *args, "--outdir", str(self.out),
                                   "--out", str(dest), "--level", "full"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            contents = (dest / "report.md").read_text(encoding="utf-8")
            self.assertIn("negative citation", contents.lower())
            self.assertIn("Citation count unknown.", contents)
            self.assertIn("Cited by 0.", contents)
        for data in (report.load_run(run), report.load_project(self.out)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (201, 201, 201))
            report.apply_filters(data, min_citations=0)
            self.assertNotIn("Paper 0", [r["title"] for r in data["unique"]])
            self.assertIn("Last paper", [r["title"] for r in data["unique"]])
            self.assertIn("negative citation", " ".join(report.diagnostics(data)).lower())
        csv_counts = {r["title"]: r["cited_by"] for r in project.parse_csv(
            (run / "all_records.csv").read_text(encoding="utf-8"))}
        self.assertIsNone(csv_counts["Paper 0"])
        self.assertEqual(csv_counts["Last paper"], 0)

    def test_blank_rows_are_flagged_while_sparse_references_survive(self):
        docs = [{}, {"doi": ["10.5555/sparse"]}, {"citation_count": 12},
                {"title": ["  "], "bibcode": "  ", "author": ["  "]}, {"bibcode": "real-id"}]
        reply = {"response": {"numFound": 5, "docs": docs}}
        status, console = self.search([reply])
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        self.assertEqual(read(run / "counts.json")["A"]["ads"], 5)
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], reply)
        error = read(run / "errors.json")["A"]["ads"]
        self.assertEqual((error["page"], error["retrieved"]), (1, 2))
        for number in (1, 3, 4):
            self.assertIn(f"row {number}: no bibliographic fields", error["message"])
        rows = read(run / "records/A_ads.json")
        self.assertEqual(rows[0]["doi"], "10.5555/sparse")
        self.assertEqual(rows[1]["url"], "https://ui.adsabs.harvard.edu/abs/real-id")
        self.assertEqual(len(read(run / "all_records.json")), 2)
        self.assertEqual((run / "all_records.ris").read_text(encoding="utf-8").count("TY  -"), 2)
        for data in (report.load_run(run), report.load_project(self.out)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (5, 2, 2))
        for args in ([str(run)], ["--project"]):
            dest = self.out / ("project-report" if args == ["--project"] else "run-report")
            proc = subprocess.run([sys.executable, str(ROOT / "report.py"), *args, "--outdir", str(self.out),
                                   "--out", str(dest)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("row 1: no bibliographic fields", (dest / "report.md").read_text(encoding="utf-8"))

    def test_only_blank_row_does_not_become_a_unique_reference(self):
        reply = {"response": {"numFound": 1, "docs": [{}]}}
        status, console = self.search([reply])
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "all_records.json"), [])
        self.assertEqual(read(run / "meta.json")["record_files"], {})
        self.assertEqual(read(run / "errors.json")["A"]["ads"]["retrieved"], 0)
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], reply)

    def test_arxiv_default_venue_is_not_evidence_of_a_reference(self):
        feed = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">
          <o:totalResults>2</o:totalResults><entry/><entry><id>https://example.org/one</id></entry></feed>'''
        with patch.object(librarian, "_get", return_value=feed), patch.object(librarian.time, "sleep"):
            page = next(librarian.bk_arxiv.pages("fixture", 2))
        self.assertIn("row 1: no bibliographic fields", page.error)
        self.assertEqual(page.response, feed.decode())
        row, = page.rows
        self.assertEqual((row["url"], row["journal"]), ("https://example.org/one", "arXiv preprint"))

    def test_provider_field_mappings_require_real_metadata_before_defaults(self):
        def parse(name, item):
            return librarian._json_record(item, librarian.DEFAULT_BACKENDS[name]["parse"]["fields"])

        for backend, item in (("ads", {"bibcode": [None]}), ("inspire", {}),
                              ("crossref", {"author": [{"given": None, "family": None}]})):
            with self.subTest(backend=backend), self.assertRaisesRegex(ValueError, "no bibliographic fields"):
                parse(backend, item)
        self.assertEqual(parse("ads", {"issn": ["", "1234-567X"]})["issn"], "1234-567X")
        self.assertEqual(parse("inspire", {"id": 10})["journal"], "INSPIRE record")
        fields = {"title": "title", "url": {"template": "https://example.org", "vars": {"id": "id"}}}
        with self.assertRaisesRegex(ValueError, "no bibliographic fields"):
            librarian._json_record({"id": 10}, fields)
        self.assertEqual(librarian._json_record({"title": "Study", "id": 10}, fields)["url"],
                         "https://example.org")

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

    def test_repeated_scopus_page_is_archived_without_counting_it_again(self):
        rows = [{"dc:title": f"Paper {i}", "prism:doi": f"10.1234/{i}"} for i in range(25)]
        replies = [{"search-results": {"opensearch:totalResults": "50", "entry": rows,
                                       "opensearch:startIndex": str(offset)}} for offset in (0, 25)]
        args = ["scopus" if arg == "ads" else arg for arg in self.args]
        with patch.dict(os.environ, SCOPUS_API_KEY="offline"):
            status, console = self.search(replies, args)
        self.assertEqual(status, 1, console)
        run, = (self.out / "runs").iterdir()
        self.assertEqual(read(run / "state.json")["status"], "partial")
        pages = [read(f) for f in sorted((run / "pages/A_scopus").glob("*.json"))]
        self.assertEqual([p["response"] for p in pages], replies)
        self.assertEqual(pages[1]["repeat_of"], 1)
        error = read(run / "errors.json")["A"]["scopus"]
        self.assertEqual((error["kind"], error["page"], error["retrieved"]), ("repeated_page", 2, 25))
        call = read(run / "meta.json")["acquisition"]["A"]["scopus"]
        self.assertEqual((call["reported_hits"], call["retrieved"], call["stop_reason"]), (50, 25, "repeated_page"))
        for data in (report.load_run(run), report.load_project(self.out)):
            stats = report.stats(data)
            self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (50, 25, 25))
            self.assertIn("page 1", " ".join(report.diagnostics(data)).lower())
        for arguments, folder in (([str(run)], "single"), (["--project"], "project")):
            dest = self.out / folder
            proc = subprocess.run([sys.executable, str(ROOT / "report.py"), *arguments, "--outdir", str(self.out),
                                   "--out", str(dest)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report_text = (dest / "report.md").read_text(encoding="utf-8")
            self.assertIn("| Total | 50 | 50 | 25 | 25 |", report_text)
            self.assertNotIn("exclude them with", report_text)

    def test_replay_uses_whole_provider_entries_before_the_local_limit(self):
        def response(records, cursor):
            return {"meta": {"count": 6, "next_cursor": cursor}, "results": records}
        # The provider's unmapped field distinguishes two genuinely different pages.
        first = [{"display_name": title, "source_field": 1} for title in ("Shared", "Other")]
        second = [dict(row, source_field=2) for row in first]
        pages = [response(first, "next"), response(second, "last"), response(first, "end")]
        with patch.dict(os.environ, OPENALEX_API_KEY="offline"), patch.object(librarian.time, "sleep"), \
                patch.object(librarian, "_json", side_effect=pages):
            checked = list(librarian.BACKENDS["openalex"][0].pages("stars", 5))
        self.assertEqual([len(p.rows) for p in checked], [2, 2, 0])
        self.assertEqual(checked[-1].repeat_of, 1)
        self.assertEqual(checked[-1].response, pages[-1])
        with patch.dict(os.environ, OPENALEX_API_KEY="offline"), patch.object(librarian.time, "sleep"), \
                patch.object(librarian, "_json", side_effect=pages), self.assertRaises(librarian.BackendError) as err:
            librarian.bk_openalex("stars", 5)
        self.assertEqual(err.exception.kind, "repeated_page")

    def test_overlapping_pages_and_independent_blocks_keep_all_occurrences(self):
        self.queries.write_text(json.dumps({n: {"groups": [[n]]} for n in ("A", "B")}), encoding="utf-8")
        shared = {"display_name": "Shared", "doi": "10.1234/shared"}
        first = {"meta": {"count": 4, "next_cursor": "next"}, "results": [shared, shared]}
        second = {"meta": {"count": 4}, "results": [shared, {"display_name": "Other", "doi": "10.1234/other"}]}
        with patch.dict(os.environ, OPENALEX_API_KEY="offline"):
            status, console = self.search([first, second, first, second],
                                         ["openalex" if arg == "ads" else arg for arg in self.args])
        self.assertEqual(status, 0, console)
        run, = (self.out / "runs").iterdir()
        stats = report.stats(report.load_run(run))
        self.assertEqual((stats["n_identified"], stats["n_retrieved"], stats["n_unique"]), (8, 8, 2))

    def test_arxiv_repeated_entries_stop_even_if_feed_metadata_changes(self):
        def feed(start):
            return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">'
                    f'<o:totalResults>4</o:totalResults><o:startIndex>{start}</o:startIndex>'
                    '<entry><id>paper-id</id></entry></feed>').encode()
        with patch.object(librarian, "_get", side_effect=[feed(0), feed(1)]), patch.object(librarian.time, "sleep"):
            pages = list(librarian.bk_arxiv.pages("stars", 4))
        self.assertEqual([len(p.rows) for p in pages], [1, 0])
        self.assertEqual(pages[1].response, feed(1).decode())
        self.assertEqual(pages[1].failure().kind, "repeated_page")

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
        with patch.object(librarian, "_open_http", side_effect=failure), self.assertRaises(librarian.BackendError) as err:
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
