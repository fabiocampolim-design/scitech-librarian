# SPDX-License-Identifier: Apache-2.0
"""CORE's canonical search route keeps request identity out of a redirect."""
import io
import json
import os
import socket
import unittest
from copy import deepcopy
from email.message import Message
from unittest.mock import patch
from urllib.request import BaseHandler, HTTPSHandler, build_opener
from urllib.response import addinfourl
from urllib.parse import urlsplit, urlunsplit

import librarian


class CoreAccessTests(unittest.TestCase):
    def test_archived_core_definition_retains_provider_id_during_replay(self):
        definition = deepcopy(librarian.DEFAULT_BACKENDS["core"])
        definition["request"]["url"] = "https://api.core.ac.uk/v3/search/works"
        definition["parse"].pop("record_id", None)
        response = {"totalHits": 1, "limit": 2, "offset": 0, "results": [
            {"id": 42, "title": "Synthetic archived CORE result", "yearPublished": 2025,
             "doi": "10.5555/core", "journals": [], "authors": [{"name": "A. Researcher"}],
             "abstract": "Synthetic fixture", "citationCount": 0}]}
        rows, error = librarian._legacy_page_rows(
            {"page": 1, "reported_hits": 1, "response": response}, definition, 2, {})
        self.assertIsNone(error)
        self.assertEqual(rows[0].get("provider_record_id"), "42")

    def test_saved_core_definition_retains_provider_id_when_parsed(self):
        definition = deepcopy(librarian.DEFAULT_BACKENDS["core"])
        definition["request"]["url"] = "https://api.core.ac.uk/v3/search/works"
        definition["parse"].pop("record_id", None)
        response = {"totalHits": 1, "limit": 2, "offset": 0, "results": [
            {"id": 42, "title": "Synthetic saved CORE result", "yearPublished": 2025,
             "doi": "10.5555/core", "journals": [], "authors": [{"name": "A. Researcher"}],
             "abstract": "Synthetic fixture", "citationCount": 0}]}
        with patch.dict(os.environ, {}, clear=True), patch("librarian._json", return_value=response):
            total, rows = librarian._make_fetch(definition)("graphene", 2)
        self.assertEqual(total, 1)
        self.assertEqual(rows[0].get("provider_record_id"), "42")

    def test_builtin_core_search_reaches_provider_with_credential_and_identity(self):
        # CORE's slashless route redirects to the documented endpoint.
        # urllib drops endpoint-only headers, and CORE refuses the next request.
        class CoreServer(HTTPSHandler):
            handler_order = 100

            def __init__(self):
                # Replace the default HTTPS handler without loading a real
                # platform trust store for this entirely synthetic transport.
                BaseHandler.__init__(self)

            def https_open(self, request):
                parts = urlsplit(request.full_url)
                headers = Message()
                if parts.netloc != "api.core.ac.uk":
                    raise AssertionError("unexpected provider")
                if parts.path == "/v3/search/works":
                    headers["Location"] = urlunsplit(parts._replace(path="/v3/search/works/"))
                    status, body = 301, b""
                elif (parts.path == "/v3/search/works/"
                      and request.get_header("Authorization") == "Bearer synthetic-core-key"
                      and request.get_header("User-agent", "").startswith("scitech-librarian/")
                      and "core-contact@example.org" in request.get_header("User-agent", "")):
                    status, body = 200, json.dumps({"totalHits": 1, "limit": 2, "offset": 0,
                        "results": [{"id": 42, "title": "Synthetic CORE result", "yearPublished": 2025,
                                     "doi": "10.5555/core", "journals": [],
                                     "authors": [{"name": "A. Researcher"}],
                                     "abstract": "Synthetic fixture", "citationCount": 0}]}).encode()
                else:
                    status, body = 403, b"error code: 1010"
                response = addinfourl(io.BytesIO(body), headers, request.full_url, status)
                response.msg = "OK" if status == 200 else "Moved" if status == 301 else "Forbidden"
                return response

        def local_opener(handler):
            return build_opener(handler, CoreServer())

        error = None
        with patch.dict(os.environ, {"CORE_API_KEY": "synthetic-core-key",
                                     "CORE_CONTACT_EMAIL": "core-contact@example.org"}, clear=True), \
                patch("librarian.urllib.request.build_opener", side_effect=local_opener), \
                patch("ssl._create_default_https_context",
                      side_effect=AssertionError("real TLS context forbidden in offline fixture")), \
                patch.object(socket, "create_connection", side_effect=AssertionError("external network forbidden")):
            try:
                total, records = librarian._make_fetch(librarian.DEFAULT_BACKENDS["core"])("graphene", 2)
            except librarian.BackendError as failure:
                error = str(failure)
        self.assertIsNone(error, error)
        self.assertEqual(total, 1)
        self.assertEqual([row["doi"] for row in records], ["10.5555/core"])
        self.assertEqual(records[0]["title"], "Synthetic CORE result")


if __name__ == "__main__":
    unittest.main()
