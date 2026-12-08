# SPDX-License-Identifier: Apache-2.0
"""Offline regression tests for archive identity and count history."""
import csv
import io
import json
import shutil
import subprocess
import time
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian as lib
import project
import report

STAMP = "20261130T143205"
DATE = "2026-11-30 14:32:05"
IDS = [STAMP + "-00000000-0000-4000-8000-%012d" % i for i in range(3)]


def dump(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def record(title):
    return dict(title=title, year="2020", doi="", journal="Journal", authors=["A Smith"],
                url="", abstract="", cited_by=1)


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.queries = self.out / "input.json"
        dump(self.queries, {b: {"groups": [[b]]} for b in ("A", "B")})

    def search(self, fetch):
        argv = ["librarian.py", "--outdir", str(self.out), "--queries", str(self.queries),
                "--blocks", "A", "--backends", "openalex", "--no-report"]
        backend = (fetch, lambda groups, block: groups[0][0], None)
        with patch.object(sys, "argv", argv), patch.dict(lib.BACKENDS, openalex=backend), \
                patch.object(lib, "OUTDIR", self.out), redirect_stdout(io.StringIO()), \
                redirect_stderr(io.StringIO()) as err:
            try:
                return lib.main(), err.getvalue()
            finally:
                project.close_logging(lib.logging.getLogger("librarian"))


class RunIdentityTests(Fixture):
    def test_exclusive_reservation_retries_only_colliding_id(self):
        occupied = self.out / "runs" / IDS[0]
        occupied.mkdir(parents=True)
        sentinel = occupied / "counts.json"
        sentinel.write_bytes(b"prior evidence")
        with patch.object(lib.uuid, "uuid4", side_effect=[UUID(x[16:]) for x in IDS]):
            a = lib.reserve_run(self.out, STAMP)
            b = lib.reserve_run(self.out, STAMP)
        self.assertEqual([a.name, b.name], IDS[1:])
        self.assertEqual(sentinel.read_bytes(), b"prior evidence")

    def test_reservation_failure_precedes_fetch(self):
        fetch = Mock()
        with patch.object(lib, "reserve_run", side_effect=PermissionError("test/runs")):
            status, err = self.search(fetch)
        self.assertNotEqual(status, 0)
        self.assertIn("test/runs", err)
        fetch.assert_not_called()

    def test_standalone_search_retains_provenance(self):
        with patch.dict(sys.modules, {"project": None}):
            status, err = self.search(lambda q, n: (1, [record("standalone")]))
        self.assertEqual(status, 0, err)
        run, = (self.out / "runs").iterdir()
        saved, = read(run / "all_records.json")
        self.assertEqual(saved["first_seen"], read(run / "meta.json")["started"])
        self.assertEqual(saved["found_by"], ["openalex@" + run.name])

    def test_python_driver_blank_rows_are_preserved_as_evidence(self):
        rows = [dict(record(""), year="", journal="", authors=[]), record("Valid")]
        status, err = self.search(lambda q, want: (2, rows))
        self.assertEqual(status, 1, err)
        run, = (self.out / "runs").iterdir()
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], rows)
        self.assertEqual([r["title"] for r in read(run / "all_records.json")], ["Valid"])
        self.assertIn("row 1: no bibliographic fields", read(run / "errors.json")["A"]["openalex"]["message"])

    def test_standalone_driver_preserves_negative_citation_observation(self):
        rows = [dict(record("Unknown"), cited_by="-1"), dict(record("Zero"), cited_by=0)]
        missing = record("Unreported")
        del missing["cited_by"]
        rows.append(missing)
        with patch.dict(sys.modules, {"project": None}):
            status, err = self.search(lambda q, want: (3, rows))
        self.assertEqual(status, 1, err)
        run, = (self.out / "runs").iterdir()
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], rows)
        refs = read(run / "all_records.json")
        self.assertEqual([(r["title"], r.get("cited_by")) for r in refs],
                         [("Zero", 0), ("Unknown", None), ("Unreported", None)])

    def test_paged_driver_keeps_its_raw_response_for_a_blank_row(self):
        response = {"provider_rows": [{"cited": 3}]}
        @lib._paged_backend
        def fetch(query, want):
            yield lib.ProviderPage(1, [dict(record(""), year="", journal="", authors=[])], response)
        status, err = self.search(fetch)
        self.assertEqual(status, 1, err)
        run, = (self.out / "runs").iterdir()
        page, = (run / "pages").rglob("*.json")
        self.assertEqual(read(page)["response"], response)
        self.assertEqual(read(run / "all_records.json"), [])

    def test_full_run_provenance_and_clock(self):
        status, err = self.search(lambda q, want: (1, [record("saved")]))
        self.assertEqual(status, 0, err)
        run, = (self.out / "runs").iterdir()
        meta = read(run / "meta.json")
        self.assertEqual(UUID(run.name[16:]).version, 4)
        self.assertEqual(meta["run_id"], run.name)
        self.assertEqual(meta["stamp"], run.name[:15])
        self.assertIn(run.name, (run / "run.log").read_text(encoding="utf-8"))
        for file in ("records/A_openalex.json", "all_records.json"):
            saved, = read(run / file)
            self.assertEqual(saved["member"], run.name)
            self.assertEqual(saved["member_date"], meta["started"])
        self.assertEqual(saved["found_by"], ["openalex@" + run.name])
        self.assertEqual(saved["first_seen"], meta["started"])


