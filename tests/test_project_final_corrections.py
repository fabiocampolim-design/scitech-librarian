# SPDX-License-Identifier: Apache-2.0
"""Archive interchange between supported installations, with isolated module paths."""
import base64
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tools = self.root / "report-only"
        self.tools.mkdir()
        for name in ("report.py", "render.py", "i18n.py"):
            shutil.copyfile(ROOT / name, self.tools / name)
        self.study = self.root / "study"
        self.env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "LANG") if k in os.environ}
        self.env.update(PYTHONSAFEPATH="1", HOME=str(self.root), USERPROFILE=str(self.root), PYTHONIOENCODING="utf-8")
        self.lone = self.root / "lone"
        self.lone.mkdir()
        shutil.copyfile(ROOT / "librarian.py", self.lone / "librarian.py")

    def command(self, *args):
        return subprocess.run([sys.executable, "-I", *map(str, args)], cwd=self.root, env=self.env,
                              text=True, capture_output=True)

    def archive(self, ident="20260101T120000"):
        run = self.study / "runs" / ident
        selected = {"title": "Selected title", "doi": "10.1234/shared", "cited_by": 2}
        legacy = {"title": "Legacy title", "authors": ["A", "B"], "year": "2020"}
        sparse = {"title": "Sparse occurrence"}
        others = [dict(legacy, authors=["A", "C"]), sparse, sparse]
        one = [selected, legacy, dict(legacy), *others]
        two = dict(selected, title="Omitted title", cited_by=90, backend="two")
        for name, data in (("counts", {"A": {"one": len(one), "two": 1}}),
                           ("records/A_one", one), ("records/A_two", [two]),
                           ("all_records", [dict(two, block="A"), legacy, *others])):
            save(run / (name + ".json"), data)
        return run

    def test_scoped_standalone_bibliography_and_screening_population(self):
        run = self.archive()
        # Exercise the same isolated install via its CLI and its public report model.
        result = self.command(self.tools / "report.py", run, "--backends", "one", "--format", "txt", "--level", "full")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = (run / "report.txt").read_text(encoding="utf-8")
        self.assertIn("Selected title", report)
        self.assertNotIn("Omitted title", report)
        probe = """import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import report
d=report.apply_filters(report.load_run(Path(sys.argv[2])), backends=['one'])
s=report.stats(d)
p=report.prisma_numbers(d,s)
rows=[[r['title'],r.get('cited_by'),r.get('authors'),r.get('occurrence_id'),r['found_by']] for r in d['unique']]
filtered=report.apply_filters(d,min_citations=10)
print(json.dumps([rows,[s[k] for k in ('db_acquired','db_unique','n_unique','n_displayed')],
                  p['to_screen'],report.stats(filtered)['n_displayed']]))"""
        result = self.command("-c", probe, self.tools, run)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows, counts, screening, threshold = json.loads(result.stdout)
        self.assertEqual(counts, [6, 5, 5, 5])
        self.assertEqual((screening, threshold), (5, 0))
        self.assertIn(["Selected title", 2], [r[:2] for r in rows])
        self.assertEqual([r[2] for r in rows if r[0] == "Legacy title"], [["A", "B"], ["A", "C"]])
        sparse_ids = [r[3] for r in rows if r[0] == "Sparse occurrence"]
        self.assertEqual(len(set(sparse_ids)), 2)
        self.assertTrue(all(row[4] == ["one@" + run.name] for row in rows))
        repeat = self.command("-c", probe, self.tools, run)
        self.assertEqual(result.stdout, repeat.stdout)

    def test_selected_oa_and_sparse_ids_match_full_reader(self):
        run = self.study / "runs/20260101T120000"
        probe = """import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import report
data=report.load_run(Path(sys.argv[2]))
report.apply_filters(data,backends=sys.argv[3:],oa_only=True)
print(json.dumps([report.stats(data)['db_unique'],[r['title'] for r in data['unique']],
                  data['oa_conflicts_excluded'],[r.get('oa_evidence',[]) for r in data['acquired_unique']]]))"""
        paper = {"title": "Observed DOI", "doi": "10.1234/oa", "cited_by": 10}
        for case in ("combined", "conflict", "excluded closed", "excluded open", "empty", "null"):
            with self.subTest(case=case):
                source = dict(paper, backend="one", block="A")
                raw = {"one": [source]}
                combined = [dict(source, is_oa=True)]
                selected = ["one"]
                if case in ("conflict", "excluded closed", "excluded open"):
                    source["is_oa"] = case != "excluded open"
                    raw["two"] = [dict(source, backend="two", cited_by=1, is_oa=not source["is_oa"])]
                    if case == "conflict":
                        selected.append("two")
                elif case in ("empty", "null"):
                    optional = "" if case == "empty" else None
                    raw["one"] = [dict(title=title, block="A", backend="one", member=optional,
                                       occurrence_id=optional, is_oa=True) for title in ("Sparse A", "Sparse B")]
                    combined = raw["one"]
                for path in (run / "records").glob("*.json"):
                    path.unlink()
                save(run / "counts.json", {"A": {key: len(rows) for key, rows in raw.items()}})
                save(run / "all_records.json", combined)
                for key, rows in raw.items():
                    save(run / "records" / ("A_" + key + ".json"), rows)
                for install in (self.tools, ROOT):
                    result = self.command("-c", probe, install, run, *selected)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    unique, shown, conflicts, evidence = json.loads(result.stdout)
                    if case in ("empty", "null"):
                        self.assertEqual((unique, shown), (2, ["Sparse A", "Sparse B"]))
                    else:
                        self.assertEqual(unique, 1)
                        self.assertEqual(shown, [] if case in ("conflict", "excluded open") else ["Observed DOI"])
                        self.assertEqual(conflicts, ["10.1234/oa"] if case == "conflict" else [])
                        self.assertEqual({o["is_oa"] for o in evidence[0]},
                                         {True, False} if case == "conflict" else {case != "excluded open"})
                        if case == "combined":
                            self.assertEqual(evidence[0][0]["source"], "all_records.json@" + run.name)

    def test_latest_skips_running_search_before_selecting_partial_or_legacy(self):
        legacy = self.archive()
        active = self.archive("20260103T120000")
        save(active / "state.json", {"status": "running"})
        for partial in (False, True):
            latest = self.archive("20260102T120000") if partial else legacy
            if partial:
                for name, data in (("state", {"status": "partial"}), ("meta", {"archive_version": 2, "junk_count": 0}),
                                   ("queries", {}), ("errors", {}), ("blocks", {})):
                    save(latest / (name + ".json"), data)
            result = self.command(self.tools / "report.py", "--latest", "--outdir", self.study, "--format", "txt")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((latest / "report.txt").is_file())
            self.assertFalse((active / "report.txt").exists())
        (active / "state.json").write_text("[")
        result = self.command(self.tools / "report.py", "--latest", "--outdir", self.study)
        self.assertIn("state.json", result.stderr)
        self.assertIn(active.name, result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_explicit_extra_records_require_a_reader(self):
        run = self.archive()
        extra = self.root / "extra.json"
        save(extra, [{"title": "Extra document", "doi": "10.1234/extra"}])
        for install in (self.tools, ROOT):
            dest = self.root / install.name
            dest = dest / "output"
            result = self.command(install / "report.py", run, "--records", extra, "--format", "txt", "--out", dest)
            if install == self.tools:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("project.py", result.stderr)
                self.assertFalse(dest.exists())
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Extra document", (dest / "report.txt").read_text(encoding="utf-8"))

    def test_earlier_acquisition_api_with_history(self):
        # Model the prior API surface without a runtime dependency on repository ancestry.
        (self.tools / "librarian.py").write_text("import csv\n"
            "def read_history(path):\n    with path.open() as f: return list(csv.DictReader(f))\n"
            "def retry_lineage(*args, **kwargs): raise AssertionError('no retry requested')\n")
        old = self.archive()
        new = self.archive("20260102T120000")
        with (self.study / "counts_history.csv").open("w", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(["timestamp", "block", "backend", "count", "run_id"])
            for run in (old, new):
                writer.writerow([run.name, "A", "one", 6, run.name])
        for selection in ([new], ["--latest"]):
            result = self.command(self.tools / "report.py", *selection, "--outdir", self.study, "--level", "full",
                                  "--format", "txt")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 earlier run", (new / "report.txt").read_text(encoding="utf-8"))
            self.assertIn("drift comparison unavailable", result.stderr)

    def search(self, install, out):
        query = self.root / "queries.json"
        save(query, {"A": {"groups": [["fixture"]]}})
        source = """import socket, sys
def offline(*args, **kwargs):
    raise AssertionError("offline acquisition")
socket.getaddrinfo = socket.create_connection = offline
sys.path.insert(0, sys.argv.pop(1))
import librarian as lib
lib._json=lambda *a,**k: {'message': {'total-results':1,'items':[{'title':['Rich record'],
    'type':'journal-article','container-title':['Venue'],'ISSN':['1111-1111'],'DOI':'10.5555/test'}]}}
lib.time.sleep=lambda _:None
sys.argv[0]='librarian.py'
sys.exit(lib.main())"""
        result = self.command("-c", source, install, "--queries", query, "--blocks", "A", "--backends", "crossref",
                              "--limit", "1", "--outdir", out, "--no-report")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        run, = (out / "runs").iterdir()
        return run

    def recover(self, install, run):
        return self.command(install / "librarian.py", "--recover-run", run.name, "--outdir", run.parent.parent)

    def test_marked_and_historical_projection_interchange(self):
        for writer, profile in ((self.lone, "standalone-v1"), (ROOT, "project-merge-v1")):
            source = self.search(writer, self.root / ("source-" + profile))
            for marked in (True, False):
                for reader in (self.lone, ROOT):
                    with self.subTest(writer=profile, marked=marked, reader=reader.name):
                        run = self.root / (profile + reader.name + str(marked)) / "runs" / source.name
                        shutil.copytree(source, run)
                        for name in ("state", "meta"):
                            path = run / (name + ".json")
                            data = json.loads(path.read_bytes())
                            if marked:
                                self.assertEqual(data.get("combined_projection"), profile)
                            else:
                                data.pop("combined_projection", None)
                                save(path, data)
                        before = [(p, p.read_bytes()) for p in (run / "state.json", run / "meta.json", run / "all_records.json")]
                        result = self.recover(reader, run)
                        if reader == self.lone and writer == ROOT:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertIn("project.py", result.stderr)
                        else:
                            self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertTrue(all(p.read_bytes() == b for p, b in before))

    def test_interrupted_legacy_recovery_binds_only_its_own_projection(self):
        source = self.search(self.lone, self.study)
        for combined_exists in (False, True):
            run = self.root / str(combined_exists) / "runs" / source.name
            shutil.copytree(source, run)
            (run / "meta.json").unlink()
            state = json.loads((run / "state.json").read_bytes())
            state.update(status="running")
            state.pop("combined_projection", None)
            save(run / "state.json", state)
            if not combined_exists:
                (run / "all_records.json").unlink()
            result = self.recover(ROOT, run)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = "standalone-v1" if combined_exists else "project-merge-v1"
            for path in (run / "meta.json", run / "state.json"):
                final = json.loads(path.read_bytes())
                self.assertEqual(final.get("combined_projection"), expected)
                self.assertEqual(final["recovery"]["combined_projection"], expected)
            result = self.recover(ROOT, run)
            self.assertEqual(result.returncode, 0, result.stderr)

    def interrupt(self, run, stop):
        harness = """import os,sys,json
from pathlib import Path
sys.path.insert(0,sys.argv.pop(1))
import librarian as lib
stop=sys.argv.pop(1)
replace=os.replace
def interrupt(src,dst):
    if ((stop=='before-meta' and Path(dst).name=='meta.json') or
        (stop=='before-final-state' and Path(dst).name=='state.json' and
         json.loads(Path(src).read_bytes()).get('status')!='running')):
        raise OSError('injected interruption')
    replace(src,dst)
os.replace=interrupt
sys.exit(lib.main())"""
        return self.command("-c", harness, ROOT, stop, "--recover-run", run.name, "--outdir", run.parent.parent,
                            "--who", "Planner", "--reason", "First recovery")

    def test_present_empty_meta_is_invalid(self):
        run = self.search(self.lone, self.study)
        state = run / "state.json"
        save(state, dict(json.loads(state.read_bytes()), status="running"))
        meta = run / "meta.json"
        save(meta, {})
        before = state.read_bytes()
        result = self.recover(self.lone, run)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((state.read_bytes(), meta.read_bytes()), (before, b"{}"))

    def test_pending_target_is_immutable_across_operators_and_newlines(self):
        source = self.search(self.lone, self.study)
        state, meta = source / "state.json", source / "meta.json"
        marker = json.loads(state.read_bytes())
        marker.pop("combined_projection")
        save(state, dict(marker, status="running"))
        meta.unlink()
        self.assertIn("injected interruption", self.interrupt(source, "before-meta").stderr)
        planned = json.loads(state.read_bytes())["recovery_projection"]
        for case in ("original", "LF", "CRLF", "estimate", "outcome", "unknown version", "extra field",
                     "malformed payload", "digest", "wrong target", "duplicate JSON field", "invalid receipt", "v1 before", "v1 after"):
            with self.subTest(case=case):
                run = self.root / case / "runs" / source.name
                shutil.copytree(source, run)
                path, meta = run / "state.json", run / "meta.json"
                checkpoint = json.loads(path.read_bytes())
                intent = checkpoint["recovery_projection"]
                encoded = base64.b64decode(intent.get("meta_b64", ""))
                if case in ("estimate", "outcome"):
                    calls = run / "acquisition.json"
                    value = json.loads(calls.read_bytes())
                    if case == "estimate":
                        value["A"]["crossref"]["hit_count_kind"] = "estimate"
                    else:
                        value["A"]["crossref"]["stop_reason"] = "requested_limit"
                    save(calls, value)
                elif case in ("LF", "CRLF"):
                    encoded = encoded.replace(b"\r\n", b"\n").replace(b"\n", b"\n" if case == "LF" else b"\r\n")
                    intent.update(after=hashlib.sha256(encoded).hexdigest(),
                                  meta_b64=base64.b64encode(encoded).decode())
                elif case == "unknown version":
                    intent["version"] = 3
                elif case == "extra field":
                    intent["extra"] = True
                elif case == "malformed payload":
                    intent["meta_b64"] = "!!!"
                elif case == "digest":
                    intent["after"] = "1" * 64
                elif case in ("wrong target", "duplicate JSON field", "invalid receipt"):
                    target = json.loads(encoded)
                    if case == "wrong target":
                        target["junk_count"] = True
                    elif case == "invalid receipt":
                        target["recovery"]["at"] = "unknown"
                    encoded = json.dumps(target, ensure_ascii=False, indent=2).encode()
                    if case == "duplicate JSON field":
                        encoded = encoded.replace(b'"junk_count": 0', b'"junk_count": 9, "junk_count": 0')
                    intent.update(after=hashlib.sha256(encoded).hexdigest(), meta_b64=base64.b64encode(encoded).decode())
                elif case.startswith("v1"):
                    intent["version"] = 1
                    intent.pop("meta_b64", None)
                    if case == "v1 after":
                        meta.write_bytes(encoded)
                save(path, checkpoint)
                def artifacts():
                    return {f.relative_to(run): f.read_bytes() for f in run.rglob("*") if f.is_file()}
                before = artifacts()
                result = self.command(self.lone / "librarian.py", "--recover-run", run.name,
                                      "--outdir", run.parent.parent, "--who", "Resumer", "--reason", "Later recovery")
                if case in ("original", "LF", "CRLF", "v1 after"):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(meta.read_bytes(), encoded)
                    self.assertEqual(hashlib.sha256(encoded).hexdigest(), intent["after"])
                    final = json.loads(path.read_bytes())
                    self.assertEqual(final["recovery"], json.loads(encoded)["recovery"])
                    self.assertEqual(final["recovery"]["who"], "Planner")
                    self.assertEqual(final["finished"], final["recovery"]["at"])
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(artifacts(), before)
        self.assertEqual(planned["version"], 2)

    def test_recovery_profile_publication_interruptions_check_both_metadata_versions(self):
        source = self.search(self.lone, self.study)
        for stop in ("before-meta", "before-final-state"):
            for damage in ("none", "meta", "row", "oa", "absent", "unexpected meta", "missing rows", "missing combined"):
                with self.subTest(stop=stop, damage=damage):
                    run = self.root / (stop + damage) / "runs" / source.name
                    shutil.copytree(source, run)
                    state_path, meta_path = run / "state.json", run / "meta.json"
                    for path in (state_path, meta_path):
                        data = json.loads(path.read_bytes())
                        data.pop("combined_projection", None)
                        if path == state_path:
                            data["status"] = "running"
                        save(path, data)
                    if damage in ("absent", "unexpected meta"):
                        meta_path.unlink()
                    result = self.interrupt(run, stop)
                    self.assertIn("injected interruption", result.stderr)
                    if damage == "unexpected meta":
                        save(meta_path, {})
                    elif damage == "meta":
                        meta_path.write_bytes(meta_path.read_bytes() + b" ")
                    elif damage == "missing rows":
                        file, = (run / "records").glob("*.json")
                        file.unlink()
                    elif damage == "missing combined":
                        (run / "all_records.json").unlink()
                    elif damage == "row":
                        file, = (run / "records").glob("*.json")
                        rows = json.loads(file.read_bytes())
                        rows[0]["title"] = "A changed record"
                        save(file, rows)
                    elif damage == "oa":
                        rows = json.loads((run / "all_records.json").read_bytes())
                        rows[0]["is_oa"] = True
                        save(run / "all_records.json", rows)
                    result = self.recover(ROOT, run)
                    if damage in ("none", "absent"):
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(state_path.read_bytes())["combined_projection"], "standalone-v1")
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(json.loads(state_path.read_bytes())["status"], "running")

    def test_conflicting_unknown_and_damaged_projections_refuse(self):
        source = self.search(self.lone, self.study)
        for defect in ("future", "conflict", "recovery conflict", "final intent", "rows", "legacy rows"):
            with self.subTest(defect=defect):
                run = self.root / defect / "runs" / source.name
                shutil.copytree(source, run)
                for name in ("state", "meta"):
                    path = run / (name + ".json")
                    data = json.loads(path.read_bytes())
                    if defect == "future":
                        data["combined_projection"] = "future-v9"
                    elif defect == "conflict":
                        data["combined_projection"] = "standalone-v1" if name == "state" else "project-merge-v1"
                    elif defect == "recovery conflict":
                        data["recovery"] = {"combined_projection": "future-v9"}
                    elif defect == "final intent" and name == "meta":
                        data["recovery_projection"] = {"version": 2}
                    elif defect == "legacy rows":
                        data.pop("combined_projection", None)
                    save(path, data)
                if "rows" in defect:
                    path = run / "all_records.json"
                    rows = json.loads(path.read_bytes())
                    rows[0]["title"] = "Different publication"
                    save(path, rows)
                result = self.recover(ROOT, run)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse((run.parent.parent / "counts_history.csv").exists())
