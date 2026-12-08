# SPDX-License-Identifier: Apache-2.0
"""Offline acquisition contracts through CLI entry points and saved evidence."""
import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import librarian as lib
import project
import report
import wos_manual


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def archive_snapshot(run):
    """Compare archive evidence byte for byte and track OS lock sidecars by presence."""
    evidence, locks = {}, set()
    for path in run.rglob("*"):
        if path.is_file():
            name = path.relative_to(run).as_posix()
            if name in {"writer.lock", "all_records.lock"}:
                locks.add(name)
            else:
                evidence[name] = path.read_bytes()
    return evidence, locks


def cross(rows=None, total=2, token=None):
    if rows is None:
        rows = [{"title": ["Work"], "DOI": "10.5555/example"},
                {"title": ["Deposit"], "container-title": ["Zenodo"]}]
    return {"message": {"total-results": total, "items": rows, "next-cursor": token}}


class Corrections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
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

    def isolate_queries(self):
        install = self.root / "isolated" / "tools"
        install.mkdir(parents=True)
        (install / "queries.example.json").write_text('{"EXAMPLE":{"groups":[["public example"]]}}')
        working = self.root / "isolated-work"
        working.mkdir()
        previous = Path.cwd()
        os.chdir(working)
        self.addCleanup(os.chdir, previous)
        for attr, value in (("HERE", install), ("ROOT", install.parent)):
            patcher = patch.object(lib, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_working_query_examples_and_override(self):
        self.isolate_queries()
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
                    evidence = archive_snapshot(run)
                    self.assertEqual(self.cli(args)[0], 0)
                    self.assertEqual(evidence, archive_snapshot(run))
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
        (run / "acquisition.json").unlink()
        (self.root / "counts_history.csv").unlink()
        page = run / "pages/A_crossref/000001.json"
        saved = {k: v for k, v in read(page).items() if k in ("block", "backend", "page", "reported_hits", "response")}
        page.write_text(json.dumps(saved))
        # Operational sidecars can survive an older recovery attempt.
        self.assertTrue((run / "writer.lock").is_file())
        (run / "all_records.lock").touch()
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
        run, = (self.root / "runs").iterdir()
        lock = run / "writer.lock"
        lock.unlink()  # Older archives have only the projection lock.
        with patch.dict(os.environ, UNPAYWALL_EMAIL="fixture@example.invalid"):
            for code, kind, expected in ((404, "other", 0), (503, "server", 1)):
                with patch.object(lib, "unpaywall", side_effect=lib.BackendError("fixture", kind=kind, code=code)):
                    stats = project.oa_pass(self.root)
                self.assertEqual((stats.get("not_found"), stats["unresolved"]), (int(code == 404), expected))
                self.assertFalse(lock.exists())

    def test_malformed_json_private_fields_and_truncation(self):
        body = b'{"password":"private-value","note":"broken"' + b'x' * 10000
        with patch.object(lib, "_get", return_value=body):
            self.assertEqual(self.search(self.root)[0], 1)
        page, = (self.root / "runs").glob("*/pages/*/*.json")
        self.assertNotIn("private-value", page.read_text())
        self.assertTrue(read(page)["truncated"])

    def test_explicit_overlay_destination_and_example_pilot(self):
        self.isolate_queries()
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
        self.isolate_queries()
        with patch("builtins.input", return_value="q"):
            code, msg = self.cli(["walk", "--outdir", self.root], wos_manual.main)
        self.assertEqual(code, 2, msg)
        self.assertIn("example", msg.lower())
        self.assertFalse((self.root / "manual_wos").exists())

    def recover(self, run, *extra):
        return self.cli(["--outdir", run.parent.parent, "--recover-run", run.name, *extra])

    def test_terminal_recovery_validates_derivatives_before_history(self):
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "_publish_or_report", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root)[0], 130)
        run, = (self.root / "runs").iterdir()
        history = self.root / "counts_history.csv"
        self.assertFalse(history.exists())
        for file, invalid in (("counts.json", {"A": {"crossref": 19}}), ("records/A_crossref.json", [])):
            path = run / file
            before = path.read_bytes()
            path.write_text(json.dumps(invalid))
            with self.subTest(file=file):
                invalid_archive, locks = archive_snapshot(run)
                self.assertEqual(self.recover(run)[0], 1)
                self.assertFalse(history.exists())
                self.assertEqual(read(path), invalid)
                self.assertEqual(archive_snapshot(run), (invalid_archive, locks | {"all_records.lock"}))
            path.write_bytes(before)
        before = archive_snapshot(run)
        publish = lib._publish_or_report
        def publish_while_locked(path):
            for name in ("writer", "all_records.json"):
                with self.assertRaisesRegex(ValueError, "active writer"):
                    with lib._history_lock(path / name, blocking=False):
                        pass
            return publish(path)
        with patch.object(lib, "_publish_or_report", publish_while_locked):
            self.assertEqual(self.recover(run)[0], 0)
        self.assertEqual(self.recover(run)[0], 0)
        self.assertEqual(before, archive_snapshot(run))
        self.assertEqual([r["count"] for r in lib.read_history(history)], ["2"])

    def test_legacy_counts_only_validates_saved_sample_and_keeps_bodyless_success(self):
        for with_body in (True, False):
            dest = self.root / str(with_body)
            with patch.object(lib, "_json", return_value=cross(total=0 if with_body else 3)):
                self.search(dest, "--counts-only")
            run, = (dest / "runs").iterdir()
            state_path = run / "state.json"
            state = read(state_path)
            for field in ("writer_protocol", "finished", "last_started"):
                state.pop(field, None)
            state_path.write_text(json.dumps(dict(state, status="running")))
            for path in [run / name for name in ("meta.json", "counts.json", "errors.json", "acquisition.json")] + [
                    dest / "counts_history.csv"]:
                path.unlink()
            page = run / "pages/A_crossref/000001.json"
            checkpoint = {k: v for k, v in read(page).items() if k in ("block", "backend", "page", "reported_hits", "response")}
            args = ["--confirm-stopped", "--who", "R", "--reason", "stopped"]
            if with_body:
                page.write_text(json.dumps(dict(checkpoint, reported_hits=41)))
                self.assertEqual(self.recover(run, *args)[0], 1)
                self.assertFalse((dest / "counts_history.csv").exists())
            page.write_text(json.dumps(checkpoint))
            code, msg = self.recover(run, *args)
            self.assertEqual(code, 0, msg)
            self.assertEqual(read(run / "counts.json")["A"]["crossref"], 0 if with_body else 3)
            if with_body:
                self.assertEqual(read(run / "errors.json")["A"]["crossref"]["kind"], "count_mismatch")

    def test_recovery_keeps_conflicting_original_attribution_and_lineage(self):
        atomic = lib.atomic_json
        def writer(path, value, **kwargs):
            if path.name == "state.json" and value["status"] == "complete":
                raise KeyboardInterrupt
            return atomic(path, value, **kwargs)
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "atomic_json", writer):
            self.assertEqual(self.search(self.root, "--who", "Original", "--reason", "Protocol")[0], 130)
        run, = (self.root / "runs").iterdir()
        meta = (run / "meta.json").read_bytes()
        state = read(run / "state.json")
        for key, value in (("who", "Other"), ("reason", "Other reason"), ("search_id", "other-id"),
                           ("retry_of", "other-parent")):
            with self.subTest(key=key):
                (run / "state.json").write_text(json.dumps(dict(state, **{key: value})))
                code, msg = self.recover(run)
                self.assertEqual(code, 1, msg)
                self.assertEqual((run / "meta.json").read_bytes(), meta)
                self.assertFalse((self.root / "counts_history.csv").exists())

    def test_recovery_rejects_unrequested_or_uncorroborated_oa_fields(self):
        self.query.write_text('{"A":{"groups":[["one"]]},"B":{"groups":[["two"]]}}')
        for name, extras in (("off", []), ("other-block", ["--pdfs", "--pdf-blocks", "B"]),
                             ("wrong-link", ["--pdfs"])):
            dest = self.root / name
            with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "write_csv", side_effect=KeyboardInterrupt), \
                    patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), \
                    patch.object(lib, "unpaywall", return_value={"is_oa": True, "oa_pdf": "https://example.org/evidence"}):
                self.assertEqual(self.search(dest, *extras)[0], 130)
            run, = (dest / "runs").iterdir()
            path = run / "records/A_crossref.json"
            rows = read(path)
            rows[0].update(is_oa=True, oa_pdf="https://example.org/unsupported")
            path.write_text(json.dumps(rows))
            with self.subTest(name=name):
                code, msg = self.recover(run)
                self.assertEqual(code, 1, msg)
                self.assertEqual(read(path), rows)
                self.assertFalse((dest / "counts_history.csv").exists())

    def test_recovery_finishes_interrupted_oa_record_write_from_saved_observation(self):
        def writer(path, value, **kwargs):
            if path.parent.name == "records" and "is_oa" in value[0]:
                raise KeyboardInterrupt
            return atomic(path, value, **kwargs)
        atomic = lib.atomic_json
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "atomic_json", writer), \
                patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), \
                patch.object(lib, "unpaywall", return_value={"is_oa": True, "oa_pdf": "https://example.org/paper"}):
            self.assertEqual(self.search(self.root, "--pdfs")[0], 130)
        run, = (self.root / "runs").iterdir()
        self.assertNotIn("is_oa", read(run / "records/A_crossref.json")[0])
        # The shared cache may later change. Validate against this run's own saved lookup.
        (self.root / "unpaywall_cache.json").unlink()
        code, msg = self.recover(run)
        self.assertEqual(code, 0, msg)
        self.assertEqual(read(run / "all_records.json")[0]["oa_pdf"], "https://example.org/paper")
        self.assertEqual(self.recover(run)[0], 0)

    def stop_after_oa_record(self, filename):
        atomic = lib.atomic_json
        def writer(path, value, **kwargs):
            atomic(path, value, **kwargs)
            if path.name == filename and path.parent.name == "records" and "is_oa" in value[0]:
                raise KeyboardInterrupt
        return patch.object(lib, "atomic_json", writer)

    def test_prior_protocol_one_oa_record_write_before_summary(self):
        for case in ("resolved", "closed", "cache-only", "changed-cache", "changed-row", "current-order"):
            dest = self.root / case
            answer = {"is_oa": False} if case == "closed" else {"is_oa": True, "oa_pdf": "https://example.org/evidence"}
            with patch.object(lib, "_json", return_value=cross()), patch.dict(
                    os.environ, UNPAYWALL_EMAIL="test@example.invalid"), patch.object(
                    lib, "unpaywall", return_value=answer), self.stop_after_oa_record("A_crossref.json"):
                self.assertEqual(self.search(dest, "--pdfs", "--pdf-blocks", "A")[0], 130)
            run, = (dest / "runs").iterdir()
            state = read(run / "state.json")
            if case != "current-order":
                state.pop("last_started")
            (run / "state.json").write_text(json.dumps(state))
            (run / "oa.json").unlink()
            self.assertFalse((run / "meta.json").exists())
            record = run / "records/A_crossref.json"
            rows = read(record)
            if case == "cache-only":
                for k in answer:
                    rows[0].pop(k)
            elif case == "changed-row":
                rows[0]["title"] = "different"
            record.write_text(json.dumps(rows))
            if case == "changed-cache":
                (dest / "unpaywall_cache.json").write_text(json.dumps({"10.5555/example": {"is_oa": False}}))
            with self.subTest(case=case):
                code, msg = self.recover(run)
                if case in ("resolved", "closed", "cache-only"):
                    self.assertEqual(code, 0, msg)
                    self.assertEqual(self.recover(run)[0], 0)
                    summary = read(run / "oa.json")
                    self.assertEqual(summary["observations"], {"10.5555/example": answer} if case != "cache-only" else {})
                    self.assertEqual(summary["resolved"], int(case != "cache-only"))
                    self.assertEqual(len(summary["unresolved"]), int(case == "cache-only"))
                    data = report.load_run(run)
                    self.assertEqual((data["meta"]["acquisition"]["A"]["crossref"]["retrieved"], len(data["unique"])), (2, 1))
                    self.assertEqual(data["unique"][0].get("is_oa"), answer["is_oa"] if case != "cache-only" else None)
                    self.assertEqual([r["count"] for r in lib.read_history(dest / "counts_history.csv")], ["2"])
                else:
                    self.assertEqual(code, 1, msg)
                    self.assertEqual(read(record), rows)
                    self.assertFalse((run / "oa.json").exists())
                    self.assertFalse((dest / "counts_history.csv").exists())

    def test_prior_oa_write_can_stop_between_whole_record_files(self):
        self.query.write_text('{"A":{"groups":[["one"]]},"B":{"groups":[["two"]]}}')
        payload = cross([{"DOI": "10.5555/same", "title": ["One"]}, {"DOI": "10.5555/same", "title": ["Two"]}])
        with patch.object(lib, "_json", return_value=payload), patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), \
                patch.object(lib, "unpaywall", return_value={"is_oa": False}), self.stop_after_oa_record("B_crossref.json"):
            self.assertEqual(self.search(self.root, "--pdfs")[0], 130)
        run, = (self.root / "runs").iterdir()
        state = read(run / "state.json")
        state.pop("last_started")
        (run / "state.json").write_text(json.dumps(state))
        (run / "oa.json").unlink()
        first, second = sorted((run / "records").glob("*.json"))
        complete = first.read_bytes()
        for path in (first, second):
            rows = read(path)
            for row in (rows[-1:] if path == first else rows):
                row.pop("is_oa")
            path.write_text(json.dumps(rows))
        # Two same-DOI rows in one atomically written file cannot straddle OA versions.
        code, msg = self.recover(run)
        self.assertEqual(code, 1, msg)
        self.assertFalse((self.root / "counts_history.csv").exists())
        older_second = second.read_bytes()
        newer_second = read(second)
        for row in newer_second:
            row["is_oa"] = False
        second.write_text(json.dumps(newer_second))
        older_first = read(first)
        older_first[0].pop("is_oa")
        first.write_text(json.dumps(older_first))
        # The original writer advanced through files in acquisition order.
        self.assertEqual(self.recover(run)[0], 1)
        self.assertFalse((self.root / "counts_history.csv").exists())
        first.write_bytes(complete)
        second.write_bytes(older_second)
        code, msg = self.recover(run)
        self.assertEqual(code, 0, msg)
        self.assertTrue(all(r["is_oa"] is False for r in read(second)))
        self.assertEqual(read(run / "oa.json")["observations"], {"10.5555/same": {"is_oa": False}})

    def test_declarative_item_paths_choose_first_nonempty_or_actual_empty(self):
        for backend, field, payload in (("crossref", "message.items", cross()),
                                        ("semanticscholar", "data", {"total": 2, "data": [{"title": "One"}, {"title": "Two"}]})):
            for mode in ("fallback", "preferred", "only-empty"):
                dest = self.root / backend / mode
                cfg = json.loads(json.dumps(lib.DEFAULT_BACKENDS[backend]))
                cfg["parse"]["items"] = "preferred|" + field
                overlay = self.root / "provider.json"
                overlay.write_text(json.dumps({backend: cfg}))
                sample = dict(payload, preferred=[])
                if mode == "only-empty":
                    sample = {"preferred": [], "message": {"total-results": 0}, "total": 0}
                if mode == "preferred":
                    sample["preferred"] = [{"title": ["Preferred"]} if backend == "crossref" else {"title": "Preferred"}]
                with self.subTest(backend=backend, mode=mode), patch.object(lib, "_json", return_value=sample):
                    code, msg = self.search(dest, "--limit", "1" if mode == "preferred" else "2", "--backends-file", overlay,
                                            "--keep-junk", backend=backend)
                    self.assertEqual(code, 0, msg)
                    run, = (dest / "runs").iterdir()
                    got = [r["title"] for r in read(run / "all_records.json")]
                    expected = {"fallback": ["Work", "Deposit"] if backend == "crossref" else ["One", "Two"],
                                "preferred": ["Preferred"], "only-empty": []}
                    self.assertEqual(got, expected[mode])

    def test_mapped_alternative_distinguishes_missing_from_empty_list(self):
        cfg = json.loads(json.dumps(lib.DEFAULT_BACKENDS["semanticscholar"]))
        cfg["parse"]["items"] = "preferred[].paper|data"
        overlay = self.root / "provider.json"
        overlay.write_text(json.dumps({"semanticscholar": cfg}))
        for case, response in (("missing", {"total": 2}), ("empty", {"preferred": [], "total": 2})):
            dest = self.root / case
            with self.subTest(case=case), patch.object(lib, "_json", return_value=response):
                code, msg = self.search(dest, "--backends-file", overlay, backend="semanticscholar")
                self.assertEqual(code, int(case == "missing"), msg)
                run, = (dest / "runs").iterdir()
                self.assertEqual(read(run / "counts.json"), {"A": {"semanticscholar": 2}})

    def test_bulk_result_list_is_required_for_token_exhaustion(self):
        for index, fields in enumerate(({}, {"data": None}, {"data": ""}, {"data": {}}, {"data": []})):
            dest = self.root / str(index)
            payload = dict(total=37, **fields)
            with patch.object(lib, "_json", return_value=payload):
                code, msg = self.search(dest, backend="semanticscholar")
            with self.subTest(fields=fields):
                self.assertEqual(code, 0 if fields == {"data": []} else 1, msg)
                run, = (dest / "runs").iterdir()
                self.assertEqual(read(run / "counts.json")["A"]["semanticscholar"], 37)
                if code:
                    self.assertIn("list", read(run / "errors.json")["A"]["semanticscholar"]["message"])
                    self.assertEqual(read(run / "pages/A_semanticscholar/000001.json")["response"], payload)

    def test_malformed_atom_withholds_private_element_value(self):
        with patch.object(lib, "_get", return_value=b"<feed><x:password>unconfigured-value</x:password><broken"):
            self.assertEqual(self.search(self.root, backend="arxiv")[0], 1)
        page, = (self.root / "runs").glob("*/pages/*/*.json")
        self.assertNotIn("unconfigured-value", page.read_text())
        self.assertIn("diagnostic_excerpt", read(page))

    def test_historical_comparison_requires_same_request_and_endpoint(self):
        for field in ("filter", "url", "header", "same"):
            dest = self.root / field
            for index, year in enumerate(("2025", "2026")):
                cfg = json.loads(json.dumps(lib.DEFAULT_BACKENDS["crossref"]))
                cfg["request"]["params"]["filter"] = "from-pub-date:" + (year if field == "filter" else "2025")
                if field == "header":
                    cfg["auth"] = {"env": "FIXTURE_SCOPE_KEY", "optional": True, "header": "X-Key",
                                   "static": {"Accept-Language": "en" if index else "es"}}
                if field == "url":
                    cfg["request"]["url"] = f"https://{year}.example.invalid/search"
                overlay = self.root / "provider.json"
                overlay.write_text(json.dumps({"crossref": cfg}))
                with patch.object(lib.time, "time", return_value=1700000000 + 3600 * index), \
                        patch.object(lib, "_json", return_value=cross([], 0 if index else 4)):
                    self.assertEqual(self.search(dest, "--counts-only", "--backends-file", overlay)[0], 0)
            run = sorted((dest / "runs").iterdir())[-1]
            for text in ((run / "run.log").read_text(), " ".join(report.diagnostics(report.load_run(run)))):
                with self.subTest(field=field):
                    self.assertEqual("same query returned 4 hits" in text, field == "same")

    def test_comparison_reconciles_saved_purpose_evidence(self):
        for case in ("state-pilot", "state-formal", "meta-formal", "conflict", "unknown", "invalid"):
            dest = self.root / case
            with patch.object(lib.time, "time", return_value=1700000000), patch.object(lib, "_json", return_value=cross([], 4)):
                extra = ["--exploratory"] if case == "state-pilot" else []
                self.assertEqual(self.search(dest, "--counts-only", *extra)[0], 0)
            prior, = (dest / "runs").iterdir()
            for filename in ("meta.json", "state.json"):
                path = prior / filename
                if ((filename == "meta.json" and case in ("state-pilot", "state-formal")) or
                        (filename == "state.json" and case == "meta-formal")):
                    path.unlink()
                    continue
                data = read(path)
                if case == "unknown":
                    data.pop("exploratory")
                if filename == "state.json" and case in ("conflict", "invalid"):
                    data["exploratory"] = True if case == "conflict" else 0
                path.write_text(json.dumps(data))
            with patch.object(lib.time, "time", return_value=1700003600), patch.object(lib, "_json", return_value=cross([], 0)):
                code, msg = self.search(dest, "--counts-only")
                self.assertEqual(code, 0, msg)
            current = sorted((dest / "runs").iterdir())[-1]
            for output in (msg, (current / "run.log").read_text(), " ".join(report.diagnostics(report.load_run(current)))):
                with self.subTest(case=case):
                    self.assertEqual("same query returned 4 hits" in output, case in ("state-formal", "meta-formal"))
            if case == "state-formal":
                path = current / "state.json"
                path.write_text(json.dumps(dict(read(path), exploratory=True)))
                self.assertNotIn("same query returned 4 hits", " ".join(report.diagnostics(report.load_run(current))))

    def test_repeated_scope_switches_never_drop_an_exclusion(self):
        with patch.object(lib, "_json", return_value=cross()) as fetch:
            code, msg = self.search(self.root, "--skip", "crossref", "--skip", "ieee")
        self.assertEqual(code, 2, msg)
        self.assertFalse(fetch.called)
        self.assertFalse((self.root / "runs").exists())

    def test_recovery_distinguishes_started_unattempted_and_unknown_calls(self):
        self.query.write_text('{"A":{"groups":[["one"]]},"B":{"groups":[["two"]]}}')
        for legacy in (False, True):
            dest = self.root / str(legacy)
            with patch.object(lib, "_json", return_value=cross()) as fetch, patch.object(lib, "_safe_response", side_effect=KeyboardInterrupt):
                self.assertEqual(self.search(dest)[0], 130)
                self.assertEqual(fetch.call_count, 1)
            run, = (dest / "runs").iterdir()
            if legacy:
                # A previous writer's archive has a first-call transport error but no durable starts for B.
                state = read(run / "state.json")
                state.pop("writer_protocol")
                state.pop("last_started", None)
                (run / "state.json").write_text(json.dumps(state))
                (run / "errors.json").write_text('{"A":{"crossref":{"kind":"network","message":"timeout","retrieved":0}}}')
            code, msg = self.recover(run, *(["--confirm-stopped", "--who", "R", "--reason", "exited"] if legacy else []))
            self.assertEqual(code, 0, msg)
            errors = read(run / "errors.json")
            with self.subTest(legacy=legacy):
                self.assertEqual(errors["A"]["crossref"]["kind"], "network" if legacy else "interrupted")
                self.assertEqual(errors["B"]["crossref"]["kind"], "unknown_stage" if legacy else "not_attempted")
                self.assertEqual(read(run / "counts.json"), {"A": {"crossref": "ERR"}, "B": {"crossref": "ERR"}})

    def test_terminal_recovery_verifies_independent_posthoc_oa_receipts(self):
        replies = cross([{"title": ["First"], "DOI": "10.5555/1"}, {"title": ["Second"], "DOI": "10.5555/2"}])
        with patch.object(lib, "_json", return_value=replies), patch.object(lib, "_publish_or_report", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root, "--who", "Searcher")[0], 130)
        run, = (self.root / "runs").iterdir()
        oa = {"is_oa": True, "oa_pdf": "https://example.org/paper"}
        with patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), patch.object(
                lib, "unpaywall", side_effect=[oa, lib.BackendError("retry", "network"), {"is_oa": False}]):
            paths = [run / "records/A_crossref.json", run / "all_records.json"]
            snapshots = []
            for _ in range(2):
                snapshots.append({p: p.read_bytes() for p in paths})
                project.oa_pass(self.root, [run.name], who="Librarian", reason="Find accessible copies")
        final = {p: p.read_bytes() for p in paths}
        for snapshot in snapshots:
            for targets in ([paths[0]], [paths[1]], paths):
                for path in targets:
                    path.write_bytes(snapshot[path])
                with self.subTest(targets=[p.name for p in targets]):
                    code, msg = self.recover(run)
                    self.assertEqual(code, 1, msg)
                    self.assertFalse((self.root / "counts_history.csv").exists())
                    self.assertTrue(all(p.read_bytes() == snapshot[p] for p in targets))
                for path in targets:
                    path.write_bytes(final[path])
        baseline = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
        cache_path = self.root / "unpaywall_cache.json"
        expected_cache = cache_path.read_bytes()
        cache_path.write_text(json.dumps({"10.5555/1": {"is_oa": False}, "10.5555/2": {"is_oa": False}}))
        self.assertEqual(self.recover(run)[0], 1)
        cache_path.write_bytes(expected_cache)
        events = [read(p) for p in (self.root / "audit/events").glob("*.json")]
        event = next(e for e in events if e["target"].endswith("/records/A_crossref.json"))
        blob = self.root / "audit/blobs" / event["before"]
        original = blob.read_bytes()
        blob.write_bytes(b"[]")
        self.assertEqual(self.recover(run)[0], 1)
        blob.write_bytes(original)
        self.assertFalse((self.root / "counts_history.csv").exists())
        code, msg = self.recover(run)
        self.assertEqual(code, 0, msg)
        self.assertEqual(baseline, {p: p.read_bytes() for p in run.rglob("*") if p.is_file()})
        self.assertEqual((read(run / "meta.json")["who"], read(run / "meta.json")["pdfs"]), ("Searcher", False))
        self.assertFalse((run / "oa.json").exists())
        self.assertEqual([r["count"] for r in lib.read_history(self.root / "counts_history.csv")], ["2"])

    def test_posthoc_writer_excludes_recovery_until_all_projections_are_complete(self):
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "_publish_or_report", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root, "--who", "Searcher")[0], 130)
        run, = (self.root / "runs").iterdir()
        save = project.audit.versioned_write
        attempts = []
        def check_during_write(outdir, path, *args, **kwargs):
            if path.name == "all_records.json":
                self.assertIs(read(run / "records/A_crossref.json")[0]["is_oa"], False)
                self.assertNotIn("is_oa", read(path)[0])
                before, locks = archive_snapshot(run)
                self.assertEqual(locks, {"writer.lock", "all_records.lock"})
                attempts.append(self.recover(run))
                self.assertFalse((self.root / "counts_history.csv").exists())
                self.assertEqual(archive_snapshot(run), (before, locks))
            return save(outdir, path, *args, **kwargs)
        with patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), patch.object(
                lib, "unpaywall", return_value={"is_oa": False}), patch.object(project.audit, "versioned_write", check_during_write):
            project.oa_pass(self.root, [run.name], who="Librarian", reason="OA")
        (code, msg), = attempts
        self.assertEqual(code, 1, msg)
        self.assertIn("active writer", msg)
        code, msg = self.recover(run)
        self.assertEqual(code, 0, msg)
        self.assertIs(read(run / "all_records.json")[0]["is_oa"], False)
        self.assertEqual(read(run / "meta.json")["who"], "Searcher")

    def test_legacy_oa_writer_excludes_recovery_through_first_publication(self):
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "_publish_or_report", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root, "--who", "Searcher")[0], 130)
        run, = (self.root / "runs").iterdir()
        for name in ("state.json", "meta.json"):
            path = run / name
            data = read(path)
            for key in ("writer_protocol", "last_started"):
                data.pop(key)
            path.write_text(json.dumps(data))
        (run / "writer.lock").unlink()
        history = self.root / "counts_history.csv"
        ready, write_retained, halfway, finish = (Event() for _ in range(4))
        save = project.audit.versioned_write
        publish = lib._publish_or_report

        def staged_write(outdir, path, *args, **kwargs):
            if path.name == "all_records.json":
                halfway.set()
                self.assertTrue(finish.wait(5))
            else:
                ready.set()
                self.assertTrue(write_retained.wait(5))
            return save(outdir, path, *args, **kwargs)

        def publish_after_retained_write(path):
            # Reproduce the former gap between successful validation and publication.
            write_retained.set()
            self.assertTrue(halfway.wait(5))
            self.assertIs(read(path / "records/A_crossref.json")[0]["is_oa"], False)
            self.assertNotIn("is_oa", read(path / "all_records.json")[0])
            return publish(path)

        with patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), patch.object(
                lib, "unpaywall", return_value={"is_oa": False}), patch.object(project.audit, "versioned_write", staged_write), \
                ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(project.oa_pass, self.root, [run.name], who="Librarian", reason="Find accessible copies")
            try:
                self.assertTrue(ready.wait(5))
                before, locks = archive_snapshot(run)
                self.assertEqual(locks, {"all_records.lock"})
                with patch.object(lib, "_publish_or_report", publish_after_retained_write):
                    code, msg = self.recover(run)
                self.assertEqual((code, history.exists()), (1, False), msg)
                self.assertIn("active writer", msg)
                self.assertEqual(archive_snapshot(run), (before, {"writer.lock", "all_records.lock"}))
                write_retained.set()
                self.assertTrue(halfway.wait(5))
                partial = archive_snapshot(run)
                code, msg = self.recover(run)
                self.assertEqual(code, 1, msg)
                self.assertIn("active writer", msg)
                self.assertFalse(history.exists())
                self.assertEqual(archive_snapshot(run), partial)
            finally:
                write_retained.set()
                finish.set()
            worker.result(timeout=5)

        before = archive_snapshot(run)
        for _ in range(2):
            code, msg = self.recover(run)
            self.assertEqual(code, 0, msg)
            self.assertEqual(archive_snapshot(run), before)
        self.assertEqual([r["count"] for r in lib.read_history(history)], ["2"])
        data = report.load_run(run)
        self.assertEqual((data["meta"]["acquisition"]["A"]["crossref"]["retrieved"], len(data["unique"])), (2, 1))
        self.assertIs(read(run / "all_records.json")[0]["is_oa"], False)
        self.assertEqual(data["meta"]["who"], "Searcher")
        self.assertNotIn("writer_protocol", data["meta"])

    def test_recovery_refuses_partly_applied_posthoc_oa(self):
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "_publish_or_report", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root)[0], 130)
        run, = (self.root / "runs").iterdir()
        save = project.audit.versioned_write
        def stop_before_combined(outdir, path, *args, **kwargs):
            if path.name == "all_records.json":
                raise KeyboardInterrupt
            return save(outdir, path, *args, **kwargs)
        with patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"), patch.object(
                lib, "unpaywall", return_value={"is_oa": False}), patch.object(project.audit, "versioned_write", stop_before_combined):
            with self.assertRaises(KeyboardInterrupt):
                project.oa_pass(self.root, [run.name], who="R", reason="OA")
        before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}
        code, msg = self.recover(run)
        self.assertEqual(code, 1, msg)
        self.assertFalse((self.root / "counts_history.csv").exists())
        self.assertEqual(before, {p: p.read_bytes() for p in run.rglob("*") if p.is_file()})
        with patch.dict(os.environ, UNPAYWALL_EMAIL="test@example.invalid"):
            project.oa_pass(self.root, [run.name], who="R", reason="finish OA")
        code, msg = self.recover(run)
        self.assertEqual(code, 0, msg)
        self.assertIs(read(run / "all_records.json")[0]["is_oa"], False)

    def test_recovery_refuses_page_after_recorded_call_frontier(self):
        self.query.write_text('{"A":{"groups":[["one"]]},"B":{"groups":[["two"]]}}')
        with patch.object(lib, "_json", return_value=cross()), patch.object(lib, "write_csv", side_effect=KeyboardInterrupt):
            self.assertEqual(self.search(self.root)[0], 130)
        run, = (self.root / "runs").iterdir()
        state = read(run / "state.json")
        state["last_started"] = ["A", "crossref"]
        (run / "state.json").write_text(json.dumps(state))
        self.assertEqual(self.recover(run)[0], 1)
        self.assertEqual(read(run / "state.json"), state)
        self.assertFalse((self.root / "counts_history.csv").exists())

    def test_legacy_repeat_rechecks_both_count_and_entries(self):
        payload = cross(total=5, token="more")
        with patch.object(lib, "_json", side_effect=[payload, payload]):
            self.assertEqual(self.search(self.root)[0], 1)
        run, = (self.root / "runs").iterdir()
        for path in ("meta.json", "acquisition.json", "errors.json", "counts.json", "all_records.json"):
            (run / path).unlink()
        (self.root / "counts_history.csv").unlink()
        state = read(run / "state.json")
        for key in ("last_started", "writer_protocol", "finished"):
            state.pop(key, None)
        (run / "state.json").write_text(json.dumps(dict(state, status="running")))
        for path in sorted((run / "pages/A_crossref").glob("*.json")):
            checkpoint = {k: v for k, v in read(path).items()
                          if k in ("block", "backend", "page", "reported_hits", "response", "repeat_of")}
            path.write_text(json.dumps(checkpoint))
        last = run / "pages/A_crossref/000002.json"
        original = last.read_bytes()
        args = ["--confirm-stopped", "--who", "R", "--reason", "exited"]
        for changed in (cross(total=41), cross([{"title": ["different"]}], total=5)):
            last.write_text(json.dumps(dict(json.loads(original), response=changed)))
            with self.subTest(changed=changed):
                self.assertEqual(self.recover(run, *args)[0], 1)
                self.assertFalse((self.root / "counts_history.csv").exists())
        last.write_bytes(original)
        code, msg = self.recover(run, *args)
        self.assertEqual(code, 0, msg)
        self.assertEqual(read(run / "errors.json")["A"]["crossref"]["kind"], "repeated_page")
