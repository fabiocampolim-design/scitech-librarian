# SPDX-License-Identifier: Apache-2.0
"""Acquisition clocks, immutable workflow progress and legacy evidence."""
import hashlib
import io
import json
import math
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from threading import Barrier
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import doi_verification
import librarian as lib
import librarian_audit as audit
import pdf_downloads
import project
import report
from test_project_pdfs import Response, pdf
from test_run_archives import Fixture as SearchFixture


class AcquisitionClockTests(SearchFixture):
    def test_boundary_clock_recovers_its_own_archive(self):
        before = math.nextafter(1800000000.0, 0)
        with patch.object(lib.time, "time", return_value=before):
            code, error = self.search(lambda q, want: (0, []))
        self.assertEqual(code, 0, error)
        run, = (self.out / "runs").iterdir()
        state = json.loads((run / "state.json").read_bytes())
        meta = json.loads((run / "meta.json").read_bytes())
        local = datetime.fromisoformat(state["recorded_local"])
        self.assertEqual(run.name[:15], local.strftime("%Y%m%dT%H%M%S"))
        self.assertEqual(meta["started"], local.strftime("%Y-%m-%d %H:%M:%S"))
        self.assertEqual(local, datetime.fromisoformat(state["started"]))
        argv = ["librarian.py", "--recover-run", run.name, "--outdir", str(self.out),
                "--who", "Tester", "--reason", "Confirm archive"]
        with patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(lib.main(), 0)

    def test_archived_utc_local_and_id_agree_and_survive_offline_recovery(self):
        code, error = self.search(lambda q, want: (0, []))
        self.assertEqual(code, 0, error)
        run, = (self.out / "runs").iterdir()
        meta = json.loads((run / "meta.json").read_bytes())
        state = json.loads((run / "state.json").read_bytes())
        self.assertIn("recorded_local", state)
        local = datetime.fromisoformat(state["recorded_local"])
        self.assertIsNotNone(local.utcoffset())
        self.assertEqual(local.strftime("%Y%m%dT%H%M%S"), run.name[:15])
        self.assertEqual(local, datetime.fromisoformat(meta["recorded_at"]))
        self.assertEqual(state["recorded_local"], meta["recorded_local"])
        for target in ("state.json", "meta.json"):
            path = run / target
            value = json.loads(path.read_bytes())
            value["recorded_local"] = "2001-02-03T04:05:06+01:00"
            project.write_json(path, value)
        argv = ["librarian.py", "--recover-run", run.name, "--outdir", str(self.out),
                "--who", "Checker", "--reason", "Offline confirmation"]
        with patch.object(sys, "argv", argv), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertNotEqual(lib.main(), 0, "conflicting saved acquisition clocks must refuse confirmation")


class ChronologyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_fixture(self, ident, recorded, n):
        run = self.root / "runs" / ident
        project.write_json(run / "meta.json", {"recorded_at": recorded, "exploratory": False})
        project.write_json(run / "counts.json", {"A": {"x": n}})
        project.write_json(run / "records/A_x.json", [{"title": "Shared", "doi": "10.1234/shared"}])
        project.write_json(run / "queries.json", {"A": {"x": "same"}})
        project.write_json(run / "backends.json", {"x": {"request": {"url": "https://fixture.invalid", "params": {}}}})
        return run

    def test_dst_fold_orders_latest_discovery_and_count_comparisons(self):
        early = self.run_fixture("20261101T015500", "2026-11-01T01:55:00-04:00", 18)
        late = self.run_fixture("20261101T010500", "2026-11-01T01:05:00-05:00", 3)
        (self.root / "counts_history.csv").write_text("timestamp,block,backend,count,run_id\n" + "".join(
            f"{r.name},A,x,{n},{r.name}\n" for r, n in ((late, 3), (early, 18))))
        data = report.load_project(self.root, latest=True)
        self.assertEqual([m["id"] for m in data["members"]], [late.name])
        self.assertEqual(data["unique"][0]["first_seen"][:19], "2026-11-01 01:55:00")
        saved = report.load_run(late)
        self.assertEqual(report._drift(saved), [("A", 18, 3, early.name)])
        checklist = dict((num, val) for num, _, val in report._prisma_s_rows(saved, report.stats(saved)))
        self.assertIn("1 earlier run", checklist["12"])

    def test_opposite_offsets_keep_the_local_day_and_first_discovery(self):
        early = self.run_fixture("20260202T003000", "2026-02-02T00:30:00+09:00", 1)
        late = self.run_fixture("20260201T235900", "2026-02-01T23:59:00-03:00", 1)
        day = report.load_project(self.root, since="2026-02-01", until="2026-02-01")
        self.assertEqual([m["id"] for m in day["members"]], [late.name])
        self.assertEqual(day["provenance"]["10.1234/shared"]["first_member"], ("run", early.name))
        self.assertEqual(report.apply_filters(day, diff=True, since="2026-02-01", until="2026-02-01")["unique"], [])

    def test_ingest_preserves_the_offset_and_naive_legacy_history_is_labelled(self):
        # Fix the local acquisition clock, independently of the test runner zone.
        now = datetime.fromisoformat("2026-10-12T23:59:00-03:00")
        with patch.object(project, "datetime") as clock:
            clock.now.return_value.astimezone.return_value = now
            src = project.ingest(self.root, [], "Empty", method="database", reported_hits=0)
        self.assertEqual(src.get("recorded_local"), "2026-10-12T23:59:00-03:00")
        self.assertEqual(src["recorded_at"], "2026-10-13T02:59:00+00:00")
        folder = self.root / "manual/older"
        project.write_json(folder / "source.json", {"ingested": "2020-04-19 21:30:00"})
        project.write_json(folder / "records.json", [])
        history = project.history_entries(self.root, {}, {})
        event = next(e for e in history if e["target"] == "older")
        self.assertEqual(event["at"], "2020-04-19 21:30:00")
        self.assertEqual(event.get("recording_zone"), "timezone unknown")

    def test_member_merge_keeps_earliest_original_local_date_when_inputs_are_reversed(self):
        early = self.run_fixture("20260202T003000", "2026-02-02T00:30:00+09:00", 1)
        self.run_fixture("20260201T235900", "2026-02-01T23:59:00-03:00", 1)
        rows = [project.member_records(m)[0] for m in reversed(project.members(self.root))]
        merged, = project.merge(rows)
        self.assertEqual(merged["first_seen"], "2026-02-02 00:30:00")
        # Merging that projection again must preserve its earlier observation.
        later = dict(rows[0], member_date="2026-02-01 20:00:00", member_recorded_at="2026-02-01T23:00:00Z")
        again, = project.merge([merged, later])
        self.assertEqual(again["first_seen"], "2026-02-02 00:30:00")
        self.assertIn("x@" + early.name, again["found_by"])

    def test_pilot_context_and_strictly_earlier_instants(self):
        early = self.run_fixture("20261101T015500", "2026-11-01T05:55:00Z", 9)
        project.write_json(early / "meta.json", {"recorded_at": "2026-11-01T05:55:00Z", "exploratory": True})
        late = self.run_fixture("20261101T010500", "2026-11-01T06:05:00Z", 0)
        same = self.run_fixture("20261101T020500", "2026-11-01T02:05:00-04:00", 15)
        (self.root / "counts_history.csv").write_text("timestamp,block,backend,count,run_id\n" + "".join(
            f"{r.name},A,x,{n},{r.name}\n" for r, n in ((late, 0), (same, 15), (early, 9))))
        data = report.load_run(late)
        item = dict((n, val) for n, _, val in report._prisma_s_rows(data, report.stats(data)))["12"]
        self.assertIn("1 earlier run", item)
        self.assertIn("1 exploratory", item)
        self.assertEqual(lib._prev_counts(data["history"], late.name), ({"x": 9}, early.name))
        self.assertEqual(report._drift(data), [])

    def test_repeated_verification_freezes_both_file_versions_and_annotations(self):
        path = self.root / "screening.json"
        def cli(*args):
            with patch.object(sys, "argv", ["project.py", *args, "--outdir", str(self.root),
                                            "--who", "Reviewer", "--reason", "Compare source versions"]), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(project.main(), 0)
        for content in (b'{}', b'{"records_screened": 4}'):
            path.write_bytes(content)
            cli("verify-evidence", "screening.json")
        raw = json.loads((self.root / "project.json").read_bytes())
        first, last = [r for r in raw["history"] if r["action"] == "verification"]
        self.assertEqual(last["supersedes"], first["id"])
        for entry, expected in ((first, b'{}'), (last, b'{"records_screened": 4}')):
            self.assertEqual((self.root / "audit/blobs" / entry["after"]).read_bytes(), expected)
        for note in ("First check", "Second check"):
            cli("clarify", first["id"], note)
        notes = [e for e in json.loads((self.root / "project.json").read_bytes())["history"]
                 if e["action"] == "clarification"]
        self.assertEqual([(e["after"], e["target"], e["supersedes"]) for e in notes],
                         [(note, first["id"], None) for note in ("First check", "Second check")])

    def test_latest_standalone_report_without_project_module(self):
        early = self.run_fixture("20261101T015500", "2026-11-01T05:55:00Z", 2)
        late = self.run_fixture("20261101T010500", "2026-11-01T06:05:00Z", 1)
        for run in (early, late):
            project.write_json(run / "all_records.json", [])
        (self.root / "counts_history.csv").write_text("timestamp,block,backend,count,run_id\n" + "".join(
            f"{r.name},A,x,{n},{r.name}\n" for r, n in ((early, 2), (late, 1))))
        args = ["report.py", "--latest", "--outdir", str(self.root), "--format", "txt"]
        for runtime in (lib, None):
            with patch.object(report, "_project", None), patch.object(report, "_lib", runtime), \
                    patch.object(sys, "argv", args), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(report.main(), 0)
                data = report.load_run(late)
                item = dict((n, val) for n, _, val in report._prisma_s_rows(data, report.stats(data)))["12"]
                self.assertIn("1 earlier run", item)
            self.assertTrue((late / "report.txt").is_file())
            self.assertFalse((early / "report.txt").exists())

    def test_manual_correction_tie_uses_the_parsed_observation(self):
        now = datetime.fromisoformat("2026-01-02T12:00:00+00:00")
        item = self.root / "paper.json"
        project.write_json(item, [{"title": "Shared", "doi": "10.1234/shared"}])
        for field, stamp in (("recorded_at", "2026-01-02T12:00:00Z"),
                             ("ingested", "2026-01-02T08:00:00-04:00")):
            out = self.root / field
            with self.subTest(field=field), patch.object(project, "datetime") as clock, \
                    patch.object(project.uuid, "uuid4", side_effect=["9", "1"]):
                clock.now.return_value.astimezone.return_value = now
                original = project.ingest(out, [item], "Source")
                folder = out / "manual" / original["import_id"]
                original.pop("recorded_at")
                original.pop("recorded_local")
                original[field] = stamp
                project.write_json(folder / "source.json", original)
                correction = project.ingest(out, [item], supersedes=original["import_id"], who="Tester", reason="Review")
                self.assertEqual(correction.get("same_time_order"), 1)
                self.assertEqual(report.load_project(out)["provenance"]["10.1234/shared"]["first_member"],
                                 ("manual", original["import_id"]))

    def test_remerged_legacy_discovery_is_independent_of_input_order(self):
        paper = {"title": "Shared", "doi": "10.1234/shared"}
        legacy = dict(paper, member_date="2026-03-01", member_recorded_at="2026-03-01T00:00:00Z",
                      first_seen="2026-01-01")
        february = dict(paper, member_date="2026-02-01", member_recorded_at="2026-02-01T00:00:00Z")
        for rows in ([legacy, february], [february, legacy]):
            result, = project.merge(rows)
            self.assertEqual(result["first_seen"], "2026-01-01")
            self.assertNotIn("first_seen_at", result)

    def test_invalid_sibling_clock_keeps_other_sources_and_csv_rows(self):
        early = self.run_fixture("20261101T015500", "2026-11-01T05:55:00Z", 2)
        middle = self.run_fixture("20261101T015900", "", 7)
        late = self.run_fixture("20261101T010500", "2026-11-01T06:05:00Z", 1)
        for run in (early, middle, late):
            project.write_json(run / "all_records.json", [])
        (middle / "meta.json").write_text("{")
        project.write_json(middle / "state.json", {"started": "2026-11-01T06:00:00Z"})
        path = self.root / "counts_history.csv"
        path.write_text("timestamp,block,backend,count\n" + "".join(
            f"{r.name},A,x,{n}\n" for r, n in ((early, 2), (middle, 7), (late, 1))))
        for runtime in (lib, None):
            with self.subTest(runtime=runtime), patch.object(report, "_project", None), patch.object(report, "_lib", runtime):
                log = io.StringIO()
                args = ["report.py", "--latest", "--outdir", str(self.root), "--format", "txt"]
                with patch.object(sys, "argv", args), redirect_stderr(log), redirect_stdout(io.StringIO()):
                    self.assertEqual(report.main(), 0, log.getvalue())
                    data = report.load_run(late)
                self.assertTrue((late / "report.txt").exists())
                self.assertEqual(len(data["history"]), 3)
                affected = next(r for r in data["history"] if r["run_id"] == middle.name)
                self.assertTrue(affected["known_instant"])
                item = dict((n, val) for n, _, val in report._prisma_s_rows(data, report.stats(data)))["12"]
                self.assertIn("2 earlier run", item)
                self.assertIn(middle.name, log.getvalue())
                self.assertIn("meta.json", log.getvalue())

    def test_history_keeps_state_only_utc_separate_from_original_local_wall_time(self):
        run = self.root / "runs/20260201T235900"
        utc = "2026-02-02T02:59:00Z"
        project.write_json(run / "state.json", {"started": utc, "status": "running"})
        event, = [e for e in project.history_entries(self.root, {}, {}) if e["action"] == "search"]
        self.assertEqual((event["at"], event["recorded_local"], event["recording_zone"]),
                         (utc, "2026-02-01 23:59:00", "timezone unknown"))

    def test_stripped_single_run_displays_offset_or_uncertainty(self):
        run = self.run_fixture("20260201T235900", "2026-02-02T02:59:00Z", 1)
        project.write_json(run / "all_records.json", [])
        path = run / "meta.json"
        for local in ("2026-02-01T23:59:00-03:00", ""):
            meta = json.loads(path.read_bytes())
            meta.update(started="2026-02-01 23:59:00", recorded_local=local)
            project.write_json(path, meta)
            with self.subTest(local=local), patch.object(report, "_project", None), patch.object(report, "_lib", None):
                md = report.render_md(*report.build(report.load_run(run)))
                row = next(line for line in md.splitlines() if "Run started" in line)
                self.assertIn(local or "timezone unknown", row)

    def test_local_aware_legacy_import_supplies_its_own_instant(self):
        stamps = {"first": "2026-02-02T00:30:00+09:00", "second": "2026-02-01T23:59:00-03:00"}
        for name, stamp in stamps.items():
            folder = self.root / "manual" / name
            project.write_json(folder / "source.json", {"name": name, "ingested": stamp})
            project.write_json(folder / "records.json", [{"title": "Shared", "doi": "10.5555/shared"}])
        day = report.load_project(self.root, until="2026-02-01")
        self.assertEqual(day["unique"][0]["first_seen"], stamps["first"])
        self.assertIn("2026-02-01T23:59:00 -0300", project.status(self.root))

    def test_pending_wos_filters_by_original_recording_day(self):
        project.write_json(self.root / "manual_wos/counts.json", {"A": {"reported_hits": 13,
            "search_id": "session", "search_date": "2026-09-01", "recorded_local": "2026-10-12T23:59:00-03:00",
            "recorded_at": "2026-10-13T02:59:00Z"}})
        data = report.load_project(self.root, until="2026-10-12")
        self.assertEqual([(r["recorded_day"], r["recording_zone"], r["search_date"]) for r in data["pending_wos"]],
                         [("2026-10-12", "-0300", "2026-09-01")])


class ProgressTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_retained_bytes_for_distinct_workflow_records(self):
        for route in ("pdf", "openalex", "crossref"):
            sizes = []
            for n in (8, 16):
                root = self.root / (route + str(n))
                source = self.root / "input.json"
                rows = [dict(title=f"Study {i:03} " + (chr(65+i)*180), doi=f"10.5555/{i:03}",
                             is_oa=True, oa_pdf=f"https://papers.example/{i:03}.pdf") for i in range(n)]
                source.write_text(json.dumps(rows))
                project.ingest(root, [source], "Study")
                def response(url, **kwargs):
                    return Response(pdf(url.rsplit("/", 1)[-1]), url=url)
                def work(url, **kwargs):
                    if "crossref.org" in url:
                        if "filter=" in url:
                            return b'{"message":{"total-results":0,"items":[]}}'
                        doi = unquote(urlsplit(url).path).split("/works/")[1]
                        return json.dumps({"message": {"DOI": doi, "title": [rows[int(doi.split("/")[-1])]["title"]]}}).encode()
                    doi = unquote(url).split("doi:")[-1].split("?")[0]
                    return json.dumps({"doi": doi, "display_name": rows[int(doi.split("/")[-1])]["title"],
                                       "is_retracted": False}).encode()
                with patch.object(audit.os, "fsync"), patch.object(pdf_downloads, "_open", side_effect=response), \
                        patch.object(lib, "_get", side_effect=work), patch.object(doi_verification.time, "sleep"):
                    state = (pdf_downloads.download(root, limit=n) if route == "pdf"
                             else doi_verification.verify(root, [route], limit=n))
                self.assertEqual(state["status"], "complete")
                self.assertEqual([r["status"] for r in state["records"]],
                                 ["downloaded" if route == "pdf" else "observed"] * n)
                manifest = (root / "pdfs/downloads" / state["id"] / "state.json" if route == "pdf"
                            else root / "verification" / state["id"] / "artifact.json")
                self.assertEqual(json.loads(manifest.read_bytes()), state)
                if route == "crossref":
                    pages = [json.loads(p.read_bytes()) for p in (manifest.parent / "pages").glob("*.json")]
                    self.assertEqual(sorted(p["phase"] for p in pages), ["metadata"] * n + ["notices"] * n)
                sizes.append(sum(f.stat().st_size for f in (root / "audit").rglob("*") if f.is_file()))
            with self.subTest(route=route, sizes=sizes):
                self.assertLess(sizes[1], sizes[0] * 2.65)

    def test_noop_checkpoint_preserves_unspent_credit(self):
        target = self.root / "artifact.json"
        budget = audit.ProgressBudget()
        for i in range(35):
            value = {"status": "running", "records": [{"key": "a", "value": i}, {"key": "b", "title": "x" * 800}]}
            for _ in range(2):
                receipt = audit.progress_write(self.root, target, value, "progress", "A", "Check", budget=budget)
            if i and (self.root / "audit/blobs" / receipt["after"]).exists():
                return
        self.fail("idempotent updates between real changes prevented every periodic full checkpoint")

    def test_recurring_projection_cannot_repeatedly_spend_checkpoint_credit(self):
        target = self.root / "artifact.json"
        self.assertTrue(hasattr(audit, "ProgressBudget"), "new delta bytes pay for periodic full checkpoints")
        budget = audit.ProgressBudget()
        def save(n):
            value = {"status": "running", "records": [{"key": i, "title": str(i) * 500, "n": n if i == 0 else 0}
                                                     for i in range(5)]}
            return audit.progress_write(self.root, target, value, "progress", "A", "Observation", budget=budget)["after"]
        initial = save(0)
        recurring = None
        for n in range(1, 30):
            previous = recurring
            recurring = save(n)
            if (self.root / "audit/blobs" / recurring).is_file():
                break
        else:
            self.fail("expected a periodic full checkpoint")
        self.assertNotEqual(initial, recurring)
        for other in (101, 102, 103, 104):
            self.assertEqual(save(n - 1), previous)
            new = save(other)
            self.assertTrue((self.root / "audit/progress" / new / "recipe.json").is_file())

    def test_interrupt_after_projection_and_unchanged_recovery(self):
        path = self.root / "verification/test/artifact.json"
        value = {"records": [{"v": "selection" * 500}, {"v": 1}], "status": "running"}
        self.assertTrue(hasattr(audit, "progress_write"), "pending progress needs verified content")
        def save():
            return audit.progress_write(self.root, path, value, "check", "Reviewer", "Observation")
        save()
        value["records"][1]["v"] = 2
        with patch.object(Path, "replace", side_effect=OSError("receipt interruption")), self.assertRaises(OSError):
            save()
        pending, = audit.stored_events(self.root, groups=("pending",))
        self.assertEqual(pending["status"], "applied")
        self.assertEqual(audit.progress_bytes(self.root, pending["after"]), path.read_bytes())
        original = save()
        real = audit._atomic
        with patch.object(audit, "_atomic") as write:
            def interrupt(p, data):
                if p == path:
                    raise KeyboardInterrupt
                real(p, data)
            write.side_effect = interrupt
            with self.assertRaises(KeyboardInterrupt):
                save()
        entry, = audit.stored_events(self.root, groups=("pending",))
        self.assertEqual((entry["before"], entry["after"], entry["status"]),
                         (original["after"], original["after"], "unchanged; publication unknown"))

    def test_progress_reconstructs_interrupted_versions_and_rejects_damaged_proof(self):
        path = self.root / "verification/id/artifact.json"
        states = [{"records": [{"title": "kept" * 500, "value": n}], "status": "running"} for n in (1, 2)]
        # Modify one of many rows, keeping the delta smaller than a checkpoint.
        for value in states:
            value["records"].extend([{"title": "unchanged" * 500}] * 4)
        audit.versioned_write(self.root, path, states[0], "old_checkpoint", "A", "First")
        self.assertTrue(hasattr(audit, "progress_write"), "workflow progress must have reconstructible revision proof")
        old = path.read_bytes()
        atomic = audit._atomic
        def interrupt(target, data):
            if target == path:
                raise KeyboardInterrupt
            atomic(target, data)
        with patch.object(audit, "_atomic", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            audit.progress_write(self.root, path, states[1], "checkpoint", "B", "Next")
        pending, = audit.stored_events(self.root, groups=("pending",))
        self.assertEqual(pending["status"], "not applied")
        self.assertEqual(audit.progress_bytes(self.root, pending["before"]), old)
        after = audit.progress_bytes(self.root, pending["after"])
        self.assertEqual(json.loads(after), states[1])
        self.assertEqual(hashlib.sha256(after).hexdigest(), pending["after"])
        audit.progress_write(self.root, path, states[1], "checkpoint", "C", "Retry")
        self.assertEqual(path.read_bytes(), after)
        recipe = self.root / "audit/progress" / pending["after"] / "recipe.json"
        original = json.loads(recipe.read_bytes())
        for change in ({"version": True}, {"parent": pending["after"]}, {"parent": "f" * 64},
                       {"parent": "../other"}, {"rows": [[-1, {}]]}, {"rows": [[0, {"value": 3}]]}):
            with self.subTest(change=change):
                project.write_json(recipe, dict(original, **change))
                with self.assertRaises(ValueError):
                    audit.progress_bytes(self.root, pending["after"])
        project.write_json(recipe, original)
        (self.root / "audit/blobs" / pending["before"]).write_bytes(b"damaged base")
        with self.assertRaisesRegex(ValueError, "checksum"):
            audit.progress_bytes(self.root, pending["after"])

    def test_empty_destination_is_preserved_and_concurrent_writers_reuse_one_recipe(self):
        paths = [self.root / "verification" / str(i) / "artifact.json" for i in (1, 2)]
        def save(path, value):
            return audit.progress_write(self.root, path, value, "checkpoint", "Observer", "Test")
        for i, path in enumerate(paths):
            save(path, {"records": [{"x": i}], "status": "running"})
        shared = {"records": [{"x": 4}], "status": "running"}
        raw = json.dumps(shared, indent=2).encode()
        digest = hashlib.sha256(raw).hexdigest()
        proof = self.root / "audit/progress" / digest
        proof.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "missing"):
            save(paths[0], shared)
        self.assertEqual(list(proof.iterdir()), [])
        proof.rmdir()  # Remove the synthetic damaged directory for the concurrency control.
        ready = Barrier(2)
        rename = Path.rename
        def publish(source, dest):
            if dest == proof:
                ready.wait(timeout=10)
            return rename(source, dest)
        with patch.object(Path, "rename", publish), ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(lambda p: save(p, shared), paths))
        self.assertEqual([r["after"] for r in receipts], [digest, digest])
        self.assertEqual([p.read_bytes() for p in paths], [raw, raw])
        self.assertEqual(audit.progress_bytes(self.root, digest), raw)
        self.assertIn(json.loads((proof / "recipe.json").read_bytes())["parent"], [r["before"] for r in receipts])

    def test_progress_directory_symlink_rejected_before_contact(self):
        src = self.root / "input.json"
        src.write_text('[{"title": "Study", "doi": "10.1234/test", "is_oa": true, "oa_pdf": "https://papers.example/p.pdf"}]')
        root = self.root / "study"
        project.ingest(root, [src])
        external = self.root / "external"
        external.mkdir()
        (root / "audit").mkdir(exist_ok=True)
        try:
            (root / "audit/progress").symlink_to(external, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        with patch.object(lib, "_get", side_effect=AssertionError("unexpected DOI request")), \
                patch.object(pdf_downloads, "_open", side_effect=AssertionError("unexpected PDF request")):
            for action in (lambda: pdf_downloads.download(root), lambda: doi_verification.verify(root, ["crossref"])):
                with self.assertRaisesRegex(ValueError, "symlink"):
                    action()
        self.assertEqual(list(external.iterdir()), [])



if __name__ == "__main__":
    unittest.main()