class ArchiveReaderTests(Fixture):
    def setUp(self):
        super().setUp()
        self.legacy = "20251130T143205"
        for ident in [self.legacy] + IDS:
            run = self.out / "runs" / ident
            run.mkdir(parents=True)
            dump(run / "counts.json", {"A": {"x": 99}})
            if ident != self.legacy:
                dump(run / "meta.json", {"run_id": ident, "stamp": STAMP})
        (self.out / "runs" / "20990101T000000").mkdir()
        self.table = self.out / "counts_history.csv"
        with self.table.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([["timestamp", "block", "backend", "count", "run_id"],
                                     [self.legacy, "A", "x", 1, self.legacy]] +
                                    [[STAMP, "A", "x", i + 3, ident] for i, ident in enumerate(IDS)])

    def test_full_identity_dates_and_both_latest_modes(self):
        legacy = self.out / "runs" / self.legacy
        self.assertEqual(report.load_run(legacy)["meta"]["started"], "2025-11-30 14:32:05")
        data = report.load_run(self.out / "runs" / IDS[0])
        self.assertEqual(data["stamp"], IDS[0])
        self.assertEqual(data["meta"]["started"], DATE)
        self.assertEqual([m["id"] for m in project.members(self.out)], [self.legacy] + IDS)
        manual = self.out / "manual" / "expert"
        manual.mkdir(parents=True)
        dump(manual / "records.json", [])
        dump(manual / "source.json", {"ingested": DATE})
        self.assertEqual(report.load_project(self.out, latest=True)["members"][0]["id"], "expert")
        self.assertEqual(report.load_project(self.out, latest=True, sources="auto")["members"][0]["id"], IDS[-1])
        proc = subprocess.run([sys.executable, str(ROOT / "report.py"), "--latest", "--outdir", str(self.out)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(IDS[-1], (self.out / "runs" / IDS[-1] / "report.md").read_text(encoding="utf-8"))

    def test_history_only_compares_strictly_earlier_and_separates_peers(self):
        data = report.load_run(self.out / "runs" / IDS[0])
        self.assertEqual(lib._prev_counts(data["history"], IDS[0]), ({"x": 1}, self.legacy))
        self.assertEqual(lib._prev_counts(data["history"], "20270101T000000"), ({"x": 5}, IDS[-1]))
        self.assertEqual(report._drift(data), [])  # Legacy counts alone do not identify the exact query.
        for archive in (data["run"], self.out / "runs" / self.legacy):
            dump(archive / "queries.json", {"A": {"x": "same query"}})
            dump(archive / "backends.json", {"x": {"request": {"url": "https://fixture.invalid/search", "params": {"q": "{q}"}}}})
        self.assertEqual(report._drift(report.load_run(data["run"])), [])  # Purpose is still unknown.
        dump(self.out / "runs" / self.legacy / "meta.json", {"exploratory": False})
        current_meta = data["run"] / "meta.json"
        dump(current_meta, dict(read(current_meta), exploratory=False))
        self.assertEqual(report._drift(report.load_run(data["run"])), [("A", 1, 99, self.legacy)])
        report.write_reports(data["run"], "full", ["md"])
        md = (data["run"] / "report.md").read_text(encoding="utf-8")
        self.assertIn("1 earlier run(s)", md)
        for ident, value in zip([self.legacy] + IDS, [1, 3, 4, 5]):
            self.assertIn(f"| {ident} | {value} |", md)
        self.assertFalse(report._drift(report.load_run(self.out / "runs" / self.legacy)))

    def test_checklist_distinguishes_unavailable_history_and_same_second_peers(self):
        run = self.out / "runs" / IDS[-1]
        header, _, *peers = self.table.read_text(encoding="utf-8").splitlines()
        for contents, expected in (("damaged", "Count history unavailable"),
                                   ("\n".join([header] + peers), "No strictly earlier start is recorded")):
            self.table.write_text(contents + "\n", encoding="utf-8")
            report.write_reports(run, "full", ["md"])
            item = next(line for line in (run / "report.md").read_text(encoding="utf-8").splitlines()
                        if line.startswith("| 12 |"))
            self.assertIn(expected, item)

    def test_partial_or_different_provider_sets_do_not_establish_drift(self):
        run = self.out / "runs" / IDS[0]
        for new_counts in ({"x": 1, "y": "ERR"}, {"x": 1}, {"x": 1, "z": 0}):
            dump(run / "counts.json", {"A": new_counts})
            with self.table.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows([["timestamp", "block", "backend", "count", "run_id"],
                                         [self.legacy, "A", "x", 1, self.legacy],
                                         [self.legacy, "A", "y", 9, self.legacy]] +
                                        [[STAMP, "A", k, v, run.name] for k, v in new_counts.items()])
            data = report.load_run(run)
            with self.subTest(new_counts=new_counts):
                self.assertEqual(report._drift(data), [])
                if "ERR" in new_counts.values():
                    report.write_reports(run, "full", ["md"])
                    md = (run / "report.md").read_text(encoding="utf-8")
                    self.assertIn(f"| {run.name} | Incomplete |", md)

    def test_legacy_inspection_only_normalizes_in_memory(self):
        self.table.write_bytes(b"timestamp,block,backend,count\r\n20251130T143205,A,x,1\r\n")
        before = self.table.read_bytes()
        data = report.load_run(self.out / "runs" / self.legacy)
        self.assertEqual(data["history"][0]["run_id"], self.legacy)
        self.assertEqual(self.table.read_bytes(), before)
        self.assertFalse((data["run"] / "meta.json").exists())


# Execute the script as __main__; only the clock and HTTP transport are replaced.
SEARCH_CHILD = """
import io, json, runpy, sys, time, urllib.request
from pathlib import Path
from unittest.mock import patch

script, block, root = sys.argv[1:4]
sys.argv = [script] + sys.argv[4:]
root = Path(root)
clock = time.mktime(time.strptime("20261130T143205", "%Y%m%dT%H%M%S"))

def response(req, **kwargs):
    (root / ("ready-" + block)).touch()
    if block == "A":
        deadline = time.monotonic() + 12
        while not (root / "release-A").exists():
            if time.monotonic() > deadline:
                raise SystemExit("timed out waiting for B")
            time.sleep(.02)
    data = {"meta": {"count": 1 if block == "A" else 9},
            "results": [{"display_name": "paper " + block, "publication_year": 2020}]}
    return io.BytesIO(json.dumps(data).encode())

with patch.object(time, "time", return_value=clock), patch.object(urllib.request.OpenerDirector, "open", lambda self, *a, **kw: response(*a, **kw)):
    runpy.run_path(script, run_name="__main__")
"""


class ConcurrentCliTests(Fixture):
    def launch(self, block):
        args = [sys.executable, "-c", SEARCH_CHILD, str(ROOT / "librarian.py"), block,
                str(self.out), "--outdir", str(self.out), "--queries", str(self.queries),
                "--backends", "openalex", "--blocks", block]
        if block == "B":
            args.append("--counts-only")
        child = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def close():
            if child.poll() is None:
                child.kill()
            child.communicate()
        self.addCleanup(close)
        return child

    def finish(self, child):
        stdout, stderr = child.communicate(timeout=20)
        self.assertEqual(child.returncode, 0, stdout + stderr)

    def test_simultaneous_starts_reverse_completion_and_project_move(self):
        first = self.launch("A")
        deadline = time.monotonic() + 10
        while not (self.out / "ready-A").exists():
            if first.poll() is not None or time.monotonic() > deadline:
                self.fail("A never reached the provider: " + str(first.poll()))
            time.sleep(.02)
        self.finish(self.launch("B"))
        (self.out / "release-A").touch()
        self.finish(first)
        runs = sorted((self.out / "runs").iterdir())
        self.assertEqual(len(runs), 2)
        by_block = {read(run / "meta.json")["blocks"][0]: run for run in runs}
        a, b = by_block["A"], by_block["B"]
        for block, run, total in (("A", a, 1), ("B", b, 9)):
            self.assertEqual(run.name[:15], STAMP)
            self.assertEqual(read(run / "counts.json"), {block: {"openalex": total}})
            self.assertEqual(list(read(run / "queries.json")), [block])
            self.assertIn(run.name, (run / "report.md").read_text(encoding="utf-8"))
        self.assertEqual(read(a / "records" / "A_openalex.json")[0]["member"], a.name)
        self.assertEqual(list((b / "records").iterdir()), [])
        with (self.out / "counts_history.csv").open(encoding="utf-8", newline="") as f:
            self.assertEqual([row["run_id"] for row in csv.DictReader(f)], [b.name, a.name])

        legacy = self.out / "runs" / "20200101T000000"
        legacy.mkdir()
        dump(legacy / "counts.json", {"A": {"openalex": 0}})
        dump(self.out / "project.json", {"labels": {legacy.name: "Original search"}, "exclude": [b.name]})
        with tempfile.TemporaryDirectory() as moved:
            copy = shutil.copytree(self.out, Path(moved) / "relocated")
            for root in (self.out, copy):
                data = report.load_project(root)
                self.assertEqual([m["id"] for m in data["members"]], [legacy.name, a.name])
                self.assertEqual(data["members"][0]["label"], "Original search")
                self.assertEqual(data["unique"][0]["found_by"], ["openalex@" + a.name])
                self.assertEqual(report.load_project(root, latest=True)["members"][0]["id"], a.name)


class HistoryPublicationTests(Fixture):
    def archive(self, ident, counts=None):
        run = self.out / "runs" / ident
        run.mkdir(parents=True)
        dump(run / "meta.json", {"run_id": ident, "stamp": ident[:15],
                                 "blocks": ["A", "B"], "backends": ["x", "y"]})
        dump(run / "counts.json", {"A": {"x": 42}} if counts is None else counts)
        return run

    @property
    def hist(self):
        return self.out / "counts_history.csv"

    def rows(self):
        with self.hist.open(encoding="utf-8", newline="") as f:
            return list(csv.reader(f))

    def test_migrate_losslessly_and_recover_twice_offline(self):
        old = [["20250101T100000", "B", "x", val] for val in ("ERR", "", "42")]
        with self.hist.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([["timestamp", "block", "backend", "count"]] + old)
        run = self.archive(IDS[1])
        files = {p.name: p.read_bytes() for p in run.iterdir()}
        for _ in range(2):
            cli = subprocess.run([sys.executable, str(ROOT / "librarian.py"), "--publish-history",
                                  str(run), "--queries", "missing-file"], capture_output=True, text=True)
            self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(self.rows(), [["timestamp", "block", "backend", "count", "run_id"]] +
                         [r + [r[0]] for r in old] +
                         [[STAMP, "A", "x", "42", IDS[1]], [STAMP, "A", "y", "", IDS[1]]])
        self.assertEqual({p.name: p.read_bytes() for p in run.iterdir()}, files)
        self.assertEqual(list(run.parent.iterdir()), [run])

    def test_failed_replace_malformed_history_and_conflicts_preserve_evidence(self):
        run = self.archive(IDS[1])
        for data in (b"", b"unrelated,header\n", b"timestamp,block,backend,count\nx,A\n",
                     b'timestamp,block,backend,count\n"unfinished\n'):
            self.hist.write_bytes(data)
            with self.assertRaises(ValueError):
                lib.publish_run_history(run)
            self.assertEqual(self.hist.read_bytes(), data)
        self.hist.unlink()
        lib.publish_run_history(run)
        before = self.hist.read_bytes()
        second = self.archive(IDS[2])
        with patch.object(lib.os, "replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                lib.publish_run_history(second)
        self.assertEqual(self.hist.read_bytes(), before)
        lib.publish_run_history(second)
        self.assertEqual(len(self.rows()), 5)
        before = self.hist.read_bytes()
        dump(run / "counts.json", {"A": {"x": 43}})
        with self.assertRaisesRegex(ValueError, "conflict"):
            lib.publish_run_history(run)
        self.assertEqual(self.hist.read_bytes(), before)

    def test_replay_with_full_install_and_invalid_backend_overlay(self):
        tools = self.out / "tools"
        tools.mkdir()
        for src in ROOT.glob("*.py"):
            shutil.copyfile(src, tools / src.name)
        (self.out / "backends.json").write_text("malformed", encoding="utf-8")
        run = self.archive(IDS[0])
        proc = subprocess.run([sys.executable, str(tools / "librarian.py"), "--publish-history", str(run)],
                              cwd=self.out, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.rows()[1][-1], run.name)

    def test_impossible_timestamp_leaves_legacy_history_intact(self):
        run = self.archive(IDS[0])
        for stamp in ("20260231T143205", "20261130T246199", "20261130T144799"):
            before = f"timestamp,block,backend,count\n{stamp},A,x,70\n".encode()
            self.hist.write_bytes(before)
            with self.assertRaisesRegex(ValueError, "timestamp"):
                lib.publish_run_history(run)
            self.assertEqual(self.hist.read_bytes(), before)

    def test_other_run_conflicts_block_publication(self):
        first, second = [self.archive(ident) for ident in IDS[:2]]
        lib.publish_run_history(first)
        with self.hist.open("a", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow([STAMP, "A", "x", "99", first.name])
        before = self.hist.read_bytes()
        with self.assertRaisesRegex(ValueError, "conflict|duplicate"):
            lib.publish_run_history(second)
        self.assertEqual(self.hist.read_bytes(), before)

    @unittest.skipIf(sys.platform == "win32", "POSIX file permissions")
    def test_migration_preserves_existing_history_permissions(self):
        self.hist.write_bytes(b"timestamp,block,backend,count\n")
        self.hist.chmod(0o640)
        lib.publish_run_history(self.archive(IDS[0]))
        self.assertEqual(self.hist.stat().st_mode & 0o777, 0o640)

    def test_concurrent_first_publications_after_writer_termination(self):
        runs = [self.archive(ident) for ident in IDS]
        lock_code = ("import librarian, sys; from pathlib import Path; "
                     "with_lock = librarian._history_lock(Path(sys.argv[1])); "
                     "with_lock.__enter__(); print('locked', flush=True); input()")
        with subprocess.Popen([sys.executable, "-c", lock_code, str(self.hist)], cwd=ROOT,
                              stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True) as holder:
            try:
                self.assertEqual(holder.stdout.readline().strip(), "locked")
            finally:
                holder.kill()
        writers = [subprocess.Popen([sys.executable, str(ROOT / "librarian.py"), "--publish-history",
                                     str(run)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                   for run in runs]
        try:
            for writer in writers:
                _, err = writer.communicate(timeout=20)
                self.assertEqual(writer.returncode, 0, err)
        finally:
            for writer in writers:
                if writer.poll() is None:
                    writer.kill()
                writer.communicate()
        rows = self.rows()
        self.assertEqual(len(rows), 7)
        self.assertEqual(sorted(r[-1] for r in rows[1:]), sorted(IDS * 2))

    def test_search_finalized_when_publication_fails(self):
        self.hist.write_bytes(b"malformed\n")
        code, err = self.search(lambda q, n: (1, [record("retrieved")]))
        self.assertNotEqual(code, 0)
        self.assertIn("--publish-history", err)
        run, = (self.out / "runs").iterdir()
        for file in ("run.log", "meta.json", "queries.json", "counts.json", "all_records.json"):
            self.assertTrue((run / file).is_file(), file)
        self.assertEqual(self.hist.read_bytes(), b"malformed\n")


if __name__ == "__main__":
    unittest.main()
