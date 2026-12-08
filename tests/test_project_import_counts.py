# SPDX-License-Identifier: Apache-2.0
"""Count an exact export once per search while retaining each import action."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import project
import report


class ImportCountsTests(unittest.TestCase):
    def test_zero_hit_manual_export_warns_on_import_and_in_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "export.csv"
            export.write_bytes(b"title,doi\nPaper,10.5555/1\n")
            proc = subprocess.run([sys.executable, project.__file__, "ingest", str(export), "--outdir", tmp,
                                   "--method", "database", "--reported-hits", "0"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("0 hits", proc.stdout + proc.stderr)
            member, = project.members(root)
            src = member["source"]
            self.assertEqual((src["reported_hits"], src["n_records"]), (0, 1))
            self.assertEqual((member["path"] / src["inputs"][0]["path"]).read_bytes(), export.read_bytes())
            data = report.load_project(root)
            counts = report.stats(data)
            self.assertEqual((counts["n_identified"], counts["n_retrieved"], counts["n_unique"]), (0, 1, 1))
            message, = [m for m in report.diagnostics(data) if "0 hits" in m]
            self.assertIn(member["id"], message)

    def test_separate_linked_imports_can_supply_the_zero_and_the_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zero = project.ingest(root, [], "WoS", block="A", method="database", reported_hits=0)
            self.assertFalse(report.diagnostics(report.load_project(root)))
            export = root / "batch.csv"
            export.write_bytes(b"title,doi\nPaper,10.5555/1\n")
            project.ingest(root, [export], "independent", block="B", method="database", reported_hits=4)
            self.assertFalse(report.diagnostics(report.load_project(root)))
            batch = project.ingest(root, [export], "WoS", block="A", same_search_as=zero["import_id"])
            data = report.load_project(root)
            warning, = [m for m in report.diagnostics(data) if "0 hits" in m]
            for src in (zero, batch):
                self.assertIn(src["import_id"], warning)
            report.apply_filters(data, blocks=["B"])
            self.assertFalse(report.diagnostics(data))

    def test_twenty_records_three_actions_two_searches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "export.json"
            export.write_text(json.dumps([{"title": f"Paper {i}", "doi": f"10.5555/{i}"}
                                          for i in range(20)]), encoding="utf-8")
            first = project.ingest(root, [export], "database", method="database")
            repeat = project.ingest(root, [export], "database", method="database",
                                    same_search_as=first["import_id"])
            third = project.ingest(root, [export], "database", method="database")
            data = report.load_project(root)
            counts = report.stats(data)

            self.assertIsNone(counts["n_identified"])
            self.assertEqual(40, counts["n_fetched"])
            self.assertEqual(20, counts["n_unique"])
            self.assertEqual(20, counts["n_dupes"])
            self.assertEqual({first["import_id"], repeat["import_id"], third["import_id"]},
                             {m["id"] for m in data["members"]})
            self.assertEqual(3, len(data["unique"][0]["found_by"]))

    def test_linked_imports_use_the_researchers_only_recorded_count(self):
        for first_has_count in (False, True):
            with self.subTest(first_has_count=first_has_count), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                file = root / "export.csv"
                file.write_text("title,doi\nPaper,10.5555/1\n", encoding="utf-8")
                first = project.ingest(root, [file], "database", block="A", method="database",
                                       **({"reported_hits": 37} if first_has_count else {}))
                project.ingest(root, [file], "database", block="A", method="database",
                               same_search_as=first["import_id"],
                               **({} if first_has_count else {"reported_hits": 37}))
                data = report.load_project(root)
                counts = report.stats(data)
                self.assertEqual((37, 1), (counts["n_identified"], counts["n_retrieved"]))
                project.ingest(root, [file], "database", block="A", method="database")
                data = report.load_project(root)
                md = report.render_md(*report.build(data))
                self.assertIsNone(report.stats(data)["n_identified"])
                self.assertIn("37 known", md)

    def test_conflicting_linked_counts_produce_a_draft_with_each_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            one, two = root / "one.csv", root / "two.csv"
            one.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            two.write_text("title,doi\nTwo,10.5555/2\n", encoding="utf-8")
            first = project.ingest(root, [one], "WoS", method="database", reported_hits=1)
            second = project.ingest(root, [two], "WoS", method="database", reported_hits=7,
                                    same_search_as=first["import_id"])
            repeat = project.ingest(root, [two], "WoS", method="database", reported_hits=7,
                                    same_search_as=second["import_id"])
            project.ingest(root, [one], "Scopus", method="database", reported_hits=12)
            out = root / "draft"
            proc = subprocess.run([sys.executable, report.__file__, "--project", "--outdir", str(root),
                                   "--out", str(out), "--format", "md"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            draft = (out / "report.md").read_text(encoding="utf-8")
            for source in (first, second, repeat):
                self.assertIn(f"{source['import_id']}={source['reported_hits']}", draft)
            data = report.load_project(root)
            counts = report.stats(data)
            self.assertEqual(counts["db_identified"], {"manual:WoS": None, "manual:Scopus": 12})
            self.assertIsNone(counts["n_identified"])
            self.assertEqual((counts["n_retrieved"], counts["n_unique"]), (3, 2))

    def test_count_conflict_follows_the_search_into_filtered_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            first = project.ingest(root, [export], "first", block="A", method="database", reported_hits=1)
            second = project.ingest(root, [export], "second", block="B", method="database",
                                    reported_hits=7, same_search_as=first["import_id"])
            project.ingest(root, [export], "independent", block="C", method="database", reported_hits=4)
            for scope, expected in (({"blocks": ["A"]}, None), ({"backends": ["manual:second"]}, None),
                                    ({"blocks": ["C"]}, 4)):
                with self.subTest(scope=scope):
                    data = report.apply_filters(report.load_project(root), **scope)
                    self.assertEqual(report.stats(data)["n_identified"], expected)
                    diagnostics = "\n".join(report.diagnostics(data))
                    for source in (first, second):
                        self.assertEqual(source["import_id"] in diagnostics, expected is None)

            settings = project.load_project(root)
            settings["exclude"] = [second["import_id"]]
            project.save_project(root, settings, who="Reviewer", reason="Update fixture settings")
            data = report.load_project(root)
            self.assertEqual(report.stats(data)["n_identified"], 5)
            self.assertFalse(report.diagnostics(data))

    def test_update_uses_conflicts_known_by_its_end_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            with patch.object(project, "datetime") as clock:
                clock.now.side_effect = [datetime(2026, 1, 1), datetime(2026, 2, 1)]
                first = project.ingest(root, [], "WoS", method="database", reported_hits=0)
                second = project.ingest(root, [export], "WoS", method="database", reported_hits=7,
                                        same_search_as=first["import_id"])
            jan = report.load_project(root, until="2026-01-31")
            self.assertEqual(report.stats(jan)["n_identified"], 0)
            self.assertNotIn(second["import_id"], "\n".join(report.diagnostics(jan)))
            feb = report.load_project(root, since="2026-02-01", until="2026-02-28")
            counts = report.stats(feb)
            self.assertIsNone(counts["n_identified"])
            self.assertEqual(counts["n_retrieved"], 1)
            self.assertIn(f"{first['import_id']}=0", "\n".join(report.diagnostics(feb)))

    def test_unanswered_checklist_fields_and_explicit_negative_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "export.csv"
            file.write_text("title,doi\nPaper,10.5555/1\n", encoding="utf-8")
            src = project.ingest(root, [file], "database", method="database")

            def checklist():
                data = report.load_project(root)
                return {item: answer for item, _, answer in report._prisma_s_rows(data, report.stats(data))}
            rows = checklist()
            self.assertNotIn("public APIs", rows["1"])
            self.assertNotIn("archived in queries.json", rows["8"])
            self.assertEqual(rows["9"], "not recorded")
            for item in ("5", "7", "11", "14"):
                self.assertEqual(rows[item], "not recorded")
            self.assertIn("not recorded", rows["13"])
            self.assertNotIn(src["ingested"][:10], rows["13"])
            (root / "screening.json").write_text(json.dumps({
                "peer_review": "No external peer review", "prior_work": "   ",
                "citation_searching": "Not performed"}), encoding="utf-8")
            rows = checklist()
            self.assertEqual(rows["14"], "No external peer review")
            self.assertEqual(rows["5"], "Not performed")
            self.assertEqual(rows["11"], "not recorded")

    def test_repeated_file_in_a_batch_preserves_other_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            one, two = root / "a.csv", root / "b.csv"
            one.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            two.write_text("title,doi\nTwo,10.5555/2\n", encoding="utf-8")
            first = project.ingest(root, [one], "email", method="citation")
            project.ingest(root, [one, two], "email", method="citation",
                           same_search_as=first["import_id"])
            data = report.load_project(root)
            counts = report.stats(data)
            self.assertEqual((2, 2, 2, 0), (counts["n_other"], counts["n_fetched"],
                                            counts["n_unique"], counts["n_dupes"]))

    def test_filtered_report_counts_the_copy_in_its_selected_source_or_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            first = project.ingest(root, [export], "first", block="A", method="database")
            project.ingest(root, [export], "second", block="B", method="database",
                           same_search_as=first["import_id"])
            for scope in ({"backends": ["manual:second"]}, {"blocks": ["B"]}):
                with self.subTest(scope=scope):
                    data = report.apply_filters(report.load_project(root), **scope)
                    counts = report.stats(data)
                    self.assertEqual((1, None, 1), (counts["n_fetched"], counts["n_identified"],
                                                 counts["n_unique"]))
                    self.assertEqual(2, len(data["unique"][0]["found_by"]))

    def test_same_source_name_two_acquisition_methods(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / "one.csv"
            export.write_text("title,doi\nOne,10.5555/1\n", encoding="utf-8")
            project.ingest(root, [export], "provider", method="database")
            project.ingest(root, [export], "provider", method="citation")
            counts = report.stats(report.load_project(root))
            self.assertEqual((None, 1, 2), (counts["n_identified"], counts["n_other"],
                                         counts["n_fetched"]))


if __name__ == "__main__":
    unittest.main()
