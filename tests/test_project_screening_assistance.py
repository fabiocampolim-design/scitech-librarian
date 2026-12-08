# SPDX-License-Identifier: Apache-2.0
"""Rule evidence and reproducible review samples never finalize screening."""
import hashlib
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import librarian_audit as audit
import project
import report


class ScreeningAssistanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"
        self.inputs = 0
        guard = patch.object(socket, "create_connection", side_effect=AssertionError("network forbidden"))
        guard.start()
        self.addCleanup(guard.stop)

    def api(self):
        self.assertIsNotNone(importlib.util.find_spec("screening_assistance"), "screening assistance is missing")
        return importlib.import_module("screening_assistance")

    def add(self, *rows, **options):
        self.inputs += 1
        path = self.root / ("input" + str(self.inputs) + ".json")
        path.write_text(json.dumps(rows), encoding="utf-8")
        options.setdefault("method", "database")
        return project.ingest(self.out, [path], **options)["import_id"]

    def rules(self, value=None, raw=None):
        path = self.root / "review-rules.json"
        if raw is None:
            value = value if value is not None else {
                "version": 1, "rules": [{"label": "Inspect topic", "any": [{"field": "title", "regex": "quantum"}]}]}
            raw = json.dumps(value, ensure_ascii=False, indent=4).encode("utf-8") + b"\n"
        path.write_bytes(raw)
        return path

    def suggest(self, rules=None, **options):
        return self.api().suggest(self.out, rules or self.rules(), who="Reviewer", reason="Apply protocol aids", **options)

    def sample(self, **options):
        return self.api().sample(self.out, who="Reviewer", reason="Audit potential misses", **options)

    def cli(self, *args):
        argv = ["project.py", *args, "--outdir", str(self.out), "--who", "Reviewer", "--reason", "Checked source"]
        stream = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(stream), redirect_stderr(stream):
            code = project.main()
        self.assertEqual(code, 0, stream.getvalue())

    def figures(self):
        data = report.load_project(self.out)
        return report.prisma_numbers(data, report.stats(data))

    def test_rule_evidence_uses_all_and_any_and_keeps_exact_rules_and_missing_abstracts(self):
        self.add({"doi": "10.5555/a", "title": "QUANTUM transport", "abstract": "A lattice model"},
                 {"doi": "10.5555/b", "title": "Quantum review"},
                 {"doi": "10.5555/c", "title": "Classical transport", "abstract": "A continuum model"})
        rules = self.rules({"version": 1, "rules": [{"label": "Candidate", "all": [
            {"field": "title", "regex": "quantum"}, {"field": "abstract", "regex": "model"}],
            "any": [{"field": "title", "regex": "transport"}, {"field": "abstract", "regex": "lattice"}]}]})
        before = rules.read_bytes()
        result = self.suggest(rules)
        by_key = {r["key"]: r for r in result["records"]}
        self.assertEqual(by_key["10.5555/a"]["labels"], ["Candidate"])
        self.assertEqual(by_key["10.5555/b"]["labels"], [])
        self.assertTrue(by_key["10.5555/b"]["missing_abstract"])
        self.assertFalse(by_key["10.5555/c"]["missing_abstract"])
        evidence = by_key["10.5555/a"]["rules"][0]
        self.assertTrue(evidence["matched"])
        self.assertEqual([e["text"] for e in evidence["criteria"] if e["matched"]],
                         ["QUANTUM", "model", "transport", "lattice"])
        self.assertEqual(by_key["10.5555/b"]["rules"][0]["criteria"][1]["status"], "missing")
        self.assertEqual(result["rules_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual((self.out / result["rules_file"]).read_bytes(), before)
        self.assertEqual(result["summary"], {"unique_records": 3, "matched_records": 1,
                                           "unmatched_records": 2, "missing_abstracts": 1})

    def test_bad_rules_fail_before_creating_artifacts(self):
        self.add({"doi": "10.5555/a", "title": "Record"})
        values = [[], {}, {"version": 2, "rules": []}, {"version": 1, "rules": []},
                  {"version": 1, "rules": [{"label": "Empty"}]},
                  {"version": 1, "rules": [{"label": "Wrong field", "all": [{"field": "doi", "regex": "a"}]}]},
                  {"version": 1, "rules": [{"label": "Bad expression", "all": [{"field": "title", "regex": "["}]}]},
                  {"version": 1, "rules": [{"label": "Too many repetitions", "all": [
                      {"field": "title", "regex": "a{999999999999999999999999}"}]}]},
                  {"version": 1, "rules": [{"label": "", "any": [{"field": "title", "regex": "a"}]}]},
                  {"version": 1, "rules": [{"label": "Same", "any": [{"field": "title", "regex": "a"}]}] * 2},
                  {"version": 1, "rules": [{"label": "Typo", "any": [{"field": "title", "regex": "a"}], "exclude": True}]}]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.suggest(self.rules(value))
        for raw in (b"{", b'{"version":1,"rules":[],"version":2}', b"\xff"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.suggest(self.rules(raw=raw))
        self.assertFalse((self.out / "screening_assistance").exists())

    def test_formal_scope_and_portable_member_aliases_validate_before_writing(self):
        first = self.add({"doi": "10.5555/a", "title": "Quantum first"}, block="old")
        second = self.add({"doi": "10.5555/b", "title": "Quantum second"})
        pilot = self.add({"doi": "10.5555/pilot", "title": "Quantum pilot"}, exploratory=True)
        excluded = self.add({"doi": "10.5555/excluded", "title": "Quantum omitted"})
        self.cli("exclude", excluded)
        self.cli("alias", "old", "current")
        result = self.suggest()
        self.assertEqual(result["members"], sorted(["manual/" + first, "manual/" + second]))
        self.assertEqual([r["key"] for r in result["records"]], ["10.5555/a", "10.5555/b"])
        single = self.suggest(member_ids=[first])
        portable = self.suggest(member_ids=["manual/" + first])
        self.assertEqual(single["input_sha256"], portable["input_sha256"])
        before = set((self.out / "screening_assistance").iterdir())
        for ids in ([pilot], [excluded], ["missing"], [], [first, "manual/" + first], ["../escape"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.suggest(member_ids=ids)
        self.assertEqual(set((self.out / "screening_assistance").iterdir()), before)

    def test_confirmed_duplicates_have_one_key_and_conflicting_decisions_stay_unknown(self):
        self.add({"doi": "10.5555/a", "title": "Quantum first"},
                 {"doi": "10.5555/b", "title": "Quantum second"},
                 {"doi": "10.5555/c", "title": "Other"})
        self.cli("screen", "10.5555/a", "title", "exclude")
        self.cli("screen", "10.5555/b", "title", "include")
        self.cli("confirm-duplicate", "10.5555/a", "10.5555/b")
        result = self.suggest()
        self.assertEqual([r["key"] for r in result["records"]], ["10.5555/a", "10.5555/c"])
        self.assertEqual(result["records"][0]["aliases"], ["10.5555/a", "10.5555/b"])
        result = self.sample(size=10, seed=7)
        self.assertEqual(result["population_size"], 0)
        self.assertEqual(result["decision_summary"], {"excluded": 0, "included": 0, "unknown": 2})
        self.cli("screen", "10.5555/b", "title", "exclude")
        result = self.sample(size=10, seed=7)
        self.assertEqual(result["population_keys"], ["10.5555/a"])
        self.assertEqual(result["records"][0]["title_decision"], "exclude")
        self.assertTrue(result["records"][0]["decision_events"])

    def test_excluded_sample_retains_population_seed_size_and_review_evidence(self):
        self.add(*[{"doi": "10.5555/" + c, "title": "Paper " + c} for c in "abcdef"])
        for c in "abcde":
            self.cli("screen", "10.5555/" + c, "title", "exclude")
        result = self.sample(size=3, seed="protocol-2026")
        repeat = self.sample(size=3, seed="protocol-2026")
        self.assertEqual(result["selected_keys"], repeat["selected_keys"])
        self.assertEqual(result["selected_keys"], ["10.5555/d", "10.5555/c", "10.5555/e"])
        self.assertEqual((result["population_size"], result["requested_size"], result["sample_size"]), (5, 3, 3))
        self.assertEqual(result["population_keys"], ["10.5555/" + c for c in "abcde"])
        self.assertEqual(result["seed"], "protocol-2026")
        self.assertEqual(result["decision_summary"], {"excluded": 5, "included": 0, "unknown": 1})
        self.assertIsNone(result["recall_estimate"])
        self.assertTrue(all(r["decision_events"][0]["who"] == "Reviewer" for r in result["records"]))
        self.assertNotEqual(result["id"], repeat["id"])

    def test_sample_bounds_and_empty_population_are_explicit(self):
        self.add({"doi": "10.5555/a", "title": "Paper"})
        empty = self.sample(size=4, seed=0)
        self.assertEqual((empty["population_size"], empty["sample_size"], empty["selected_keys"]), (0, 0, []))
        self.cli("screen", "10.5555/a", "title", "exclude")
        capped = self.sample(size=4, seed=0)
        self.assertEqual((capped["requested_size"], capped["sample_size"]), (4, 1))
        for options in ({"size": 0, "seed": 0}, {"size": -1, "seed": 0}, {"size": True, "seed": 0},
                        {"size": 1.5, "seed": 0}, {"size": 1, "seed": None},
                        {"size": 1, "seed": ""}, {"size": 1, "seed": True},
                        {"size": 1, "seed": 0, "population": "all"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.sample(**options)

    def test_unmatched_population_is_explicit_and_includes_missing_abstract_candidates(self):
        self.add({"doi": "10.5555/a", "title": "Quantum paper"},
                 {"doi": "10.5555/b", "title": "Other paper"},
                 {"doi": "10.5555/c", "title": "Other topic", "abstract": "An abstract"})
        suggestion = self.suggest()
        result = self.sample(size=10, seed=123, population="unmatched", suggestions_id=suggestion["id"])
        self.assertEqual(result["population_keys"], ["10.5555/b", "10.5555/c"])
        self.assertEqual(result["suggestions_id"], suggestion["id"])
        self.assertEqual(sum(r["missing_abstract"] for r in result["records"]), 1)
        with self.assertRaises(ValueError):
            self.sample(size=1, seed=123, population="unmatched")
        with self.assertRaises(ValueError):
            self.sample(size=1, seed=123, suggestions_id=suggestion["id"])

    def test_unmatched_rejects_stale_scope_or_changed_inputs(self):
        first = self.add({"doi": "10.5555/a", "title": "First"})
        second = self.add({"doi": "10.5555/b", "title": "Second"})
        suggestion = self.suggest(member_ids=[first])
        with self.assertRaisesRegex(ValueError, "scope|input|population"):
            self.sample(size=2, seed=1, population="unmatched", suggestions_id=suggestion["id"], member_ids=[second])
        # With no override, a sample inherits the suggestions' recorded scope.
        result = self.sample(size=2, seed=1, population="unmatched", suggestions_id=suggestion["id"])
        self.assertEqual(result["population_keys"], ["10.5555/a"])
        self.add({"doi": "10.5555/a", "title": "First", "abstract": "Newly retrieved abstract"})
        with self.assertRaises(ValueError):
            self.sample(size=2, seed=1, population="unmatched", suggestions_id=suggestion["id"],
                        member_ids=[first, second])

    def test_same_scope_rejects_suggestions_when_verified_abstract_evidence_changes(self):
        ident = self.add({"doi": "10.5555/a", "title": "Paper"})
        suggestion = self.suggest()
        # Rebuild a consistent fixture archive with newly available evidence.
        folder = self.out / "manual" / ident
        source = json.loads((folder / "source.json").read_bytes())
        original = folder / source["inputs"][0]["path"]
        original.write_text(json.dumps([{"doi": "10.5555/a", "title": "Paper", "abstract": "New evidence"}]),
                            encoding="utf-8")
        source["inputs"][0]["sha256"] = hashlib.sha256(original.read_bytes()).hexdigest()
        rows = json.loads((folder / "records.json").read_bytes())
        rows[0]["abstract"] = "New evidence"
        (folder / "records.json").write_text(json.dumps(rows), encoding="utf-8")
        source["records_sha256"] = project._records_sha256(rows)
        (folder / "source.json").write_text(json.dumps(source), encoding="utf-8")
        self.assertEqual(report.load_project(self.out)["unique"][0]["abstract"], "New evidence")
        with self.assertRaisesRegex(ValueError, "input population changed"):
            self.sample(size=1, seed=0, population="unmatched", suggestions_id=suggestion["id"])

    def test_run_and_manual_with_same_basename_use_the_occurrences_own_namespace(self):
        ident = self.add({"title": "Manual", "doi": "10.5555/manual"})
        run = self.out / "runs" / ident
        row = {"title": "Auto", "doi": "10.5555/run", "block": "A", "backend": "ads"}
        for file, data in (("counts", {"A": {"ads": 1}}), ("records/A_ads", [row]), ("all_records", [row])):
            project.write_json(run / (file + ".json"), data)
        artifact = self.suggest()
        saved = json.loads((self.out / "screening_assistance" / artifact["id"] / "artifact.json").read_bytes())
        self.assertEqual({r["key"]: r["members"] for r in saved["records"]},
                         {"10.5555/run": ["runs/" + ident], "10.5555/manual": ["manual/" + ident]})
        fields = ("key", "aliases", "members", "title", "abstract")
        inputs = {"members": sorted(["runs/" + ident, "manual/" + ident]),
                  "records": [{k: row[k] for k in fields} for row in saved["records"]]}
        self.assertEqual(saved["input_sha256"], hashlib.sha256(self.api()._encoded(inputs)).hexdigest())

    def test_historical_automatic_provider_with_manual_prefix_uses_run_origin(self):
        run = self.out / "runs/20260101T120000"
        provider = "manual:index"
        row = {"title": "Historical", "doi": "10.5555/run", "backend": provider, "block": "A"}
        for name, data in (("counts", {"A": {provider: 1}}), ("records/legacy", [row]), ("all_records", [row])):
            project.write_json(run / (name + ".json"), data)
        raw = (run / "records/legacy.json").read_bytes()
        self.cli("suggest-screening", "--rules", str(self.rules()))
        path, = self.out.glob("screening_assistance/*/artifact.json")
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["records"][0]["members"], ["runs/" + run.name])
        data = report.apply_filters(report.load_project(self.out), backends=[provider])
        self.assertEqual([r["title"] for r in data["unique"]], ["Historical"])
        self.assertEqual((run / "records/legacy.json").read_bytes(), raw)

    def test_duplicate_imports_use_richest_abstract_and_keep_both_member_references(self):
        first = self.add({"doi": "10.5555/a", "title": "Quantum paper"})
        second = self.add({"doi": "10.5555/A", "title": "Quantum paper", "abstract": "Lattice evidence"})
        result = self.suggest(self.rules({"version": 1, "rules": [{"label": "Read evidence", "all": [
            {"field": "abstract", "regex": "lattice"}]}]}))
        row, = result["records"]
        self.assertEqual(row["key"], "10.5555/a")
        self.assertEqual(row["labels"], ["Read evidence"])
        self.assertFalse(row["missing_abstract"])
        self.assertEqual(row["members"], sorted(["manual/" + first, "manual/" + second]))

    def test_population_identity_and_decisions_come_from_the_same_report_snapshot(self):
        self.add({"doi": "10.5555/a", "title": "First"}, {"doi": "10.5555/b", "title": "Second"})
        self.cli("screen", "10.5555/b", "title", "exclude")
        real_load = report.load_project
        changed = False

        def update_then_read(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                # Schedule a real project revision between membership lookup and
                # the report snapshot. Keep the actual reader and decision code.
                with patch.object(report, "load_project", real_load):
                    self.cli("confirm-duplicate", "10.5555/a", "10.5555/b")
            return real_load(*args, **kwargs)

        with patch.object(report, "load_project", side_effect=update_then_read):
            result = self.sample(size=1, seed=0)
        self.assertEqual(result["population_keys"], ["10.5555/a"])
        self.assertEqual(result["records"][0]["aliases"], ["10.5555/a", "10.5555/b"])

    def test_concurrent_member_exclusion_cannot_silently_shrink_the_requested_population(self):
        ident = self.add({"doi": "10.5555/a", "title": "Paper"})
        real_load = report.load_project
        changed = False

        def exclude_then_read(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                self.cli("exclude", ident)
            return real_load(*args, **kwargs)

        with patch.object(report, "load_project", side_effect=exclude_then_read):
            with self.assertRaisesRegex(ValueError, "scope|population|membership"):
                self.suggest(member_ids=[ident])
        self.assertFalse((self.out / "screening_assistance").exists())

    def test_assistance_refuses_symlinked_archive_destinations_and_sources(self):
        ident = self.add({"doi": "10.5555/a", "title": "Paper"})
        external = self.root / "external"
        external.mkdir()
        target = self.out / "screening_assistance"
        try:
            target.symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlinks unavailable: " + str(exc))
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.suggest()
        self.assertEqual(list(external.iterdir()), [])
        target.unlink()
        source = self.out / "manual" / ident / "records.json"
        moved = external / "records.json"
        source.rename(moved)
        source.symlink_to(moved)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.sample(size=1, seed=1)

    def test_samples_cannot_be_used_as_rule_suggestions(self):
        self.add({"doi": "10.5555/a", "title": "Paper"})
        previous = self.sample(size=1, seed=1)
        with self.assertRaisesRegex(ValueError, "suggestions artifact"):
            self.sample(size=1, seed=1, population="unmatched", suggestions_id=previous["id"])

    def test_tampered_suggestions_or_rules_and_untrusted_paths_are_rejected(self):
        self.add({"doi": "10.5555/a", "title": "Other"})
        for target in ("artifact_file", "rules_file"):
            suggestion = self.suggest()
            path = self.out / suggestion[target]
            path.write_bytes(path.read_bytes() + b" ")
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "checksum|integrity"):
                self.sample(size=1, seed=1, population="unmatched", suggestions_id=suggestion["id"])
        for ident in ("../escape", "/tmp/escape", "missing"):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                self.sample(size=1, seed=1, population="unmatched", suggestions_id=ident)

    def test_sources_with_failed_integrity_cannot_be_silently_sampled(self):
        ident = self.add({"doi": "10.5555/a", "title": "Original"})
        file = self.out / "manual" / ident / "records.json"
        rows = json.loads(file.read_bytes())
        rows[0]["title"] = "Unverified edit"
        file.write_text(json.dumps(rows), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity|damaged|checksum|verified"):
            self.suggest()
        self.assertFalse((self.out / "screening_assistance").exists())

    def test_actor_env_fallback_and_audit_receipt_capture_artifact_integrity(self):
        self.add({"doi": "10.5555/a", "title": "Other"})
        with patch.dict(os.environ, {"LIBRARIAN_ACTOR": "Protocol reviewer", "LIBRARIAN_REASON": "Recorded audit"}):
            result = self.api().suggest(self.out, self.rules())
        event, = [e for e in audit.stored_events(self.out) if e["action"] == "screening_suggestions"]
        self.assertEqual((result["who"], event["who"], event["reason"]),
                         ("Protocol reviewer", "Protocol reviewer", "Recorded audit"))
        self.assertEqual(event["target"], result["artifact_file"])
        self.assertEqual(event["after"], hashlib.sha256((self.out / result["artifact_file"]).read_bytes()).hexdigest())
        self.assertEqual(json.loads((self.out / "audit/blobs" / event["after"]).read_bytes()), result)
        with patch.dict(os.environ, {"LIBRARIAN_ACTOR": "", "LIBRARIAN_REASON": ""}):
            with self.assertRaises(ValueError):
                self.api().suggest(self.out, self.rules())

    def test_assistance_preserves_authoritative_files_and_unknown_prisma_totals(self):
        self.add({"doi": "10.5555/a", "title": "Quantum paper"}, {"doi": "10.5555/b", "title": "Other"})
        self.cli("screen", "10.5555/b", "title", "exclude")
        form = self.out / "screening.json"
        form.write_bytes(b'{"records_screened":null,"records_excluded":null}\n')
        files = [self.out / "project.json", form, *self.out.glob("manual/*/records.json"),
                 *self.out.glob("manual/*/source.json")]
        before = {str(f.relative_to(self.out)): f.read_bytes() for f in files}
        figures = self.figures()
        suggestions = self.suggest()
        self.sample(size=10, seed="check")
        self.sample(size=10, seed="check", population="unmatched", suggestions_id=suggestions["id"])
        self.assertEqual(self.figures(), figures)
        self.assertIsNone(figures["screened"])
        self.assertEqual({str(f.relative_to(self.out)): f.read_bytes() for f in files}, before)

    def test_occurrence_keys_and_sample_evidence_survive_a_moved_project(self):
        self.add({"title": "Same title"}, {"title": "Same title"}, {"title": "Another title"})
        suggestions = self.suggest()
        keys = [r["key"] for r in suggestions["records"]]
        self.assertEqual(len(set(keys)), 3)
        self.assertTrue(all(k.startswith("occurrence:") for k in keys))
        original = self.sample(size=2, seed="portable", population="unmatched", suggestions_id=suggestions["id"])
        destination = self.root / "moved" / "lit"
        destination.parent.mkdir()
        shutil.move(str(self.out), str(destination))
        moved = self.api().sample(destination, size=2, seed="portable", population="unmatched",
                                  suggestions_id=suggestions["id"], who="Reviewer", reason="Repeat after move")
        self.assertEqual(moved["selected_keys"], original["selected_keys"])
        self.assertEqual(moved["input_sha256"], original["input_sha256"])
        self.assertNotIn(str(self.root), json.dumps(moved))


if __name__ == "__main__":
    unittest.main()
