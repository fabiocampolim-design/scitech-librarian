# SPDX-License-Identifier: Apache-2.0
"""An interruption, an explicit retry and an independent rerun through the normal commands."""
import hashlib
import subprocess
import sys
import unittest

import test_project_acquisition as acquisition


class LinkedRetryWorkflow(unittest.TestCase):
    setUp = acquisition.AcquisitionTests.setUp
    search = acquisition.AcquisitionTests.search

    def test_archived_attempts_and_independent_search(self):
        def page(first, last):
            return {"response": {"numFound": 350, "docs": [
                {"title": [f"Paper {i}"], "bibcode": f"ADS{i}", "doi": [f"10.5555/study.{i}"]}
                for i in range(first, last)]}}

        def archive_hashes(folder):
            return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).digest()
                    for p in folder.rglob("*") if p.is_file()}

        def figures():
            data = acquisition.report.load_project(self.out)
            flow = acquisition.report.prisma_numbers(data, acquisition.report.stats(data))
            return flow["identified"], flow["retrieved"], flow["to_screen"]

        rc, messages = self.search([page(0, 200), KeyboardInterrupt()])
        self.assertEqual(rc, 130, messages)
        parent, = (self.out / "runs").iterdir()
        before = archive_hashes(parent)
        self.assertEqual(figures(), (350, 200, 200))
        rc, messages = self.search([page(0, 200), page(200, 350)], self.args + ["--retry-of", parent.name])
        self.assertEqual(rc, 0, messages)
        self.assertEqual(figures(), (350, 350, 350))
        rc, messages = self.search([page(0, 200), page(200, 350)])
        self.assertEqual(rc, 0, messages)
        self.assertEqual(figures(), (700, 700, 350))
        self.assertEqual(archive_hashes(parent), before)
        self.assertEqual(len(list((self.out / "runs").iterdir())), 3)
        dest = self.out / "final"
        run = subprocess.run([sys.executable, str(acquisition.ROOT / "report.py"), "--project", "--outdir",
                              str(self.out), "--out", str(dest)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("| Records retrieved (downloaded / ingested) | 700 |", (dest / "report.md").read_text())


if __name__ == "__main__":
    unittest.main()
