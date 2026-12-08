# SPDX-License-Identifier: Apache-2.0
"""Offline audit of acquisition, journal metrics and enrichment through their public interfaces."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journals
import librarian
import project
import test_project_acquisition as acquisition


class OperationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name)

    def cli(self, script, *args, stdin=None):
        result = subprocess.run([sys.executable, str(ROOT / script), *map(str, args), "--outdir", str(self.out)],
                                input=stdin, capture_output=True, text=True, cwd=self.out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def history(self):
        return json.loads(self.cli("project.py", "history", "--json"))

    def test_wos_search_operator_is_distinct_from_the_person_archiving_the_export(self):
        queries = self.out / "queries.json"
        queries.write_text(json.dumps({"A": {"groups": [["stars"]]}}))
        self.cli("wos_manual.py", "walk", "--queries", queries, "--who", "Ana", "--reason", "Protocol search",
                 stdin="\n1\n2026-11-01\n")
        counts = self.out / "manual_wos" / "counts.json"
        session = json.loads(counts.read_text())["A"]
        self.assertEqual((session["who"], session["reason"]), ("Ana", "Protocol search"))
        (self.out / "manual_wos/ris/A.ris").write_text("TY  - JOUR\nTI  - Paper\nER  -\n")
        self.cli("wos_manual.py", "ingest", "--search-id", session["search_id"],
                 "--who", "Bia", "--reason", "Received export")
        src, = (self.out / "manual").glob("*/source.json")
        source = json.loads(src.read_text())
        self.assertEqual((source["acquisition_id"], source["who"], source["reason"]),
                         (session["search_id"], "Bia", "Received export"))
        entries = self.history()
        self.assertTrue(any(e["who"] == "Ana" and e["reason"] == "Protocol search" for e in entries))
        self.assertTrue(any(e["who"] == "Bia" and e["reason"] == "Received export" for e in entries))
        self.cli("wos_manual.py", "ingest", "--search-id", session["search_id"],
                 "--who", "Chen", "--reason", "Verify registered export")
        reused, = [e for e in self.history() if e["action"] == "wos_import_reused"]
        self.assertEqual((reused["who"], reused["reason"], reused["target"]),
                         ("Chen", "Verify registered export", source["import_id"]))
        self.assertEqual(reused["evidence"]["acquisition_id"], session["search_id"])
        self.assertEqual(list((self.out / "manual").glob("*/source.json")), [src])
        self.assertEqual(json.loads(src.read_text()), source)

    def test_lone_search_script_under_its_old_name_keeps_identity_and_source_fingerprint(self):
        script = self.out / "litscan.py"
        shutil.copyfile(ROOT / "librarian.py", script)
        queries = self.out / "queries.json"
        queries.write_text('{"A":{"groups":[["stars"]]}}')
        runner = """
