# SPDX-License-Identifier: Apache-2.0
"""Offline project update reports, exercised through the public CLI."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JAN = "20260115T120000"
FEB = "20260215T120000-00000000-0000-4000-8000-000000000002"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def paper(letter, backend, block="Q"):
    return {"doi": "10.1234/" + letter, "title": "Paper " + letter,
            "backend": backend, "block": block}


class ProjectUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def run_archive(self, ident, backend, letters):
        run = self.out / "runs" / ident
        save(run / "counts.json", {"Q": {backend: len(letters)}})
        save(run / "records" / f"Q_{backend}.json", [paper(x, backend) for x in letters])
        return run

    def manual_archive(self, name, date, backend, letters, method="database"):
        src = self.out / "manual" / name
        save(src / "source.json", {"name": backend, "ingested": date, "method": method})
        save(src / "records.json", [paper(x, "manual:" + backend) for x in letters])

    def report(self, *opts):
        dest = self.out / "rendered"
        subprocess.run([sys.executable, str(ROOT / "report.py"), "--project", "--quiet",
                        "--outdir", str(self.out), "--out", str(dest),
                        "--level", "full", "--format", "md", *opts],
                       check=True, capture_output=True, text=True)
        return (dest / "report.md").read_text(encoding="utf-8")

    def test_pilot_discoveries_survive_and_latest_selects_the_last_formal_run(self):
        early = self.run_archive(JAN, "ads", "AC")
        save(early / "meta.json", {"exploratory": True})
        self.run_archive(FEB, "scopus", "AB")
        late = self.run_archive("20260301T000000", "ads", "D")
        save(late / "meta.json", {"exploratory": True})
        md = self.report("--latest", "--diff")
        self.assertIn("#### Paper B\n", md)
        self.assertNotIn("#### Paper A\n", md)
        self.assertNotIn("#### Paper D\n", md)
        self.assertIn("| Records identified from databases | 2 |", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 2 |", md)
        form = json.loads((self.out / "screening.json").read_text())
        self.assertIsNone(form["members"])  # A discoveries-only report cannot confirm screening totals.
        md = self.report("--until", "2026-01-31")
        self.assertIn(early.name, md)
        self.assertNotIn(late.name, md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 0 |", md)
        # An old, unscoped screening log may include pilots. A confirmed formal list is unambiguous.
        save(self.out / "screening.json", {"records_screened": 2})
        self.assertIn("| Records screened | -- |", self.report())
        save(self.out / "screening.json", {"members": [f"runs/{FEB}"], "records_screened": 2})
        self.assertIn("| Records screened | 2 |", self.report())

    def test_february_retrievals_discoveries_and_duplicates(self):
        self.run_archive(JAN, "ads", "A")
        self.run_archive(FEB, "scopus", "AB")
        for opts in [("--since", "2026-02-01"), ("--since", "2026-02-01", "--backends", "scopus"),
                     ("--latest",)]:
            with self.subTest(opts=opts):
                md = self.report(*opts, "--diff")
                self.assertIn("| Records retrieved (downloaded / ingested) | 2 |", md)
                self.assertIn("| Removed before screening: duplicates | 0 |", md)
                self.assertIn("| Records to screen (unique) | 2 |", md)
                self.assertIn("| Total | 2 | 2 | 2 | 2 | 1 |", md)
                self.assertIn("#### Paper B\n", md)
                self.assertNotIn("#### Paper A\n", md)
                self.assertIn("2026-01-15", md)
                self.assertIn(f"ads@{JAN}, scopus@{FEB}", md)
                self.assertRegex(md, rf"\| {FEB} \| run \| .*? \| database \| 2 \| 1 \|")

    def test_zero_new_keeps_real_duplicates_within_the_selection(self):
        self.run_archive(JAN, "ads", "A")
        self.run_archive(FEB, "scopus", "AA")
        md = self.report("--since", "2026-02-15", "--until", "2026-02-15", "--diff")
        self.assertIn("| Total | 2 | 2 | 2 | 1 | 0 |", md)
        self.assertIn("| Removed before screening: duplicates | 1 |", md)
        self.assertIn("| Records to screen (unique) | 1 |", md)
        self.assertNotIn("#### Paper A\n", md)

    def test_latest_with_a_window_uses_project_discoveries_within_that_window(self):
        self.run_archive(JAN, "ads", "A")
        self.run_archive(FEB, "scopus", "AB")
        md = self.report("--latest", "--since", "2026-01-01", "--until", "2026-02-28", "--diff")
        self.assertIn("| Total | 2 | 2 | 2 | 2 | 2 |", md)
        self.assertIn("#### Paper A\n", md)

    def test_a_transient_input_cannot_change_a_historical_report(self):
        self.run_archive(JAN, "ads", "A")
        extra = self.out / "today.ris"
        extra.write_text("TY  - JOUR\nTI  - Paper B\nER  -\n", encoding="utf-8")
        # The date of a transient source is the time of the report.
        md = self.report("--until", "2000-01-01", "--records", str(extra))
        self.assertNotIn("Paper B", md)
        self.assertNotIn("manual:today", md)

    def test_manual_discovery_survives_type_filter_and_member_exclusion(self):
        self.manual_archive("export", "2026-01-05 12:00:00", "export", "AC")
        self.run_archive(FEB, "scopus", "AB")
        for excluded in ([], ["export"]):
            with self.subTest(excluded=excluded):
                save(self.out / "project.json", {"exclude": excluded})
                md = self.report("--sources", "auto", "--since", "2026-02-01", "--diff")
                self.assertIn("| Total | 2 | 2 | 2 | 2 | 1 |", md)
                self.assertIn(f"manual:export@export, scopus@{FEB}", md)
                self.assertIn("2026-01-05", md)
                self.assertNotIn("Paper C", md)

    def test_first_seen_survives_backend_filter_without_a_date_filter(self):
        self.run_archive(JAN, "ads", "AC")
        self.run_archive(FEB, "scopus", "AB")
        md = self.report("--backends", "scopus")
        self.assertIn("#### Paper A\n", md)
        self.assertNotIn("Paper C", md)
        self.assertIn(f"ads@{JAN}, scopus@{FEB}", md)
        self.assertIn("| 2026-01 | 1 |", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 2 |", md)
        self.assertRegex(md, rf"\| {JAN} \| run \| .*? \| database \| 0 \| 0 \|")
        self.assertRegex(md, rf"\| {FEB} \| run \| .*? \| database \| 2 \| 1 \|")
        historical = self.report("--until", "2026-01-31", "--diff")
        self.assertNotIn(FEB, historical)
        self.assertIn("| Total | 2 | 2 | 2 | 2 | 2 |", historical)

    def test_venue_filtered_earlier_occurrence_is_archived_discovery_evidence(self):
        jan = self.run_archive(JAN, "ads", "")
        save(jan / "junk.json", [paper("A", "ads")])
        self.run_archive(FEB, "scopus", "AB")
        md = self.report("--since", "2026-02-01", "--backends", "scopus", "--diff")
        self.assertIn("| Total | 2 | 2 | 2 | 2 | 1 |", md)
        self.assertIn(f"ads@{JAN}, scopus@{FEB}", md)
        self.assertNotIn("#### Paper A\n", md)

    def test_manual_actions_with_shared_backend_preserve_prisma_methods(self):
        self.manual_archive("db-export", "2026-01-06", "catalogue", "A", "database")
        self.manual_archive("citation-export", "2026-02-06", "catalogue", "B", "citation")
        self.manual_archive("friend", "2026-02-14", "friend", "C", "expert")
        md = self.report("--sources", "manual", "--backends", "manual:catalogue")
        self.assertIn("| Records identified from databases | -- |", md)
        self.assertIn("| Records identified via other methods | 1 |", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 2 |", md)
        db_row = next(row for row in md.splitlines() if row.startswith("| db-export | manual |"))
        self.assertIn("catalogue", db_row)
        self.assertIn("| 6 | Contacts | none recorded |", md)


if __name__ == "__main__":
    unittest.main()
