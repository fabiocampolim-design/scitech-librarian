# SPDX-License-Identifier: Apache-2.0
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian_audit as audit
import project


class DecisionHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.study = Path(temp.name) / "study"
        self.study.mkdir()

    def cli(self, *args, who="", reason="", success=True):
        env = dict(os.environ, LIBRARIAN_ACTOR=who, LIBRARIAN_REASON=reason)
        result = subprocess.run([sys.executable, str(ROOT / "project.py"), *args, "--outdir", str(self.study)],
                                capture_output=True, text=True, env=env)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result

    def history(self):
        return json.loads(self.cli("history", "--json").stdout)

    def test_project_changes_preserve_actor_reason_values_and_correction_in_a_portable_history(self):
        self.cli("init", "--name", "Oxygen", "--backends", "ads", who="Fabio", reason="Approved protocol")
        project.write_json(self.study / "runs" / "batch" / "counts.json", {"A": {"ads": 0}})
        for command, who, reason in [
                (["label", "batch", "pilot"], "Ana", "Initial classification"),
                (["label", "batch", "formal"], "Fabio", "Verified against protocol"),
                (["exclude", "batch"], "Ana", "Duplicate search"),
                (["include", "batch"], "Fabio", "Independent search"),
                (["approve-backends", "ads", "openalex"], "Fabio", "Protocol amendment")]:
            self.cli(*command, "--who", who, "--reason", reason)
        timeline = self.history()
        first, second = [e for e in timeline if e["action"] == "label"]
        self.assertEqual([first["after"], second["before"], second["after"]], ["pilot", "pilot", "formal"])
        self.assertEqual((second["who"], second["reason"], second["supersedes"]),
                         ("Fabio", "Verified against protocol", first["id"]))
        self.assertTrue(first["at"] <= second["at"])
        self.assertEqual([e["after"] for e in timeline if e["action"] == "exclude"], [True, False])
        self.assertEqual([e["after"] for e in timeline if e["action"] == "approved_backends"],
                         [["ads"], ["ads", "openalex"]])
        copied = self.study.with_name("moved")
        shutil.copytree(self.study, copied)
        self.study = copied
        self.assertEqual(self.history(), timeline)

    def test_legacy_observation_and_later_clarification_are_separate(self):
        manifest = self.study / "project.json"
        original = b'{"labels":{"batch":"trial"}}'
        manifest.write_bytes(original)
        legacy, = [e for e in self.history() if e["action"] == "label"]
        self.assertIsNone(legacy["who"])
        self.assertIsNone(legacy["at"])
        self.assertIsNone(legacy["reason"])
        self.assertEqual(manifest.read_bytes(), original)
        self.cli("clarify", legacy["id"], "Listed as a pilot in notebook 4",
                 who="Ana", reason="Checked the original notebook")
        timeline = self.history()
        self.assertIn(legacy, timeline)
        note, = [e for e in timeline if e["action"] == "clarification"]
        self.assertEqual(note["target"], legacy["id"])
        self.assertEqual(note["who"], "Ana")
        self.assertIsNotNone(note["at"])

    def test_history_includes_each_import_and_corrective_original(self):
        file = self.study.parent / "export.csv"
        file.write_text("title\nFirst export\n")
        self.cli("ingest", str(file), "--who", "Ana", "--reason", "Initial export")
        first, = [e for e in self.history() if e["action"] == "import"]
        file.write_text("title\nCorrected export\n")
        invalid = self.cli("ingest", str(file), "--supersedes", first["target"], "--who", "Fabio", success=False)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("--reason", invalid.stdout + invalid.stderr)
        self.cli("ingest", str(file), "--supersedes", first["target"], "--who", "Fabio",
                 "--reason", "Recovered missing abstract")
        first_again, correction = [e for e in self.history() if e["action"] == "import"]
        self.assertEqual(first_again, first)
        self.assertEqual(correction["supersedes"], first["id"])
        self.assertEqual(correction["reason"], "Recovered missing abstract")
        self.assertEqual(correction["who"], "Fabio")
        self.assertEqual((self.study / "manual" / first["target"] / "originals/1/export.csv").read_text(),
                         "title\nFirst export\n")

    def test_malformed_decision_history_prevents_overwrite(self):
        manifest = self.study / "project.json"
        original = b'{"history":"damaged"}'
        manifest.write_bytes(original)
        result = self.cli("label", "batch", "x", who="Ana", reason="Review", success=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(manifest.read_bytes(), original)

    def test_older_form_keeps_unknown_attribution_when_a_report_observes_it(self):
        (self.study / "screening.json").write_text('{"records_screened":3}')
        original, = [e for e in self.history() if e["target"] == "screening.json#records_screened"]
        self.assertIsNone(original["who"])
        self.assertIsNone(original["at"])
        result = subprocess.run([sys.executable, str(ROOT / "report.py"), "--project", "--outdir", str(self.study),
                                 "--who", "Reader", "--reason", "Inspect the current form"], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        (self.study / "screening.json").write_text('{"records_screened":2}')
        values = [e for e in self.history() if e["target"] == "screening.json#records_screened"]
        self.assertEqual({e["after"] for e in values}, {2, 3})
        self.assertTrue(all(e["who"] is None and e["at"] is None for e in values))

    def test_lost_approval_and_unreadable_independent_inputs_remain_visible(self):
        self.cli("init", "--name", "Study", "--backends", "ads", who="Ana", reason="Protocol")
        manifest = self.study / "project.json"
        p = json.loads(manifest.read_bytes())
        del p["approved_backends"]
        manifest.write_text(json.dumps(p))
        for relative, content in (("manual/old/source.json", "{"), ("audit/events/bad.json", '{"id":"bad"}')):
            path = self.study / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        rows = self.history()
        self.assertEqual({e["target"] for e in rows if e["action"] == "unavailable"},
                         {"manual/old/source.json", "audit/events/bad.json"})
        self.assertEqual({e["who"] for e in rows if e["action"] == "approved_backends"}, {"Ana", None})
        self.cli("history")

    def test_screening_agent_cannot_approve_a_database_change(self):
        self.cli("authorize", "Agent", who="Ana", reason="Screen records")
        for command in (["approve-backends", "scopus"], ["init", "--name", "x", "--backends", "scopus"]):
            self.assertNotEqual(self.cli(*command, who="Agent", reason="Expand", success=False).returncode, 0)
        self.assertNotIn("approved_backends", json.loads((self.study / "project.json").read_text()))

    def test_interrupted_identical_write_is_not_misattributed_to_a_completed_operation(self):
        target = self.study / "journals" / "metrics.json"
        audit.versioned_write(self.study, target, {"old": 1}, "metrics", "Ana", "Initial values")
        atomic = audit._atomic

        def interrupted(path, data):
            if path == target.resolve():
                raise OSError("interrupted before publication")
            atomic(path, data)

        with patch.object(audit, "_atomic", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "interrupted before publication"):
                audit.versioned_write(self.study, target, {"old": 1}, "metrics", "Ben", "Refresh")
        pending, = [e for e in self.history() if e["who"] == "Ben"]
        self.assertEqual(pending["status"], "unchanged; publication unknown")
        audit.versioned_write(self.study, target, {"old": 2}, "metrics", "Ana", "Updated values")
        self.assertIn(pending, self.history())

    def test_known_offsets_order_events_by_instant(self):
        for name, stamp in (("later", "2026-12-05T08:00:00-03:00"), ("earlier", "2026-12-05T10:30:00+00:00")):
            path = self.study / "manual" / name / "source.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"recorded_at": stamp, "ingested": stamp}))
        self.assertEqual([e["target"] for e in self.history()], ["earlier", "later"])

    def test_python_settings_save_keeps_history_and_refuses_a_stale_writer(self):
        old = project.load_project(self.study)
        settings = project.load_project(self.study)
        settings["defaults"]["metric"] = "jcr_jif"
        project.save_project(self.study, settings, who="Ana", reason="Protocol specifies JCR")
        old["labels"]["batch"] = "pilot"
        with self.assertRaisesRegex(ValueError, "reload"):
            project.save_project(self.study, old, who="Ben", reason="Pilot classification")
        event, = [e for e in self.history() if e["action"] == "defaults"]
        self.assertEqual((event["who"], event["after"]), ("Ana", {"metric": "jcr_jif"}))
        settings["defaults"]["metric"] = "sjr"
        project.save_project(self.study, settings, who="Ana", reason="Amended protocol")
        self.assertEqual([e["after"]["metric"] for e in self.history() if e["action"] == "defaults"],
                         ["jcr_jif", "sjr"])


if __name__ == "__main__":
    unittest.main()
