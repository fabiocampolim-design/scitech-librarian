# SPDX-License-Identifier: Apache-2.0
"""Saved OA PDF downloads: offline evidence, bounded transport and recovery."""
import concurrent.futures
import hashlib
from http.client import IncompleteRead
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pdf_downloads
import project
import report


def pdf(tag="one", stream=False):
    data = b"%PDF-1.7\n%" + tag.encode() + b"\n"
    offset = len(data)
    if stream:
        data += b"1 0 obj\n<< /Type /XRef /Size 1 /W [1 1 1] /Length 3 >>\nstream\n\0\0\0\nendstream\nendobj\n"
    else:
        data += b"xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 1 >>\n"
    return data + b"startxref\n" + str(offset).encode() + b"\n%%EOF\n"


class Response(io.BytesIO):
    def __init__(self, body=None, *, url="https://papers.example/file.pdf", headers=None, status=200):
        body = pdf() if body is None else body
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Length": str(len(body)), "Content-Type": "application/pdf", **(headers or {})}
        self.url = url

    def geturl(self):
        return self.url


def record(doi="10.5555/one", **extra):
    return dict(title="Same title", doi=doi, year="2025", authors=["Researcher"],
                is_oa=True, oa_pdf="https://papers.example/" + doi.rsplit("/", 1)[-1] + ".pdf", **extra)


class PdfDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "lit"
        self.inputs = 0
        real_connect = socket.create_connection
        def local_only(address, *args, **kw):
            if address[0] not in ("127.0.0.1", "localhost", "::1"):
                raise AssertionError("external network forbidden")
            return real_connect(address, *args, **kw)
        guard = patch("socket.create_connection", side_effect=local_only)
        guard.start()
        self.addCleanup(guard.stop)
        pause = patch("pdf_downloads.time.sleep")
        pause.start()
        self.addCleanup(pause.stop)

    def add(self, *rows, **kw):
        self.inputs += 1
        file = self.root / f"input{self.inputs}.json"
        file.write_text(json.dumps(rows))
        return project.ingest(self.out, [file], **kw)

    def run_download(self, side_effect=None, **kw):
        with patch.object(pdf_downloads, "_open", side_effect=side_effect or (lambda *a, **k: Response())) as get:
            state = pdf_downloads.download(self.out, who="Reviewer", reason="Read saved OA papers", **kw)
        return state, get

    def file(self, entry):
        return self.out / entry["file"]["path"]

    def test_stable_identity_and_content_versions_prevent_title_collisions(self):
        self.add(record(), record("10.5555/two"))
        state, get = self.run_download()
        self.assertEqual(state["summary"]["downloaded"], 2)
        self.assertEqual(get.call_count, 2)
        first, second = state["records"]
        self.assertNotEqual(self.file(first), self.file(second))
        self.assertEqual(self.file(first).read_bytes(), pdf())
        self.assertEqual(first["file"]["sha256"], hashlib.sha256(pdf()).hexdigest())
        before = {r["key"]: self.file(r) for r in state["records"]}
        state, get = self.run_download()
        self.assertEqual(state["summary"]["cached"], 2)
        get.assert_not_called()
        self.assertEqual({r["key"]: self.file(r) for r in state["records"]}, before)

    def test_selection_deduplicates_and_skips_closed_missing_and_conflicting_oa(self):
        good = record()
        closed = dict(record("10.5555/closed"), is_oa=False)
        missing = dict(record("10.5555/missing"), oa_pdf="", oa_url="https://papers.example/landing")
        conflict = record("10.5555/conflict")
        src = self.add(good, closed, missing, conflict)
        self.add(good, dict(conflict, is_oa=False))
        pilot = self.add(record("10.5555/pilot"), exploratory=True)
        state, get = self.run_download()
        self.assertEqual((state["summary"]["downloaded"], len(state["skipped"])), (1, 3))
        self.assertEqual(get.call_count, 1)
        self.assertEqual(state["records"][0]["key"], "10.5555/one")
        self.assertIn("manual/" + src["import_id"], state["records"][0]["members"])
        state, get = self.run_download(member_ids=[pilot["import_id"]])
        self.assertEqual([r["key"] for r in state["records"]], ["10.5555/pilot"])

    def test_member_keys_caps_and_invalid_scope_before_contact(self):
        src = self.add(record(), record("10.5555/two"))
        state, _ = self.run_download(limit=1)
        self.assertEqual((state["summary"]["selected"], state["summary"]["not_selected"]), (1, 1))
        state, _ = self.run_download(member_ids=[src["import_id"]], keys=["10.5555/two"])
        self.assertEqual([r["key"] for r in state["records"]], ["10.5555/two"])
        for kw in ({"member_ids": ["missing"]}, {"keys": ["10.5555/absent"]}, {"limit": 0},
                   {"max_bytes": -1}, {"timeout": float("inf")}):
            with self.subTest(kw=kw), patch.object(pdf_downloads, "_open") as get:
                with self.assertRaises(ValueError):
                    pdf_downloads.download(self.out, **kw)
                get.assert_not_called()

    def test_saved_alternative_link_succeeds_and_keeps_first_failure(self):
        first = self.add(record())
        self.add(dict(record(), oa_pdf="https://papers.example/alternative.pdf"))
        def get(url, **kw):
            if url.endswith("one.pdf"):
                raise OSError("temporary failure")
            return Response(url=url)
        state, _ = self.run_download(get)
        entry, = state["records"]
        self.assertEqual(entry["status"], "downloaded")
        self.assertEqual([a["status"] for a in entry["attempts"]], ["failed", "downloaded"])
        self.assertIn("manual/" + first["import_id"], entry["members"])

    def test_html_mime_truncation_and_invalid_xref_do_not_publish_pdf(self):
        self.add(record())
        bad = [(b"<html>login</html>", {}), (pdf()[:-9], {}),
               (pdf().replace(b"startxref\n", b"badxref\n"), {}),
               (b"%PDF-1.7\nstartxref\n0\n%%EOF\n", {}),
               (pdf(), {"Content-Length": str(len(pdf()) + 10)})]
        for body, headers in bad:
            with self.subTest(body=body[:20], headers=headers):
                state, _ = self.run_download(lambda *a, **kw: Response(body, headers=headers))
                self.assertEqual((state["status"], state["summary"]["failed"]), ("partial", 1))
                self.assertFalse(list((self.out / "pdfs/files").glob("*.pdf")))
        state, _ = self.run_download(lambda *a, **kw: Response(pdf(), headers={"Content-Type": "application/octet-stream"}))
        self.assertEqual(state["summary"]["downloaded"], 1)

    def test_classic_stream_and_incremental_pdf_structure(self):
        for i, body in enumerate((pdf(), pdf(stream=True), pdf() + pdf("update")[len(b"%PDF-1.7\n%update\n"):])):
            # Build an incremental update with a correct offset from the original file.
            if i == 2:
                original = pdf()
                body = original + b"xref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 1 >>\nstartxref\n" + str(len(original)).encode() + b"\n%%EOF\n"
            path = self.root / str(i)
            path.write_bytes(body)
            self.assertIsNone(pdf_downloads.validate_pdf(path))

    def test_size_limit_applies_with_and_without_declared_length(self):
        self.add(record())
        for length in (str(len(pdf())), ""):
            state, _ = self.run_download(lambda *a, **kw: Response(headers={"Content-Length": length}), max_bytes=20)
            self.assertEqual(state["summary"]["failed"], 1)
            self.assertIn("limit", state["records"][0]["attempts"][0]["error"])
            self.assertFalse(list((self.out / "pdfs/files").glob("*.pdf")))

    def test_attribution_is_masked_in_every_pdf_event_and_cli_log(self):
        member = self.add(record())
        original = self.out / "manual" / member["import_id"] / "records.json"
        before = original.read_bytes()
        url = "https://paper.example/test?resource=private-marker#secret-fragment"
        actor = "Reader"
        reason = "Consult copy " + url
        with patch.object(pdf_downloads, "_open", return_value=Response()):
            state = pdf_downloads.download(self.out, who=actor, reason=reason)
        for args, environment in ((["--who", actor + " at " + url, "--reason=" + reason], {}),
                                  ([], {"LIBRARIAN_ACTOR": actor, "LIBRARIAN_REASON": reason})):
            result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "download-pdfs",
                                     "--outdir", str(self.out), *args], env=dict(os.environ, **environment),
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        history = project.history_entries(self.out, project.load_project(self.out), {})
        events = [e for e in history if e["action"] in {"pdf_download_checkpoint", "pdf_download", "pdf_transfer"}]
        self.assertEqual({e["action"] for e in events}, {"pdf_download_checkpoint", "pdf_download", "pdf_transfer"})
        self.assertIn(actor, {e["who"] for e in events})
        self.assertTrue(any(e["who"].startswith(actor + " at https://") for e in events))
        for event in events:
            self.assertTrue(event["who"].startswith(actor))
            self.assertTrue(event["reason"].startswith("Consult copy https://paper.example/test?"))
        evidence = [json.dumps(events), json.dumps(state)]
        logs = [p.read_text(encoding="utf-8") for p in (self.out / "logs").glob("project_*.log")]
        self.assertTrue(any("Consult copy https://" in log for log in logs))
        evidence.extend(logs)
        for content in evidence:
            for private in ("private-marker", "secret-fragment"):
                self.assertNotIn(private, content)
        self.assertEqual(original.read_bytes(), before)

    def test_pdf_attribution_accepts_dash_text_and_apostrophe_url_paths(self):
        self.add(dict(record(), is_oa=False, oa_pdf=""))
        for option, text in (("--rea", "- use source https://paper.invalid/read?scope=dash-private#dash-fragment"),
                             ("--who", "Reader at https://paper.invalid/O'Brien?view=apostrophe-private#apostrophe-fragment")):
            with self.subTest(option=option):
                result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "download-pdfs",
                                         "--outdir", str(self.out), option, text], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                history = project.history_entries(self.out, project.load_project(self.out), {})
                published = [json.dumps([ev for ev in history if ev["action"].startswith("pdf_")]),
                             result.stdout, result.stderr]
                published.extend(p.read_text(encoding="utf-8") for pattern in ("logs/project*.log", "pdfs/downloads/*/state.json")
                                 for p in self.out.glob(pattern))
                self.assertTrue(any("paper.invalid" in text for text in published))
                for content in published:
                    prefix = "dash" if option == "--rea" else "apostrophe"
                    self.assertNotIn(prefix + "-private", content)
                    self.assertNotIn(prefix + "-fragment", content)

        self.add(record("10.5555/transfer"))
        reason = "Read at https://paper.invalid/O'Brien?view=transfer-private#transfer-fragment"
        with patch.object(pdf_downloads, "_open", return_value=Response()):
            state = pdf_downloads.download(self.out, who="Reader", reason=reason)
        transfers = [e for e in project.history_entries(self.out, project.load_project(self.out), {})
                     if e["action"] == "pdf_transfer"]
        self.assertTrue(transfers)
        for evidence in (state, transfers):
            published = json.dumps(evidence)
            self.assertIn("paper.invalid/O'Brien", published)
            self.assertNotIn("transfer-private", published)
            self.assertNotIn("transfer-fragment", published)

    def test_pdf_attribution_keeps_internal_apostrophe_runs_in_one_url(self):
        closed = self.add(dict(record(), is_oa=False, oa_pdf=""))
        source_file = self.out / "manual" / closed["import_id"] / "records.json"
        source_bytes = source_file.read_bytes()
        path = "https://paper.invalid/d''Angelo/reader'''s-copy"
        url = path + "?edition=private-edition#private-section"
        who = "O'Brien at " + url
        reason = "Use '" + url + "' for review"
        expected = ("O'Brien at " + path + "?[redacted]", "Use '" + path + "?[redacted]' for review")

        result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "download-pdfs",
                                 "--outdir", str(self.out), "--who", who, "--reason", reason],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest, = self.out.glob("pdfs/downloads/*/state.json")
        cli = json.loads(manifest.read_bytes())
        self.assertEqual(cli["summary"]["selected"], 0)
        with self.subTest(surface="zero-transfer CLI"):
            self.assertEqual((cli["who"], cli["reason"]), expected)
            logs = [p.read_text(encoding="utf-8") for p in self.out.glob("logs/project*.log")]
            self.assertTrue(any(expected[1] in log for log in logs))
            for content in [*logs, result.stdout, result.stderr]:
                self.assertNotIn("private-edition", content)
                self.assertNotIn("private-section", content)

        self.add(record("10.5555/transfer"))
        with patch.object(pdf_downloads, "_open", return_value=Response()):
            state = pdf_downloads.download(self.out, who=who, reason=reason)
        self.assertEqual(state["summary"]["downloaded"], 1)
        history = project.history_entries(self.out, project.load_project(self.out), {})
        events = [e for e in history if e["action"].startswith("pdf_")]
        self.assertEqual({e["action"] for e in events}, {"pdf_transfer", "pdf_download", "pdf_download_checkpoint"})
        for item in [state, *events]:
            self.assertEqual((item["who"], item["reason"]), expected)
        self.assertEqual(source_file.read_bytes(), source_bytes)

    def test_merged_retry_preserves_first_parents_prior_title_privacy(self):
        capability = "fixture-previous-link-value"
        first = dict(record("10.5555/a"), title="Study " + capability)
        protected = self.add(dict(first, oa_pdf="https://example.invalid/doc?access=" + capability))
        self.add(first, record("10.5555/b"))
        failed, _ = self.run_download(lambda *a, **k: (_ for _ in ()).throw(OSError("unavailable")))
        parent = self.out / "pdfs/downloads" / failed["id"] / "state.json"
        before = parent.read_bytes()
        for args in (["exclude", "manual/" + protected["import_id"]], ["confirm-duplicate", "10.5555/a", "10.5555/b"]):
            result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), *args, "--outdir", str(self.out),
                                     "--who", "Reader", "--reason", "Checked publication identity"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        with patch.object(pdf_downloads, "_open", return_value=Response()) as opened:
            state = pdf_downloads.retry(self.out, failed["id"])
        self.assertEqual(opened.call_count, 1)
        self.assertNotIn(capability, json.dumps(state))
        self.assertEqual(state["records"][0]["title"], "[see archived record]")
        self.assertEqual(parent.read_bytes(), before)

    def test_retry_maps_pending_parent_keys_to_one_confirmed_record(self):
        self.add(record(), record("10.5555/alias"))
        failed, _ = self.run_download(lambda *a, **k: (_ for _ in ()).throw(OSError("unavailable")))
        result = subprocess.run([sys.executable, str(ROOT / "project.py"), "confirm-duplicate", "10.5555/one",
                                 "10.5555/alias", "--outdir", str(self.out), "--who", "Reader",
                                 "--reason", "Checked both publications"], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        with patch.object(pdf_downloads, "_open", return_value=Response()) as opened:
            retry = pdf_downloads.retry(self.out, failed["id"])
        self.assertEqual(opened.call_count, 1)
        saved = json.loads((self.out / "pdfs/downloads" / retry["id"] / "state.json").read_bytes())
        self.assertEqual(saved["summary"].get("pending_parent_records"), 2)
        self.assertEqual(saved["summary"]["retry_targets"], 1)
        self.assertIn("2 pending parent records, 1 distinct retry target", project.status(self.out))
        entry, = saved["records"]
        self.assertEqual(entry["parent_records"], [{"number": i, "reference": project.pdf_reference(r["key"])}
                                                   for i, r in enumerate(failed["records"], 1)])

    def test_failed_download_retries_only_failed_records_with_attribution(self):
        self.add(record(), record("10.5555/two"))
        def get(url, **kw):
            if url.endswith("two.pdf"):
                raise OSError("interrupted read")
            return Response(url=url)
        state, _ = self.run_download(get)
        with patch.object(pdf_downloads, "_open", side_effect=lambda *a, **kw: Response()) as get:
            retried = pdf_downloads.retry(self.out, state["id"], who="Second reviewer", reason="Retry failed URL")
        self.assertEqual(get.call_count, 1)
        self.assertEqual(retried["retry_of"], state["id"])
        self.assertEqual([r["key"] for r in retried["records"]], ["10.5555/two"])
        events = project.history_entries(self.out, project.load_project(self.out), {})
        self.assertTrue(any(e["action"] == "pdf_download" and e["who"] == "Second reviewer" for e in events))
        self.assertIn(state["id"], project.status(self.out))

    def test_corrupt_cached_file_is_verified_and_preserved_during_repair(self):
        self.add(record())
        state, _ = self.run_download()
        path = self.file(state["records"][0])
        path.write_bytes(b"damaged cache")
        state, get = self.run_download()
        self.assertEqual((get.call_count, state["summary"]["downloaded"]), (1, 1))
        self.assertEqual(path.read_bytes(), pdf())
        self.assertIn(b"damaged cache", [p.read_bytes() for p in (self.out / "pdfs/corrupt").iterdir()])

    def test_new_link_and_content_version_preserve_previous_file(self):
        src = self.add(record())
        state, _ = self.run_download()
        old = self.file(state["records"][0])
        new_src = self.add(dict(record(), oa_pdf="https://papers.example/new-version.pdf"))
        state, get = self.run_download(lambda *a, **kw: Response(pdf("new")), member_ids=[new_src["import_id"]])
        self.assertEqual(get.call_count, 1)
        self.assertNotEqual(self.file(state["records"][0]), old)
        self.assertEqual(old.read_bytes(), pdf())
        self.assertNotEqual(src["import_id"], new_src["import_id"])

    def test_prepared_publication_recovers_before_and_after_file_rename(self):
        for after_move in (False, True):
            with self.subTest(after_move=after_move):
                self.out = self.root / str(after_move)
                self.add(record())
                actual = pdf_downloads._publish
                def stop(*a, **kw):
                    if after_move:
                        actual(*a, **kw)
                    raise KeyboardInterrupt()
                with patch.object(pdf_downloads, "_publish", side_effect=stop), self.assertRaises(KeyboardInterrupt):
                    self.run_download()
                folder, = (self.out / "pdfs/downloads").glob("pdf-*")
                with patch.object(pdf_downloads, "_open", side_effect=AssertionError("prepared file was fetched again")):
                    state = pdf_downloads.retry(self.out, folder.name)
                self.assertEqual(state["summary"]["cached"], 1)
                self.assertEqual(self.file(state["records"][0]).read_bytes(), pdf())

    def test_concurrent_workers_share_verified_cache(self):
        self.add(record())
        with patch.object(pdf_downloads, "_open", side_effect=lambda *a, **kw: Response()) as get:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                states = list(pool.map(lambda _: pdf_downloads.download(self.out), range(2)))
        self.assertEqual(get.call_count, 1)
        self.assertEqual(sorted(s["summary"]["cached"] for s in states), [0, 1])

    def test_copied_project_reuses_relative_file_evidence(self):
        self.add(record())
        state, _ = self.run_download()
        moved = shutil.copytree(self.out, self.root / "moved")
        shutil.rmtree(self.out)
        self.out = moved
        state, get = self.run_download()
        get.assert_not_called()
        self.assertEqual(state["summary"]["cached"], 1)
        self.assertTrue(self.file(state["records"][0]).is_file())

    def test_downloads_do_not_change_records_or_prisma_screening(self):
        self.add(record(), method="database", reported_hits=12)
        before = report.load_project(self.out)
        flow = report.prisma_numbers(before, report.stats(before))
        hashes = {str(p): p.read_bytes() for p in (self.out / "manual").rglob("*.json")}
        self.run_download()
        after = report.load_project(self.out)
        self.assertEqual(report.prisma_numbers(after, report.stats(after)), flow)
        self.assertIsNone(flow["screened"])
        self.assertEqual({str(p): p.read_bytes() for p in (self.out / "manual").rglob("*.json")}, hashes)

    def test_masked_non_http_and_credential_urls_fail_without_contact(self):
        for i, url in enumerate(("file:///etc/passwd", "https://user:password@example.com/a.pdf",
                                 "https://papers.example/a?token=[redacted]")):
            self.out = self.root / str(i)
            self.add(dict(record(), oa_pdf=url))
            with patch.object(pdf_downloads, "_open") as get:
                state = pdf_downloads.download(self.out)
            get.assert_not_called()
            self.assertEqual(state["summary"]["failed"], 1)
            self.assertNotIn("password", json.dumps(state))

    def test_http_redirects_validation_headers_and_private_url_redaction(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, dict(self.headers)))
                if self.path.startswith("/start"):
                    self.send_response(302)
                    self.send_header("Location", "/document?token=private-value")
                    self.end_headers()
                else:
                    body = pdf()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            def log_message(self, *a):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/start?token=private-value"
        self.add(dict(record(), oa_pdf=url))
        state = pdf_downloads.download(self.out, allow_local_network=True)
        self.assertEqual(state["summary"]["downloaded"], 1)
        self.assertEqual(len(requests), 2)
        self.assertTrue(requests[0][1]["User-Agent"].startswith("scitech-librarian/"))
        self.assertNotIn("Authorization", requests[0][1])
        for p in self.out.rglob("*.json"):
            if "/pdfs/" in str(p) or "/audit/" in str(p):
                self.assertNotIn("private-value", p.read_text(), str(p))
        self.assertTrue(state["records"][0]["attempts"][0]["redirects"])

    def test_invalid_retry_id_and_cli_help_work_under_isolated_python(self):
        for ident in ("../other", "pdf-absent"):
            with self.assertRaises(ValueError):
                pdf_downloads.retry(self.out, ident)
        result = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "download-pdfs", "--help"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--retry", result.stdout)

    def test_incomplete_http_stream_is_a_saved_failure(self):
        self.add(record())
        class BrokenResponse(Response):
            def read(self, *a):
                raise IncompleteRead(b"partial", 100)
        state, _ = self.run_download(lambda *a, **kw: BrokenResponse())
        self.assertEqual(state["summary"]["failed"], 1)
        self.assertFalse(list((self.out / "pdfs/files").glob("*.pdf")))

    def test_manifest_tampering_is_detected_before_reusing_cache(self):
        self.add(record())
        state, _ = self.run_download()
        file = self.out / "pdfs/downloads" / state["id"] / "state.json"
        data = json.loads(file.read_text())
        data["records"][0]["urls"][0]["sha256"] = "f" * 64
        data["records"][0]["file"]["url_sha256"] = "f" * 64
        file.write_text(json.dumps(data))
        with patch.object(pdf_downloads, "_open", return_value=Response()) as get:
            new = pdf_downloads.download(self.out)
        self.assertEqual(get.call_count, 1)
        self.assertEqual((new["summary"]["cached"], new["summary"]["downloaded"]), (0, 1))
        self.assertRegex(str(new["diagnostics"]), "manifest.*checksum")
        with self.assertRaisesRegex(ValueError, "manifest.*checksum"):
            pdf_downloads.retry(self.out, state["id"])

    def test_unsafe_archive_path_and_symlink_cannot_touch_external_files(self):
        self.add(record())
        outside = self.root / "outside.pdf"
        outside.write_bytes(b"keep this")
        link = self.out / "pdfs"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with patch.object(pdf_downloads, "_open") as get:
            with self.assertRaisesRegex(ValueError, "symlink"):
                pdf_downloads.download(self.out)
            get.assert_not_called()
        self.assertEqual(outside.read_bytes(), b"keep this")

    def test_retry_does_not_expand_to_new_or_excluded_sources(self):
        src = self.add(record())
        state, _ = self.run_download(lambda *a, **kw: (_ for _ in ()).throw(OSError("failed")))
        self.add(record("10.5555/new"))
        p = project.load_project(self.out)
        p["exclude"] = [src["import_id"]]
        project.write_json(self.out / "project.json", p)
        with patch.object(pdf_downloads, "_open") as get:
            retried = pdf_downloads.retry(self.out, state["id"])
            get.assert_not_called()
        self.assertEqual([r["key"] for r in retried["records"]], ["10.5555/one"])
        self.assertEqual(retried["summary"]["failed"], 1)

    def test_abrupt_process_exit_retains_completed_file_and_retries_pending_only(self):
        self.add(record(), record("10.5555/two"))
        code = '''import io, os, sys
sys.path.insert(0, sys.argv[1])
import pdf_downloads as p
p.time.sleep = lambda _: None
body = bytes.fromhex(sys.argv[3])
class Response(io.BytesIO):
    status = 200
    headers = {"Content-Length":str(len(body)), "Content-Type":"application/pdf"}
    def geturl(self): return "https://papers.example/one.pdf"
def get(url, **kw):
    if url.endswith("two.pdf"): os._exit(17)
    return Response(body)
p._open = get
p.download(sys.argv[2])
'''
        proc = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT), str(self.out), pdf().hex()],
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 17, proc.stderr)
        folder, = (self.out / "pdfs/downloads").glob("pdf-*")
        saved = json.loads((folder / "state.json").read_text())
        self.assertEqual([r["status"] for r in saved["records"]], ["downloaded", "pending"])
        with patch.object(pdf_downloads, "_open", side_effect=lambda *a, **kw: Response()) as get:
            retried = pdf_downloads.retry(self.out, folder.name)
        self.assertEqual(get.call_count, 1)
        self.assertEqual([r["key"] for r in retried["records"]], ["10.5555/two"])

    def test_cli_partial_status_and_selection_options_cannot_expand_retry(self):
        self.add(record())
        code = '''import sys
sys.path.insert(0, sys.argv[1])
import pdf_downloads as p, project
p.time.sleep = lambda _: None
def get(*a, **kw): raise OSError("offline failure")
p._open = get
sys.argv = ["project.py", "download-pdfs", "--outdir", sys.argv[2]]
raise SystemExit(project.main())
'''
        proc = subprocess.run([sys.executable, "-I", "-c", code, str(ROOT), str(self.out)],
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("1 failed", proc.stdout + proc.stderr)
        folder, = (self.out / "pdfs/downloads").glob("pdf-*")
        proc = subprocess.run([sys.executable, "-I", str(ROOT / "project.py"), "download-pdfs",
                               "--outdir", str(self.out), "--retry", folder.name, "--limit", "100"],
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    def test_unstarted_archive_after_checkpoint_failure_does_not_block_new_download(self):
        self.add(record())
        with patch.object(pdf_downloads, "_save", side_effect=OSError("checkpoint unavailable")):
            with self.assertRaises(OSError):
                self.run_download()
        state, _ = self.run_download()
        self.assertEqual(state["summary"]["downloaded"], 1)

    def test_real_http_errors_short_bodies_and_unsafe_redirects_are_saved(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/ftp":
                    self.send_response(302)
                    self.send_header("Location", "ftp://papers.example/file.pdf")
                    self.end_headers()
                    return
                body = b"<html>access denied</html>" if self.path in ("/forbidden", "/html") else pdf()
                self.send_response(403 if self.path == "/forbidden" else 200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(10000 if self.path == "/oversized" else len(body)))
                if self.path == "/encoded":
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                if self.path == "/short":
                    self.wfile.write(body[:-9])
                elif self.path != "/oversized":
                    self.wfile.write(body)
            def log_message(self, *a):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for route in ("forbidden", "html", "short", "oversized", "ftp", "encoded"):
            with self.subTest(route=route):
                self.out = self.root / route
                self.add(dict(record(), oa_pdf=f"http://127.0.0.1:{server.server_port}/{route}"))
                state = pdf_downloads.download(self.out, max_bytes=1000, allow_local_network=True)
                self.assertEqual((state["status"], state["summary"]["failed"]), ("partial", 1))
                self.assertFalse(list((self.out / "pdfs/files").glob("*.pdf")))
                attempt, = state["records"][0]["attempts"]
                self.assertTrue(attempt["error"])
                if route == "forbidden":
                    self.assertEqual(attempt["http_status"], 403)

    def test_unknown_oa_link_cannot_borrow_positive_status_from_duplicate(self):
        unknown = record()
        del unknown["is_oa"]
        self.add(unknown, dict(record(), oa_pdf=""))
        state, get = self.run_download()
        get.assert_not_called()
        self.assertEqual((state["summary"]["selected"], state["summary"]["skipped"]), (0, 1))

    def test_redirect_handler_does_not_drain_bodies_or_forward_private_headers(self):
        observations = []
        handler = pdf_downloads._Redirects(observations)
        req = Request("https://papers.example/a", headers={"Proxy-Authorization": "Basic secret",
                      "Authorization": "Bearer secret", "x-api-key": "private"})
        req.timeout = 3
        opened = []
        class Parent:
            def open(self, request, **kw):
                opened.append(request)
                return "redirected"
        handler.parent = Parent()
        response = Response()
        with patch.object(response, "read", side_effect=AssertionError("unbounded redirect body read")):
            result = handler.http_error_302(req, response, 302, "Found", {"Location": "https://elsewhere.example/a"})
        self.assertEqual(result, "redirected")
        self.assertTrue(response.closed)
        self.assertEqual(set(k.casefold() for k in opened[0].headers), {"user-agent", "accept", "accept-encoding"})

    def test_private_staging_permissions_and_partial_http_responses(self):
        self.add(record())
        actual = pdf_downloads._publish
        modes = []
        def publish(outdir, folder, entry):
            modes.append((Path(outdir) / entry["file"]["temporary"]).stat().st_mode & 0o777)
            actual(outdir, folder, entry)
        with patch.object(pdf_downloads, "_publish", side_effect=publish):
            self.run_download()
        if sys.platform != "win32":
            self.assertEqual(modes, [0o600])
        for name, headers, status in (("partial", {"Content-Range": "bytes 0-100/9999"}, 206),
                                      ("range200", {"Content-Range": "bytes 0-100/9999"}, 200)):
            self.out = self.root / name
            self.add(record())
            state, _ = self.run_download(lambda *a, **kw: Response(headers=headers, status=status))
            self.assertEqual(state["summary"]["failed"], 1)

    def test_ambiguous_http_framing_is_rejected(self):
        self.add(record())
        headers = Message()
        headers["Content-Type"] = "application/pdf"
        headers["Content-Length"] = str(len(pdf()))
        headers["Content-Length"] = str(len(pdf()) + 9)
        def get(*a, **kw):
            reply = Response()
            reply.headers = headers
            return reply
        state, _ = self.run_download(get)
        self.assertEqual(state["summary"]["failed"], 1)

    def test_symlinked_member_and_input_evidence_are_rejected_before_reading(self):
        for what in ("member", "records", "original"):
            self.out = self.root / what
            src = self.add(record())
            folder = self.out / "manual" / src["import_id"]
            target = folder if what == "member" else folder / ("records.json" if what == "records" else src["inputs"][0]["path"])
            outside = self.root / (what + "-outside")
            target.rename(outside)
            try:
                target.symlink_to(outside, target_is_directory=what == "member")
            except OSError:
                self.skipTest("symlinks unavailable")
            with patch.object(pdf_downloads, "_open") as get:
                with self.assertRaisesRegex(ValueError, "symlink"):
                    pdf_downloads.download(self.out)
                get.assert_not_called()

    def test_all_url_capabilities_and_rejected_scheme_credentials_are_masked_in_audit_blobs(self):
        for name, url in (("capability", "https://papers.example/a.pdf?resourcekey=secret-resource-value#private-fragment"),
                          ("ftp", "ftp://private-user:secret-pass-value@papers.example/a.pdf")):
            self.out = self.root / name
            self.add(dict(record(), oa_pdf=url))
            state, _ = self.run_download(lambda *a, **kw: (_ for _ in ()).throw(OSError("secret-resource-value")))
            self.assertEqual(state["summary"]["failed"], 1)
            for directory in (self.out / "pdfs", self.out / "audit"):
                for file in directory.rglob("*"):
                    if file.is_file() and file.suffix != ".lock":
                        data = file.read_bytes()
                        for secret in (b"secret-resource-value", b"private-fragment", b"private-user", b"secret-pass-value"):
                            self.assertNotIn(secret, data, str(file))

    def test_verified_transfer_receipt_recovers_if_prepared_projection_is_interrupted(self):
        self.add(record())
        actual = pdf_downloads._save
        def save(outdir, folder, state, known_urls=(), budget=None):
            if any(r["status"] == "prepared" for r in state["records"]):
                raise KeyboardInterrupt()
            actual(outdir, folder, state, known_urls, budget)
        with patch.object(pdf_downloads, "_save", side_effect=save), self.assertRaises(KeyboardInterrupt):
            self.run_download()
        folder, = (self.out / "pdfs/downloads").glob("pdf-*")
        with patch.object(pdf_downloads, "_open", side_effect=AssertionError("verified transfer fetched twice")):
            state = pdf_downloads.retry(self.out, folder.name)
        self.assertEqual(state["summary"]["cached"], 1)
        self.assertEqual(list((folder / ".parts").glob("*.part")), [])

    def test_unrelated_prepared_transfer_is_not_published_outside_new_scope(self):
        source = self.add(record())
        other = self.add(record("10.5555/two"))
        with patch.object(pdf_downloads, "_publish", side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            self.run_download(member_ids=[source["import_id"]])
        state, _ = self.run_download(member_ids=[other["import_id"]])
        self.assertEqual(state["summary"]["downloaded"], 1)
        self.assertEqual(len(list((self.out / "pdfs/files").glob("*.pdf"))), 1)

    def test_retry_uses_surviving_original_positive_observation(self):
        first = self.add(record())
        self.add(record())
        state, _ = self.run_download(lambda *a, **kw: (_ for _ in ()).throw(OSError("failed")))
        p = project.load_project(self.out)
        p["exclude"] = [first["import_id"]]
        project.write_json(self.out / "project.json", p)
        with patch.object(pdf_downloads, "_open", side_effect=lambda *a, **kw: Response()) as get:
            retried = pdf_downloads.retry(self.out, state["id"])
        self.assertEqual((get.call_count, retried["summary"]["downloaded"]), (1, 1))

    def test_confirmed_duplicate_keys_share_selection_and_conflicting_oa_evidence(self):
        self.add(record(), record("10.5555/alias"))
        result = subprocess.run([sys.executable, str(ROOT / "project.py"), "confirm-duplicate", "10.5555/one",
                                 "10.5555/alias", "--outdir", str(self.out), "--who", "Reviewer",
                                 "--reason", "Confirmed the same paper"], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state, get = self.run_download(keys=["10.5555/one"])
        self.assertEqual((state["summary"]["selected"], get.call_count), (1, 1))
        self.add(dict(record("10.5555/alias"), is_oa=False))
        state, get = self.run_download()
        self.assertEqual(state["summary"]["selected"], 0)
        get.assert_not_called()

    def test_automatic_linked_retries_share_verified_identity_and_oa_conflicts(self):
        import test_project_retries as retries
        first = [dict(record(), doi="", authors=[], year="", provider_record_id="W1")]
        second = [dict(record(), provider_record_id="W1")]
        retries.ProjectRetryTests.attempt(self, retries.FIRST, {"Q": (1, first)}, partial=True)
        retries.ProjectRetryTests.attempt(self, retries.SECOND, {"Q": (1, second)}, parent=retries.FIRST)
        state, get = self.run_download()
        self.assertEqual((state["summary"]["selected"], get.call_count), (1, 1))
        self.assertEqual(state["records"][0]["key"], "10.5555/one")
        # Both original portable occurrence and DOI keys select the same paper.
        original, = [m for m in project.members(self.out) if m["id"] == retries.FIRST]
        alias = project.rec_key(project.member_records(original)[0])
        state, get = self.run_download(keys=[alias])
        self.assertEqual(state["summary"]["cached"], 1)
        get.assert_not_called()
        second[0]["is_oa"] = False
        retries.ProjectRetryTests.attempt(self, retries.SECOND, {"Q": (1, second)}, parent=retries.FIRST)
        state, get = self.run_download()
        self.assertEqual(state["summary"]["selected"], 0)
        get.assert_not_called()

    def test_redirect_hops_are_bounded_and_every_response_is_closed(self):
        handler = pdf_downloads._Redirects([])
        req = Request("https://papers.example/a")
        req.timeout = 1
        class Parent:
            def open(self, *a, **kw):
                return "next"
        handler.parent = Parent()
        for _ in range(pdf_downloads.MAX_REDIRECTS):
            response = Response()
            self.assertEqual(handler.http_error_302(req, response, 302, "Found", {"Location": "/again"}), "next")
            self.assertTrue(response.closed)
        response = Response()
        with self.assertRaisesRegex(ValueError, "redirect limit"):
            handler.http_error_302(req, response, 302, "Found", {"Location": "/again"})
        self.assertTrue(response.closed)

    def test_unproven_partial_stage_is_preserved_outside_cache_on_retry(self):
        self.add(record())
        class Interrupted(Response):
            def read(self, *a):
                if self.tell():
                    raise KeyboardInterrupt()
                return super().read(12)
        with self.assertRaises(KeyboardInterrupt):
            self.run_download(lambda *a, **kw: Interrupted())
        folder, = (self.out / "pdfs/downloads").glob("pdf-*")
        with patch.object(pdf_downloads, "_open", side_effect=lambda *a, **kw: Response()) as get:
            state = pdf_downloads.retry(self.out, folder.name)
        self.assertEqual((get.call_count, state["summary"]["downloaded"]), (1, 1))
        self.assertEqual(list((folder / ".parts").glob("*.part")), [])
        self.assertIn(pdf()[:12], [p.read_bytes() for p in (self.out / "pdfs/corrupt").iterdir()])


if __name__ == "__main__":
    unittest.main()
