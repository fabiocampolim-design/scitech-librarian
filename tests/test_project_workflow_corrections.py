# SPDX-License-Identifier: Apache-2.0
"""Offline regression cases for acquisition credentials and post-search workflows."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from urllib.response import addinfourl

import test_project_pdfs as fixtures
import doi_verification
import librarian as lib
import pdf_downloads as pdfs
import project
import screening_assistance as assistance


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"

    def add(self, *records, **options):
        path = self.root / "records.json"
        path.write_text(json.dumps(records), encoding="utf-8")
        return project.ingest(self.out, [path], **options)["import_id"]

    def test_receipt_failure_is_partial_and_retry_preserves_scope(self):
        self.add(fixtures.record(), fixtures.record("10.5555/two"), fixtures.record("10.5555/z"))
        write = pdfs.audit.versioned_write
        def store(outdir, path, item, action, *args, **kwargs):
            if action == "pdf_transfer" and item["key"] == "10.5555/two":
                raise OSError("receipt storage unavailable")
            return write(outdir, path, item, action, *args, **kwargs)
        argv = ["project.py", "download-pdfs", "--outdir", str(self.out), "--limit", "2"]
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), \
                patch.object(pdfs.audit, "versioned_write", side_effect=store), patch.object(sys, "argv", argv), \
                patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=lambda *a, **k: fixtures.Response()):
            self.assertEqual(project.main(), 1)
        self.assertIn("partial; 1 downloaded, 0 cached, 1 failed", output.getvalue())
        folder, = (self.out / "pdfs/downloads").iterdir()
        state = json.loads((folder / "state.json").read_text())
        self.assertEqual((state["status"], state["summary"]["prepared"], state["summary"]["failed"]), ("partial", 0, 1))
        self.assertEqual(len(list((self.out / "pdfs/files").glob("*.pdf"))), 1)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            retried = pdfs.retry(self.out, state["id"])
        self.assertEqual([r["key"] for r in retried["records"]], ["10.5555/two"])
        self.assertEqual((retried["status"], retried["limit"], retried["retry_targets"]), ("complete", 2, 1))
        self.assertEqual(retried["original_selection"], {"id": state["id"], "limit": 2, "selected": 2, "not_selected": 1})

    def test_durable_preparation_survives_a_failed_file_publication(self):
        self.add(fixtures.record())
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()), \
                patch.object(pdfs, "_publish", side_effect=OSError("storage full")):
            state = pdfs.download(self.out)
        self.assertEqual((state["status"], state["summary"]["prepared"]), ("partial", 1))
        self.assertIn("storage full", str(state["records"][0]["attempts"]))
        with patch.object(pdfs, "_open", side_effect=AssertionError("receipt should recover the stage")):
            restored = pdfs.retry(self.out, state["id"])
        self.assertEqual((restored["status"], restored["summary"]["cached"]), ("complete", 1))

    def test_url_path_and_error_echoes_still_mask_capabilities(self):
        marker = "synthetic-capability"
        url = "https://example.invalid/a/" + marker + "?resource=" + marker
        self.add(dict(fixtures.record(), oa_pdf=url))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("failure " + marker)):
            state = pdfs.download(self.out)
        self.assertNotIn(marker, json.dumps(state))
        self.assertNotIn(marker, (self.out / "pdfs/downloads" / state["id"] / "state.json").read_text())

    def test_reader_tolerance_and_notice_types_keep_their_meanings(self):
        path = self.root / "paper"
        for body in (b"\n" + fixtures.pdf(), fixtures.pdf() + b"junk"):
            path.write_bytes(body)
            with self.assertRaises(ValueError):
                pdfs.validate_pdf(path)
        for kind, expected in (("withdrawal", "status_updates_reported"), ("removal", "status_updates_reported"),
                               ("retraction", "retraction_reported")):
            row = {"observations": {"crossref": {"notices": [{"types": [kind]}]}}}
            self.assertEqual(doi_verification._publication(row), expected)

    def test_reserved_doi_characters_remain_in_the_lookup_path(self):
        self.add(dict(fixtures.record(), doi="10.5555/a?b#c"))
        paths = []
        def lookup(url, **kwargs):
            paths.append(urlsplit(url).path)
            return b'{"message":{"items":[],"total-results":0}}'
        with patch.object(lib, "_get", side_effect=lookup), patch.object(lib.time, "sleep"):
            doi_verification.verify(self.out, ["crossref", "openalex"])
        self.assertIn("/works/10.5555%2Fa%3Fb%23c", paths)
        self.assertIn("/works/doi%3A10.5555%2Fa%3Fb%23c", paths)

    def test_retry_of_a_legacy_retry_recovers_the_original_cap(self):
        self.add(fixtures.record(), fixtures.record("10.5555/two"), fixtures.record("10.5555/z"))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            first = pdfs.download(self.out, limit=2)
            second = pdfs.retry(self.out, first["id"])
        # Older linked retries stored only their immediate retry cap.
        second.pop("original_selection")
        second.pop("retry_targets")
        second["limit"] = 1
        second["records"] = second["records"][:1]
        folder = self.out / "pdfs/downloads" / second["id"]
        pdfs._save(self.out, folder, second)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            third = pdfs.retry(self.out, second["id"])
        self.assertEqual(third["original_selection"], {"id": first["id"], "limit": 2, "selected": 2, "not_selected": 1})
        self.assertEqual(third["summary"]["retry_targets"], 1)
        self.assertEqual(third["summary"]["original_selection"]["not_selected"], 1)

    def test_retry_reuses_the_explicit_local_network_choice(self):
        self.add(dict(fixtures.record(), oa_pdf="http://127.0.0.1/paper"))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            denied = pdfs.download(self.out)
            first = pdfs.download(self.out, allow_local_network=True)
        self.assertFalse(denied["allow_local_network"])
        self.assertIn("--allow-local-network", denied["records"][0]["attempts"][0]["error"])
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()) as opened:
            retried = pdfs.retry(self.out, first["id"])
        self.assertIs(opened.call_args.kwargs["allow_local_network"], True)
        self.assertEqual((retried["allow_local_network"], retried["summary"]["downloaded"]), (True, 1))

    def test_independent_downloads_survive_a_damaged_transfer_receipt(self):
        for damage in ("syntax", "checksum", "identity", "file evidence"):
            with self.subTest(damage=damage):
                self.out = self.root / damage
                self.add(fixtures.record(), fixtures.record("10.5555/two"), fixtures.record("10.5555/three"))
                save = pdfs._save
                def interrupt(outdir, folder, state, known_urls, budget=None):
                    if any(r["status"] == "prepared" for r in state["records"]):
                        raise KeyboardInterrupt
                    save(outdir, folder, state, known_urls, budget)
                with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=lambda *a, **k: fixtures.Response()):
                    valid = pdfs.download(self.out, keys=["10.5555/three"])
                    with patch.object(pdfs, "_save", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
                        pdfs.download(self.out, keys=["10.5555/one"])
                receipt, = [p for p in (self.out / "pdfs/downloads").glob("*/.parts/*.part.json")
                            if p.parent.parent.name != valid["id"]]
                relative = receipt.relative_to(self.out).as_posix()
                staged = receipt.with_suffix("")
                value = json.loads(receipt.read_bytes())
                if damage == "syntax":
                    receipt.write_bytes(b"{")
                elif damage == "checksum":
                    receipt.write_bytes(receipt.read_bytes() + b" ")
                else:
                    if damage == "identity":
                        value["key"] = "10.5555/else"
                    else:
                        del value["file"]["sha256"]
                    pdfs.audit.versioned_write(self.out, receipt, value, "pdf_transfer", "Tester", "Fixture")
                before = receipt.read_bytes(), staged.read_bytes()
                with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=lambda *a, **k: fixtures.Response()) as get:
                    state = pdfs.download(self.out)
                persisted = json.loads((self.out / "pdfs/downloads" / state["id"] / "state.json").read_bytes())
                self.assertEqual((get.call_count, persisted["summary"]["downloaded"], persisted["summary"]["cached"]), (2, 2, 1))
                self.assertEqual(persisted["status"], "complete")
                self.assertTrue(any(relative in note and "receipt" in note for note in persisted["diagnostics"]))
                self.assertEqual((receipt.read_bytes(), staged.read_bytes()), before)

    def test_capability_in_title_is_masked_in_download_evidence(self):
        token = "synthetic-download-capability-8901"
        title = "Part 1 of a pdf study " + token
        url = "https://example.invalid/paper?type=pdf&download=1&resource=" + token
        member = self.add(dict(fixtures.record(), title=title, oa_pdf=url))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out)
        persisted = json.loads((self.out / "pdfs/downloads" / state["id"] / "state.json").read_bytes())
        self.assertEqual(persisted["records"][0]["title"], "Part 1 of a pdf study [redacted]")
        self.assertNotIn(token, json.dumps(state))
        receipts = [e for e in pdfs.audit.stored_events(self.out) if e["action"] in {"pdf_download_checkpoint", "pdf_transfer"}]
        self.assertTrue(receipts)
        for event in receipts:
            self.assertNotIn(token, json.dumps(event))
            for proof in self.proof_bytes(event):
                self.assertNotIn(token.encode(), proof)
        for recipe in self.recipe_bytes():
            self.assertNotIn(token.encode(), recipe)
        canonical, = json.loads((self.out / "manual" / member / "records.json").read_bytes())
        self.assertEqual((canonical["title"], canonical["oa_pdf"]), (title, url))

    def recipe_bytes(self):
        return [path.read_bytes() for path in (self.out / "audit/progress").rglob("*.json")]

    def proof_bytes(self, event):
        digest = event["after"]
        if event["action"] == "pdf_transfer":
            return [(self.out / "audit/blobs" / digest).read_bytes()]
        return [pdfs.audit.progress_bytes(self.out, digest)]

    def pdf_evidence(self, state, *, transferred=True):
        folder = self.out / "pdfs/downloads" / state["id"]
        manifests = [path.read_text() for path in folder.rglob("*.json")]
        events = [e for e in pdfs.audit.stored_events(self.out)
                  if e["action"] in {"pdf_download_checkpoint", "pdf_transfer"} and state["id"] in e["target"]]
        actions = {"pdf_download_checkpoint", "pdf_transfer"} if transferred else {"pdf_download_checkpoint"}
        self.assertEqual({e["action"] for e in events}, actions)
        proofs = self.recipe_bytes() + [proof for event in events for proof in self.proof_bytes(event)]
        return manifests + [proof.decode("utf-8") for proof in proofs]

    def test_source_query_spelling_is_masked_in_pdf_title_and_checkpoint_blobs(self):
        raw = "Synthetic%2fValue"
        second = "Arch%69ve+%2bIssue"
        title = "Test " + raw + ", " + second + " and synthetic/Value"
        url = "https://example.invalid/paper?download=1&resource=" + raw + "&resource=" + second
        row = dict(fixtures.record(), title=title, doi="", oa_pdf=url)
        member = self.add(row)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()) as opened:
            state = pdfs.download(self.out, member_ids=[member])
        self.assertEqual(opened.call_args.args, (url,))
        self.assertEqual(state["summary"]["downloaded"], 1)
        for evidence in self.pdf_evidence(state):
            self.assertNotIn(raw.casefold(), evidence.casefold())
            self.assertNotIn(second.casefold(), evidence.casefold())
        entry, = state["records"]
        self.assertEqual(entry["title"], "Test [redacted], [redacted] and synthetic/Value")
        self.assertEqual(entry["key"], project.pdf_reference(project.rec_key(row)))
        original, = json.loads((self.out / "manual" / member / "records.json").read_bytes())
        self.assertEqual((original["title"], original["oa_pdf"]), (title, url))

    def test_restricted_member_uses_opaque_out_of_scope_duplicate_alias_in_checkpoint_blobs(self):
        token = "OmItTeD-fixture-capability"
        selected = fixtures.record()
        omitted = dict(fixtures.record(), doi="", title="Other " + token,
                       oa_pdf="https://example.invalid/?grant=" + token)
        selected_member = self.add(selected)
        omitted_member = self.add(omitted)
        safe_key, hidden_key = project.rec_key(selected), project.rec_key(omitted)
        opaque = project.pdf_reference(hidden_key)
        argv = ["project.py", "confirm-duplicate", safe_key, hidden_key, "--who", "Tester",
                "--reason", "Same paper", "--outdir", str(self.out)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            self.assertEqual(project.main(), 0)
        project_before = (self.out / "project.json").read_bytes()
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()) as opened:
            state = pdfs.download(self.out, member_ids=[selected_member], keys=[opaque])
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(opened.call_args.args, (selected["oa_pdf"],))
        self.assertEqual(state["summary"]["downloaded"], 1)
        entry, = state["records"]
        self.assertEqual(state["members"], ["manual/" + selected_member])
        self.assertEqual((entry["key"], entry["members"]), (safe_key, state["members"]))
        for evidence in self.pdf_evidence(state):
            self.assertNotIn(token.casefold(), evidence.casefold())
        self.assertEqual(set(entry["aliases"]), {safe_key, opaque})
        self.assertEqual((self.out / "project.json").read_bytes(), project_before)
        original, = json.loads((self.out / "manual" / omitted_member / "records.json").read_bytes())
        self.assertEqual(project.rec_key(original), hidden_key)

    def test_global_primary_without_scoped_display_evidence_is_opaque_on_transfer_and_retry(self):
        omitted = dict(fixtures.record(), doi="", title="A Omitted-Fixture-Value",
                       oa_pdf="https://example.invalid/?resource=Omitted-Fixture-Value")
        selected = dict(fixtures.record(), doi="", title="Zoology")
        self.add(omitted)
        member = self.add(selected)
        hidden_key, safe_key = project.rec_key(omitted), project.rec_key(selected)
        reference = project.pdf_reference(hidden_key)
        argv = ["project.py", "confirm-duplicate", safe_key, hidden_key, "--who", "Tester",
                "--reason", "Same paper", "--outdir", str(self.out)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            self.assertEqual(project.main(), 0)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            failed = pdfs.download(self.out, member_ids=[member], keys=[safe_key])
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()) as opened:
            state = pdfs.retry(self.out, failed["id"])
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(opened.call_args.args, (selected["oa_pdf"],))
        self.assertEqual(state["summary"]["downloaded"], 1)
        for evidence in self.pdf_evidence(state) + self.pdf_evidence(failed, transferred=False):
            self.assertNotIn("omitted-fixture-value", evidence.casefold())
        entry, = state["records"]
        self.assertEqual((entry["key"], entry["key_encoding"]), (reference, "sha256"))
        self.assertEqual(set(entry["aliases"]), {reference, safe_key})
        with patch.object(pdfs, "_open", side_effect=AssertionError("verified PDF should be reused")):
            reused = pdfs.download(self.out, member_ids=[member], keys=[reference])
        self.assertEqual(reused["summary"]["cached"], 1)
        self.assertEqual(entry["file"]["path"], reused["records"][0]["file"]["path"])
        closed = self.add(dict(selected, is_oa=False, oa_pdf=""))
        with patch.object(pdfs, "_open", side_effect=AssertionError("closed record fetched")):
            skipped = pdfs.download(self.out, member_ids=[closed], keys=[reference])
        self.assertEqual(skipped["skipped"], [{"key": reference, "key_encoding": "sha256", "reason": "not_open"}])
        for evidence in self.pdf_evidence(skipped, transferred=False):
            self.assertNotIn("omitted-fixture-value", evidence.casefold())

    def test_title_based_record_identity_is_safe_and_resolvable_for_pdf_retries(self):
        token = "sEnSiTiVe-MixedCase-fixture"
        row = dict(fixtures.record(), doi="", title="Ancient pottery " + token,
                   oa_pdf="https://example.invalid/paper?resource=" + token)
        member = self.add(row)
        canonical = project.rec_key(row)
        opaque = "pdf-record:" + hashlib.sha256(canonical.encode()).hexdigest()
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            first = pdfs.download(self.out, keys=[canonical])
        self.assertEqual(first["records"][0]["key"], opaque)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            second = pdfs.retry(self.out, first["id"])
        with patch.object(pdfs, "_open", side_effect=AssertionError("verified file fetched again")):
            third = pdfs.download(self.out, keys=[opaque])
        self.assertEqual((second["summary"]["downloaded"], third["summary"]["cached"]), (1, 1))
        self.assertEqual(third["records"][0]["key"], opaque)
        for p in (self.out / "pdfs/downloads").rglob("*.json"):
            self.assertNotIn(token.casefold().encode(), p.read_bytes().lower())
        for event in pdfs.audit.stored_events(self.out):
            if event["action"] in {"pdf_download_checkpoint", "pdf_transfer"}:
                for proof in self.proof_bytes(event):
                    self.assertNotIn(token.encode(), proof)
        for recipe in self.recipe_bytes():
            self.assertNotIn(token.casefold().encode(), recipe.lower())
        saved, = json.loads((self.out / "manual" / member / "records.json").read_bytes())
        self.assertEqual(project.rec_key(saved), canonical)

    def test_old_cache_proof_resolves_to_new_ref_without_rewriting_legacy_evidence(self):
        token = "CaseSensitive-fixture-value"
        row = dict(fixtures.record(), doi="", title="Brief " + token, oa_pdf="https://example.invalid/paper?t=" + token)
        self.add(row)
        canonical = project.rec_key(row)
        opaque = project.pdf_reference(canonical)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            current = pdfs.download(self.out)
        path = self.out / "pdfs/downloads" / current["id"] / "state.json"
        legacy = json.loads(path.read_bytes())
        legacy.pop("pdf_reference_version")
        archived = legacy["records"][0]
        archived.pop("key_encoding")
        archived.update(key=canonical, aliases=[canonical], title=row["title"])
        pdfs.audit.versioned_write(self.out, path, legacy, "pdf_download_checkpoint", "Tester", "Legacy fixture")
        original = path.read_bytes()
        with patch.object(pdfs, "_open", side_effect=AssertionError("legacy cache proof must suffice")):
            recovered = pdfs.download(self.out, keys=[opaque])
        self.assertEqual(recovered["summary"]["cached"], 1)
        self.assertEqual(recovered["records"][0]["file"]["path"], archived["file"]["path"])
        self.assertEqual(recovered["records"][0]["key"], opaque)
        self.assertNotIn(token.casefold(), json.dumps(recovered).casefold())
        self.assertEqual(path.read_bytes(), original)

    def test_retry_with_unavailable_legacy_source_does_not_recopy_sensitive_title_identity(self):
        token = "Known-LegacyCapability"
        row = dict(fixtures.record(), doi="", title="Paper " + token, oa_pdf="https://example.invalid/?access=" + token)
        member = self.add(row)
        canonical = project.rec_key(row)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            current = pdfs.download(self.out)
        path = self.out / "pdfs/downloads" / current["id"] / "state.json"
        legacy = json.loads(path.read_bytes())
        legacy.pop("pdf_reference_version")
        archived = legacy["records"][0]
        archived.pop("key_encoding")
        archived.update(key=canonical, aliases=[canonical], title=row["title"])
        pdfs.audit.versioned_write(self.out, path, legacy, "pdf_download_checkpoint", "Tester", "Legacy fixture")
        settings = project.load_project(self.out)
        settings["exclude"] = ["manual/" + member]
        project.write_json(self.out / "project.json", settings)
        with patch.object(pdfs, "_open", side_effect=AssertionError("source excluded")):
            retried = pdfs.retry(self.out, current["id"])
        self.assertEqual((retried["status"], retried["records"][0]["key"]), ("partial", project.pdf_reference(canonical)))
        self.assertNotIn(token.casefold(), json.dumps(retried).casefold())

    def test_retry_keeps_prior_privacy_when_a_saved_oa_link_changes(self):
        token = "previous-fixture-capability"
        row = dict(fixtures.record(), doi="", title="Case " + token, oa_pdf="https://example.invalid/p?k=" + token)
        first_member = self.add(row)
        other_member = self.add(dict(row, oa_pdf="https://example.invalid/new"))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=OSError("offline")):
            failed = pdfs.download(self.out, member_ids=[first_member, other_member])
        settings = project.load_project(self.out)
        settings["exclude"] = ["manual/" + first_member]
        project.write_json(self.out / "project.json", settings)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            fixed = pdfs.retry(self.out, failed["id"])
        self.assertEqual(fixed["summary"]["downloaded"], 1)
        self.assertEqual(fixed["records"][0]["key"], project.pdf_reference(project.rec_key(row)))
        for p in (self.out / "pdfs/downloads" / fixed["id"]).rglob("*.json"):
            self.assertNotIn(token.encode(), p.read_bytes())
        with patch.object(pdfs, "_open", side_effect=AssertionError("verified reused stage fetched twice")):
            repeated = pdfs.retry(self.out, fixed["id"])
        self.assertEqual((repeated["status"], repeated["retry_targets"]), ("complete", 0))

    def test_sensitive_alias_and_skipped_key_do_not_disclose_title_values(self):
        token = "sYnTheTiC-CatalogueLink"
        hidden = dict(fixtures.record(), title="Paper " + token, doi="",
                      oa_pdf="https://example.invalid/?resource=" + token)
        bare_key = project.rec_key(hidden)
        self.add(fixtures.record(), hidden)
        argv = ["project.py", "confirm-duplicate", "10.5555/one", bare_key, "--who", "Tester",
                "--reason", "Same paper", "--outdir", str(self.out)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            self.assertEqual(project.main(), 0)
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out)
        entry, = state["records"]
        self.assertEqual(entry["key"], "10.5555/one")
        self.assertNotIn(token.casefold(), json.dumps(entry).casefold())
        self.assertIn("pdf-record:" + hashlib.sha256(bare_key.encode()).hexdigest(), entry["aliases"])

        self.out = self.root / "unknown"
        del hidden["is_oa"]
        self.add(hidden)
        no_oa = pdfs.download(self.out)
        self.assertEqual(no_oa["skipped"][0]["reason"], "unknown_oa")
        self.assertNotIn(token.casefold(), json.dumps(no_oa).casefold())

    def test_pdf_log_uses_resolvable_refs_for_supplied_keys(self):
        token = "fixture-case-sensitive-capability"
        row = dict(fixtures.record(), doi="", title="Paper " + token, oa_pdf="https://example.invalid/?key=" + token)
        self.add(row)
        canonical = project.rec_key(row)
        argv = ["project.py", "download-pdfs", "--keys=" + canonical, "--outdir", str(self.out)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), patch.object(pdfs.time, "sleep"), \
                patch.object(pdfs, "_open", return_value=fixtures.Response()):
            self.assertEqual(project.main(), 0)
        reference = project.pdf_reference(canonical)
        invalid = "pdf-record:" + "ab12" * 16
        for key, code in ((reference, 0), (invalid, 2)):
            argv = ["project.py", "download-pdfs", "--k", key, "--outdir", str(self.out)]
            with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), \
                    patch.object(pdfs, "_open", side_effect=AssertionError("unexpected fetch")):
                self.assertEqual(project.main(), code)
        logs = "".join(path.read_text() for path in (self.out / "logs").glob("project_*.log"))
        self.assertIn("--keys=[PDF selector]", logs)
        self.assertIn("unknown record keys", logs)
        self.assertNotIn(token, logs)
        self.assertNotIn(invalid, logs)
        self.assertNotIn(project.pdf_reference(reference), logs)
        self.assertIn(reference, logs)

    def test_opaque_selection_rejects_ambiguous_and_missing_operands(self):
        row = fixtures.record()
        reference = "pdf-record:" + hashlib.sha256(row["doi"].encode()).hexdigest()
        self.add(row, dict(fixtures.record(), doi=reference, title="Independent record"))
        for operand, expected in ((reference, "ambiguous"), ("pdf-record:" + "0" * 64, "unknown")):
            with self.subTest(operand=operand), self.assertRaisesRegex(ValueError, expected):
                pdfs.download(self.out, keys=[operand])
        self.assertFalse((self.out / "pdfs/downloads").exists())

    def test_literal_archived_key_with_pdf_prefix_is_not_a_trusted_projection(self):
        token = "abcdef0123456789"
        original = "pdf-record:" + token * 4
        self.add(dict(fixtures.record(), doi=original, oa_pdf="https://example.invalid/p?token=" + token))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out)
        entry, = state["records"]
        self.assertEqual(entry["key"], project.pdf_reference(original))
        self.assertEqual(entry["aliases"], [project.pdf_reference(original)])

    def test_only_known_public_selector_values_are_exempt_from_title_masking(self):
        token = "example-private-view-value-1592"
        url = "https://example.invalid/paper?type=" + token + "&download=1&grant=q7"
        self.add(dict(fixtures.record(), title="Part 1 pdf " + token + " reference-q7tail", oa_pdf=url))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out)
        self.assertEqual(state["records"][0]["title"], "Part 1 pdf [redacted] reference-[redacted]tail")

    def test_oa_validates_all_operands_before_lookup_and_accepts_portable_pilot(self):
        member = self.add(fixtures.record(), exploratory=True)
        with patch.object(lib, "unpaywall_cached", return_value={}) as get:
            with self.assertRaisesRegex(ValueError, "unknown"):
                project.oa_pass(self.out, [member, "missing"])
            get.assert_not_called()
            self.assertEqual(project.oa_pass(self.out, ["manual/" + member])["members"], 1)

    def test_qualified_member_survives_a_bare_id_collision(self):
        member = self.add(fixtures.record())
        project.write_json(self.out / "runs" / member / "counts.json", {"A": {"ads": 0}})
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            pdfs.download(self.out, member_ids=[member])
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out, member_ids=["manual/" + member])
        self.assertEqual(state["members"], ["manual/" + member])
        self.assertEqual(state["records"][0]["members"], ["manual/" + member])

    def test_unknown_closed_and_link_metadata(self):
        unknown = {"doi": "10.5555/unknown", "title": "Unknown"}
        self.add(unknown, dict(fixtures.record("10.5555/closed"), is_oa=False),
                 dict(fixtures.record(), title="Part 1 of a pdf study", oa_pdf="https://example.invalid/p?download=1&type=pdf"))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", return_value=fixtures.Response()):
            state = pdfs.download(self.out)
        self.assertEqual({r["key"]: r["reason"] for r in state["skipped"]},
                         {"10.5555/unknown": "unknown_oa", "10.5555/closed": "not_open"})
        entry, = state["records"]
        self.assertEqual(entry["title"], "Part 1 of a pdf study")
        self.assertNotIn("download=1", json.dumps(entry))

    def test_unrelated_damaged_manifest_stays_visible_and_untouched(self):
        self.add(fixtures.record(), fixtures.record("10.5555/two"))
        with patch.object(pdfs.time, "sleep"), patch.object(pdfs, "_open", side_effect=lambda *a, **k: fixtures.Response()):
            first = pdfs.download(self.out, keys=["10.5555/one"])
            manifest = self.out / "pdfs/downloads" / first["id"] / "state.json"
            manifest.write_bytes(b"{")
            lines = pdfs.status_lines(self.out)
            self.assertTrue(any(first["id"] in line and "damaged" in line for line in lines))
            second = pdfs.download(self.out, keys=["10.5555/two"])
        self.assertEqual(second["summary"]["downloaded"], 1)
        self.assertIn(first["id"], json.dumps(second["diagnostics"]))
        self.assertEqual(manifest.read_bytes(), b"{")

    def test_invalid_crossref_year_is_unknown(self):
        for component in (None, True, {}, -1, 0, 2.5, "not a year"):
            with self.subTest(component=component):
                meta = doi_verification._metadata({"DOI": "10.5555/one", "issued": {"date-parts": [[component]]}}, "crossref")
                self.assertEqual(meta["year"], "")

    def test_assistance_artifacts_include_tool_source_and_python(self):
        self.add(fixtures.record())
        rules = self.root / "rules.json"
        rules.write_text(json.dumps({"version": 1, "rules": [{"label": "match", "any": [{"field": "title", "regex": "word"}]}]}))
        actor = {"who": "Reviewer", "reason": "Review evidence"}
        for artifact in (assistance.suggest(self.out, rules, **actor), assistance.sample(self.out, size=1, seed="test", **actor)):
            saved = json.loads((self.out / artifact["artifact_file"]).read_text())
            self.assertEqual(saved.get("tool_version"), lib.VERSION)
            self.assertEqual(saved.get("python"), sys.version.split()[0])
            self.assertRegex(saved["source"]["source_sha256"], r"^[0-9a-f]{64}$")

    def test_snowball_help_describes_the_received_row_cap(self):
        with patch.object(sys, "argv", ["project.py", "snowball", "--help"]), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                project.main()
        self.assertIn("maximum received rows per seed/provider/direction", " ".join(output.getvalue().split()))


class TransportTests(unittest.TestCase):
    @staticmethod
    def provider(url):
        definition = copy.deepcopy(lib.DEFAULT_BACKENDS["crossref"])
        definition["request"]["url"] = url
        return definition

    def test_non_http_provider_fails_before_dispatch(self):
        for target in ("file:///unused-synthetic.json", "data:,fixture", "ftp://example.invalid/resource", "https:///missing-host"):
            with self.subTest(target=target), patch.object(lib, "_open_http", return_value=io.BytesIO(b'{"message":{"total-results":0,"items":[]}}')) as opener:
                with self.assertRaises((ValueError, lib.BackendError)):
                    lib.compile_backends({"fixture": self.provider(target)})["fixture"][0]("word", 1)
                opener.assert_not_called()

    def test_configured_credentials_need_an_exact_grant(self):
        definition = self.provider("https://fixture.invalid/papers")
        definition["auth"] = {"env": "SCOPUS_INSTTOKEN", "param": "partner"}
        with patch.dict(os.environ, SCOPUS_INSTTOKEN="fixture-value"), patch.object(lib, "_json", return_value={"message": {"total-results": 0, "items": []}}) as get:
            with self.assertRaisesRegex(lib.BackendError, "credential-host"):
                lib.compile_backends({"fixture": definition})["fixture"][0]("word", 1)
            get.assert_not_called()

    def test_contact_only_configured_api_follows_clean_cross_origin_redirect(self):
        seen = []
        def transport(handler, request):
            seen.append((request.full_url, dict(request.header_items())))
            response_headers = Message()
            if len(seen) == 1:
                status, body = 302, b""
                response_headers["Location"] = "https://mirror.invalid/papers"
            else:
                status, body = 200, b'{"message":{"total-results":0,"items":[]}}'
            reply = addinfourl(io.BytesIO(body), response_headers, request.full_url, status)
            reply.msg = "fixture"
            return reply
        contact = "fixture@example.invalid"
        definition = self.provider("https://api.crossref.org/works")
        with patch.dict(os.environ, CROSSREF_CONTACT_EMAIL=contact), patch.object(lib.urllib.request.HTTPSHandler, "https_open", transport):
            total, rows = lib.compile_backends({"fixture": definition})["fixture"][0]("word", 1)
        self.assertEqual((total, rows), (0, []))
        first, redirected = seen
        self.assertEqual(parse_qs(urlsplit(first[0]).query)["mailto"], [contact])
        self.assertIn(contact, first[1]["User-agent"])
        self.assertEqual(redirected[0], "https://mirror.invalid/papers")
        self.assertNotIn(contact, json.dumps(redirected))

    def test_contact_only_redirect_with_source_address_in_target_stays_private(self):
        # A provider-proposed Location can explicitly repeat the initial contact.
        # Exercise the request handler in memory; no destination is opened.
        def response(request, **kwargs):
            candidate = "https://mirror.invalid/papers?source=fixture%40example.invalid"
            lib._ProviderRedirectHandler().redirect_request(request, io.BytesIO(), 302, "Found", {}, candidate)
            return io.BytesIO(b"{}")
        with patch.object(lib, "_open_http", side_effect=response):
            with self.assertRaisesRegex(lib.BackendError, "contact"):
                lib._get("https://api.crossref.org/works?mailto=fixture%40example.invalid", tries=1)

    def test_env_bound_extra_header_is_not_redirectable(self):
        definition = self.provider("https://api.elsevier.com/fixture")
        definition["auth"] = {"env": "SCOPUS_API_KEY", "param": "partner",
                              "extra": [{"env": "SCOPUS_INSTTOKEN", "header": "Accept"}]}
        captured = []
        def stop_before_network(request, **kwargs):
            captured.append(request)
            return io.BytesIO(b'{"message":{"total-results":0,"items":[]}}')
        with patch.dict(os.environ, SCOPUS_API_KEY="example-key", SCOPUS_INSTTOKEN="example-extra"), \
                patch.object(lib, "_open_http", side_effect=stop_before_network):
            lib.compile_backends({"fixture": definition})["fixture"][0]("word", 1)
        request, = captured
        self.assertEqual(request.get_header("Accept"), "example-extra")
        self.assertNotIn("Accept", request.headers)
        with self.assertRaises(lib.BackendError):
            lib._ProviderRedirectHandler().redirect_request(request, io.BytesIO(), 302, "Found", {}, "https://example.invalid/other")

    def test_exact_cli_grants_allow_the_owned_origin_only_for_this_invocation(self):
        admitted, destination_calls = [], []
        class Destination(BaseHTTPRequestHandler):
            def do_GET(self):
                destination_calls.append(True)
                self.send_response(200)
                self.end_headers()
            def log_message(self, *args):
                pass
        class Source(BaseHTTPRequestHandler):
            def do_GET(self):
                query = parse_qs(urlsplit(self.path).query)
                admitted.append((query.get("account") == ["fixture-account"],
                                 self.headers.get("Accept") == "fixture-access"))
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", destination + "/papers")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"message":{"total-results":0,"items":[]}}')
            def log_message(self, *args):
                pass
        with ExitStack() as stack:
            def serve(handler):
                server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                stack.callback(worker.join)
                stack.callback(server.shutdown)
                return "http://127.0.0.1:%d" % server.server_port
            source, destination = serve(Source), serve(Destination)
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            queries, overlay = tmp / "queries.json", tmp / "overlay.json"
            queries.write_text(json.dumps({"A": {"groups": [["fixture"]]}}))
            definition = self.provider(source + "/papers")
            definition["credential_host"] = ["FIXTURE_ACCESS=" + source]  # Never an invocation grant.
            definition["auth"] = {"env": "FIXTURE_ACCOUNT", "param": "account",
                                  "extra": [{"env": "FIXTURE_ACCESS", "header": "Accept"}]}
            overlay.write_text(json.dumps({"fixture": definition}))
            stack.enter_context(patch.dict(os.environ, FIXTURE_ACCESS="fixture-access", FIXTURE_ACCOUNT="fixture-account",
                                          no_proxy="127.0.0.1", NO_PROXY="127.0.0.1"))
            stack.enter_context(patch.multiple(lib, BACKENDS=lib.BACKENDS, BACKENDS_CFG=lib.BACKENDS_CFG,
                                              NOKEY=lib.NOKEY, DEFAULT_EXCLUDE=lib.DEFAULT_EXCLUDE))
            args = ["librarian.py", "--queries", str(queries), "--backends-file", str(overlay),
                    "--outdir", str(tmp / "lit"), "--backends", "fixture", "--counts-only", "--no-report"]
            def run(*grants):
                argv = args + [arg for grant in grants for arg in ("--credential-host", grant)]
                with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    try:
                        return lib.main()
                    finally:
                        project.close_logging(lib.logging.getLogger("librarian"))
            account = "FIXTURE_ACCOUNT=" + source
            access = "FIXTURE_ACCESS=" + source
            self.assertNotEqual(run(account, "FIXTURE_ACCESS=" + destination), 0)
            self.assertEqual(admitted, [])
            self.assertEqual(run(account, access), 0)
            definition["request"]["url"] = source + "/redirect"
            overlay.write_text(json.dumps({"fixture": definition}))
            self.assertNotEqual(run(account, access), 0)
            self.assertNotEqual(run(), 0)
            self.assertEqual(admitted, [(True, True), (True, True)])
            self.assertEqual(destination_calls, [])

    def test_dns_deadline_cannot_dispatch_after_returning(self):
        release, finished = threading.Event(), threading.Event()
        def resolve(*args, **kwargs):
            release.wait(2)
            finished.set()
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
        with tempfile.TemporaryDirectory() as tmp, patch.object(pdfs.time, "sleep"), \
                patch.object(socket, "getaddrinfo", side_effect=resolve), patch.object(socket, "socket") as connect:
            try:
                with self.assertRaisesRegex(pdfs.DownloadError, "deadline"):
                    pdfs._fetch("http://resolver.invalid/p", Path(tmp) / "paper", timeout=.1,
                                max_bytes=1000, allow_local_network=True)
            finally:
                release.set()
                self.assertTrue(finished.wait(2))
            connect.assert_not_called()
            self.assertFalse((Path(tmp) / "paper").exists())

    def test_resolved_private_address_is_rejected_before_socket_creation(self):
        rows = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
        with tempfile.TemporaryDirectory() as tmp, patch.object(pdfs.time, "sleep"), \
                patch.object(socket, "getaddrinfo", return_value=rows), patch.object(socket, "socket") as connect:
            with self.assertRaisesRegex(pdfs.DownloadError, "non-public"):
                pdfs._fetch("http://fixture.invalid/p", Path(tmp) / "paper", timeout=1, max_bytes=1000)
            connect.assert_not_called()

    def test_credentialed_configuration_uses_the_granted_http_authority(self):
        definition = self.provider("https://api.elsevier.com/fixture")
        definition["auth"] = {"env": "SCOPUS_API_KEY", "header": "X-Account",
                              "static": {"Host": "other.invalid"}}
        with patch.dict(os.environ, SCOPUS_API_KEY="fixture-account"), patch.object(lib, "_open_http", return_value=io.BytesIO(b'{"message":{"total-results":0,"items":[]}}')) as opener:
            with self.assertRaisesRegex(lib.BackendError, "Host"):
                lib.compile_backends({"fixture": definition})["fixture"][0]("word", 1)
            opener.assert_not_called()

    def test_pdf_redirect_checks_the_destination_before_dispatch(self):
        redirects = pdfs._Redirects([])
        req = Request("https://publisher.invalid/paper")
        req.timeout = .5
        response = io.BytesIO()
        with patch.object(redirects, "parent", create=True) as parent:
            with self.assertRaisesRegex(ValueError, "non-public"):
                redirects.http_error_302(req, response, 302, "Found", {"Location": "http://127.0.0.1/paper"})
            parent.open.assert_not_called()
            self.assertTrue(response.closed)

    def test_private_addresses_are_refused_without_connecting(self):
        for host in ("127.0.0.1", "localhost", "[::1]", "169.254.169.254"):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, "local|public"):
                pdfs._check_url("http://" + host + "/paper")

    def test_slow_body_has_a_whole_transfer_deadline(self):
        release = threading.Event()
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = fixtures.pdf()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                for byte in body:
                    if release.wait(.02):
                        break
                    try:
                        self.wfile.write(bytes([byte]))
                    except OSError:
                        break
            def log_message(self, *args):
                pass
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = "http://127.0.0.1:%d/paper" % server.server_port
                with tempfile.TemporaryDirectory() as tmp, patch.object(pdfs.time, "sleep"):
                    start = time.monotonic()
                    with self.assertRaisesRegex(pdfs.DownloadError, "deadline") as failed:
                        pdfs._fetch(url, Path(tmp) / "paper", timeout=.25, max_bytes=4096, allow_local_network=True)
                    self.assertEqual(failed.exception.observation["http_status"], 200)
                    self.assertLess(time.monotonic() - start, 1.5)
                    self.assertFalse((Path(tmp) / "paper").exists())
            finally:
                release.set()
                server.shutdown()
                thread.join()
