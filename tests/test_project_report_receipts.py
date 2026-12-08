# SPDX-License-Identifier: Apache-2.0
from contextlib import redirect_stderr
import io
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import report


ROOT = Path(__file__).resolve().parents[1]


class ReportReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.study = self.base / "study"
        self.run = self.study / "runs" / "20260101T000000"
        (self.run / "records").mkdir(parents=True)
        self.write(self.run / "counts.json", {"Q": {"ads": 2}})
        self.write(self.run / "records/Q_ads.json", [
            {"title": "Old", "doi": "10.1234/old", "year": "2020"},
            {"title": "New", "doi": "10.1234/new", "year": "2025"}])

    def write(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def cli(self, *args):
        p = subprocess.run([sys.executable, str(ROOT / "report.py"), "--outdir", str(self.study),
                            "--quiet", *map(str, args)], text=True, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def receipts(self):
        return sorted((self.study / "audit/reports").glob("*/receipt.json"))

    def test_overwritten_project_report_can_be_replayed_after_inputs_change_and_project_moves(self):
        form = self.study / "screening.json"
        self.write(form, {"members": ["runs/" + self.run.name], "records_screened": 2, "records_excluded": 1})
        transient = self.base / "companion.csv"
        transient.write_text("title,doi,year\nExtra,10.1234/extra,2024\n", encoding="utf-8")
        dest = self.base / "named"
        self.cli("--project", "--records", transient, "--year-from", 2021, "--format", "md", "html",
                 "--out", dest, "--who", "Ana", "--reason", "Interim review")
        original = {fmt: (dest / ("report." + fmt)).read_bytes() for fmt in ("md", "html")}
        record, = self.receipts()
        receipt = json.loads(record.read_text())
        self.assertEqual((receipt["action"], receipt["who"], receipt["reason"]), ("report", "Ana", "Interim review"))
        snapshot = json.loads((record.parent / "snapshot.json").read_text())
        self.assertEqual(snapshot["filters"]["year_from"], 2021)
        self.assertEqual(snapshot["screening_input"]["records_excluded"], 1)
        self.assertIn("runs/" + self.run.name, snapshot["members"])
        self.assertEqual(snapshot["flow"]["all_unique"], 3)
        self.assertEqual(snapshot["statistics"]["n_displayed"], 2)
        self.assertEqual((snapshot["statistics"]["n_identified"], snapshot["statistics"]["n_retrieved"],
                          snapshot["statistics"]["n_unique"]), (2, 3, 3))
        self.assertIsNone(snapshot["flow"]["excluded"])
        self.assertEqual(snapshot["outputs"]["md"]["sha256"], hashlib.sha256(original["md"]).hexdigest())
        self.assertEqual(snapshot["transient_inputs"][0]["sha256"], hashlib.sha256(transient.read_bytes()).hexdigest())
        self.assertTrue(snapshot["document"]["nodes"])
        transient.unlink()
        self.write(form, {"members": ["runs/" + self.run.name], "records_screened": 2, "records_excluded": 0})
        self.cli("--project", "--out", dest, "--format", "md")
        self.assertNotEqual((dest / "report.md").read_bytes(), original["md"])
        self.assertEqual(len(self.receipts()), 2)
        moved = self.base / "copy"
        shutil.copytree(self.study, moved)
        self.study = moved
        replay = self.base / "replay"
        self.cli("--replay", receipt["id"], "--out", replay)
        for fmt, content in original.items():
            self.assertEqual((replay / ("report." + fmt)).read_bytes(), content)

    def test_quiet_pdf_only_publishes_and_replays_its_unicode_companion(self):
        self.write(self.run / "records/Q_ads.json", [{"title": "Study β 李", "year": "2025"}])
        dest = self.base / "named"
        dest.mkdir()
        (dest / "report.txt").write_bytes(b"unrelated")
        with patch.dict(os.environ, {"PATH": ""}):
            result = subprocess.run([sys.executable, str(ROOT / "report.py"), str(self.run),
                                     "--quiet", "--format", "pdf", "--out", str(dest)],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("builtin", result.stderr)
        pdf = (dest / "report.pdf").read_bytes()
        name = re.search(rb"Original Unicode text: ([A-Za-z0-9._-]+)", pdf).group(1).decode()
        self.assertEqual((dest / "report.txt").read_bytes(), b"unrelated")
        self.assertIn("Study β 李", (dest / name).read_text(encoding="utf-8"))
        receipt, = self.receipts()
        replay = self.base / "replay"
        self.cli("--replay", receipt.parent.name, "--out", replay)
        self.assertEqual({p.name for p in replay.iterdir()}, {"report.pdf", name})
        for p in replay.iterdir():
            self.assertEqual(p.read_bytes(), (dest / p.name).read_bytes())

    def test_failed_receipt_leaves_existing_outputs_and_no_orphan_companion(self):
        self.write(self.run / "records/Q_ads.json", [{"title": "Study β", "year": "2025"}])
        dest = self.base / "named"
        dest.mkdir()
        (dest / "report.pdf").write_bytes(b"existing")
        warnings = io.StringIO()
        with redirect_stderr(warnings), patch("render.shutil.which", return_value=None), \
             patch.object(report._archive, "publish", side_effect=OSError("receipt unavailable")), \
             self.assertRaisesRegex(OSError, "receipt unavailable"):
            report.write_reports(self.run, formats=["pdf"], out_dir=dest, quiet=True)
        self.assertIn("using the builtin PDF writer", warnings.getvalue())
        self.assertEqual([p.name for p in dest.iterdir()], ["report.pdf"])
        self.assertEqual((dest / "report.pdf").read_bytes(), b"existing")

    def test_pending_wos_and_recording_scope_appear_in_the_report_language(self):
        counts = self.study / "manual_wos/counts.json"
        counts.parent.mkdir()
        self.write(counts, {"Q": {"reported_hits": 13, "search_id": "session",
                                  "recorded_at": "2025-02-01T13:00:00+00:00"}})
        data = report.load_project(self.study)
        for lang, labels in {
            "pt-BR": ("Total arquivado", "Fuso horário do registro", "13 resultados informados"),
            "es": ("Total archivado", "Zona horaria del registro", "13 resultados declarados"),
            "de": ("Archivierte Summe", "Zeitzone der Erfassung", "13 gemeldete Treffer"),
            "fr": ("Total archivé", "Fuseau horaire de la saisie", "13 résultats déclarés"),
        }.items():
            with self.subTest(lang=lang):
                text = report.render_html(*report.build(data, lang=lang))
                for label in labels:
                    self.assertIn(label, text)
                self.assertNotIn("RIS pending", text)

    def test_report_names_current_renderer_and_preserves_archived_acquisition(self):
        self.write(self.run / "meta.json", {"version": "3.1", "source_revision": "legacy-source"})
        dest = self.base / "single"
        self.cli(self.run, "--out", dest)
        text = (dest / "report.md").read_text(encoding="utf-8")
        self.assertIn("Generated by scitech-librarian " + report.VERSION, text)
        self.assertIn("Acquisition version", text)
        self.assertIn("3.1", text)
        receipt, = self.receipts()
        snapshot = json.loads((receipt.parent / "snapshot.json").read_bytes())
        self.assertEqual(snapshot["renderer"]["version"], report.VERSION)
        self.assertRegex(snapshot["renderer"]["source_sha256"], r"^[0-9a-f]{64}$")
        inputs = json.loads((self.study / "audit/blobs" / snapshot["inputs_sha256"]).read_bytes())
        self.assertEqual(inputs["meta"]["source_revision"], "legacy-source")

    def test_single_run_report_is_registered_with_its_own_scope(self):
        self.cli(self.run, "--out", self.base / "single")
        path, = self.receipts()
        snapshot = json.loads((path.parent / "snapshot.json").read_text())
        self.assertEqual(snapshot["members"], ["runs/" + self.run.name])
        self.assertEqual(snapshot["mode"], "run")

    def test_malformed_receipt_identity_and_output_structure_preserve_destinations(self):
        self.cli(self.run, "--format", "md", "--out", self.base / "single")
        path, = self.receipts()
        record = json.loads(path.read_bytes())
        snap_path = path.parent / "snapshot.json"
        snapshot = json.loads(snap_path.read_bytes())
        dest = self.base / "restore"
        dest.mkdir()
        previous = dest / "report.md"
        previous.write_bytes(b"previous report")
        self.write(path, dict(record, action="other"))
        with self.assertRaisesRegex(ValueError, "inconsistent report receipt identity"):
            report._archive.replay(self.study, path.parent.name, dest)
        for outputs, error in (({}, "lacks outputs"), ({"md": []}, "invalid format"),
                               ({"md": {"name": "saved.pdf"}}, "invalid report artifact filename")):
            with self.subTest(outputs=outputs):
                self.write(snap_path, dict(snapshot, outputs=outputs))
                digest = hashlib.sha256(snap_path.read_bytes()).hexdigest()
                self.write(path, dict(record, after=digest, evidence=dict(record["evidence"], sha256=digest)))
                with self.assertRaisesRegex(ValueError, error):
                    report._archive.replay(self.study, path.parent.name, dest)
                self.assertEqual(list(dest.iterdir()), [previous])
                self.assertEqual(previous.read_bytes(), b"previous report")

    def test_replay_checks_every_blob_before_replacing_any_destination(self):
        self.cli(self.run, "--format", "md", "html", "--out", self.base / "single")
        receipt, = self.receipts()
        snap = json.loads((receipt.parent / "snapshot.json").read_text())
        html = snap["outputs"]["html"]["sha256"]
        (self.study / "audit" / "blobs" / html).write_bytes(b"corrupt output")
        dest = self.base / "restore"
        dest.mkdir()
        (dest / "report.md").write_bytes(b"previous output")
        cmd = [sys.executable, str(ROOT / "report.py"), "--outdir", str(self.study),
               "--replay", receipt.parent.name, "--out", str(dest)]
        result = subprocess.run(cmd, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum", result.stderr)
        self.assertEqual((dest / "report.md").read_bytes(), b"previous output")
        self.assertFalse((dest / "report.html").exists())

    def test_filtered_report_keeps_researcher_exclusions_in_project_context(self):
        self.write(self.study / "screening.json", {"members": ["runs/" + self.run.name],
                                                   "records_screened": 2, "records_excluded": 1})
        data = report.apply_filters(report.load_project(self.study), year_from=2022)
        self.assertEqual(report.prisma_numbers(data, report.stats(data))["excluded"], 1)
        md = report.render_md(*report.build(data))
        self.assertIn("Acquisition and screening totals cover the selected sources", md)
        self.assertIn("| Records excluded at screening | 1 |", md)

    def test_damaged_history_preserves_verified_retrievals_and_leaves_review_figures_unknown(self):
        self.write(self.study / "project.json", {"history": "truncated ledger"})
        data = report.load_project(self.study)
        stats = report.stats(data)
        self.assertEqual((stats["n_retrieved"], stats["n_identified"]), (2, 2))
        self.assertIsNone(stats["n_unique"])
        self.assertIsNone(report.prisma_numbers(data, stats)["screened"])
        self.assertIn("history", " ".join(report.diagnostics(data)))
        self.assertIn("| Q | 2 | 2 | 2 | -- |", report.render_md(*report.build(data)))


if __name__ == "__main__":
    unittest.main()
