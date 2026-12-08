# SPDX-License-Identifier: Apache-2.0
"""HTTP retry and shared Semantic Scholar admission behavior, without networking."""
import concurrent.futures
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from email.utils import formatdate
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.response import addinfourl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import citation_search
import librarian as lib

S2 = "https://api.semanticscholar.org/graph/v1/paper/search/bulk?query=fixture"
OTHER = "https://api.crossref.org/works"


class Clock:
    def __init__(self):
        self.tick = 100.0
        self.wall = 1700000000.0
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.tick += seconds
        self.wall += seconds


def error(code, headers=None, body=b"temporary failure"):
    return HTTPError(S2, code, "fixture failure", headers or {}, io.BytesIO(body))


class HTTPPolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clock = Clock()
        for name, value in (("XDG_CACHE_HOME", str(self.root)),
                            ("LOCALAPPDATA", str(self.root)), ("S2_API_KEY", "fixture-private-key")):
            env = patch.dict(os.environ, {name: value})
            env.start()
            self.addCleanup(env.stop)
        for attribute, callback in (("monotonic", lambda: self.clock.tick),
                                    ("time", lambda: self.clock.wall),
                                    ("sleep", self.clock.sleep)):
            timer = patch.object(lib.time, attribute, side_effect=callback)
            timer.start()
            self.addCleanup(timer.stop)
        shared = patch.object(lib.time, "clock_gettime", side_effect=lambda clock: self.clock.tick, create=True)
        shared.start()
        self.addCleanup(shared.stop)
        clock_id = patch.object(lib.time, "CLOCK_MONOTONIC", 1, create=True)
        clock_id.start()
        self.addCleanup(clock_id.stop)
        net = patch("socket.create_connection", side_effect=AssertionError("unexpected network"))
        net.start()
        self.addCleanup(net.stop)
        self.starts = []

    def get(self, sequence, *, url=OTHER, tries=3):
        sequence = iter(sequence)

        def transport(request, **kwargs):
            self.starts.append(self.clock.tick)
            item = next(sequence)
            if isinstance(item, Exception):
                raise item
            return io.BytesIO(item)

        with patch.object(lib, "_open_http", side_effect=transport):
            return lib._get(url, {"x-api-key": "fixture-private-key"}, tries=tries)

    def assert_starts(self, expected):
        self.assertEqual(len(self.starts), len(expected))
        for actual, wanted in zip(self.starts, expected):
            self.assertAlmostEqual(actual, wanted)

    def test_http_backoff_doubles_instead_of_growing_linearly(self):
        result = self.get([error(503), error(503), error(503), b"ok"], tries=4)
        self.assertEqual(result, b"ok")
        self.assertEqual(self.starts, [100.0, 105.0, 115.0, 135.0])
        self.assertEqual(self.clock.sleeps, [5, 10, 20])

    def test_network_backoff_is_exponential(self):
        result = self.get([URLError("offline"), URLError("offline"), URLError("offline"), b"ok"], tries=4)
        self.assertEqual(result, b"ok")
        self.assertEqual(self.starts, [100.0, 102.0, 106.0, 114.0])

    def test_http_backoff_is_capped(self):
        self.get([error(500) for _ in range(6)] + [b"ok"], tries=7)
        self.assertEqual(self.clock.sleeps, [5, 10, 20, 40, 60, 60])

    def test_retryable_statuses_include_gateway_timeout(self):
        for code in (429, 500, 502, 503, 504):
            with self.subTest(code=code):
                self.starts.clear()
                self.assertEqual(self.get([error(code), b"ok"]), b"ok")
                self.assertEqual(len(self.starts), 2)

    def test_authentication_and_query_errors_are_not_retried(self):
        for code in (400, 401, 403, 404, 422):
            with self.subTest(code=code):
                self.starts.clear()
                self.clock.sleeps.clear()
                with self.assertRaises(lib.BackendError) as caught:
                    self.get([error(code)])
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(len(self.starts), 1)
                self.assertEqual(self.clock.sleeps, [])

    def test_terminal_failure_does_not_sleep_or_make_another_attempt(self):
        for failure in (error(429), URLError("offline")):
            with self.subTest(failure=type(failure).__name__):
                self.starts.clear()
                self.clock.sleeps.clear()
                with self.assertRaises(lib.BackendError):
                    self.get([failure], tries=1)
                self.assertEqual(len(self.starts), 1)
                self.assertEqual(self.clock.sleeps, [])

    def test_retry_after_seconds_and_http_date_take_precedence(self):
        for use_date in (False, True):
            header = formatdate(self.clock.wall + 12, usegmt=True) if use_date else "12"
            with self.subTest(use_date=use_date):
                self.starts.clear()
                start = self.clock.tick
                self.get([error(429, {"Retry-After": header}), b"ok"])
                self.assertGreaterEqual(self.starts[1] - start, 12)

    def test_invalid_retry_after_uses_exponential_delay(self):
        for header in ("nonsense", "-10", "NaN", "Infinity"):
            with self.subTest(header=header):
                self.starts.clear()
                start = self.clock.tick
                self.get([error(503, {"Retry-After": header}), b"ok"])
                self.assertEqual(self.starts[1] - start, 5)

    def test_long_server_wait_is_deferred_without_early_retry(self):
        with self.assertRaises(lib.BackendError) as caught:
            self.get([error(429, {"Retry-After": "120"}), b"must not be sent"])
        self.assertEqual(caught.exception.code, 429)
        self.assertEqual(self.clock.sleeps, [])
        self.assertEqual(len(self.starts), 1)

    def test_every_s2_endpoint_shares_one_request_interval(self):
        endpoints = [S2, "https://api.semanticscholar.org/graph/v1/paper/DOI:10.5555/test",
                     "https://api.semanticscholar.org/graph/v1/paper/seed/references"]
        for url in endpoints:
            self.assertEqual(self.get([b"{}"], url=url), b"{}")
        self.assert_starts([100.0, 101.1, 102.2])

    def test_s2_rate_is_strictly_below_one_request_per_second(self):
        self.get([b"ok"], url=S2)
        self.get([b"ok"], url=S2)
        self.assertGreater(self.starts[1] - self.starts[0], 1.0)

    def test_older_one_second_state_receives_the_new_safety_margin(self):
        path = self.root / "scitech-librarian" / "http" / "semanticscholar.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"version": 2, "pending": False, "last_monotonic": 100.0,
                                    "next_monotonic": 101.0, "next_wall": 1700000001.0}))
        self.get([b"ok"], url=S2)
        self.assertAlmostEqual(self.starts[0], 101.1)

    def test_s2_interval_begins_after_response_completion(self):
        def slow_response(request, **kwargs):
            self.starts.append(self.clock.tick)
            self.clock.tick += 3
            self.clock.wall += 3
            return io.BytesIO(b"ok")

        with patch.object(lib, "_open_http", side_effect=slow_response):
            lib._get(S2)
        self.get([b"ok"], url=S2)
        self.assert_starts([100.0, 104.1])

    def test_terminal_s2_rate_failure_publishes_cooldown_for_the_next_call(self):
        with self.assertRaises(lib.BackendError):
            self.get([error(429, {"Retry-After": "12"})], url=S2, tries=1)
        self.get([b"ok"], url=S2)
        self.assertEqual(self.starts, [100.0, 112.0])

    def test_long_s2_cooldown_blocks_other_calls_without_network(self):
        with self.assertRaises(lib.BackendError):
            self.get([error(429, {"Retry-After": "120"})], url=S2)
        with self.assertRaises(lib.BackendError) as caught:
            self.get([b"must not be sent"], url=S2)
        self.assertEqual(caught.exception.kind, "rate")
        self.assertEqual(len(self.starts), 1)

    def test_forward_wall_clock_change_does_not_bypass_s2_spacing(self):
        self.get([b"ok"], url=S2)
        self.clock.wall += 10000
        self.get([b"ok"], url=S2)
        self.assert_starts([100.0, 101.1])

    def test_reboot_uses_remaining_wall_clock_deadline(self):
        with self.assertRaises(lib.BackendError):
            self.get([error(429, {"Retry-After": "12"})], url=S2, tries=1)
        self.clock.tick = 0
        self.clock.wall += 3
        self.get([b"ok"], url=S2)
        self.assertEqual(self.starts, [100.0, 9.0])

    def test_corrupt_limiter_state_fails_closed(self):
        self.get([b"ok"], url=S2)
        paths = list(self.root.rglob("semanticscholar.json"))
        self.assertEqual(len(paths), 1)
        paths[0].write_text("{corrupt")
        with self.assertRaises(lib.BackendError) as caught:
            self.get([b"must not be sent"], url=S2)
        self.assertEqual(caught.exception.kind, "config")
        self.assertEqual(len(self.starts), 1)

    def test_unavailable_cache_fails_before_http(self):
        path = self.root / "file-instead-of-directory"
        path.write_text("fixture")
        with patch.dict(os.environ, XDG_CACHE_HOME=str(path), LOCALAPPDATA=str(path)):
            with self.assertRaises(lib.BackendError) as caught:
                self.get([b"must not be sent"], url=S2)
        self.assertEqual(caught.exception.kind, "config")
        self.assertEqual(self.starts, [])

    def test_relative_cache_directory_cannot_create_a_workspace_local_queue(self):
        with patch.dict(os.environ, XDG_CACHE_HOME="relative-cache", LOCALAPPDATA="relative-cache"):
            with self.assertRaises(lib.BackendError) as caught:
                self.get([b"must not be sent"], url=S2)
        self.assertEqual(caught.exception.kind, "config")
        self.assertEqual(self.starts, [])

    def test_failed_completion_write_leaves_a_fail_closed_pending_request(self):
        original = lib.os.replace
        writes = []

        def disk_full_on_completion(source, target):
            writes.append(target)
            if len(writes) == 2:
                raise OSError("fixture disk full")
            return original(source, target)

        with patch.object(lib.os, "replace", side_effect=disk_full_on_completion):
            with self.assertRaises(lib.BackendError):
                self.get([error(429, {"Retry-After": "120"})], url=S2)
        self.clock.sleep(2)
        with self.assertRaises(lib.BackendError) as caught:
            self.get([b"must not be sent"], url=S2)
        self.assertEqual(caught.exception.kind, "config")
        self.assertEqual(len(self.starts), 1)

    def test_slow_error_body_finishes_before_post_request_interval_begins(self):
        clock = self.clock

        class SlowBody(io.BytesIO):
            def read(self, *args):
                clock.tick += 3
                clock.wall += 3
                return super().read(*args)

        failure = HTTPError(S2, 400, "fixture", {}, SlowBody(b"bad query"))
        with self.assertRaises(lib.BackendError):
            self.get([failure], url=S2, tries=1)
        self.get([b"ok"], url=S2)
        self.assert_starts([100.0, 104.1])

    def test_independent_python_monotonic_origins_cannot_bypass_shared_clock(self):
        process_clock = [2.0]
        with patch.object(lib.time, "monotonic", side_effect=lambda: process_clock[0]), \
                patch.object(lib.time, "clock_gettime", side_effect=lambda clock: self.clock.tick, create=True), \
                patch.object(lib.time, "CLOCK_MONOTONIC", 1, create=True):
            self.get([b"ok"], url=S2)
            process_clock[0] = 100.0
            self.get([b"ok"], url=S2)
        self.assert_starts([100.0, 101.1])

    def test_redirects_involving_s2_stop_before_the_second_physical_request(self):
        for source, target in ((S2, S2 + "-redirect"), (OTHER, S2), (S2, OTHER)):
            with self.subTest(source=source, target=target):
                seen = []
                responses = []

                def transport(handler, request):
                    seen.append(request.full_url)
                    headers = Message()
                    status = 302 if len(seen) == 1 else 200
                    if status == 302:
                        headers["Location"] = target
                    response = addinfourl(io.BytesIO(b"ok"), headers, request.full_url, status)
                    response.msg = "fixture"
                    responses.append(response)
                    return response

                with patch.object(lib.urllib.request.HTTPSHandler, "https_open", transport):
                    with self.assertRaises(lib.BackendError) as caught:
                        lib._get(source, tries=1)
                self.assertEqual(caught.exception.kind, "query")
                self.assertEqual(caught.exception.code, 302)
                self.assertEqual(seen, [source])
                self.assertTrue(all(response.closed for response in responses))

    def test_s2_state_contains_only_timing_and_has_private_permissions(self):
        self.get([b"ok"], url=S2)
        paths = list(self.root.rglob("semanticscholar.json"))
        self.assertEqual(len(paths), 1)
        state = json.loads(paths[0].read_text())
        self.assertNotIn("fixture", json.dumps(state))
        self.assertNotIn("query", json.dumps(state))
        if os.name != "nt":
            self.assertEqual(paths[0].stat().st_mode & 0o777, 0o600)
            self.assertEqual(paths[0].parent.stat().st_mode & 0o777, 0o700)

    def test_keyword_and_citation_route_use_the_same_gate(self):
        folder = self.root / "citation"
        (folder / "pages").mkdir(parents=True)
        responses = iter([
            {"total": 1, "data": [{"paperId": "one", "title": "A paper"}]},
            {"paperId": "seed", "referenceCount": 1},
            {"data": [{"citedPaper": {"paperId": "one", "title": "A paper"}}]}])

        def transport(request, **kwargs):
            self.starts.append(self.clock.tick)
            return io.BytesIO(json.dumps(next(responses)).encode())

        with patch.object(lib, "_open_http", side_effect=transport):
            total, records = lib._make_fetch(lib.DEFAULT_BACKENDS["semanticscholar"])("fixture", 1)
            self.assertEqual((total, len(records)), (1, 1))
            for path in ("paper/DOI:10.5555/test", "paper/seed/references"):
                page, data = citation_search._request(folder, "semanticscholar",
                    "https://api.semanticscholar.org/graph/v1/" + path,
                    {}, {"x-api-key": "fixture-private-key"}, ("fixture-private-key",))
                self.assertIsNotNone(page)
        self.assert_starts([100.0, 101.1, 102.2])


