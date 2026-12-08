# SPDX-License-Identifier: Apache-2.0
"""Offline acquisition contracts through CLI entry points and saved evidence."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import librarian as lib
import project
import report
import wos_manual


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cross(rows=None, total=2, token=None):
    if rows is None:
        rows = [{"title": ["Work"], "DOI": "10.5555/example"},
                {"title": ["Deposit"], "container-title": ["Zenodo"]}]
    return {"message": {"total-results": total, "items": rows, "next-cursor": token}}


class Corrections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.query = self.root / "queries.json"
        self.query.write_text('{"A":{"groups":[["stars"]]}}')
        stack = ExitStack()
        self.addCleanup(stack.close)
        for attr in ("OUTDIR", "TIMEOUT", "BLOCKS", "QUERY_FILE", "BACKENDS_CFG", "BACKENDS", "DEFAULT_EXCLUDE"):
            stack.enter_context(patch.object(lib, attr, getattr(lib, attr)))
        for attr in ("BLOCKS", "BASE", "QDIR", "RDIR", "OUTDIR"):
            stack.enter_context(patch.object(wos_manual, attr, getattr(wos_manual, attr)))
        stack.enter_context(patch.object(lib.time, "sleep"))
        stack.enter_context(patch.object(lib, "_get", side_effect=AssertionError("unexpected transport")))
        stack.enter_context(patch.dict(os.environ, OPENALEX_API_KEY="", LIBRARIAN_ACTOR="", LIBRARIAN_REASON=""))

    def cli(self, argv, entry=lib.main):
        stream = io.StringIO()
        with patch.object(sys, "argv", ["cli", *map(str, argv)]), redirect_stdout(stream), redirect_stderr(stream):
            try:
                code = entry()
            except SystemExit as error:
                code = error.code
            except KeyboardInterrupt:
                self.fail("interrupt escaped the acquisition entry point")
            finally:
                project.close_logging(lib.logging.getLogger("librarian"))
        return code, stream.getvalue()

    def search(self, out, *args, backend="crossref", queries=True):
        return self.cli(["--outdir", out, "--no-report", "--backends", backend,
                         *(["--queries", self.query] if queries else []), *args])

    def test_working_query_examples_and_override(self):
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.query.write_text('{"LOCAL":{"groups":[["local term"]]}}')
        out = self.root / "formal"
        out.mkdir()
        (out / "project.json").write_text('{"approved_backends":["openalex"]}')
        with patch.object(lib, "_json", return_value=cross()) as fetch:
            code, msg = self.search(out, "--counts-only", queries=False)
            self.assertEqual(code, 0, msg)
            self.assertEqual([parse_qs(urlsplit(c.args[0]).query)["query.bibliographic"] for c in fetch.call_args_list],
                             [["local term"]])
            self.assertIn("one-run", msg.lower())
            self.assertIn("unknown", msg.lower())
            self.assertEqual(read(next((out / "runs").iterdir()) / "counts.json"), {"LOCAL": {"crossref": 2}})
            self.query.unlink()
            self.assertIn("example", self.cli(["--list"])[1].lower())
            self.assertEqual(self.search(self.root / "absent", "--counts-only", queries=False)[0], 2)
            self.assertEqual(fetch.call_count, 1)

    def test_preflight_scope_names_and_timeout(self):
        for opts, word in [(("--skip", "crossreff"), "backend"), (("--pdf-blocks", "AA"), "block"),
                           (("--backends", "oops"), "backend"), (("--blocks", "oops"), "block"),
                           (("--timeout", "0"), "timeout"), (("--timeout", "-1"), "timeout"),
                           (("--blocks", "A", "A"), "duplicate"), (("--backends", "crossref", "crossref"), "duplicate")]:
            with self.subTest(opts=opts), patch.object(lib, "_json", return_value=cross()) as fetch:
                code, msg = self.search(self.root, *opts)
                self.assertEqual(code, 2, msg)
                self.assertIn(word, msg.lower())
                self.assertFalse(fetch.called)
                self.assertFalse((self.root / "runs").exists())

    def test_portable_archive_paths(self):
        for names in (("QD", "qd"), ("A?",), ("A/control",), ("NUL.txt",)):
            self.query.write_text(json.dumps({n: {"groups": [["x"]]} for n in names}))
            with self.subTest(names=names), patch.object(lib, "_json", return_value=cross()) as fetch:
                self.assertEqual(self.search(self.root)[0], 2)
                self.assertFalse(fetch.called)
                self.assertFalse((self.root / "runs").exists())

    def test_literal_operators_and_preflight_both_wos_forms(self):
        groups = [["degradation", "or", "and", "near", "same", "wild*", "x,y"]]
        literal = '(degradation OR "or" OR "and" OR "near" OR "same" OR "wild*" OR "x,y")'
        self.assertEqual(lib.q_wos(groups), "TS=(" + literal + ")")
        self.assertEqual(lib.q_wos_bare(groups), literal)
        self.assertIn('"x,y"', lib.q_openalex(groups))

    def test_archived_openalex_filter_rejects_filter_separator(self):
        cfg = self.root / "cfg.json"
        cfg.write_text(json.dumps({"openalex": dict(lib.DEFAULT_BACKENDS["openalex"], syntax={})}))
        self.query.write_text(json.dumps({"A": {"groups": [["music,type:book"]]}}))
        with patch.object(lib, "_json", return_value={"meta": {"count": 0}, "results": []}) as fetch:
            code, msg = self.search(self.root, "--backends-file", cfg, backend="openalex")
        self.assertEqual(code, 2, msg)
        self.assertFalse(fetch.called)

    def test_embedded_quote_stops_search_and_wos_before_output(self):
        self.query.write_text(json.dumps({"A": {"groups": [["good"]]}, "BAD": {"groups": [['"spin-orbit" coupling']]}}))
        for entry in ("auto", "manual"):
            with self.subTest(entry=entry), patch.object(lib, "_json", return_value=cross()) as fetch:
                code, msg = (self.search(self.root, backend="openalex") if entry == "auto" else
                             self.cli(["prep", "--queries", self.query, "--outdir", self.root], wos_manual.main))
                self.assertEqual(code, 2, msg)
                self.assertIn("BAD", msg)
                self.assertIn("spin-orbit", msg)
                self.assertFalse(fetch.called)
                self.assertFalse((self.root / "manual_wos/queries/A.txt").exists())

    def test_short_offset_and_fixed_page(self):
        for style in ("offset", "page"):
            root = self.root / style
            cfg = self.root / "cfg.json"
            cfg.write_text(json.dumps({"fixture": {"request": {"url": "https://fixture.invalid/search",
                "params": {"start": "{start}", "page": "{page}", "size": "{n}"},
                "paging": {"style": style, "size": 200}}, "parse": {"total": "total", "items": "items",
                "fields": {"title": "title", "doi": "doi"}}}}))
            starts = []
            def provider(url, *_):
                args = parse_qs(urlsplit(url).query)
                start = int(args["start"][0]) if style == "offset" else (int(args["page"][0]) - 1) * 200
                starts.append(start)
                size = 150 if start == 0 else int(args["size"][0])
                return {"total": 500, "items": [{"title": f"Rank {i}", "doi": f"10.5555/{i}"}
                                                for i in range(start, start + size)]}
            with self.subTest(style=style), patch.object(lib, "_json", side_effect=provider):
                code, msg = self.search(root, "--limit", "300", "--backends-file", cfg, backend="fixture")
                run, = (root / "runs").iterdir()
                titles = {r["title"] for r in read(run / "all_records.json")}
                if style == "offset":
                    self.assertEqual(code, 0, msg)
                    self.assertEqual(starts, [0, 150])
                    self.assertEqual(titles, {f"Rank {i}" for i in range(300)})
                else:
                    self.assertEqual(code, 1, msg)
                    self.assertEqual(len(titles), 150)
                    self.assertIn("gap", msg.lower())

    def test_bulk_continuation_and_repeated_token(self):
        for repeat in (False, True):
            root = self.root / str(repeat)
            requests = []
            def provider(url, *_):
                args = parse_qs(urlsplit(url).query)
                requests.append(args.get("token"))
                first = len(requests) == 1
                return {"total": 2000 if repeat else 1100, "token": "more" if first or repeat else None,
                        "data": [{"paperId": f"p{i}", "title": f"Work {i}"}
                                 for i in (range(1000) if first else range(1000, 1100))]}
            with self.subTest(repeat=repeat), patch.object(lib, "_json", side_effect=provider):
                code, msg = self.search(root, "--limit", "1200", backend="semanticscholar")
                self.assertEqual(requests, [None, ["more"]])
                self.assertEqual(code, int(repeat), msg)
                run, = (root / "runs").iterdir()
                call = read(run / "meta.json")["acquisition"]["A"]["semanticscholar"]
                self.assertEqual((call["retrieved"], call["effective_limit"]), (1100, 1200))
                self.assertEqual(call["hit_count_kind"], "estimate")
                if repeat:
                    self.assertIn("token", msg.lower())
                    self.assertEqual(read(run / "errors.json")["A"]["semanticscholar"]["page"], 2)
                    self.assertTrue((run / "pages/A_semanticscholar/000002.json").exists())

    def test_null_name_keeps_family_and_next_page(self):
        pages = [cross([{"title": ["One"], "author": [{"given": None, "family": "Smith"}]}, {"title": ["Two"]}],
                       3, "next"), cross([{"title": ["Three"]}], 3)]
        with patch.object(lib, "_json", side_effect=pages):
            code, msg = self.search(self.root)
        self.assertEqual(code, 0, msg)
        run, = (self.root / "runs").iterdir()
        rows = read(run / "records/A_crossref.json")
        self.assertEqual([r["title"] for r in rows], ["One", "Two", "Three"])
        self.assertEqual(rows[0]["authors"], ["Smith"])

    def test_malformed_body_and_missing_total_evidence(self):
        for name, body in (("crossref", b"<html>Sign in Bearer sensitive123 " + b"x" * 10000),
                           ("arxiv", b"<broken"), ("missing", b'{"message":{"items":[],"note":"test"}}')):
            with self.subTest(name=name), patch.object(lib, "_get", return_value=body):
                dest = self.root / name
                code, msg = self.search(dest, "--counts-only", backend="crossref" if name == "missing" else name)
                self.assertEqual(code, 1, msg)
                run, = (dest / "runs").iterdir()
                path, = (run / "pages").rglob("*.json")
                content = path.read_text()
                self.assertIn({"crossref": "Sign in", "arxiv": "broken", "missing": "test"}[name], content)
                self.assertLess(len(content), 6000)
                self.assertNotIn("sensitive123", content)
                self.assertEqual(list(read(run / "counts.json")["A"].values()), ["ERR"])

    def test_oa_404_is_dated_separate_unknown_and_rechecked(self):
        with patch.dict(os.environ, UNPAYWALL_EMAIL="fixture@example.invalid"), \
                patch.object(lib, "_json", return_value=cross()), \
                patch.object(lib, "unpaywall", side_effect=lib.BackendError("unindexed", code=404)) as oa:
            for i in range(2):
                code, msg = self.search(self.root, "--pdfs")
                self.assertEqual(code, 0, msg)
                self.assertEqual(oa.call_count, i + 1)
            for run in (self.root / "runs").iterdir():
                summary = read(run / "oa.json")
                self.assertIn("T", summary["not_found"]["10.5555/example"]["observed_at"])
                self.assertEqual((summary["resolved"], summary["unresolved"]), (0, {}))
                self.assertNotIn("is_oa", read(run / "all_records.json")[0])
                self.assertIn("404", " ".join(report.diagnostics(report.load_run(run))))

    def test_partial_call_diagnostics_preserve_stage(self):
        for replies, expected, forbidden in [
                ([{"meta": {"count": 2, "next_cursor": "more"}, "results": [{"display_name": "One"}]}],
                 "1 retrieved", "never asked"),
                ([KeyboardInterrupt()], "interrupt", "every call was failed"),
                ([lib.BackendError("network fixture", kind="network")], "network", "Hint:")]:
            dest = self.root / expected
            with self.subTest(expected=expected), patch.object(lib, "_json", side_effect=replies):
                self.search(dest, backend="openalex")
                run, = (dest / "runs").iterdir()
                for lines in [report.diagnostics(report.load_run(run)),
                              [ln for ln in (run / "run.log").read_text().splitlines() if ln.startswith("  *")]]:
                    self.assertIn(expected, " ".join(lines).lower())
                    self.assertNotIn(forbidden.lower(), " ".join(lines).lower())

    def test_comparisons_require_same_query_block_provider_and_purpose(self):
        for label, name, term, pilot in [("pilot", "A", "stars", True), ("other", "B", "stars", False),
                                        ("different", "A", "planets", False), ("same", "A", "stars", False)]:
            dest = self.root / label
            for prior in (True, False):
                self.query.write_text(json.dumps({name if prior else "A": {"groups": [[term if prior else "stars"]]}}))
                clock = 1700000000 if prior else 1700100000
                with patch.object(lib.time, "time", return_value=clock), \
                        patch.object(lib, "_json", return_value=cross([], 4 if prior else 0)):
                    code, msg = self.search(dest, "--counts-only", *(["--exploratory"] if prior and pilot else []))
                    self.assertEqual(code, 0, msg)
            current = sorted((dest / "runs").iterdir())[-1]
            for output in [(current / "run.log").read_text(), " ".join(report.diagnostics(report.load_run(current)))]:
                with self.subTest(label=label):
                    self.assertEqual("4 hits" in output, label == "same")
                    self.assertNotIn("do not report", output)

    def test_recovery_after_persistence_and_finalization_interruptions(self):
        for point in ("_safe_response", "page_persist", "records", "junk", "page_counts",
                      "write_ris", "after_call", "_outcome", "merge", "write_csv", "write_bibtex",
                      "write_csl", "all_records", "run.log", "run_meta", "meta", "final_state"):
            dest = self.root / point
            atomic = lib.atomic_json
            write_text = Path.write_text
            count_writes = 0
            def writer(path, value, **kw):
                nonlocal count_writes
                if path.name == "counts.json":
                    count_writes += 1
                if (point == "page_persist" and "pages" in path.parts or
                        point == "records" and path.parent.name == "records" or
                        point == "junk" and path.name == "junk.json" or
                        point == "page_counts" and path.name == "counts.json" and count_writes == 1 or
                        point == "after_call" and path.name == "counts.json" and count_writes == 2 or
                        point == "all_records" and path.name == "all_records.json" or
                        point == "meta" and path.name == "meta.json" or
                        point == "final_state" and path.name == "state.json" and value["status"] != "running"):
                    raise KeyboardInterrupt
                return atomic(path, value, **kw)

            def write(path, *args, **kw):
                if point == "run.log" and path.name == "run.log":
                    raise KeyboardInterrupt
                return write_text(path, *args, **kw)

            with self.subTest(point=point):
                with ExitStack() as stack:
                    stack.enter_context(patch.object(lib, "_json", return_value=cross()))
                    stack.enter_context(patch.object(lib, "atomic_json", writer))
                    stack.enter_context(patch.object(Path, "write_text", write))
                    if point in ("_safe_response", "write_ris", "_outcome", "write_csv", "write_bibtex",
                                 "write_csl", "run_meta", "merge"):
                        stack.enter_context(patch.object(project if point == "merge" else lib, point,
                                                         side_effect=KeyboardInterrupt))
                    code, msg = self.search(dest, "--who", "Searcher")
                self.assertEqual(code, 130, msg)
                run, = (dest / "runs").iterdir()
                args = ["--recover-run", run.name, "--outdir", dest, "--who", "Archivist", "--reason", "worker exited"]
                with patch.object(lib, "_json", side_effect=AssertionError("offline recovery")):
                    code, msg = self.cli(args)
                    self.assertEqual(code, 0, msg)
                    evidence = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
                    self.assertEqual(self.cli(args)[0], 0)
                    self.assertEqual(evidence, {p: p.read_bytes() for p in evidence})
                data = report.load_run(run)
                call = data["meta"]["acquisition"]["A"]["crossref"]
                persisted = point not in ("_safe_response", "page_persist")
                self.assertEqual((call["reported_hits"], call["retrieved"], len(data["unique"]), len(data["junk"])),
                                 (2, 2, 1, 1) if persisted else (None, 0, 0, 0))
                self.assertEqual(data["meta"]["who"], "Searcher")
                self.assertEqual(data["meta"]["recovery"]["who"], "Archivist")
                self.assertEqual(len(lib.read_history(dest / "counts_history.csv")), 1)

    def test_active_writer_and_inconsistent_page_refused(self):
        dest = self.root
        results = []
        def provider(*_):
            run, = (dest / "runs").iterdir()
            results.append(self.cli(["--recover-run", run.name, "--outdir", dest, "--confirm-stopped",
                                     "--who", "Archivist", "--reason", "inspect"]))
            return cross()
        with patch.object(lib, "_json", side_effect=provider), patch.object(lib, "write_csv", side_effect=KeyboardInterrupt):
            code, msg = self.search(dest)
        self.assertEqual(code, 130, msg)
        self.assertEqual(results[0][0], 1)
        self.assertIn("active", results[0][1].lower())
        run, = (dest / "runs").iterdir()
        page = run / "pages/A_crossref/000001.json"
        damaged = dict(read(page), block="unrelated")
        page.write_text(json.dumps(damaged))
        code, msg = self.cli(["--recover-run", run.name, "--outdir", dest])
        self.assertEqual(code, 1, msg)
        self.assertEqual(read(page), damaged)
        self.assertEqual(read(run / "state.json")["status"], "running")
        self.assertFalse((dest / "counts_history.csv").exists())

    def test_stopped_legacy_writer_requires_attributed_attestation_and_intact_evidence(self):
        with patch.object(lib, "_json", return_value=cross()):
            code, msg = self.search(self.root)
        self.assertEqual(code, 0, msg)
        run, = (self.root / "runs").iterdir()
        # Recreate the old writer's files after it committed one page but before final metadata.
        state = read(run / "state.json")
        state.pop("writer_protocol", None)
        state.pop("finished", None)
        (run / "state.json").write_text(json.dumps(dict(state, status="running")))
        (run / "meta.json").unlink()
        page = run / "pages/A_crossref/000001.json"
        saved = {k: v for k, v in read(page).items() if k in ("block", "backend", "page", "reported_hits", "response")}
        page.write_text(json.dumps(saved))
        args = ["--outdir", self.root, "--recover-run", run.name]
        for extra in ([], ["--confirm-stopped"], ["--confirm-stopped", "--who", "Researcher"]):
            code, msg = self.cli(args + extra)
            self.assertNotEqual(code, 0, msg)
            self.assertIn("--confirm-stopped", msg)
            self.assertEqual(read(run / "state.json")["status"], "running")
        args.extend(["--confirm-stopped", "--who", "Researcher", "--reason", "process has exited"])
        page.unlink()
        self.assertEqual(self.cli(args)[0], 1)
        self.assertEqual(read(run / "state.json")["status"], "running")
        page.write_text(json.dumps(saved))
        code, msg = self.cli(args)
        self.assertEqual(code, 0, msg)
        meta = read(run / "meta.json")
        self.assertTrue(meta["recovery"]["confirmed_stopped"])
        self.assertEqual(meta["recovery"]["who"], "Researcher")
        self.assertEqual(read(run / "counts.json"), {"A": {"crossref": 2}})
        self.assertEqual(len(report.load_run(run)["unique"]), 1)
        self.assertEqual(self.cli(args)[0], 0)

    def test_project_oa_separates_coverage_from_transport(self):
        with patch.object(lib, "_json", return_value=cross()):
            self.assertEqual(self.search(self.root)[0], 0)
        with patch.dict(os.environ, UNPAYWALL_EMAIL="fixture@example.invalid"):
            for code, kind, expected in ((404, "other", 0), (503, "server", 1)):
                with patch.object(lib, "unpaywall", side_effect=lib.BackendError("fixture", kind=kind, code=code)):
                    stats = project.oa_pass(self.root)
                self.assertEqual((stats.get("not_found"), stats["unresolved"]), (int(code == 404), expected))

    def test_malformed_json_private_fields_and_truncation(self):
        body = b'{"password":"private-value","note":"broken"' + b'x' * 10000
        with patch.object(lib, "_get", return_value=body):
            self.assertEqual(self.search(self.root)[0], 1)
        page, = (self.root / "runs").glob("*/pages/*/*.json")
        self.assertNotIn("private-value", page.read_text())
        self.assertTrue(read(page)["truncated"])

    def test_explicit_overlay_destination_and_example_pilot(self):
        cfg = self.root / "local.json"
        code, msg = self.cli(["--init-backends", "--queries", self.query, "--backends-file", cfg])
        self.assertEqual(code, 0, msg)
        self.assertIn(str(cfg), msg)
        self.assertIn("crossref", read(cfg))
        with patch.object(lib, "_json", return_value=cross()):
            code, msg = self.search(self.root, "--exploratory", "--counts-only", queries=False)
            self.assertEqual(code, 0, msg)
        run, = (self.root / "runs").iterdir()
        self.assertTrue(read(run / "meta.json")["exploratory"])
        self.assertIn("example", msg.lower())

    def test_attestation_cannot_override_future_protocol(self):
        with patch.object(lib, "_json", return_value=cross()):
            self.assertEqual(self.search(self.root)[0], 0)
        run, = (self.root / "runs").iterdir()
        state = dict(read(run / "state.json"), status="running", writer_protocol=99)
        (run / "state.json").write_text(json.dumps(state))
        args = ["--outdir", self.root, "--recover-run", run.name, "--confirm-stopped", "--who", "R", "--reason", "exited"]
        code, msg = self.cli(args)
        self.assertEqual(code, 1, msg)
        self.assertEqual(read(run / "state.json"), state)

    def test_s2_cap_and_estimate_with_large_response(self):
        def page(start, size, token):
            return {"total": 1500, "data": [{"title": f"Work {i}", "paperId": f"p{i}"}
                                             for i in range(start, start + size)], "token": token}
        with patch.object(lib, "_json", side_effect=[page(0, 1000, "next"), page(1000, 500, "unused")]) as fetch:
            code, msg = self.search(self.root, "--limit", "1100", backend="semanticscholar")
            self.assertEqual(code, 0, msg)
            self.assertEqual(fetch.call_count, 2)
        run, = (self.root / "runs").iterdir()
        last = read(run / "pages/A_semanticscholar/000002.json")
        self.assertEqual((last.get("received"), len(last["rows"])), (500, 100))
        self.assertEqual(lib._effective_limit(lib.DEFAULT_BACKENDS["semanticscholar"], 10000001), 10000000)
        self.assertIn("estimate", msg.lower())

    def test_wos_walk_refuses_inferred_example(self):
        with patch("builtins.input", return_value="q"):
            code, msg = self.cli(["walk", "--outdir", self.root], wos_manual.main)
        self.assertEqual(code, 2, msg)
        self.assertIn("example", msg.lower())
        self.assertFalse((self.root / "manual_wos").exists())