import io, runpy, sys, urllib.request
sys.argv = sys.argv[1:]
urllib.request.OpenerDirector.open = lambda self, *a, **kw: io.BytesIO(b'{"response":{"numFound":0,"docs":[]}}')
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        cmd = [sys.executable, "-I", "-c", runner, str(script), "--outdir", str(self.out), "--queries",
               str(queries), "--backends", "ads", "--no-report", "--who", "Reviewer", "--reason", "Repeat"]
        fingerprints = []
        for i in range(2):
            before = set((self.out / "runs").glob("*"))
            proc = subprocess.run(cmd, cwd=self.out, env=dict(os.environ, ADS_TOKEN="fixture"), capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run, = set((self.out / "runs").glob("*")) - before
            meta = json.loads((run / "meta.json").read_bytes())
            self.assertEqual((meta["who"], meta["reason"], meta["status"]), ("Reviewer", "Repeat", "complete"))
            fingerprints.append(meta["source_sha256"])
            if i == 0:
                with script.open("ab") as f:
                    f.write(b"\n# locally modified installation\n")
        self.assertNotEqual(*fingerprints)

    def test_metric_import_preserves_both_observations_and_identifies_its_source(self):
        file = self.out / "metrics.csv"
        original = b"title,value,internal_notes\nPhysics,4,fixture-private-column\n"
        revised = b"title,value,internal_notes\nPhysics,7,fixture-private-column\n"
        for data, person in ((original, "Ana"), (revised, "Bia")):
            file.write_bytes(data)
            self.cli("journals.py", "import-csv", file, "--provider", "custom", "--year", "2025",
                     "--name-col", "title", "--value-col", "value", "--who", person, "--reason", "Release " + person)
        first, second = [e for e in self.history() if e["action"] == "journal_metrics"]
        self.assertEqual([first["who"], second["who"]], ["Ana", "Bia"])
        for e, data, value in ((first, original, 4), (second, revised, 7)):
            digest = hashlib.sha256(data).hexdigest()
            self.assertIn(digest, json.dumps(e["evidence"]))
            snapshot = json.loads((self.out / "audit/blobs" / e["after"]).read_bytes())
            venue, = snapshot.values()
            self.assertEqual(venue["metrics"]["custom"]["2025"], value)
        self.assertEqual(first["after"], second["before"])
        self.assertNotEqual(first["after"], second["after"])
        for blob in (self.out / "audit/blobs").iterdir():
            self.assertNotIn(b"fixture-private-column", blob.read_bytes())

    def test_journal_response_credentials_do_not_enter_versioned_snapshots(self):
        secret = "fixture-private-key"
        response = {"id": f"https://openalex.org/S1?api_key={secret}", "summary_stats": {"h_index": 3}}
        with patch.dict(os.environ, OPENALEX_API_KEY=secret), patch.object(journals.time, "sleep"), \
                patch.object(journals, "_venues", return_value=[("Physics", [])]), \
                patch.object(journals, "fetch_openalex", return_value=response):
            journals.fetch(self.out, ["openalex"], who="Ana", reason="Verify journal")
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotIn(secret.encode(), path.read_bytes(), path)

    def test_journal_fetch_checkpoints_retain_the_attribution_before_interruption(self):
        def response(name, issns):
            if name == "Journal 26":
                raise KeyboardInterrupt()
            return {"summary_stats": {"2yr_mean_citedness": 2}}
        with patch.dict(os.environ, LIBRARIAN_ACTOR="Ana", LIBRARIAN_REASON="Refresh for review"), \
                patch.object(journals, "_venues", return_value=[(f"Journal {i}", []) for i in range(1, 27)]), \
                patch.object(journals, "fetch_openalex", side_effect=response), patch.object(journals.time, "sleep"):
            with self.assertRaises(KeyboardInterrupt):
                journals.fetch(self.out, ["openalex"])
        self.assertEqual(len(journals.load_store(self.out)), 25)
        event, = [e for e in self.history() if e["action"] == "journal_metrics"]
        self.assertEqual((event["who"], event["reason"]), ("Ana", "Refresh for review"))

    def test_oa_enrichment_saves_the_original_and_enriched_rows(self):
        file = self.out / "references.csv"
        file.write_text("Title,DOI\nPaper,10.1234/a\n")
        src = project.ingest(self.out, [file])
        target = f"manual/{src['import_id']}/records.json"
        original = (self.out / target).read_bytes()
        with patch.object(librarian, "unpaywall_cached", return_value={"10.1234/a": {"is_oa": True}}):
            project.oa_pass(self.out, who="Bia", reason="Screening update")
        current = (self.out / target).read_bytes()
        self.assertTrue(json.loads(current)[0]["is_oa"])
        event, = [e for e in self.history() if e["action"] == "oa_enrichment" and e["target"] == target]
        self.assertEqual((event["who"], event["reason"]), ("Bia", "Screening update"))
        self.assertEqual((self.out / "audit/blobs" / event["before"]).read_bytes(), original)
        self.assertEqual((self.out / "audit/blobs" / event["after"]).read_bytes(), current)


class SafePathCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.install = self.workspace / "installation"
        self.install.mkdir()
        for source in ROOT.glob("*.py"):
            shutil.copyfile(source, self.install / source.name)
        for name in ("project.py", "report.py"):
            (self.workspace / name).write_text(
                "raise RuntimeError('untrusted working-directory module')\n", encoding="utf-8")
        self.out = self.workspace / "study"
        self.queries = self.workspace / "queries.json"
        self.queries.write_text('{"A":{"groups":[["stars"]]}}', encoding="utf-8")
        self.env = dict(os.environ, ADS_TOKEN="fixture", PYTHONSAFEPATH="1")
        self.env.pop("PYTHONPATH", None)

    def search(self):
        # Isolated mode also exercises safe import paths on Python 3.9, before -P existed.
        runner = """
import io, runpy, sys, urllib.request
def offline(request, **kwargs):
    if not request.full_url.startswith('https://api.adsabs.harvard.edu/v1/search/query?'):
        raise AssertionError('Unexpected request: ' + request.full_url)
    return io.BytesIO(b'{"response":{"numFound":1,"docs":[{"title":["Fixture paper"],"bibcode":"fixture-1"}]}}')
urllib.request.OpenerDirector.open = lambda self, *a, **kw: offline(*a, **kw)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        return subprocess.run(
            [sys.executable, "-I", "-c", runner, str(self.install / "librarian.py"),
             "--queries", str(self.queries), "--outdir", str(self.out), "--backends", "ads",
             "--who", "Reviewer", "--reason", "Protocol search"],
            cwd=self.workspace, env=self.env, capture_output=True, text=True, timeout=20)

    def test_safe_path_search_writes_automatic_report_and_invocation_log(self):
        result = self.search()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        run, = (self.out / "runs").iterdir()
        self.assertTrue((run / "report.md").is_file(), result.stdout + result.stderr)
        self.assertIn("Fixture paper", (run / "report.md").read_text(encoding="utf-8"))
        self.assertTrue((run / "prisma.json").is_file())
        log, = (self.out / "logs").glob("librarian_*.log")
        self.assertIn("Protocol search", log.read_text(encoding="utf-8"))
        receipt, = (self.out / "audit/reports").glob("*/receipt.json")
        self.assertEqual(json.loads(receipt.read_text(encoding="utf-8"))["who"], "Reviewer")

    def test_missing_report_returns_failure_and_preserves_acquired_records(self):
        (self.install / "report.py").unlink()
        result = self.search()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("report", result.stderr)
        run, = (self.out / "runs").iterdir()
        rows = json.loads((run / "all_records.json").read_text(encoding="utf-8"))
        self.assertEqual([row["title"] for row in rows], ["Fixture paper"])

    def test_broken_report_dependency_is_not_reported_as_success(self):
        (self.install / "report.py").write_text(
            "raise ImportError('fixture missing report dependency')\n", encoding="utf-8")
        result = self.search()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("fixture missing report dependency", result.stderr)

    def test_isolated_cli_entrypoints_find_their_companion_modules(self):
        for script in ("librarian.py", "project.py", "report.py", "journals.py", "wos_manual.py"):
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, "-I", str(self.install / script), "--version"],
                                        cwd=self.workspace, env=self.env, capture_output=True,
                                        text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("unknown", result.stdout)


class SearchOperationTests(unittest.TestCase):
    setUp = acquisition.AcquisitionTests.setUp
    search = acquisition.AcquisitionTests.search

    def test_automatic_report_credits_the_search_operator(self):
        args = [v for v in self.args if v != "--no-report"] + ["--who", "Bia", "--reason", "Protocol run"]
        status, output = self.search([{"response": {"numFound": 0, "docs": []}}], args)
        self.assertEqual(status, 0, output)
        receipt, = (self.out / "audit/reports").glob("*/receipt.json")
        entry = json.loads(receipt.read_text())
        self.assertEqual((entry["who"], entry["reason"]), ("Bia", "Protocol run"))

    def test_search_records_identity_before_contact_and_final_outcome(self):
        states = []
        def transport(*args):
            path, = (self.out / "runs").glob("*/state.json")
            states.append(json.loads(path.read_text()))
            raise KeyboardInterrupt()
        with patch.dict(os.environ, LIBRARIAN_ACTOR="Authorized reviewer", LIBRARIAN_REASON="Protocol update"):
            status, output = self.search(transport, self.args + ["--exploratory", "--keep-junk"])
        self.assertEqual(status, 130, output)
        run, = (self.out / "runs").iterdir()
        meta = json.loads((run / "meta.json").read_text())
        first, = states
        for observation in (first, meta):
            self.assertEqual((observation.get("who"), observation.get("reason")),
                             ("Authorized reviewer", "Protocol update"))
        self.assertEqual((first["status"], meta["status"]), ("running", "partial"))
        self.assertLessEqual(first["started"], meta["finished"])
        self.assertEqual((first.get("exploratory"), first.get("keep_junk"), first.get("limit")),
                         (True, True, 350))


if __name__ == "__main__":
    unittest.main()