class ConcurrentPacingTests(unittest.TestCase):
    def test_threads_do_not_start_requests_together(self):
        with tempfile.TemporaryDirectory() as folder:
            starts = []

            def transport(request, **kwargs):
                starts.append(time.monotonic())
                return io.BytesIO(b"ok")

            with patch.dict(os.environ, XDG_CACHE_HOME=folder, LOCALAPPDATA=folder), \
                    patch.object(lib, "_open_http", side_effect=transport):
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    answers = list(pool.map(lambda n: lib._get(S2 + str(n)), range(3)))
            self.assertEqual(answers, [b"ok", b"ok", b"ok"])
            starts.sort()
            self.assertTrue(all(b - a >= 1.09 for a, b in zip(starts, starts[1:])), starts)

    def test_processes_in_different_workspaces_share_the_queue(self):
        code = """import io,sys,time
sys.path.insert(0,sys.argv[1])
import librarian
def transport(request, **kwargs):
    # Python 3.9 on macOS gives time.monotonic() a process-local origin.
    if hasattr(time, 'CLOCK_MONOTONIC') and hasattr(time, 'clock_gettime'):
        start = time.clock_gettime(time.CLOCK_MONOTONIC)
    else:
        start = time.monotonic()
    print(start, flush=True)
    return io.BytesIO(b'ok')
librarian._open_http=transport
librarian._get('https://api.semanticscholar.org/graph/v1/paper/'+sys.argv[2])
"""
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, XDG_CACHE_HOME=folder, LOCALAPPDATA=folder,
                       S2_API_KEY="fixture-key", CONTACT_EMAIL="suite@example.invalid")
            processes = []
            for number in range(3):
                cwd = Path(folder) / str(number)
                cwd.mkdir()
                processes.append(subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(number)],
                    cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            starts = []
            for process in processes:
                stdout, stderr = process.communicate(timeout=20)
                self.assertEqual(process.returncode, 0, stderr)
                starts.append(float(stdout.strip()))
            starts.sort()
            self.assertTrue(all(b - a >= 1.09 for a, b in zip(starts, starts[1:])), starts)


if __name__ == "__main__":
    unittest.main()
