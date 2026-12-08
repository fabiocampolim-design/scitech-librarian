# SPDX-License-Identifier: Apache-2.0
"""Project reports with damaged evidence in otherwise usable research directories."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project

if __package__:
    from .report_assertions import diagnostic_text
else:
    from report_assertions import diagnostic_text


class DamagedDraftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "draft_[evidence]_"

    def archive(self, stamp, title):
        run = self.root / "runs" / stamp
        rows = [{"title": title, "doi": "10.1234/" + title, "block": "A", "backend": "ads"}]
        project.write_json(run / "counts.json", {"A": {"ads": 7}})
        project.write_json(run / "records" / "A_ads.json", rows)
        return run

    def cli(self, *args):
        dest = self.root / "draft"
        proc = subprocess.run([sys.executable, str(ROOT / "report.py"), "--outdir", str(self.root),
                               "--project", "--out", str(dest), "--level", "full", *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return (dest / "report.md").read_text(encoding="utf-8")

    def test_excluded_earlier_damage_keeps_selected_totals_and_discovery_unknown(self):
        jan = self.archive("20260101T000000", "older")
        bad = jan / "records" / "A_ads.json"
        bad.write_text("[")
        self.archive("20260201T000000", "later")
        project.write_json(self.root / "project.json", {"exclude": [jan.name]})
        md = self.cli("--since", "2026-02-01", "--diff")
        self.assertIn(str(bad), diagnostic_text(md))
        self.assertIn("| Total | 7 | 7 | 1 | 1 | -- |", md)
        self.assertIn("later", md)
        self.assertNotIn("#### later\n", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", md)
        self.assertEqual(bad.read_text(), "[")

    def test_selected_damage_keeps_independent_papers_and_totals(self):
        early = self.archive("20260101T000000", "earlier")
        late = self.archive("20260201T000000", "broken")
        (late / "records" / "A_ads.json").write_text("[")
        project.write_json(late / "records" / "B_foo.json", [
            {"title": "Surviving second block", "doi": "10.1234/survivor", "block": "B", "backend": "foo"}])
        md = self.cli()
        self.assertIn("Surviving second block", md)
        self.assertIn("earlier", md)
        self.assertIn("| Records identified from databases | -- |", md)
        self.assertIn("| Total | 14 | -- | -- | -- | -- |", md)
        self.assertIn("B / foo: Retrieved rows have no archived hit observation.", diagnostic_text(md))
        ads = self.cli("--backends", "ads")
        self.assertIn("| Records identified from databases | 14 |", ads)
        self.assertNotIn("B / foo:", diagnostic_text(ads))
        self.assertIn("| Records retrieved (downloaded / ingested) | -- |", md)
        self.assertIn("| Removed before screening: duplicates | -- |", md)
        self.assertIn(early.name, md)
        self.assertIn("2026-01-01", md)
        filtered = self.cli("--blocks", "B")
        self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", filtered)
        self.assertIn("| Removed before screening: duplicates | 0 |", filtered)
        self.assertIn("Surviving second block", filtered)

    def test_unreadable_import_manifest_preserves_other_members(self):
        self.archive("20260201T000000", "later")
        bad = self.root / "manual" / "old-export" / "source.json"
        project.write_json(bad, {})
        project.write_json(bad.parent / "records.json", [])
        bad.write_text("[")
        md = self.cli("--sources", "auto", "--since", "2026-02-01", "--diff")
        self.assertIn(str(bad), diagnostic_text(md))
        self.assertIn("| Total | 7 | 7 | 1 | 1 | -- |", md)
        self.assertIn("later", md)
        with self.assertRaises(ValueError):
            project.members(self.root)

    def test_damaged_count_file_keeps_raw_evidence(self):
        run = self.archive("20260101T000000", "intact")
        (run / "counts.json").unlink()
        md = self.cli()
        self.assertIn("#### intact", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", md)
        self.assertIn("| Records identified from databases | -- |", md)
        self.assertIn(str(run / "counts.json"), diagnostic_text(md))

    def test_unusable_search_settings_preserve_verified_data_and_unknown_mode(self):
        run = self.archive("20260101T000000", "intact")
        for invalid in ({"counts_only": []}, {"acquisition": {"A": []}}):
            with self.subTest(invalid=invalid):
                project.write_json(run / "meta.json", invalid)
                md = self.cli()
                self.assertIn("#### intact", md)
                self.assertIn(str(run / "meta.json"), diagnostic_text(md))
                self.assertIn("| Mode | not recorded |", md)
                self.assertIn("| Records screened | -- |", md)
                self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", md)

    def test_underscored_block_and_provider_resolve_using_archived_pair(self):
        run = self.archive("20260101T000000", "intact")
        project.write_json(run / "counts.json", {"A": {"ads": 7}, "LASER_OPTICS": {"lab_index": 23}})
        bad = run / "records" / "LASER_OPTICS_lab_index.json"
        bad.write_text("[")
        all_blocks = self.cli()
        self.assertIn("| Records retrieved (downloaded / ingested) | -- |", all_blocks)
        unaffected = self.cli("--blocks", "A")
        self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", unaffected)
        self.assertIn(str(bad), diagnostic_text(unaffected))

    def test_damaged_project_screening_form_keeps_acquisition_results(self):
        self.archive("20260101T000000", "intact")
        form = self.root / "screening.json"
        form.write_text("{")
        md = self.cli()
        self.assertIn(str(form), diagnostic_text(md))
        self.assertIn("| Records screened | -- |", md)
        self.assertIn("| Records retrieved (downloaded / ingested) | 1 |", md)

    def test_later_damage_does_not_invalidate_earlier_discovery(self):
        self.archive("20260101T000000", "first")
        later = self.archive("20260201T000000", "damaged")
        (later / "records" / "A_ads.json").write_text("[")
        md = self.cli("--until", "2026-01-31", "--diff")
        self.assertIn("| Total | 7 | 7 | 1 | 1 | 1 |", md)
        self.assertIn("#### first\n", md)
        self.assertNotIn(later.name, md)


if __name__ == "__main__":
    unittest.main()
