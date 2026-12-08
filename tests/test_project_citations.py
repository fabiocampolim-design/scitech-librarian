# SPDX-License-Identifier: Apache-2.0
"""Offline citation acquisition, recovery, evidence and PRISMA checks."""
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import citation_search
import librarian
import project
import report


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def work(n, **extra):
    return dict(id=f"https://openalex.org/W{n}", display_name=f"Paper {n}",
                doi=f"https://doi.org/10.5555/p{n}", publication_year=2025,
                authorships=[{"author": {"display_name": f"Author {i}"}} for i in range(18)],
                **extra)


class CitationSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"
        keys = patch.dict(os.environ, OPENALEX_API_KEY="fixture/private+key", S2_API_KEY="s2/secret")
        keys.start()
        self.addCleanup(keys.stop)
        net = patch("socket.create_connection", side_effect=AssertionError("unexpected external network"))
        net.start()
        self.addCleanup(net.stop)
        pause = patch("citation_search.time.sleep")
        pause.start()
        self.addCleanup(pause.stop)
        self.calls = []

    def search(self, response, **kw):
        def get(url, headers=None, **kwargs):
            self.calls.append((url, headers))
            return json.dumps(response(url, parse_qs(urlsplit(url).query))).encode()
        with patch.object(librarian, "_get", side_effect=get):
            return citation_search.search(self.out, ["10.5555/seed"], ["openalex"],
                                          "backward", 300, who="Researcher", reason="Follow seed", **kw)

    def only_member(self):
        member, = project.members(self.out)
        return member, project.member_records(member)

    def test_openalex_cursor_pages_cap_raw_evidence_and_complete_authors(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99", "title": "Seed"}
            self.assertEqual(q["filter"], ["cited_by:W99"])
            start = 1 if q["cursor"] == ["*"] else 101
            size = int(q["per_page"][0])
            self.assertEqual(size, 100 if start == 1 else 3)
            return {"meta": {"count": 200, "next_cursor": "page2"},
                    "results": [work(i) for i in range(start, start + size)]}
        with patch.object(citation_search, "PAGE_SIZE", 100):
            def get(url, headers=None, **kw):
                self.calls.append((url, headers))
                return json.dumps(response(url, parse_qs(urlsplit(url).query))).encode()
            with patch.object(librarian, "_get", side_effect=get):
                src = citation_search.search(self.out, ["https://doi.org/10.5555/seed"],
                                             ["openalex"], "backward", 103)
        m, rows = self.only_member()
        self.assertEqual(len(rows), 103)
        self.assertEqual(rows[0]["title"], "Paper 1")
        self.assertEqual(len(rows[0]["authors"]), 18)
        self.assertEqual(src["method"], "citation")
        call, = src["citation_search"]["calls"]
        self.assertEqual((call["reported_hits"], call["retrieved"], call["stop"]), (200, 103, "limit"))
        original = read(m["path"] / src["inputs"][0]["path"])
        self.assertEqual(len(original["pages"]), 3)
        text = json.dumps(original)
        self.assertNotIn("fixture/private+key", text)
        self.assertNotIn("fixture%2Fprivate%2Bkey", text)
        self.assertEqual(rows[0]["citation_links"][0]["seed"], "10.5555/seed")

    def test_both_directions_and_providers_keep_links_and_separate_routes(self):
        def response(url, q):
            if "openalex.org" in url:
                if "filter" not in q:
                    return {"id": "https://openalex.org/W99"}
                return {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]}
            if urlsplit(url).path.endswith(("/references", "/citations")):
                key = "citedPaper" if "/references" in url else "citingPaper"
                return {"data": [{key: {"paperId": "abc1", "title": "Paper 1", "year": 2025,
                                         "externalIds": {"DOI": "10.5555/p1"},
                                         "authors": [{"name": f"Author {i}"} for i in range(18)]}}]}
            return {"paperId": "seed1", "referenceCount": 1, "citationCount": 1}
        with patch.object(librarian, "_get", side_effect=lambda u, **kw: json.dumps(
                response(u, parse_qs(urlsplit(u).query))).encode()):
            src = citation_search.search(self.out, ["10.5555/seed"], ["openalex", "semanticscholar"],
                                         "both", 10)
        m, rows = self.only_member()
        self.assertEqual(len(rows), 4)
        merged, = project.merge(rows)
        self.assertEqual(len(merged["citation_links"]), 4)
        file = self.root / "database.json"
        file.write_text(json.dumps([{"title": "Paper 1", "doi": "10.5555/p1"}]))
        project.ingest(self.out, [file], method="database", reported_hits=12)
        data = report.load_project(self.out)
        stats = report.stats(data)
        self.assertEqual(stats["other_by"], {"citation": 4})
        self.assertEqual(report.prisma_numbers(data, stats)["identified"], 12)
        text = report.render_md(*report.build(data, "full"))
        self.assertIn("Citation searching", text)
        self.assertIn("10.5555/seed", text)
        self.assertEqual(len(src["citation_search"]["calls"]), 4)

    def test_s2_pagination_unknown_totals_and_fields(self):
        calls = []
        def response(url, headers=None, **kw):
            calls.append(url)
            if not urlsplit(url).path.endswith("/citations"):
                value = {"paperId": "abc"}
            else:
                q = parse_qs(urlsplit(url).query)
                offset = int(q["offset"][0])
                self.assertEqual(headers["x-api-key"], "s2/secret")
                self.assertIn("authors", q["fields"][0])
                value = {"data": [{"citingPaper": {"paperId": str(offset), "title": f"Row {offset}"}}]}
                if offset == 0:
                    value["next"] = 1
            return json.dumps(value).encode()
        with patch.object(librarian, "_get", side_effect=response):
            src = citation_search.search(self.out, ["10.5555/seed"], ["semanticscholar"], "forward", 10)
        self.assertEqual(len(calls), 3)
        call, = src["citation_search"]["calls"]
        self.assertIsNone(call["reported_hits"])
        self.assertEqual((call["retrieved"], call["status"]), (2, "complete"))

    def test_failed_second_page_preserves_first_and_redacts_error(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            if q["cursor"] != ["*"]:
                raise librarian.BackendError("denied fixture/private+key", kind="auth", code=403)
            return {"meta": {"count": 200, "next_cursor": "next"}, "results": [work(i) for i in range(100)]}
        src = self.search(response)
        _, rows = self.only_member()
        self.assertEqual(len(rows), 100)
        self.assertEqual(src["citation_search"]["status"], "partial")
        self.assertNotIn("fixture/private+key", json.dumps(src))
        self.assertIn("denied", report.render_md(*report.build(report.load_project(self.out), "full")))

    def test_malformed_rows_and_negative_metrics_preserve_usable_records(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            return {"meta": {"count": 3, "next_cursor": None},
                    "results": [work(1), {}, work(2, cited_by_count=-1)]}
        src = self.search(response)
        _, rows = self.only_member()
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[1]["cited_by"])
        self.assertEqual(src["citation_search"]["status"], "partial")
        call, = src["citation_search"]["calls"]
        self.assertEqual((call["received"], call["retrieved"]), (3, 2))
        self.assertIn("row 2", " ".join(call["errors"]))

    def test_repeated_whole_page_is_saved_but_not_counted_twice(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            return {"meta": {"count": 200, "next_cursor": "different" if q["cursor"] == ["*"] else "third"},
                    "results": [work(i) for i in range(100)]}
        src = self.search(response)
        _, rows = self.only_member()
        self.assertEqual(len(rows), 100)
        call, = src["citation_search"]["calls"]
        self.assertEqual(call["stop"], "repeated_page")
        folder, = (self.out / "citation_searches").glob("citation-*")
        self.assertEqual(len(list((folder / "pages").glob("*.json"))), 3)

    def test_interruption_offline_publish_idempotency_and_history(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            if q["cursor"] != ["*"]:
                raise KeyboardInterrupt()
            return {"meta": {"count": 200, "next_cursor": "next"}, "results": [work(i) for i in range(100)]}
        with self.assertRaises(KeyboardInterrupt):
            self.search(response)
        self.assertEqual(project.members(self.out), [])
        folder, = (self.out / "citation_searches").glob("citation-*")
        self.assertIn(folder.name, project.status(self.out))
        with patch.object(librarian, "_get", side_effect=AssertionError("offline publication contacted API")):
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                sources = list(pool.map(lambda _: citation_search.publish(self.out, folder.name), range(2)))
        self.assertEqual(sources[0]["import_id"], sources[1]["import_id"])
        self.assertEqual(sources[0]["citation_search"]["status"], "partial")
        _, rows = self.only_member()
        self.assertEqual(len(rows), 100)
        events = project.history_entries(self.out, project.load_project(self.out), {})
        self.assertTrue(any(e["action"] == "citation-search" and e["who"] == "Researcher" for e in events))

    def test_crash_after_import_is_recovered_without_duplicate(self):
        def response(url, q):
            return ({"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        actual = project.ingest
        def crash(*args, **kwargs):
            actual(*args, **kwargs)
            raise KeyboardInterrupt()
        with patch.object(project, "ingest", side_effect=crash), self.assertRaises(KeyboardInterrupt):
            self.search(response)
        folder, = (self.out / "citation_searches").glob("citation-*")
        src = citation_search.publish(self.out, folder.name)
        self.assertEqual(len(project.members(self.out)), 1)
        self.assertEqual(read(folder / "state.json")["import_id"], src["import_id"])

    def test_copied_project_preserves_links_and_checks_summary_against_original(self):
        def response(url, q):
            return ({"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        self.search(response)
        copy = shutil.copytree(self.out, self.root / "moved")
        shutil.rmtree(self.out)
        member, = project.members(copy)
        self.assertEqual(project.member_records(member)[0]["citation_links"][0]["provider"], "openalex")
        source = member["source"]
        source["citation_search"]["calls"][0]["reported_hits"] = 999
        (member["path"] / "source.json").write_text(json.dumps(source))
        with self.assertRaisesRegex(ValueError, "citation.*evidence"):
            project.member_records(member)

    def test_bad_inputs_and_unsafe_publish_id_never_contact_provider(self):
        for seeds, backends, direction, limit in (([], ["openalex"], "both", 1),
                (["notdoi"], ["openalex"], "both", 1), (["10.5555/a"], [], "both", 1),
                (["10.5555/a"], ["ads"], "both", 1), (["10.5555/a"], ["openalex"], "wrong", 1),
                (["10.5555/a"], ["openalex"], "both", 0)):
            with self.subTest(values=(seeds, backends, direction, limit)), patch.object(librarian, "_get") as get:
                with self.assertRaises(ValueError):
                    citation_search.search(self.out, seeds, backends, direction, limit)
                get.assert_not_called()
        with self.assertRaises(ValueError):
            citation_search.publish(self.out, "../manual")

    def test_credentials_echoed_in_metadata_and_invalid_response_body_are_redacted(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            return {"meta": {"count": 1, "next_cursor": None},
                    "results": [work(1, abstract_inverted_index={"fixture/private+key": [0]})]}
        self.search(response)
        for path in self.out.rglob("*.json"):
            self.assertNotIn("fixture/private+key", path.read_text(), str(path))
        other = self.root / "bad-response"
        with patch.object(librarian, "_get", return_value=b"<html>fixture/private+key</html>"):
            src = citation_search.search(other, ["10.5555/a"], ["openalex"], "backward", 1)
        self.assertEqual(src["citation_search"]["status"], "partial")
        folder, = (other / "citation_searches").glob("citation-*")
        page = read(sorted((folder / "pages").glob("*.json"))[0])
        self.assertIn("[redacted]", page["response_text"])

    def test_removing_citation_summary_cannot_hide_route_or_failed_calls(self):
        self.search(lambda url, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        source = member["source"]
        del source["citation_search"]
        source["method"] = "database"
        (member["path"] / "source.json").write_text(json.dumps(source))
        with self.assertRaisesRegex(ValueError, "citation.*evidence"):
            project.member_records(member)

    def test_malformed_citation_summary_is_an_archive_error(self):
        self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        member["source"]["citation_search"] = {"calls": "broken"}
        (member["path"] / "source.json").write_text(json.dumps(member["source"]))
        with self.assertRaisesRegex(ValueError, "invalid citation search"):
            project.members(self.out)

    def test_repeat_detection_uses_paper_ids_despite_metadata_changes(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            n = 1 if q["cursor"] == ["*"] else 2
            return {"meta": {"count": 300, "next_cursor": "next" + str(n)},
                    "results": [work(i, cited_by_count=n) for i in range(100)]}
        src = self.search(response)
        _, rows = self.only_member()
        self.assertEqual(len(rows), 100)
        self.assertEqual(src["citation_search"]["calls"][0]["stop"], "repeated_page")

    def test_raw_row_cap_bounds_malformed_retrieval(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            return {"meta": {"count": 200, "next_cursor": "next"}, "results": [{}] * 3}
        with patch.object(librarian, "_get", side_effect=lambda u, **kw: json.dumps(
                response(u, parse_qs(urlsplit(u).query))).encode()) as get:
            src = citation_search.search(self.out, ["10.5555/seed"], ["openalex"], "backward", 3)
        self.assertEqual(get.call_count, 2)
        call, = src["citation_search"]["calls"]
        self.assertEqual((call["received"], call["retrieved"], call["stop"], call["status"]),
                         (3, 0, "limit", "partial"))

    def test_missing_cursor_key_and_repeated_cursor_are_partial(self):
        def response(url, q):
            return ({"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 300, "next_cursor": "next"},
                     "results": [work(i + (100 if q["cursor"] != ["*"] else 0)) for i in range(100)]})
        with patch.dict(os.environ, OPENALEX_API_KEY=""):
            src = self.search(response)
        self.assertIn("OPENALEX_API_KEY", str(src["citation_search"]["calls"][0]["errors"]))
        self.assertEqual(src["n_records"], 100)
        self.out = self.root / "repeated-cursor"
        src = self.search(response)
        self.assertEqual(src["n_records"], 200)
        self.assertEqual(src["citation_search"]["calls"][0]["stop"], "repeated_cursor")

    def test_zero_hit_contradiction_and_seed_failure_are_visible(self):
        src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                          {"meta": {"count": 0, "next_cursor": None}, "results": [work(1)]})
        self.assertEqual(src["n_records"], 1)
        call, = src["citation_search"]["calls"]
        self.assertEqual(call["reported_hits"], 0)
        self.assertEqual(call["status"], "partial")
        self.out = self.root / "missing-seed"
        src = self.search(lambda u, q: {"error": "not found"})
        self.assertEqual(src["n_records"], 0)
        self.assertEqual(src["citation_search"]["status"], "partial")
        text = report.render_md(*report.build(report.load_project(self.out)))
        self.assertIn("no valid provider paper ID", text)

    def test_multiple_seeds_keep_repeat_finds_and_exploratory_scope(self):
        def response(url, q):
            return ({"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        with patch.object(librarian, "_get", side_effect=lambda u, **kw: json.dumps(
                response(u, parse_qs(urlsplit(u).query))).encode()):
            src = citation_search.search(self.out, ["10.5555/a", "10.5555/b", "10.5555/a"],
                                         ["openalex"], "forward", 10, exploratory=True)
        member, rows = self.only_member()
        self.assertTrue(member["exploratory"])
        self.assertEqual(len(rows), 2)
        merged, = project.merge(rows)
        self.assertEqual({link["seed"] for link in merged["citation_links"]}, {"10.5555/a", "10.5555/b"})
        self.assertEqual(len(src["citation_search"]["calls"]), 2)
        self.assertEqual(report.load_project(self.out)["members"], [])

    def test_abrupt_process_exit_recovers_saved_page_with_cli_partial_status(self):
        code = '''import json, os, sys
sys.path.insert(0, sys.argv[1])
import citation_search as c
import librarian
c.time.sleep = lambda _: None
def get(url, **kw):
    if "filter=" not in url:
        return b'{"id":"https://openalex.org/W99"}'
    if "cursor=%2A" not in url:
        os._exit(17)
    return json.dumps({"meta":{"count":200,"next_cursor":"next"},
                       "results":[{"id":"https://openalex.org/W1","display_name":"Saved","doi":"10.5555/saved"}]}).encode()
librarian._get = get
c.search(sys.argv[2], ["10.5555/seed"], ["openalex"], "backward", 200)
'''
        result = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT), str(self.out)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertEqual(project.members(self.out), [])
        folder, = (self.out / "citation_searches").glob("citation-*")
        result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "snowball",
                                 "--outdir", str(self.out), "--publish", folder.name],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        _, rows = self.only_member()
        self.assertEqual([r["title"] for r in rows], ["Saved"])

    def test_report_receipt_keeps_citation_provenance_after_move_and_replays(self):
        self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        output = self.root / "rendered"
        result = subprocess.run([sys.executable, str(ROOT / "report.py"), "--project", "--outdir", str(self.out),
                                 "--format", "md", "--out", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        original = (output / "report.md").read_bytes()
        receipt, = (self.out / "audit/reports").glob("*/receipt.json")
        moved = shutil.copytree(self.out, self.root / "moved")
        shutil.rmtree(self.out)
        restored = self.root / "restored"
        result = subprocess.run([sys.executable, str(ROOT / "report.py"), "--outdir", str(moved),
                                 "--replay", receipt.parent.name, "--out", str(restored)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((restored / "report.md").read_bytes(), original)
        flow = report.prisma_numbers(report.load_project(moved), report.stats(report.load_project(moved)))
        self.assertIsNone(flow["screened"])
        self.assertEqual(flow["other_by"], {"citation": 1})

    def test_archived_export_can_be_imported_again_with_its_citation_evidence(self):
        src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                          {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        original = member["path"] / src["inputs"][0]["path"]
        other = self.root / "another-project"
        with self.assertRaisesRegex(ValueError, "citation.*method"):
            project.ingest(other, [original])
        self.assertEqual(project.members(other), [])
        restored = project.ingest(other, [original], method="citation")
        self.assertEqual(restored["citation_search"], src["citation_search"])
        copied, = project.members(other)
        self.assertEqual(len(project.member_records(copied)[0]["citation_links"]), 1)

    def test_reimported_pilot_keeps_designation_and_cannot_be_promoted(self):
        src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                          {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]}, exploratory=True)
        member, _ = self.only_member()
        original = member["path"] / src["inputs"][0]["path"]
        other = self.root / "reimported-pilot"
        copied = project.ingest(other, [original], method="citation")
        self.assertTrue(copied["exploratory"])
        self.assertEqual(report.load_project(other)["members"], [])
        with self.assertRaisesRegex(ValueError, "exploratory"):
            project.ingest(other, [original], method="citation", exploratory=False)

    def test_missing_summary_field_is_rejected_before_publication(self):
        src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                          {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        original = read(member["path"] / src["inputs"][0]["path"])
        del original["citation_search"]["calls"][0]["reported_hits"]
        file = self.root / "invalid.json"
        file.write_text(json.dumps(original))
        with self.assertRaisesRegex(ValueError, "invalid citation search"):
            project.ingest(self.root / "bad-import", [file], method="citation")

    def test_disappearing_page_total_cannot_hide_short_retrieval(self):
        def response(url, q):
            if "filter" not in q:
                return {"id": "https://openalex.org/W99"}
            if q["cursor"] == ["*"]:
                return {"meta": {"count": 9, "next_cursor": "next"}, "results": [work(1)]}
            return {"meta": {"next_cursor": None}, "results": [work(2)]}
        src = self.search(response)
        call, = src["citation_search"]["calls"]
        self.assertEqual((call["reported_hits"], call["retrieved"], call["status"]), (9, 2, "partial"))

    def test_seed_and_endpoint_count_disagreement_preserves_both_observations(self):
        def get(url, **kw):
            return json.dumps({"paperId": "seed", "referenceCount": 20} if "/references?" not in url else
                              {"total": 1, "data": [{"citedPaper": {"paperId": "one", "title": "Found"}}]}).encode()
        with patch.object(librarian, "_get", side_effect=get):
            src = citation_search.search(self.out, ["10.5555/seed"], ["semanticscholar"], "backward", 100)
        call, = src["citation_search"]["calls"]
        self.assertEqual(call["status"], "partial")
        self.assertIsNone(call["reported_hits"])
        self.assertEqual(set(call["observed_totals"]), {1, 20})
        self.assertEqual(call["retrieved"], 1)

    def test_utf16_json_and_citation_exports_keep_existing_encoding_support(self):
        file = self.root / "ordinary.json"
        file.write_bytes(json.dumps([{"title": "Évidence"}], ensure_ascii=False).encode("utf-16"))
        src = project.ingest(self.out, [file])
        member, = project.members(self.out)
        self.assertEqual(project.member_records(member)[0]["title"], "Évidence")
        self.assertEqual((member["path"] / src["inputs"][0]["path"]).read_bytes(), file.read_bytes())
        self.out = self.root / "citations"
        src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                          {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        envelope = read(member["path"] / src["inputs"][0]["path"])
        file.write_bytes(json.dumps(envelope).encode("utf-16"))
        project.ingest(self.root / "utf16-citations", [file], method="citation")
        copied, = project.members(self.root / "utf16-citations")
        self.assertEqual(project.member_records(copied)[0]["title"], "Paper 1")

    def test_report_withholds_unverified_citation_summary_after_integrity_failure(self):
        self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                    {"meta": {"count": 1, "next_cursor": None}, "results": [work(1)]})
        member, _ = self.only_member()
        source = member["source"]
        source["citation_search"]["calls"][0]["reported_hits"] = 999
        source["citation_search"]["calls"][0]["errors"] = ["Unverified claim"]
        (member["path"] / "source.json").write_text(json.dumps(source))
        text = report.render_md(*report.build(report.load_project(self.out), "simple"))
        self.assertIn("citation search evidence disagrees", text)
        self.assertNotIn("999", text)
        self.assertNotIn("Unverified claim", text)

    def test_known_seed_count_survives_failure_before_first_relation_page(self):
        for failure in (RuntimeError("unavailable"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                self.out = self.root / type(failure).__name__
                def get(url, **kw):
                    if "/references?" in url:
                        raise failure
                    return b'{"paperId":"seed","referenceCount":17}'
                with patch.object(librarian, "_get", side_effect=get):
                    if isinstance(failure, KeyboardInterrupt):
                        with self.assertRaises(KeyboardInterrupt):
                            citation_search.search(self.out, ["10.5555/seed"], ["semanticscholar"], "backward", 100)
                        folder, = (self.out / "citation_searches").glob("citation-*")
                        src = citation_search.publish(self.out, folder.name)
                    else:
                        src = citation_search.search(self.out, ["10.5555/seed"], ["semanticscholar"], "backward", 100)
                call, = src["citation_search"]["calls"]
                self.assertEqual((call["reported_hits"], call["retrieved"], call["status"]), (17, 0, "partial"))

    def test_oversized_provider_page_keeps_usable_rows_within_user_cap(self):
        with patch.object(citation_search, "PAGE_SIZE", 2):
            src = self.search(lambda u, q: {"id": "https://openalex.org/W99"} if "filter" not in q else
                              {"meta": {"count": 3, "next_cursor": None}, "results": [work(i) for i in range(3)]})
        call, = src["citation_search"]["calls"]
        self.assertEqual((call["reported_hits"], call["received"], call["retrieved"], call["status"]),
                         (3, 3, 3, "partial"))
        self.assertIn("requested", " ".join(call["errors"]))

    def test_cli_requires_explicit_scope_and_reports_partial_exit(self):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "snowball",
                                 "--outdir", str(self.out), "--seeds", "10.5555/seed"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--backends", result.stdout + result.stderr)
        self.assertEqual(project.members(self.out), [])


if __name__ == "__main__":
    unittest.main()
