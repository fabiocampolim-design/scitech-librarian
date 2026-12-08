# SPDX-License-Identifier: Apache-2.0
"""Offline project and single-attempt reports over linked automatic acquisitions."""
import json
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import librarian
import project
import report


FIRST = "20260101T120000-00000000-0000-4000-8000-000000000001"
SECOND = "20260102T120000-00000000-0000-4000-8000-000000000002"
THIRD = "20260103T120000-00000000-0000-4000-8000-000000000003"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def article(n, **fields):
    return dict({"title": f"Work {n}", "doi": f"10.1234/{n}", "provider_record_id": f"W{n}"}, **fields)


class ProjectRetryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name).resolve()

    def attempt(self, name, calls, *, parent=None, root=FIRST, partial=False, query="stellar", junk=(), backend="openalex"):
        run = self.out / "runs" / name
        queries, blocks, counts, files = {}, {}, {}, {}
        for block, (hits, rows) in calls.items():
            rows = [dict(r, block=block, backend=backend) for r in rows]
            files[f"{block}_{backend}.json"] = len(rows)
            save(run / "records" / f"{block}_{backend}.json", rows)
            queries[block] = {backend: query}
            blocks[block] = {"groups": [[query]]}
            counts[block] = {backend: hits}
        meta = {"run_id": name, "archive_version": 2, "blocks": list(calls), "backends": [backend],
                "counts_only": False, "limit": 600, "keep_junk": False, "junk_count": len(junk),
                "checked_repeated_pages": True, "record_files": files}
        if parent is not None:
            meta.update(retry_of=parent, search_id=root)
        errors = {"Q": {backend: {"kind": "network", "message": "page download interrupted"}}} if partial else {}
        for file, data in {"meta": meta, "queries": queries, "blocks": blocks, "counts": counts, "errors": errors,
                           "junk": [dict(r, block="Q", backend=backend) for r in junk], "all_records": [],
                           "backends": {backend: librarian.DEFAULT_BACKENDS[backend]},
                           "state": {"status": "partial" if partial else "complete"}}.items():
            save(run / (file + ".json"), data)
        return run

    def numbers(self, data):
        s = report.stats(data)
        return (s["n_identified"], s["n_retrieved"], s["n_unique"], s["n_dupes"])

    def review(self, *args):
        output = io.StringIO()
        argv = ["project.py", *args, "--outdir", str(self.out), "--who", "Reviewer", "--reason", "Read the paper"]
        with patch.object(sys, "argv", argv), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(project.main(), 0, output.getvalue())
        return output.getvalue()

    def test_retry_enrichment_preserves_review_study_and_independent_discovery(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W9"}
        key = 'bibliography:["study", "2020", ["jones"]]'
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [old])})
        self.review("screen", key, "title", "include")
        self.review("screen", key, "fulltext", "include")
        self.review("link-study", "Study 9", key)
        self.attempt(SECOND, {"Q": (1, [dict(old, doi="10.1234/x")])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 1, 1))
        for data in (data, report.load_project(self.out, latest=True)):
            flow = report.prisma_numbers(data, report.stats(data))
            self.assertEqual((flow["screened"], flow["reports_included"], flow["studies_included"]), (1, 1, 1))
        import doi_verification
        selected, _ = doi_verification._load(self.out, None, [key])
        self.assertEqual([row["doi"] for row in selected], ["10.1234/x"])
        self.review("screen", "10.1234/x", "fulltext", "exclude")
        data = report.load_project(self.out)
        self.assertEqual(report.prisma_numbers(data, report.stats(data))["reports_included"], 0)
        first, correction = [e for e in data["project"]["history"] if e["action"] == "screen-fulltext"]
        self.assertEqual(correction["supersedes"], first["id"])

    def test_retry_enrichment_preserves_reviewer_confirmed_duplicates(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W9"}
        key = 'bibliography:["study", "2020", ["jones"]]'
        self.attempt(FIRST, {"Q": (2, [old, article(7)])}, partial=True)
        self.review("confirm-duplicate", key, "10.1234/7")
        self.review("screen", key, "title", "exclude")
        self.attempt(SECOND, {"Q": (2, [dict(old, doi="10.1234/x"), article(7)])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 1, 1))
        self.assertEqual(report.prisma_numbers(data, report.stats(data))["excluded"], 1)
        import screening_assistance
        from pdf_downloads import _collect
        _, records, _, summary, _ = screening_assistance._collect(self.out, None)
        self.assertEqual((len(records), summary["excluded"]), (1, 1))
        self.assertEqual(records[0]["aliases"], sorted([key, "10.1234/7", "10.1234/x"]))
        entries, _ = _collect(self.out, keys=[key])
        self.assertEqual(set(entries), {"10.1234/7"})
        self.assertEqual(entries["10.1234/7"]["aliases"], sorted([key, "10.1234/7", "10.1234/x"]))
        self.review("revoke-duplicate", "10.1234/x", "10.1234/7")
        self.assertEqual(self.numbers(report.load_project(self.out)), (2, 2, 2, 0))

    def test_retry_identity_respects_a_rejected_match(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W9"}
        independent = article(7, doi="10.1234/x")
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [independent])})
        key = 'bibliography:["study", "2020", ["jones"]]'
        self.review("reject-duplicate", key, independent["doi"])
        self.review("screen", key, "title", "exclude")
        self.attempt(SECOND, {"Q": (1, [dict(old, doi=independent["doi"])])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 3, 2, 1))
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["screened"])

    def test_latest_decision_precedes_retry_enrichment_under_another_key(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W9"}
        independent = article(7, doi="10.1234/x")
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [independent])})
        self.review("screen", 'bibliography:["study", "2020", ["jones"]]', "title", "exclude")
        self.review("screen", independent["doi"], "title", "include")
        self.attempt(SECOND, {"Q": (1, [dict(old, doi=independent["doi"])])}, parent=FIRST)
        data = report.load_project(self.out)
        flow = report.prisma_numbers(data, report.stats(data))
        self.assertEqual((flow["screened"], flow["excluded"]), (1, 0))

    def test_review_of_ambiguous_old_byline_is_not_assigned_to_either_enriched_doi(self):
        rows = [{"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": native}
                for native in ("W1", "W2")]
        self.attempt(FIRST, {"Q": (2, rows)}, partial=True)
        self.review("screen", 'bibliography:["study", "2020", ["jones"]]', "title", "exclude")
        self.attempt(SECOND, {"Q": (2, [dict(r, doi="10.1234/" + r["provider_record_id"]) for r in rows])},
                     parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 2, 0))
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["screened"])
        self.assertTrue(any("10.1234/w1" in note and "10.1234/w2" in note
                            for note in report.diagnostics(data)))

    def test_unresolved_second_provider_id_keeps_the_old_review_ambiguous(self):
        rows = [{"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": native}
                for native in ("W1", "W2")]
        self.attempt(FIRST, {"Q": (2, rows)}, partial=True)
        self.review("screen", 'bibliography:["study", "2020", ["jones"]]', "title", "exclude")
        self.attempt(SECOND, {"Q": (2, [dict(rows[0], doi="10.1234/x"), rows[1]])}, parent=FIRST)
        self.review("screen", "10.1234/x", "title", "include")
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 2, 0))
        self.assertIsNone(report.prisma_numbers(data, report.stats(data))["screened"])

    def test_independent_provider_ids_constrain_review_aliases_across_member_filters(self):
        import pdf_downloads
        import screening_assistance
        key = 'bibliography:["study", "2020", ["jones"]]'
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W1"}
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [dict(old, provider_record_id="W2")])})
        self.review("screen", key, "title", "exclude")
        self.attempt(SECOND, {"Q": (1, [dict(old, doi="10.1234/x")])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 2, 0))
        self.assertIn(key, data["ambiguous_retry_keys"])
        for members in ([SECOND], [THIRD]):
            refs = ["runs/" + m for m in members]
            restricted = report.load_project(self.out, member_refs=refs)
            self.assertIsNone(report.prisma_numbers(restricted, report.stats(restricted))["screened"])
            _, records, _, summary, _ = screening_assistance._collect(self.out, refs)
            self.assertEqual(summary["unknown"], 1)
            downloads, _ = pdf_downloads._collect(self.out, member_ids=members)
            self.assertEqual(set(downloads), {records[0]["key"]})
            with self.assertRaisesRegex(ValueError, "unknown record keys"):
                pdf_downloads._collect(self.out, member_ids=members, keys=[key])

    def test_independent_native_ids_from_different_providers_do_not_conflict(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W1"}
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [dict(old, provider_record_id="C2")])}, backend="crossref")
        self.review("screen", 'bibliography:["study", "2020", ["jones"]]', "title", "exclude")
        self.attempt(SECOND, {"Q": (1, [dict(old, doi="10.1234/x")])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 1, 1))
        self.assertEqual(report.prisma_numbers(data, report.stats(data))["excluded"], 1)

    def test_independent_conflicting_doi_prevents_transfer_by_reused_provider_id(self):
        old = {"title": "Study", "authors": ["Jones"], "year": "2020", "provider_record_id": "W1"}
        self.attempt(FIRST, {"Q": (1, [old])}, partial=True)
        self.attempt(THIRD, {"Q": (1, [article(7, provider_record_id="W1")])})
        self.review("screen", 'bibliography:["study", "2020", ["jones"]]', "title", "exclude")
        self.attempt(SECOND, {"Q": (1, [dict(old, doi="10.1234/x")])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 3, 3, 0))
        subset = report.load_project(self.out, member_refs=["runs/" + SECOND])
        self.assertIsNone(report.prisma_numbers(subset, report.stats(subset))["excluded"])

    def test_partial_and_complete_attempt_keep_their_archives_and_count_one_search(self):
        rows = [article(n) for n in range(350)]
        original = self.attempt(FIRST, {"Q": (350, rows[:200])}, partial=True)
        retry = self.attempt(SECOND, {"Q": (350, rows)}, parent=FIRST)
        before = {p: p.read_bytes() for p in (self.out / "runs").rglob("*.json")}
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (350, 350, 350, 0))
        self.assertEqual(self.numbers(report.load_run(original)), (350, 200, 200, 0))
        self.assertEqual(self.numbers(report.load_run(retry)), (350, 350, 350, 0))
        md = report.render_md(*report.build(data))
        self.assertIn("page download interrupted", md)
        self.assertIn("retry", md.lower())
        self.assertNotIn("PRISMA 'identified' sums both", md)
        self.assertEqual(before, {p: p.read_bytes() for p in (self.out / "runs").rglob("*.json")})
        self.attempt(THIRD, {"Q": (350, rows[:1])})
        self.assertEqual(self.numbers(report.load_project(self.out)), (700, 351, 350, 1))

    def test_selection_and_multiple_blocks_keep_native_record_and_work_identity_distinct(self):
        same_work = [article(1), article(1, provider_record_id="another-native-work")]
        self.attempt(FIRST, {"Q": (3, same_work), "B": (1, same_work[:1])}, partial=True)
        self.attempt(SECOND, {"Q": (3, [*same_work, same_work[0]]), "B": (1, same_work[:1])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (4, 4, 1, 3))
        self.assertEqual(self.numbers(report.apply_filters(data, blocks=["Q"])), (3, 3, 1, 2))
        self.assertEqual(self.numbers(report.load_project(self.out, since="2026-01-02")), (4, 4, 1, 3))
        self.assertEqual(self.numbers(report.load_project(self.out, until="2026-01-01")), (4, 3, 1, 2))

    def test_stable_ids_and_bibliographic_fallback_keep_sparse_and_unrelated_rows_distinct(self):
        old = [{"title": "Old spelling", "provider_record_id": "W3"},
               {"title": "Article", "doi": "https://doi.org/10.1234/D"},
               {"title": "A complete reference", "year": "2022", "authors": ["Smith"]},
               {"title": "Sparse entry", "source_id": "journal"}]
        new = [{"title": "New spelling", "provider_record_id": "W3", "abstract": "Longer evidence"},
               {"title": "Article", "doi": "10.1234/d", "provider_record_id": "W4", "is_oa": True},
               {"title": "A complete reference", "year": "2022", "authors": ["Smith"]},
               {"title": "Sparse entry", "source_id": "journal"}]
        self.attempt(FIRST, {"Q": (8, old)}, partial=True)
        self.attempt(SECOND, {"Q": (8, new)}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (8, 5, 5, 0))
        rich, = [r for r in data["unique"] if r.get("abstract")]
        self.assertEqual(rich["found_by"], ["openalex@" + FIRST, "openalex@" + SECOND])
        self.assertEqual(rich["first_seen"][:10], "2026-01-01")
        self.assertEqual(self.numbers(report.apply_filters(data, oa_only=True)), (8, 5, 5, 0))
        self.assertEqual([project.rec_key(r) for r in data["unique"]], ["10.1234/d"])
        latest = report.apply_filters(report.load_project(self.out, latest=True), diff=True)
        self.assertEqual([r["title"] for r in latest["unique"]], ["Sparse entry"])

    def test_chained_retries_reconcile_unknown_count_and_keep_venue_removals(self):
        self.attempt(FIRST, {"Q": ("ERR", [])}, partial=True, junk=[article(0)])
        self.attempt(SECOND, {"Q": (3, [article(1)])}, partial=True, parent=FIRST, junk=[article(0)])
        self.attempt(THIRD, {"Q": (3, [article(1), article(2)])}, parent=SECOND, junk=[article(0)])
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (3, 3, 2, 0))
        self.assertEqual(report.stats(data)["n_junk"], 1)
        self.assertEqual(len(data["failed_calls"]), 2)
        md = report.render_md(*report.build(data, level="intermediate"))
        venue_table = md.partition("## Filtered non-curated venues")[2].split("##", 1)[0]
        self.assertIn("| ? | 1 |", venue_table)
        save(self.out / "project.json", {"exclude": [SECOND]})
        self.assertEqual(self.numbers(report.load_project(self.out)), (3, 3, 2, 0))

    def test_conflicting_counts_keep_both_observations_visible(self):
        self.attempt(FIRST, {"Q": (4, [article(1)])}, partial=True)
        self.attempt(SECOND, {"Q": (5, [article(1), article(2)])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (None, 2, 2, 0))
        diag = " ".join(report.diagnostics(data))
        for ident, value in ((FIRST, 4), (SECOND, 5)):
            self.assertIn(f"{ident}={value}", diag)
        latest = report.load_project(self.out, since="2026-01-02")
        self.assertEqual(self.numbers(latest), (None, 2, 2, 0))
        self.assertIn(f"{FIRST}=4", " ".join(report.diagnostics(latest)))
        report.write_reports(d=latest, out_dir=self.out / "draft", quiet=True)
        snapshot, = (self.out / "audit/reports").glob("*/snapshot.json")
        digest = json.loads(snapshot.read_text())["inputs_sha256"]
        frozen = json.loads((self.out / "audit/blobs" / digest).read_text())
        self.assertEqual(frozen["retry_count_conflicts"][0]["observations"], {FIRST: 4, SECOND: 5})
        historical = report.load_project(self.out, until="2026-01-01")
        self.assertEqual(self.numbers(historical), (4, 1, 1, 0))
        save(self.out / "project.json", {"exclude": [FIRST]})
        self.assertEqual(self.numbers(report.load_project(self.out)), (5, 2, 2, 0))

    def test_out_of_day_formal_parent_retains_only_count_comparison_credit(self):
        parent_id = FIRST.replace("20260101T120000", "20260202T003000")
        child_id = SECOND.replace("20260102T120000", "20260201T235900")
        parent = self.attempt(parent_id, {"Q": (4, [article(3)])}, partial=True)
        child = self.attempt(child_id, {"Q": (5, [article(1), article(2)])}, parent=parent_id, root=parent_id)
        for path, local in ((parent, "2026-02-02T00:30:00+09:00"), (child, "2026-02-01T23:59:00-03:00")):
            meta = json.loads((path / "meta.json").read_bytes())
            save(path / "meta.json", dict(meta, recorded_local=local, recorded_at=local))
        data = report.load_project(self.out, until="2026-02-01")
        self.assertEqual([m["id"] for m in data["members"]], [child_id])
        self.assertEqual(self.numbers(data), (None, 2, 2, 0))
        self.assertIn(f"{parent_id}=4", " ".join(report.diagnostics(data)))
        save(self.out / "project.json", {"exclude": [parent_id]})
        self.assertEqual(self.numbers(report.load_project(self.out, until="2026-02-01")), (5, 2, 2, 0))

    def test_clean_zero_retry_with_legacy_parent_beyond_calendar_cutoff(self):
        parent = self.attempt(SECOND, {"Q": (0, [])}, partial=True)
        child = self.attempt(FIRST, {"Q": (0, [])}, parent=SECOND, root=SECOND)
        save(parent / "errors.json", {"Q": {"openalex": {"kind": "count_mismatch"}}})
        for run in (parent, child):
            meta = json.loads((run / "meta.json").read_bytes())
            save(run / "meta.json", dict(meta, counts_only=True, acquisition={}))
        self.assertEqual(report.stats(report.load_project(self.out))["db_to_screen"], 0)
        data = report.load_project(self.out, until="2026-01-01")
        self.assertEqual([(m["id"], m["retry_root"]) for m in data["members"]], [(FIRST, SECOND)])
        self.assertEqual(report.stats(data)["db_to_screen"], 0)

    def test_out_of_day_retry_comparison_requires_a_verified_formal_link(self):
        parent_id = FIRST.replace("20260101T120000", "20260202T003000")
        child_id = SECOND.replace("20260102T120000", "20260201T235900")
        child = self.attempt(child_id, {"Q": (5, [article(1), article(2)])}, parent=parent_id, root=parent_id)
        def set_meta(path, **fields):
            meta = json.loads((path / "meta.json").read_bytes())
            save(path / "meta.json", dict(meta, **fields))
        set_meta(child, recorded_local="2026-02-01T23:59:00-03:00")
        for pilot, query in ((True, "stellar"), (False, "different")):
            parent = self.attempt(parent_id, {"Q": (4, [article(3)])}, partial=True, query=query)
            set_meta(parent, recorded_local="2026-02-02T00:30:00+09:00", exploratory=pilot)
            with self.subTest(pilot=pilot, query=query):
                result = report.load_project(self.out, until="2026-02-01")
                self.assertEqual(self.numbers(result), (5, 2, 2, 0))
                self.assertEqual(result["members"][0]["id"], child_id)
                self.assertIn("retry", " ".join(report.diagnostics(result)).lower())

    def test_broken_or_incompatible_links_leave_occurrences_in_separate_attempts(self):
        self.attempt(FIRST, {"Q": (1, [article(1)])}, partial=True)
        for parent, root, query in ((FIRST, FIRST, "different"), (FIRST, THIRD, "stellar"),
                                    (THIRD, THIRD, "stellar"), (SECOND, SECOND, "stellar")):
            with self.subTest(parent=parent, root=root, query=query):
                self.attempt(SECOND, {"Q": (1, [article(1)])}, parent=parent, root=root, query=query)
                data = report.load_project(self.out)
                self.assertEqual(self.numbers(data), (2, 2, 1, 1))
                diag = " ".join(report.diagnostics(data))
                self.assertIn(SECOND, diag)
                self.assertIn("retry", diag.lower())

    def test_same_second_retry_follows_parent_regardless_of_uuid_order(self):
        root = FIRST[:-1] + "9"
        self.attempt(root, {"Q": (2, [article(1)])}, partial=True)
        self.attempt(FIRST, {"Q": (2, [article(1), article(2)])}, parent=root, root=root)
        latest = report.load_project(self.out, latest=True)
        self.assertEqual([m["id"] for m in latest["members"]], [FIRST])
        data = report.apply_filters(latest, diff=True)
        self.assertEqual([r["doi"] for r in data["unique"]], ["10.1234/2"])

    def test_equal_instant_dependency_agrees_across_latest_and_history(self):
        root = FIRST[:-1] + "9"
        parent = self.attempt(root, {"Q": (2, [article(1)])}, partial=True)
        child = self.attempt(FIRST, {"Q": (2, [article(1), article(2)])}, parent=root, root=root)
        for path, clock in ((parent, "2026-01-01T12:00:00Z"), (child, "2026-01-01T09:00:00-03:00")):
            meta = json.loads((path / "meta.json").read_bytes())
            save(path / "meta.json", dict(meta, recorded_at=clock))
        (self.out / "counts_history.csv").write_text("timestamp,block,backend,count,run_id\n" + "".join(
            f"{p.name[:15]},Q,openalex,2,{p.name}\n" for p in (parent, child)))
        self.assertEqual(report.load_project(self.out, latest=True)["members"][-1]["id"], child.name)
        for project_module, reader in ((project, librarian), (None, librarian), (None, None)):
            with self.subTest(project=bool(project_module), reader=bool(reader)), \
                    patch.object(report, "_project", project_module), patch.object(report, "_lib", reader):
                self.assert_latest_cli(child, project_module, reader)
                data = report.load_run(child)
                item = dict((n, v) for n, _, v in report._prisma_s_rows(data, report.stats(data)))["12"]
                self.assertIn("No strictly earlier", item)
        events = [e["target"] for e in project.history_entries(self.out, {}, {}) if e["action"] == "search"]
        self.assertEqual(events, [root, FIRST])

    def assert_latest_cli(self, expected, project_module, reader):
        args = ["report.py", "--latest", "--outdir", str(self.out), "--format", "md"]
        with patch.object(report, "_project", project_module), patch.object(report, "_lib", reader), \
                patch.object(sys, "argv", args), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as log, \
                patch.object(report, "load_run", wraps=report.load_run) as loaded:
            self.assertEqual(report.main(), 0, log.getvalue())
            self.assertEqual(loaded.call_args_list[0].args[0], expected)

    def test_invalid_child_selection_cannot_break_a_tie(self):
        root = FIRST[:-1] + "9"
        parent = self.attempt(root, {"Q": (2, [article(1)])}, partial=True)
        child = self.attempt(FIRST, {"Q": (2, [article(2)])}, parent=root, root=root)
        meta = json.loads((child / "meta.json").read_bytes())
        for field, names in (("blocks", ["Q", "Q"]), ("backends", ["openalex", "openalex"]),
                             ("blocks", ["X"]), ("backends", ["other"]), ("blocks", []), ("backends", [])):
            save(child / "meta.json", dict(meta, **{field: names}))
            with self.subTest(field=field, names=names), redirect_stderr(io.StringIO()):
                self.assertEqual(report.load_project(self.out, latest=True)["members"][-1]["id"], root)
                history = [e["target"] for e in project.history_entries(self.out, {}, {}) if e["action"] == "search"]
                self.assertEqual(history, [child.name, root])
            for project_module, reader in ((project, librarian), (None, librarian), (None, None)):
                with self.subTest(field=field, names=names, project=bool(project_module), reader=bool(reader)):
                    self.assert_latest_cli(parent, project_module, reader)

    def test_shared_instant_keeps_verified_ancestry_across_an_unknown_wall_clock(self):
        root = FIRST[:-1] + "9"
        parent = self.attempt(root, {"Q": (3, [article(1)])}, partial=True)
        middle = self.attempt(FIRST.replace("T120000", "T080000"), {"Q": (3, [article(2)])},
                              parent=root, root=root, partial=True)
        child = self.attempt(FIRST, {"Q": (3, [article(1), article(3)])}, parent=middle.name, root=root)
        for run, at in ((parent, "2026-01-01T12:00:00Z"), (child, "2026-01-01T12:00:00+00:00")):
            meta = json.loads((run / "meta.json").read_bytes())
            save(run / "meta.json", dict(meta, recorded_at=at))
        (self.out / "counts_history.csv").write_text("timestamp,block,backend,count,run_id\n" + "".join(
            f"{p.name[:15]},Q,openalex,3,{p.name}\n" for p in (child, middle, parent)))
        data = report.load_project(self.out)
        with self.subTest(view="discovery"):
            self.assertEqual(data["provenance"]["10.1234/1"]["first_member"], ("run", root))
        expected = [middle.name, parent.name, child.name]
        with self.subTest(view="members"):
            self.assertEqual([m["id"] for m in data["members"]], expected)
        with self.subTest(view="history"):
            history = [e["target"] for e in project.history_entries(self.out, {}, {}) if e["action"] == "search"]
            self.assertEqual(history, expected)
        with self.subTest(view="project latest"):
            self.assertEqual(report.load_project(self.out, latest=True)["members"][-1]["id"], child.name)
        for project_module, reader in ((project, librarian), (None, librarian), (None, None)):
            with self.subTest(project=bool(project_module), reader=bool(reader)):
                self.assert_latest_cli(child, project_module, reader)
                with patch.object(report, "_project", project_module), patch.object(report, "_lib", reader):
                    single = report.load_run(child)
                    item = dict((n, v) for n, _, v in report._prisma_s_rows(single, report.stats(single)))["12"]
                    self.assertIn("No strictly earlier", item)
                    self.assertIn("uncertain", item)
                    # An unselected intermediate still belongs to the verified chain on disk.
                    orders = report._tied_run_orders({parent: ("noon", None), child: ("noon", middle.name)})
                    self.assertEqual(orders.get(child), 2)

        clocks = {parent: ("noon", None), child: ("noon", middle.name)}
        legacy_reader = SimpleNamespace(retry_lineage=librarian.retry_lineage)
        with patch.object(report, "_lib", legacy_reader):
            self.assertEqual(report._tied_run_orders(clocks), {child: 2})
            self.assertEqual(report._verified_retry(child, json.loads((child / "meta.json").read_bytes()))[0], root)
        with patch.dict(sys.modules, {"report": None}), redirect_stderr(io.StringIO()) as log:
            self.assertEqual(project._tied_run_orders(clocks), {})
            self.assertIn("ordering unavailable", log.getvalue())

    def test_equal_instant_rejects_unevidenced_standalone_dependencies(self):
        root = FIRST[:-1] + "9"
        parent = self.attempt(root, {"Q": (2, [article(1)])}, partial=True)
        child = self.attempt(FIRST, {"Q": (2, [article(2)])}, parent=root, root=root)
        for path, file, change in (
                (child, "queries", {"Q": {"openalex": "changed"}}),
                (parent, "backends", {}),
                (child, "meta", {"exploratory": True}),
                (parent, "state", {"status": "complete"}),
                (parent, "state", {"status": "running"}),
                (child, "state", {"status": "running"}),
                (child, "meta", {"junk_count": False}),
                (child, "meta", {"limit": False}),
                (child, "meta", {"retry_of": "../" + root}),
                (parent, "meta", {"retry_of": FIRST, "search_id": root}),
                (child, "queries", None)):
            with self.subTest(path=path.name, file=file, change=change):
                target = path / (file + ".json")
                raw = target.read_bytes()
                try:
                    if change is None:
                        target.unlink()
                    else:
                        save(target, dict(json.loads(raw), **change) if file == "meta" else change)
                    clocks = {parent: ("same", None), child: ("same", root)}
                    for reader in (librarian, None):
                        with patch.object(report, "_project", None), patch.object(report, "_lib", reader), \
                                redirect_stderr(io.StringIO()):
                            self.assertEqual(report._tied_run_orders(clocks), {})
                finally:
                    target.write_bytes(raw)

    def test_equal_time_verification_rejects_linked_or_misnamed_evidence(self):
        root = FIRST[:-1] + "9"
        parent = self.attempt(root, {"Q": (2, [article(1)])}, partial=True)
        for ident, linked in ((FIRST, parent / "queries.json"), ("20260231T120000", None)):
            child = self.attempt(ident, {"Q": (2, [article(2)])}, parent=root, root=root)
            for reader in (librarian, None):
                with self.subTest(reader=bool(reader), ident=ident), patch.object(report, "_project", None), \
                        patch.object(report, "_lib", reader), patch.object(Path, "is_symlink", lambda p: p == linked), \
                        redirect_stderr(io.StringIO()):
                    self.assertEqual(report._tied_run_orders({parent: ("same", None), child: ("same", root)}), {})

    def test_conflicting_dois_on_one_native_identifier_keep_both_works_and_provenance(self):
        self.attempt(FIRST, {"Q": (2, [article(1)])}, partial=True)
        self.attempt(SECOND, {"Q": (2, [article(2, provider_record_id="W1"), article(1)])}, parent=FIRST)
        data = report.load_project(self.out)
        self.assertEqual(self.numbers(data), (2, 2, 2, 0))
        diag = " ".join(report.diagnostics(data))
        for identifier in ("W1", "10.1234/1", "10.1234/2"):
            self.assertIn(identifier, diag)
        latest = report.apply_filters(report.load_project(self.out, latest=True), diff=True)
        self.assertEqual([r["doi"] for r in latest["unique"]], ["10.1234/2"])


if __name__ == "__main__":
    unittest.main()
