# SPDX-License-Identifier: Apache-2.0
"""Offline CLI integration for the approved recovery commands."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import project


class RecoveryCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"
        file = self.root / "input.json"
        file.write_text(json.dumps([{"title": "Exact paper", "doi": "10.5555/one", "abstract": "Selected topic"}]))
        project.ingest(self.out, [file])

    def cli(self, *args):
        with patch.object(sys, "argv", ["project.py", *args, "--outdir", str(self.out),
                                       "--who", "Reviewer", "--reason", "Offline integration"]), \
                redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            status = project.main()
        return status, stdout.getvalue() + stderr.getvalue()

    def test_verification_cli_resolves_and_keeps_provider_failure_visible(self):
        for valid in (True, False):
            value = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.5555/one",
                     "display_name": "Exact paper", "is_retracted": False} if valid else {}
            with patch.object(librarian, "_get", return_value=json.dumps(value).encode()), patch("doi_verification.time.sleep"):
                status, text = self.cli("verify-dois", "--backends", "openalex")
            self.assertEqual(status, 0 if valid else 1, text)
            self.assertIn("DOI verification", text)
        events = project.history_entries(self.out, project.load_project(self.out), {})
        self.assertTrue(any(e["action"] == "doi_verification" and e["who"] == "Reviewer" for e in events))

    def test_suggestion_and_sample_cli_preserve_authoritative_inputs(self):
        rules = self.root / "rules.json"
        rules.write_text(json.dumps({"version": 1, "rules": [{"label": "different topic", "all": [{"field": "title", "regex": "unrelated"}]}]}))
        before = {p: p.read_bytes() for p in (self.out / "manual").rglob("*") if p.is_file()}
        status, output = self.cli("suggest-screening", "--rules", str(rules))
        self.assertEqual(status, 0, output)
        folders = list((self.out / "screening_assistance").glob("*/artifact.json"))
        self.assertEqual(len(folders), 1)
        ident = json.loads(folders[0].read_text())["id"]
        status, output = self.cli("sample-screening", "--size", "5", "--seed", "review-a",
                                  "--population", "unmatched", "--suggestions-id", ident)
        self.assertEqual(status, 0, output)
        self.assertIn("1 of 1", output)
        self.assertEqual(before, {p: p.read_bytes() for p in (self.out / "manual").rglob("*") if p.is_file()})

    def test_all_new_commands_have_isolated_cli_help_and_verification_requires_sources(self):
        for command in ("verify-dois", "suggest-screening", "sample-screening"):
            proc = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), command, "--help"], text=True, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "verify-dois", "--outdir", str(self.out)],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--backends", proc.stderr)


if __name__ == "__main__":
    unittest.main()
