# SPDX-License-Identifier: Apache-2.0
"""Offline checks for permanent manual import actions and archived originals."""
import concurrent.futures
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project
import report


class ManualImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def cli(self, *args):
        if "--supersedes" in args and "--who" in args:
            args = (*args, "--reason", "Repair export in fixture")
        return subprocess.run([sys.executable, str(ROOT / "project.py"), "ingest",
                               "--outdir", str(self.out), *map(str, args)],
                              capture_output=True, text=True)

    def test_exploratory_import_batches_inherit_purpose_and_independent_search_counts(self):
        file = self.write(self.root / "export.csv", b"title,doi\nPaper,10.5555/one\n")
        result = self.cli(file, "--method", "database", "--reported-hits", "42", "--exploratory")
        self.assertEqual(result.returncode, 0, result.stderr)
        pilot, = project.members(self.out)
        for link in (["--same-search-as", pilot["id"]], ["--supersedes", pilot["id"], "--who", "Reviewer"]):
            result = self.cli(file, *link)
            self.assertEqual(result.returncode, 0, result.stderr)
        pilots = project.members(self.out)
        self.assertEqual(len(pilots), 3)
        for m in pilots:
            self.assertTrue(m["source"]["exploratory"])
            self.assertEqual((m["path"] / m["source"]["inputs"][0]["path"]).read_bytes(), file.read_bytes())
        result = self.cli(file, "--method", "database", "--reported-hits", "35")
        self.assertEqual(result.returncode, 0, result.stderr)
        d = report.load_project(self.out)
        formal, = d["members"]
        flow = report.prisma_numbers(d, report.stats(d))
        self.assertEqual((flow["identified"], flow["retrieved"], flow["to_screen"]), (35, 1, 1))
        result = self.cli(file, "--same-search-as", formal["id"], "--exploratory")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(project.members(self.out)), 4)

    def test_ingest_reads_bom_before_quoted_csv_header_and_keeps_original(self):
        data = ('"Article Title",Year\r\n"Étude, part one",2024\r\n'
                '"Étude, part two",2025\r\n').encode("utf-8-sig")
        file = self.write(self.root / "references.csv", data)
        result = self.cli(file, "--name", "CSV")
        self.assertEqual(result.returncode, 0, result.stderr)
        member, = project.members(self.out)
        self.assertEqual([(r["title"], r["year"]) for r in project.member_records(member)],
                         [("Étude, part one", "2024"), ("Étude, part two", "2025")])
        original, = member["source"]["inputs"]
        self.assertEqual((member["path"] / original["path"]).read_bytes(), data)
        self.assertEqual(original["sha256"], hashlib.sha256(data).hexdigest())

    def test_wos_ingest_keeps_wrapped_ris_values_with_their_own_fields(self):
        file = self.write(self.out / "manual_wos" / "ris" / "A.ris", (
            "TY  - JOUR\r\nTI  - A wrapped\r\n      title\r\n"
            "AB  - The first line\r\n      continues here\r\nand ends here.\r\n"
            "KW  - A keyword\r\n      and its continuation\r\n"
            "N2  - An alternate abstract\r\n      with extra text.\r\nER  -\r\n"
            "\r\nTY  - JOUR\r\nTI  - Second paper\r\n"
            "N2  - Another abstract\r\n      in two lines.\r\nER  -"
        ).encode("utf-8-sig"))
        result = subprocess.run([sys.executable, str(ROOT / "wos_manual.py"), "ingest", "--map-ris", "A.ris", "A",
                                 "--outdir", str(self.out)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        member, = project.members(self.out)
        first, second = project.member_records(member)
        self.assertEqual(first["abstract"], "The first line continues here and ends here.")
        self.assertEqual(first["title"], "A wrapped title")
        self.assertEqual(second["abstract"], "Another abstract in two lines.")
        original, = member["source"]["inputs"]
        self.assertEqual((member["path"] / original["path"]).read_bytes(), file.read_bytes())

    def test_inbox_same_stem_keeps_both_and_copy_resolves_each_original(self):
        inbox = self.out / "inbox"
        csv = self.write(inbox / "export.csv", b"title\r\nCSV paper\r\n")
        ris = self.write(inbox / "export.ris", b"TY  - JOUR\r\nTI  - RIS paper\r\nER  -\r\n")
        expected = {p.name: p.read_bytes() for p in (csv, ris)}
        result = self.cli("--inbox")
        self.assertEqual(result.returncode, 0, result.stderr)
        copy = shutil.copytree(self.out, self.root / "copy")
        shutil.rmtree(self.out)
        members = project.members(copy)
        self.assertEqual(len(members), 2)
        self.assertEqual(len({m["id"] for m in members}), 2)
        self.assertEqual({r["title"] for m in members for r in project.member_records(m)},
                         {"CSV paper", "RIS paper"})
        for m in members:
            src = m["source"]
            self.assertEqual(src["name"], "export")
            self.assertEqual(src["import_id"], m["id"])
            original, = src["inputs"]
            data = (m["path"] / original["path"]).read_bytes()
            self.assertEqual(data, expected[original["name"]])
            self.assertEqual(original["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(list((copy / "inbox").iterdir()), [])

    def test_metadata_names_and_repeated_basenames_are_safe(self):
        files = [self.write(self.root / str(i) / name,
                            ('[  {"title":"%d", "private_field":true}  ]\r\n' % i).encode())
                 for i, name in enumerate(("records.json", "source.json", "records.json"))]
        project.ingest(self.out, files, "batch")
        m, = project.members(self.out)
        self.assertEqual([r["title"] for r in project.member_records(m)], ["0", "1", "2"])
        self.assertEqual([x["name"] for x in m["source"]["inputs"]], [f.name for f in files])
        self.assertEqual([(m["path"] / x["path"]).read_bytes() for x in m["source"]["inputs"]],
                         [f.read_bytes() for f in files])

    def test_exact_repeat_correction_and_independent_search(self):
        f = self.write(self.root / "export.json", json.dumps([{"title": str(i)} for i in range(20)]).encode())
        first = project.ingest(self.out, [f], "search", method="database")
        self.assertIn("import_id", first)
        first_id = first["import_id"]
        for args in (["--same-search-as", first_id], []):
            result = self.cli(f, "--name", "search", "--method", "database", *args)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = {m["id"]: (m["path"] / "source.json").read_bytes() for m in project.members(self.out)}
        f.write_text('[{"title":"Revised"}]', encoding="utf-8")
        result = self.cli(f, "--name", "search", "--supersedes", first_id, "--who", "Reviewer")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        ms = project.members(self.out)
        self.assertEqual(len(ms), 4)
        self.assertEqual([m["source"]["search_id"] for m in ms].count(first_id), 3)
        revision, = [m for m in ms if m["source"].get("supersedes") == first_id]
        self.assertEqual(revision["source"]["who"], "Reviewer")
        self.assertTrue(revision["source"]["ingested"])
        for m in ms:
            if m["id"] in evidence:
                self.assertEqual((m["path"] / "source.json").read_bytes(), evidence[m["id"]])

    def test_cli_correction_keeps_database_evidence_after_excluding_original(self):
        file = self.write(self.root / "export.csv", b"title,doi\nPaper,10.5555/1\n")
        first = project.ingest(self.out, [file], "Web of Science", block="Q", method="database",
                               reported_hits=37, search_date="2025-01-01", origin="WoS UI",
                               acquisition_id="wos-session", search_query="TS=(solar)", who="Collector",
                               note="Initial export")
        old, = project.members(self.out)
        original = old["path"] / first["inputs"][0]["path"]
        before = (old["path"] / "source.json").read_bytes()
        result = self.cli(original, "--supersedes", old["id"], "--who", "Reviewer")
        self.assertEqual(result.returncode, 0, result.stderr)
        revised, = [m for m in project.members(self.out) if m["id"] != old["id"]]
        src = revised["source"]
        for key in ("search_id", "method", "block", "reported_hits", "search_date",
                    "name", "display_name", "origin", "acquisition_id", "search_query"):
            self.assertEqual(src[key], first[key], key)
        self.assertEqual((src["who"], src["supersedes"], src["note"]), ("Reviewer", old["id"], ""))
        self.assertEqual((old["path"] / "source.json").read_bytes(), before)
        self.assertEqual((revised["path"] / src["inputs"][0]["path"]).read_bytes(), file.read_bytes())
        self.assertEqual(report.stats(report.load_project(self.out))["n_retrieved"], 1)
        subprocess.run([sys.executable, str(ROOT / "project.py"), "exclude", old["id"], "--who", "Reviewer",
                        "--reason", "Use the verified correction", "--outdir", str(self.out)], check=True, capture_output=True)
        data = report.load_project(self.out)
        counts = report.stats(data)
        self.assertEqual((counts["n_identified"], counts["n_retrieved"], counts["n_unique"],
                          counts["n_other"]), (37, 1, 1, 0))
        self.assertEqual(data["counts"]["Q"], {"manual:Web-of-Science": 37})
        self.assertEqual(data["unique"][0]["block"], "Q")

    def test_inbox_correction_accepts_explicit_changes_and_preserves_search_chain(self):
        file = self.write(self.root / "export.csv", b"title\nPaper\n")
        first = project.ingest(self.out, [file], "Original", block="Q", method="database",
                               reported_hits=37, search_date="2025-01-01")
        self.write(self.out / "inbox" / "replacement.csv", file.read_bytes())
        result = self.cli("--inbox", "--supersedes", first["import_id"], "--who", "Reviewer",
                          "--name", "Revised", "--block", "MANUAL", "--reported-hits", "41",
                          "--search-date", "2025-01-02")
        self.assertEqual(result.returncode, 0, result.stderr)
        second, = [m["source"] for m in project.members(self.out) if m["id"] != first["import_id"]]
        self.assertEqual((second["name"], second["block"], second["reported_hits"], second["search_date"]),
                         ("Revised", "MANUAL", 41, "2025-01-02"))
        self.write(self.out / "inbox" / "corrected.csv", file.read_bytes())
        result = self.cli("--inbox", "--supersedes", second["import_id"], "--who", "Reviewer")
        self.assertEqual(result.returncode, 0, result.stderr)
        third, = [m["source"] for m in project.members(self.out)
                  if m["source"].get("supersedes") == second["import_id"]]
        self.assertEqual((third["search_id"], third["name"], third["reported_hits"]),
                         (first["search_id"], "Revised", 41))

    def test_corrections_to_zero_hit_and_legacy_unknown_counts(self):
        first = project.ingest(self.out, [], "WoS", method="database", reported_hits=0)
        result = self.cli("--supersedes", first["import_id"], "--who", "Reviewer")
        self.assertEqual(result.returncode, 0, result.stderr)
        zero, = [m["source"] for m in project.members(self.out) if m["id"] != first["import_id"]]
        self.assertEqual((zero["search_id"], zero["reported_hits"], zero["inputs"]),
                         (first["search_id"], 0, []))
        legacy = self.out / "manual" / "old-search"
        self.write(legacy / "source.json", b'{"method":"database","block":"A"}')
        self.write(legacy / "records.json", b"[]")
        export = self.write(self.root / "reparse.csv", b"title\nPaper\n")
        result = self.cli(export, "--supersedes", legacy.name, "--who", "Reviewer")
        self.assertEqual(result.returncode, 0, result.stderr)
        corrected, = [m["source"] for m in project.members(self.out)
                      if m["source"].get("supersedes") == legacy.name]
        self.assertEqual((corrected["search_id"], corrected["name"], corrected["method"],
                          corrected["block"]), ("old-search", "old-search", "database", "A"))
        self.assertIsNone(corrected.get("reported_hits"))
        self.assertFalse(corrected.get("search_date"))

    def test_correction_explicitly_assigned_to_a_different_search_keeps_evidence_separate(self):
        export = self.write(self.root / "export.csv", b"title\nPaper\n")
        old = project.ingest(self.out, [export], "First", block="Q", method="database",
                             reported_hits=37, search_date="2025-01-01", acquisition_id="session-1")
        target = project.ingest(self.out, [export], "Second", method="citation")
        result = self.cli(export, "--supersedes", old["import_id"], "--who", "Reviewer",
                          "--same-search-as", target["import_id"], "--name", "Second")
        self.assertEqual(result.returncode, 0, result.stderr)
        revision, = [m["source"] for m in project.members(self.out) if m["source"].get("supersedes")]
        self.assertEqual((revision["search_id"], revision["method"]), (target["search_id"], "citation"))
        for key in ("reported_hits", "search_date", "acquisition_id"):
            self.assertNotIn(key, revision)

    def test_concurrent_imports_publish_separately(self):
        f = self.write(self.root / "same.json", b'[{"title":"Same"}]')
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.cli(f), range(4)))
        self.assertTrue(all(r.returncode == 0 for r in results))
        ms = project.members(self.out)
        self.assertEqual(len({m["id"] for m in ms}), 4)
        self.assertEqual([project.member_records(m)[0]["title"] for m in ms], ["Same"] * 4)

    def test_same_clock_retries_id_collision_and_orders_linked_actions(self):
        file = self.write(self.root / "records.json", b'[{"title":"Same"}]')
        clock = datetime(2026, 2, 1, 12)
        # Force even the normally unique UUID to collide, then assign the repeat a
        # lexically earlier ID to check that provenance still credits the original.
        with patch.object(project, "datetime") as timer, \
                patch.object(project.uuid, "uuid4", side_effect=["b", "b", "a"]):
            timer.now.return_value = clock
            original = project.ingest(self.out, [file], "Source")
            repeat = project.ingest(self.out, [file], "Source", same_search_as=original["import_id"])
        self.assertEqual([m["id"] for m in project.members(self.out)],
                         [original["import_id"], repeat["import_id"]])

    def test_replacement_delivered_while_inbox_imports_is_left_for_next_pass(self):
        f = self.write(self.out / "inbox" / "drop.json", b'[{"title":"First"}]')
        real_ingest = project.ingest
        def deliver_replacement(*args, **kwargs):
            src = real_ingest(*args, **kwargs)
            f.write_bytes(b'[{"title":"Next"}]')
            return src
        with patch.object(project, "ingest", deliver_replacement):
            self.assertEqual(len(project.ingest_inbox(self.out)), 1)
        self.assertTrue(f.is_file())
        self.assertEqual(len(project.ingest_inbox(self.out)), 1)
        self.assertEqual({project.member_records(m)[0]["title"] for m in project.members(self.out)},
                         {"First", "Next"})

    def test_interrupted_inbox_shows_the_original_and_recovery_in_both_commands(self):
        f = self.write(self.out / "inbox" / "drop.json", b'[{"title":"First"}]')
        with patch.object(project, "ingest", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                project.ingest_inbox(self.out)
        claimed, = (self.out / "inbox").rglob(f.name)
        self.assertIn(str(claimed), project.status(self.out))
        retry = self.cli("--inbox")
        self.assertIn(str(claimed.resolve()), retry.stdout)
        self.assertIn("move", retry.stdout)
        # If the writer dies after publication, recovery points at that precise action.
        claimed.rename(f)
        original = project.ingest
        def stop_after_publication(*args, **kwargs):
            original(*args, **kwargs)
            raise KeyboardInterrupt
        with patch.object(project, "ingest", stop_after_publication):
            with self.assertRaises(KeyboardInterrupt):
                project.ingest_inbox(self.out)
        m, = project.members(self.out)
        claimed, = (self.out / "inbox").rglob(f.name)
        self.assertIn("already archived as " + m["id"], project.status(self.out))
        retry = self.cli("--inbox")
        self.assertIn("already archived as " + m["id"], retry.stdout)
        self.assertTrue(claimed.is_file())

    def test_invalid_link_or_unattributed_revision_cannot_publish(self):
        f = self.write(self.root / "data.json", b"[]")
        for flag, value in (("--same-search-as", "missing"), ("--supersedes", "../x")):
            result = self.cli(f, flag, value)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(project.members(self.out), [])
        first = project.ingest(self.out, [f], "search")
        self.assertIn("import_id", first)
        result = self.cli(f, "--supersedes", first["import_id"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--who", result.stdout + result.stderr)
        self.assertEqual(len(project.members(self.out)), 1)

    def test_inbox_accepts_explicit_search_group_and_source_label(self):
        f = self.write(self.root / "data.json", b'[{"title":"Paper"}]')
        first = project.ingest(self.out, [f], "database", method="database")
        inbox_file = self.write(self.out / "inbox" / "repeat.json", f.read_bytes())
        args = ("--inbox", "--name", "database", "--method", "database", "--same-search-as")
        self.assertNotEqual(self.cli(*args, "missing").returncode, 0)
        self.assertTrue(inbox_file.exists())
        result = self.cli(*args, first["import_id"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        repeat, = [m["source"] for m in project.members(self.out) if m["id"] != first["import_id"]]
        self.assertEqual(repeat["name"], "database")
        self.assertEqual(repeat["search_id"], first["search_id"])

    def test_publish_failure_leaves_inbox_and_prior_action_intact(self):
        f = self.write(self.root / "good.json", b'[{"title":"First"}]')
        project.ingest(self.out, [f], "good")
        m, = project.members(self.out)
        pending = self.write(self.out / "inbox" / f.name, b'[{"title":"Second"}]')
        real_write = Path.write_text
        def fail_source(path, *args, **kwargs):
            if path.name == "source.json":
                self.assertEqual([x["id"] for x in project.members(self.out)], [m["id"]])
                raise OSError("injected manifest error")
            return real_write(path, *args, **kwargs)
        with patch.object(Path, "write_text", fail_source):
            self.assertEqual(project.ingest_inbox(self.out), [])
        self.assertTrue(pending.is_file())
        m, = project.members(self.out)
        self.assertEqual(project.member_records(m)[0]["title"], "First")

    def test_legacy_input_digests_require_the_surviving_originals(self):
        old = self.out / "manual" / "legacy"
        f = self.write(old / "x.json", b'[{"title":"Historic"}]')
        records = project.parse_records(f)
        records[0].update(block="A", backend="manual:legacy")
        self.write(old / "records.json", json.dumps(records).encode())
        src = {"name": "legacy", "files": ["x.json"], "kind": "auto", "n_records": 1, "block": "A"}
        source = self.write(old / "source.json", json.dumps(src).encode())
        before = {p: p.read_bytes() for p in old.iterdir()}
        m, = project.members(self.out)
        known, = project.manual_inputs(m)
        self.assertEqual(known["sha256"], hashlib.sha256(f.read_bytes()).hexdigest())
        current = project.ingest(self.out, [f], "legacy", block="A", same_search_as=m["id"])
        self.assertEqual(current["search_id"], "legacy")
        self.assertEqual(current["inputs"][0]["sha256"], known["sha256"])
        self.assertEqual(before, {p: p.read_bytes() for p in old.iterdir()})
        for name in ("absent.json", "records.json", "source.json"):
            source.write_text(json.dumps(dict(src, files=[name])), encoding="utf-8")
            self.assertFalse(project.manual_inputs(project.members(self.out)[0]))
        source.write_text(json.dumps(src), encoding="utf-8")
        f.write_bytes(b'[{"title":"Wrong paper"}]')
        self.assertFalse(project.manual_inputs(project.members(self.out)[0]))


if __name__ == "__main__":
    unittest.main()
