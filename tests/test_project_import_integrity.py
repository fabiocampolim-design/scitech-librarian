# SPDX-License-Identifier: Apache-2.0
"""End-to-end regressions for importing and combining bibliographic evidence."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import project
import report


class ImportIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "lit"

    def cli(self, script, *args, stdin=None):
        return subprocess.run([sys.executable, str(ROOT / script), *map(str, args),
                               "--outdir", str(self.out)], input=stdin, capture_output=True, text=True)

    def test_own_csl_roundtrip_public_import(self):
        paper = project.norm_rec(dict(title="A study", authors=["Curie, Marie"], year="2025",
                                      doi="10.1234/csl", journal="Science", url="https://example.org/a",
                                      abstract="Full text", block="Metals"))
        file = self.root / "refs.csl.json"
        librarian.write_csl([paper], file)
        result = self.cli("project.py", "ingest", file, "--name", "CSL")
        self.assertEqual(result.returncode, 0, result.stderr)
        row, = project.member_records(project.members(self.out)[0])
        for field in ("title", "authors", "year", "doi", "journal", "url", "abstract", "block"):
            self.assertEqual(row[field], paper[field], field)

    def test_csv_delimiter_and_bad_rows(self):
        file = self.root / "refs.csv"
        file.write_text('Title;DOI;Authors\n"A; B";10.1234/x;"Lee; May"\n', encoding="utf-8-sig")
        self.assertEqual(self.cli("project.py", "ingest", file, "--name", "ok").returncode, 0)
        row, = project.member_records(project.members(self.out)[0])
        self.assertEqual((row["title"], row["doi"], row["authors"]), ("A; B", "10.1234/x", ["Lee", "May"]))
        for text in ("mystery,value\na,b\n", "Title,DOI\nPaper,10.1234/1\n,\n",
                     "Title,DOI\nA, Paper,10.1234/2\n"):
            file.write_text(text)
            failed = self.cli("project.py", "ingest", file, "--name", "broken")
            self.assertNotEqual(failed.returncode, 0, text)
            self.assertIn(str(file), failed.stdout + failed.stderr)
        self.assertEqual(len(project.members(self.out)), 1)

    def test_unreadable_or_truncated_source_cannot_publish_lost_text(self):
        file = self.root / "source.csv"
        file.write_bytes("Title;DOI\nÉtude;10.1234/1\n".encode("utf-16"))
        result = self.cli("project.py", "ingest", file, "--name", "reference")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        member, = project.members(self.out)
        self.assertEqual(project.member_records(member)[0]["title"], "Étude")
        file.write_bytes(b"Title,DOI\nStudy of \xff,10.1234/2\n")
        self.assertNotEqual(self.cli("project.py", "ingest", file, "--name", "broken").returncode, 0)
        ris = self.root / "partial.ris"
        ris.write_text("TY  - JOUR\nTI  - Complete\nER  -\nTY  - JOUR\nTI  - Incomplete\n")
        self.assertNotEqual(self.cli("project.py", "ingest", ris, "--name", "broken").returncode, 0)
        self.assertEqual(len(project.members(self.out)), 1)

    def test_bad_citations_rejected_before_publication(self):
        file = self.root / "refs.csv"
        for cited in ("-1", "oops", "3.5"):
            file.write_text("title,Times Cited\nA study," + cited + "\n")
            failed = self.cli("project.py", "ingest", file, "--name", "broken")
            self.assertNotEqual(failed.returncode, 0, cited)
            self.assertIn("citation", (failed.stdout + failed.stderr).lower())
        self.assertEqual(project.members(self.out), [])
        self.assertEqual(self.cli("project.py", "status").returncode, 0)

    def test_merged_public_reports_keep_later_oa_bibliography_and_conflicts(self):
        run = self.out / "runs" / "20260101T121212"
        records = [{"doi": "10.1234/x", "block": "A", "backend": "ads"},
                   {"doi": "10.1234/x", "block": "B", "backend": "wos", "title": "Found paper",
                    "authors": ["Zhang, L"], "is_oa": True, "oa_pdf": "https://example.org/open"}]
        for row in records:
            project.write_json(run / "records" / (row["block"] + "_" + row["backend"] + ".json"), [row])
        project.write_json(run / "all_records.json", [records[0]])
        project.write_json(run / "counts.json", {"A": {"ads": 1}, "B": {"wos": 1}})
        for view in ([str(run)], ["--project"]):
            out = self.root / ("single" if view[0] != "--project" else "combined")
            result = self.cli("report.py", *view, "--oa-only", "--out", out, "--level", "full", "--format", "md")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Found paper", next(out.glob("*.md")).read_text(encoding="utf-8"))
        with_oa = report.load_project(self.out)["unique"][0]
        self.assertEqual(with_oa["authors"], ["Zhang, L"])
        self.assertEqual(with_oa["oa_pdf"], "https://example.org/open")
        self.assertEqual(with_oa["oa_evidence"][0]["source"], "wos@" + run.name)
        records[0]["is_oa"] = False
        project.write_json(run / "records" / "A_ads.json", [records[0]])
        project.write_json(run / "all_records.json", [records[0]])
        for data in (report.load_project(self.out), report.load_run(run)):
            row, = data["unique"]
            self.assertTrue(row["oa_conflict"])
            self.assertNotIn("is_oa", row)
            self.assertEqual({e["is_oa"] for e in row["oa_evidence"]}, {True, False})
            self.assertTrue(any("Conflicting open-access" in note for note in report.diagnostics(data)))
        records[0].pop("is_oa")
        for field in ("is_oa", "oa_pdf"):
            records[1].pop(field)
        for record in records:
            project.write_json(run / "records" / (record["block"] + "_" + record["backend"] + ".json"), [record])
        project.write_json(run / "all_records.json", [dict(records[0], is_oa=True, oa_url="https://example.org/old")])
        for data in (report.load_project(self.out), report.load_run(run)):
            row, = data["unique"]
            self.assertTrue(row["is_oa"])
            self.assertEqual(row["oa_url"], "https://example.org/old")
            self.assertEqual(row["oa_evidence"][0]["source"], "all_records.json@" + run.name)

    def test_ris_preserves_librarian_block(self):
        paper = project.norm_rec(dict(title="A study", block="MiX"))
        file = self.root / "refs.ris"
        librarian.write_ris([paper], file)
        self.assertEqual(self.cli("project.py", "ingest", file, "--name", "RIS").returncode, 0)
        self.assertEqual(project.member_records(project.members(self.out)[0])[0]["block"], "MiX")

    def test_link_across_methods_rejected(self):
        file = self.root / "refs.csv"
        file.write_text("title\nArticle\n")
        src = project.ingest(self.out, [file], "citations", method="citation")
        bad = self.cli("project.py", "ingest", file, "--name", "database", "--method", "database",
                       "--same-search-as", src["import_id"])
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("method", bad.stdout + bad.stderr)
        self.assertEqual(len(project.members(self.out)), 1)

    def test_same_search_inherits_original_method_when_omitted(self):
        file = self.root / "refs.csv"
        file.write_text("title\nArticle\n")
        src = project.ingest(self.out, [file], "first", method="database", reported_hits=12)
        repeat = self.cli("project.py", "ingest", file, "--name", "second", "--same-search-as", src["import_id"])
        self.assertEqual(repeat.returncode, 0, repeat.stdout + repeat.stderr)
        _, second = project.members(self.out)
        self.assertEqual(second["method"], "database")
        self.assertEqual(report.stats(report.load_project(self.out))["n_retrieved"], 1)

    def test_wos_recovers_previous_session_and_preserves_mixed_case_id(self):
        base = self.out / "manual_wos"
        project.write_json(base / "counts.json", {"small": {"reported_hits": 3, "search_date": "2025-01-01",
                                                            "search_id": "first", "query": "old query"}})
        f = base / "ris" / "small.ris"
        f.parent.mkdir()
        f.write_text("TY  - JOUR\nTI  - January\nDO  - 10.1/jan\nER  -\n")
        cfg = self.root / "q.json"
        project.write_json(cfg, {"small": {"groups": [["laser"]]}})
        advance = self.cli("wos_manual.py", "walk", "--queries", cfg, "--new-search", stdin="\n8\n2025-02-01\n")
        self.assertEqual(advance.returncode, 0, advance.stderr)
        stored = json.loads((base / "counts.json").read_text())["small"]
        (base / "ris" / stored["search_id"] / "small.ris").write_text(
            "TY  - JOUR\nTI  - February\nDO  - 10.1/feb\nER  -\n")
        status = self.cli("wos_manual.py", "status", "--queries", cfg)
        self.assertIn("first", status.stdout)
        self.assertIn(stored["search_id"], status.stdout)
        selected = self.cli("wos_manual.py", "ingest", "--queries", cfg, "--search-id", "first")
        self.assertEqual(selected.returncode, 0, selected.stderr)
        january, = project.members(self.out)
        self.assertEqual(january["source"]["acquisition_id"], "first")
        for _ in range(2):
            res = self.cli("wos_manual.py", "ingest", "--queries", cfg)
            self.assertEqual(res.returncode, 0, res.stderr)
        members = project.members(self.out)
        actual = {(m["source"]["block"], m["source"]["reported_hits"], m["source"]["search_date"],
                   project.member_records(m)[0]["title"]) for m in members}
        self.assertEqual(len(members), 2)
        self.assertEqual(actual, {("small", 3, "2025-01-01", "January"), ("small", 8, "2025-02-01", "February")})


if __name__ == "__main__":
    unittest.main()
