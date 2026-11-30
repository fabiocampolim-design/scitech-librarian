"""Offline regression tests for archive identity and count history."""
import csv
import io
import json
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


if __name__ == "__main__":
    unittest.main()
