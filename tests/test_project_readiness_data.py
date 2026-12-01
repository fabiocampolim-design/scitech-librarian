# SPDX-License-Identifier: Apache-2.0
"""Offline checks for project evidence, record identity and manual database exports."""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journals
import project


class ReadinessDataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def cli(self, script, *args):
        return subprocess.run([sys.executable, str(ROOT / script), *args, "--outdir", str(self.root)],
                              cwd=self.root, capture_output=True, text=True)

    def test_invalid_manifest_cannot_be_replaced_by_label(self):
        manifest = self.root / "project.json"
        for invalid in ('{"exclude":["hidden"],', '{"exclude":"hidden"}', '[]'):
            with self.subTest(invalid=invalid):
                manifest.write_text(invalid, encoding="utf-8")
                result = self.cli("project.py", "label", "member", "screened")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(manifest), result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertEqual(manifest.read_text(encoding="utf-8"), invalid)

    def test_damaged_metrics_cannot_be_replaced_by_import(self):
        store = journals.store_path(self.root)
        store.parent.mkdir()
        table = self.root / "metrics.csv"
        table.write_text("name,metric\nNew,7\n", encoding="utf-8")
        for invalid in ('{"old":', '[]', '{"old":{"metrics":[]}}'):
            with self.subTest(invalid=invalid):
                store.write_text(invalid, encoding="utf-8")
                result = self.cli("journals.py", "import-csv", str(table), "--provider", "x",
                                  "--year", "2025", "--name-col", "name", "--value-col", "metric")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(store), result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertEqual(store.read_text(encoding="utf-8"), invalid)

    def test_corrupt_missing_and_short_raw_evidence_cannot_be_counted_as_zero(self):
        run = self.root / "runs" / "January"
        self.write(run / "state.json", {"status": "complete"})
        self.write(run / "meta.json", {"archive_version": 2, "record_files": {"A_ads.json": 1},
                                       "junk_count": 0})
        self.write(run / "counts.json", {"A":{"ads": 1}})
        record = {"title": "A", "doi":"10.1/a", "backend":"ads", "block":"A"}
        self.write(run / "all_records.json", [record])
        path = self.write(run / "records" / "A_ads.json", [record])
        m, = project.members(self.root)
        self.assertEqual(len(project.member_records(m)), 1)
        for bad in ('[', '[]', '[42]', None):
            with self.subTest(bad=bad):
                if bad is None:
                    path.unlink()
                else:
                    path.write_text(bad, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "A_ads.json"):
                    project.member_records(m)

    def test_running_archive_hidden_and_missing_final_marker_reported(self):
        runs = self.root / "runs"
        for name in ["legacy", "active"]:
            self.write(runs / name / "counts.json", {})
        self.write(runs / "active" / "state.json", {"status": "running"})
        self.assertEqual([m["id"] for m in project.run_members(self.root)], ["legacy"])
        self.write(runs / "damaged" / "counts.json", {})
        self.write(runs / "damaged" / "meta.json", {"archive_version": 2})
        with self.assertRaisesRegex(ValueError, "state.json"):
            project.run_members(self.root)

    def test_missing_manual_evidence_is_visible(self):
        path = self.root / "manual" / "known"
        self.write(path / "source.json", {"name":"export", "n_records":1})
        with self.assertRaisesRegex(ValueError, "records.json"):
            project.members(self.root)
        records = self.write(path / "records.json", [])
        m, = project.members(self.root)
        with self.assertRaisesRegex(ValueError, "records.json"):
            project.member_records(m)
        records.write_text("[null]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "records.json"):
            project.member_records(m)

    def test_underidentified_records_kept_and_exact_title_author_year_merge(self):
        prefix = "Outcomes following early intervention in adults from the multicentre population study in "
        a = {"title": prefix + "France", "authors":["Marie Henri"], "year":2023}
        b = {"title": prefix + "Australia", "authors":["Lena South"], "year":2024}
        weak = {"title":"Editorial"}
        recs = project.merge([a, b, dict(a), weak.copy(), weak.copy(), {"title":""}])
        self.assertEqual(len(recs), 5)
        self.assertEqual(sum(bool(r.get("match_review")) for r in recs), 3)
        self.assertEqual(len({project.rec_key(r) for r in recs}), 5)

    def test_separate_ad_hoc_merges_keep_underidentified_occurrences_independent(self):
        left = project.merge([{"title":"Postscript"}])
        right = project.merge([{"title":"Editorial"}])
        self.assertEqual(len(project.merge(left + right)), 2)

    def test_journal_identity_keeps_conflicting_issns_and_resolves_secondary_issn(self):
        store = {}
        journals.import_jcr("Journal name,ISSN,eISSN,2024 JIF\n"
                            "Review (Alpha),1111-1111,1234-1234,1.2\n"
                            "Review (Beta),2222-2222,,7.5\n", store)
        def lookup(issn, name):
            return journals.metric_value(journals.lookup(store, {"issn":issn,"journal":name}), "jcr_if")[0]
        self.assertEqual(lookup("1111-1111", "Review"), 1.2)
        self.assertEqual(lookup("1234-1234", ""), 1.2)
        self.assertEqual(lookup("2222-2222", "Review"), 7.5)
        self.assertIsNone(lookup("3333-3333", "Review (Alpha)"))
        self.assertIsNone(lookup("", "Review"))

    def test_working_directories_and_approved_sources_are_project_specific(self):
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.root)
        self.assertEqual(project.resolve_outdir(None), self.root / "lit")
        d = self.root / "paper" / "tools"
        d.mkdir(parents=True)
        with patch.object(project, "HERE", d), patch.object(project, "ROOT", d.parent):
            os.chdir(d)
            self.assertEqual(project.resolve_outdir(None), d.parent / "lit")
        result = self.cli("project.py", "init", "--name", "Review", "--backends", "openalex")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(project.load_project(self.root)["approved_backends"], ["openalex"])

    def test_simultaneous_labels_keep_each_edit(self):
        labels = [str(i) for i in range(12)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(lambda key: self.cli("project.py", "label", key, key), labels))
        self.assertTrue(all(result.returncode == 0 for result in results))
        self.assertEqual(project.load_project(self.root)["labels"], dict(zip(labels, labels)))

    def test_malformed_record_fields_and_missing_legacy_occurrences_are_visible(self):
        run = self.root / "runs" / "January"
        self.write(run / "counts.json", {"A": {"ads": 2}})
        path = self.write(run / "records" / "A_ads.json", [{"title": ["wrong type"]}])
        member, = project.members(self.root)
        with self.assertRaisesRegex(ValueError, "A_ads.json"):
            project.member_records(member)
        self.write(path, [{"title": "One", "doi": "10.1/one"}])
        self.write(run / "all_records.json", [{"title":"One","doi":"10.1/one"}, {"title":"Lost","doi":"10.1/lost"}])
        with self.assertRaisesRegex(ValueError, "records"):
            project.member_records(member)

    def test_new_wos_walk_cannot_assign_a_previous_export_to_a_new_search(self):
        base = self.root / "manual_wos"
        self.write(base / "counts.json", {"A": "37"})
        old = base / "ris" / "A.ris"
        old.parent.mkdir()
        old.write_text("TY  - JOUR\nTI  - Previously retrieved\nER  -\n", encoding="utf-8")
        first = self.cli("wos_manual.py", "ingest")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        queries = self.write(self.root / "q.json", {"A":{"groups":[["coding"]]}})
        result = subprocess.run([sys.executable, str(ROOT / "wos_manual.py"), "walk", "--new-search",
                                 "--outdir", str(self.root), "--queries", str(queries)],
                                input="\n54\n2025-02-03\n", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.cli("wos_manual.py", "ingest")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("pending", result.stdout)
        self.assertEqual(len(project.members(self.root)), 1)
        self.assertTrue(old.is_file())
        current = json.loads((base / "counts.json").read_text(encoding="utf-8"))
        self.assertEqual(current["A"]["previous_searches"], [{"reported_hits":"37"}])

    def test_wos_zero_without_ris_is_archived_once(self):
        base = self.root / "manual_wos"
        self.write(base / "counts.json", {"A": 0})
        for _ in range(2):
            result = self.cli("wos_manual.py", "ingest")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        m, = project.members(self.root)
        self.assertEqual((m["source"]["reported_hits"], project.member_records(m)), (0, []))

    def test_wos_rerun_preserves_counts_dates_and_originals(self):
        base = self.root / "manual_wos"
        counts = self.write(base / "counts.json", {"A":"37", "B":{"reported_hits":12,
                                  "search_date":"2025-05-10", "search_id":"guided-B"}})
        ris = base / "ris"
        ris.mkdir()
        def export(block):
            path = ris / (block + ".ris")
            path.write_text(f"TY  - JOUR\nTI  - {block}\nDO  - 10.1/{block}\nER  -\n", encoding="utf-8")
            return path.read_bytes()
        original = export("A")
        for block in (None, "B", None):
            if block:
                export(block)
            result = self.cli("wos_manual.py", "ingest")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        sources = [m["source"] for m in project.members(self.root)]
        self.assertEqual(len(sources), 2)
        sources.sort(key=lambda s: s["block"])
        self.assertEqual([(s["reported_hits"], s["search_date"]) for s in sources],
                         [(37, ""), (12, "2025-05-10")])
        s = sources[0]
        self.assertEqual((self.root / "manual" / s["import_id"] / s["inputs"][0]["path"]).read_bytes(), original)
        self.write(counts, {"A":"37","B":{"reported_hits": 8, "search_date":"2026-06-01",
                                          "search_id":"next-B"}})
        self.assertEqual(self.cli("wos_manual.py", "ingest").returncode, 0)
        sources = [m["source"] for m in project.members(self.root) if m["source"]["block"] == "B"]
        self.assertEqual(len({s["search_id"] for s in sources}), 2)


if __name__ == "__main__":
    unittest.main()
