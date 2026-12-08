# SPDX-License-Identifier: Apache-2.0
"""End-to-end regressions for importing and combining bibliographic evidence."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import project
import report

if __package__:
    from .report_assertions import diagnostic_text
else:
    from report_assertions import diagnostic_text


class ImportIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "lit"

    def cli(self, script, *args, stdin=None):
        return subprocess.run([sys.executable, str(ROOT / script), *map(str, args),
                               "--outdir", str(self.out)], input=stdin, capture_output=True, text=True)

    def test_changed_parsed_doi_is_withheld_from_reports_and_oa(self):
        self.out = self.root / "review_[archive]_"
        source = self.root / "export.ris"
        source.write_text("TY  - JOUR\nTI  - Fixture\nDO  - 10.1234/original\nER  -\n")
        imported = project.ingest(self.out, [source], method="database", reported_hits=17)
        member, = project.members(self.out)
        parsed = (member["path"] / "records.json").resolve()
        rows = project.read_json(parsed, [])
        rows[0]["doi"] = "10.1234/altered"
        project.write_json(parsed, rows)
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                if legacy:
                    project.write_json(member["path"] / "source.json",
                                       {k: v for k, v in imported.items() if k != "records_sha256"})
                status = self.cli("project.py", "status")
                self.assertNotEqual(status.returncode, 0)
                self.assertIn(str(parsed), status.stdout + status.stderr)
                dest = self.root / "draft"
                result = self.cli("report.py", "--project", "--level", "full", "--out", dest)
                self.assertEqual(result.returncode, 0, result.stderr)
                md = (dest / "report.md").read_text(encoding="utf-8")
                self.assertIn(str(parsed), diagnostic_text(md))
                self.assertNotIn("10.1234/altered", md)
                self.assertIn("| Records identified from databases | 17 |", md)
                self.assertIn("| Records retrieved (downloaded / ingested) | -- |", md)
                with patch.object(librarian, "unpaywall_cached") as lookup:
                    with self.assertRaisesRegex(ValueError, "records.json"):
                        project.oa_pass(self.out)
                    lookup.assert_not_called()

    def test_verified_oa_update_preserves_import_integrity(self):
        source = self.root / "export.csv"
        source.write_text("Title,DOI\nSample,10.1234/sample\n")
        project.ingest(self.out, [source])
        member, = project.members(self.out)
        parsed = member["path"] / "records.json"
        before_oa = parsed.read_bytes()
        with patch.object(librarian, "unpaywall_cached", return_value={"10.1234/sample": {"is_oa": True}}):
            project.oa_pass(self.out)
        self.assertTrue(project.member_records(member)[0]["is_oa"])
        rows = project.read_json(parsed, [])
        self.assertTrue(rows[0]["is_oa"])
        rows[0]["is_oa"] = False
        project.write_json(parsed, rows)
        with self.assertRaisesRegex(ValueError, "records.json"):
            project.member_records(member)
        parsed.write_bytes(before_oa)
        with self.assertRaisesRegex(ValueError, "records.json"):
            project.member_records(member)

    def test_interrupted_oa_update_keeps_a_readable_snapshot_and_can_retry(self):
        source = self.root / "export.csv"
        source.write_text("Title,DOI\nSample,10.1234/sample\n")
        replace = project.os.replace
        for boundary in ("records", "final manifest"):
            with self.subTest(boundary=boundary), patch.object(librarian, "unpaywall_cached",
                    return_value={"10.1234/sample": {"is_oa": True}}):
                out = self.root / boundary
                project.ingest(out, [source])
                member, = project.members(out)

                def stop(staged, destination):
                    path = Path(destination)
                    if ((boundary == "records" and path.name == "records.json") or
                            (boundary == "final manifest" and path.name == "source.json"
                             and "pending_oa_records_sha256" not in json.loads(Path(staged).read_bytes()))):
                        raise OSError("interrupted OA update")
                    replace(staged, destination)

                with patch.object(project.os, "replace", side_effect=stop):
                    with self.assertRaisesRegex(OSError, "interrupted OA update"):
                        project.oa_pass(out)
                row, = project.member_records(member)
                self.assertEqual(row["doi"], "10.1234/sample")
                self.assertEqual("is_oa" in row, boundary == "final manifest")
                project.oa_pass(out)
                self.assertTrue(project.member_records(member)[0]["is_oa"])
                self.assertNotIn("pending_oa_records_sha256", project.members(out)[0]["source"])

    def test_legacy_import_can_verify_redacted_cached_oa_without_original_contact(self):
        source = self.root / "paper.ris"
        source.write_text("TY  - JOUR\nTI  - Fixture\nDO  - 10.1234/sample\nER  -\n")
        imported = project.ingest(self.out, [source])
        member, = project.members(self.out)
        imported.pop("records_sha256")
        project.write_json(member["path"] / "source.json", imported)
        named = self.out / "manual" / "early"
        project.write_json(named / "source.json", {"name": "early", "files": ["paper.ris"], "n_records": 1})
        (named / "paper.ris").write_bytes(source.read_bytes())
        project.write_json(named / "records.json", [{"title": "Fixture", "doi": "10.1234/sample",
                                                     "block": "MANUAL", "backend": "manual:early"}])
        cache = self.out / "unpaywall_cache.json"
        project.write_json(cache, {"10.1234/sample": {"is_oa": True, "oa_url": "https://example.org/a/old@example.org"}})
        with patch.object(librarian, "CONTACT", "old@example.org"):
            project.oa_pass(self.out)
        with patch.object(librarian, "CONTACT", ""):
            for member in project.members(self.out):
                with self.subTest(member=member["id"]):
                    row, = project.member_records(member)
                    self.assertEqual(row["oa_url"], "https://example.org/a/[redacted]")
                    self.assertFalse(member.get("unverified_import"))
                    rows = project.read_json(member["path"] / "records.json", [])
                    rows[0]["oa_url"] = "https://other.example.org/"
                    project.write_json(member["path"] / "records.json", rows)
                    with self.assertRaises(ValueError):
                        project.member_records(member)

    def test_named_legacy_import_distinguishes_missing_evidence_from_a_disagreement(self):
        archive = self.out / "manual" / "early"
        project.write_json(archive / "source.json", {"name": "early", "files": ["original.ris"],
                                                     "block": "A", "n_records": 1})
        project.write_json(archive / "records.json", [{"title": "Legacy paper", "doi": "10.1234/old",
                                                       "block": "A", "backend": "manual:early"}])
        data = report.load_project(self.out)
        self.assertEqual(data["unique"][0]["doi"], "10.1234/old")
        self.assertIn("no verifiable copy", " ".join(report.diagnostics(data)))
        original = archive / "original.ris"
        original.write_text("TY  - JOUR\nTI  - Legacy paper\nDO  - 10.1234/old\nER  -\n")
        data = report.load_project(self.out)
        self.assertEqual(data["unique"][0]["doi"], "10.1234/old")
        self.assertNotIn("no verifiable copy", " ".join(report.diagnostics(data)))
        original.write_text("TY  - JOUR\nTI  - Legacy paper\nDO  - 10.1234/different\nER  -\n")
        data = report.load_project(self.out)
        self.assertFalse(data["unique"])
        self.assertIn("disagree", " ".join(report.diagnostics(data)))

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

    def test_csl_roundtrip_preserves_doi_less_papers_and_author_order(self):
        bylines = [
            ["Ana Costa", "de Souza, Luís", "ATLAS Collaboration"],
            ["Costa Ana", "de Souza, Luís", "ATLAS Collaboration"],
            ["de Souza, Luís", "Ana Costa", "ATLAS Collaboration"],
        ]
        papers = [project.norm_rec({"title": "Shared title", "year": "2025", "authors": names})
                  for names in bylines]
        native = self.root / "original.json"
        csl = self.root / "references.csl.json"
        project.write_json(native, papers)
        librarian.write_csl(papers, csl)
        self.assertEqual(json.loads(csl.read_text(encoding="utf-8"))[0]["author"], [
            {"literal": "Ana Costa"}, {"family": "de Souza", "given": "Luís"},
            {"literal": "ATLAS Collaboration"},
        ])
        for file in (native, csl):
            result = self.cli("project.py", "ingest", file)
            self.assertEqual(result.returncode, 0, result.stderr)

        data = report.load_project(self.out)
        stats = report.stats(data)
        self.assertEqual((stats["n_retrieved"], stats["n_unique"]), (6, 3))
        self.assertCountEqual([r["authors"] for r in data["unique"]], bylines)
        for paper in data["unique"]:
            self.assertEqual(len(paper["found_by"]), 2)

    def test_csv_roundtrip_keeps_ordered_bylines_for_doi_less_papers(self):
        names = ["Costa, Ana", "Research and Development; Group", 'Li "Wei"', "João da Silva",
                 "M. Curie", "García Márquez, Gabriel", "李雷"]
        bylines = [names, list(reversed(names))]
        papers = [project.norm_rec({"title": "Shared title", "year": 2025, "authors": byline})
                  for byline in bylines]
        native = self.root / "original.json"
        export = self.root / "papers.csv"
        project.write_json(native, papers)
        librarian.write_csv(papers, export)
        for file in (native, export):
            result = self.cli("project.py", "ingest", file)
            self.assertEqual(result.returncode, 0, result.stderr)
        csv_member, = [m for m in project.members(self.out) if m["source"]["name"] == "papers"]
        self.assertEqual([r["authors"] for r in project.member_records(csv_member)], bylines)
        stats = report.stats(report.load_project(self.out))
        self.assertEqual((stats["n_retrieved"], stats["n_unique"]), (4, 2))

    def test_csv_large_collaboration_keeps_every_author(self):
        byline = [f"Collaboration Member {i}" for i in range(6000)]
        file = self.root / "consortium.csv"
        librarian.write_csv([{"title": "Large collaboration", "authors": byline}], file)
        previous_limit = csv.field_size_limit()
        paper, = project.parse_records(file)
        self.assertEqual(paper["authors"], byline)
        self.assertEqual(csv.field_size_limit(), previous_limit)

    def test_csv_delimiter_and_bad_rows(self):
        file = self.root / "refs.csv"
        file.write_text('Title;DOI;Authors\n"A; B";10.1234/x;"Lee; May"\n', encoding="utf-8-sig")
        self.assertEqual(self.cli("project.py", "ingest", file, "--name", "ok").returncode, 0)
        row, = project.member_records(project.members(self.out)[0])
        self.assertEqual((row["title"], row["doi"], row["authors"]), ("A; B", "10.1234/x", ["Lee", "May"]))
        for text in ("mystery,value\na,b\n", "Title,DOI\nPaper,10.1234/1\n,\n",
                     "Title,DOI\nA, Paper,10.1234/2\n", "Title,authors_json\nPaper,[bad]\n",
                     "Title,authors_json\nPaper,null\n", "Title,authors_json\nPaper,[2]\n",
                     "Title,authors_json\nPaper\n"):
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

    def test_ris_preserves_block_and_supplied_journal_issn(self):
        paper = project.norm_rec(dict(title="A study", block="MiX", journal="Shared name", issn="2434-561X"))
        other = project.norm_rec(dict(title="Another study", journal="Shared name", issn="2049-3630"))
        legacy = project.norm_rec(dict(title="Older record", journal="Shared name"))
        del legacy["issn"]
        file = self.root / "refs.ris"
        librarian.write_ris([paper, other, legacy], file)
        result = self.cli("project.py", "ingest", file, "--name", "RIS")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = project.member_records(project.members(self.out)[0])
        self.assertEqual(rows[0]["block"], "MiX")
        self.assertEqual([(r["title"], r["issn"]) for r in rows],
                         [("A study", "2434-561X"), ("Another study", "2049-3630"), ("Older record", "")])
        tags = [line for line in file.read_text(encoding="utf-8").splitlines() if line.startswith("SN  -")]
        self.assertEqual(tags, ["SN  - 2434-561X", "SN  - 2049-3630"])

    def test_bibtex_roundtrip_preserves_full_abstract_for_screening(self):
        abstract = ('ε-oxygen at 10%: "A & B", #2 costs $5.\n\n'
                    r'Compare H_{2}, x^2 ~ y, \alpha, and the literal \textbraceleft{}.'
                    '\n' + 'Measured under pressure. ' * 150 + 'Unpaired brace: }')
        article = project.norm_rec(dict(title="Measured sample", journal="Journal", abstract=abstract))
        preprint = project.norm_rec(dict(title="Calibration", abstract="Reference spectrum."))
        legacy = project.norm_rec(dict(title="No abstract supplied"))
        del legacy["abstract"]
        file = self.root / "screening.bib"
        librarian.write_bibtex([article, preprint, legacy], file)
        result = self.cli("project.py", "ingest", file)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = project.member_records(project.members(self.out)[0])
        self.assertEqual([(r["title"], r["abstract"]) for r in rows],
                         [("Measured sample", abstract), ("Calibration", "Reference spectrum."),
                          ("No abstract supplied", "")])
        self.assertEqual(file.read_text(encoding="utf-8").count("\n  abstract = {"), 2)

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

    def test_wos_walk_preserves_pilot_and_exports_only_formal_records(self):
        base = self.out / "manual_wos"
        cfg = self.root / "queries.json"
        project.write_json(cfg, {"A": {"groups": [["oxygen"]]}})
        for pilot, hits, title in [(True, 42, "Trial"), (False, 35, "Formal")]:
            args = ["--exploratory"] if pilot else ["--new-search"]
            walk = self.cli("wos_manual.py", "walk", "--queries", cfg, *args, stdin=f"\n{hits}\n2026-01-01\n")
            self.assertEqual(walk.returncode, 0, walk.stderr)
            session = json.loads((base / "counts.json").read_text())["A"]
            dest = base / "ris" if pilot else base / "ris" / session["search_id"]
            (dest / "A.ris").write_text(f"TY  - JOUR\nTI  - {title}\nER  -\n")
            batch = self.cli("wos_manual.py", "ingest", "--search-id", session["search_id"])
            self.assertEqual(batch.returncode, 0, batch.stderr)
            if pilot:
                resume = self.cli("wos_manual.py", "walk", "--queries", cfg, stdin="")
                self.assertIn("exploratory", resume.stdout)
                self.assertIn("--new-search", resume.stdout)
            rows = json.loads((base / "all_wos.json").read_text())
            self.assertEqual([r["title"] for r in rows], [] if pilot else ["Formal"])
        ms = project.members(self.out)
        self.assertEqual([m["source"]["exploratory"] for m in ms], [True, False])
        data = report.load_project(self.out)
        self.assertEqual(report.prisma_numbers(data, report.stats(data))["identified"], 35)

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
