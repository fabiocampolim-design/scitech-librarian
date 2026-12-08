# SPDX-License-Identifier: Apache-2.0
"""Provider-specific contact selection and deliberate suppression."""
import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.request import HTTPRedirectHandler
import journals

import librarian
import provider_contacts


class ProviderContactTests(unittest.TestCase):
    def test_provider_precedence_blank_suppression_and_legacy_fallback(self):
        with patch.dict(os.environ, {"CONTACT_EMAIL": "legacy@example.org", "OPENALEX_CONTACT_EMAIL": "oa@example.org"}, clear=True):
            self.assertEqual(provider_contacts.contact_for("openalex"), "oa@example.org")
            self.assertEqual(provider_contacts.contact_for("crossref"), "legacy@example.org")
            os.environ["OPENALEX_CONTACT_EMAIL"] = ""
            self.assertEqual(provider_contacts.contact_for("openalex"), "")
            os.environ["UNPAYWALL_EMAIL"] = "up@example.org"
            self.assertEqual(provider_contacts.contact_for("unpaywall"), "up@example.org")
            os.environ["UNPAYWALL_EMAIL"] = ""
            self.assertEqual(provider_contacts.contact_for("unpaywall"), "")

    def test_known_endpoint_mapping_and_unknown_host_do_not_expand_disclosure(self):
        self.assertEqual(provider_contacts.provider_for_url("https://api.openalex.org/works/W1"), "openalex")
        self.assertEqual(provider_contacts.provider_for_url("https://api.elsevier.com/content/serial/title"), "scopus")
        self.assertEqual(provider_contacts.provider_for_url("https://api.unpaywall.org/v2/10.5555/a"), "unpaywall")
        with patch.dict(os.environ, CONTACT_EMAIL="private@example.org"):
            self.assertNotIn("private@example.org", provider_contacts.user_agent("https://publisher.example/file.pdf", librarian.VERSION))
            self.assertNotIn("mailto:", provider_contacts.user_agent("https://publisher.example/file.pdf", librarian.VERSION))

    def test_shared_headers_and_query_params_honor_independent_contacts(self):
        calls = []
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): self.close()
        def open_url(req, **kw):
            calls.append(req)
            return Response(b"{}")
        with patch.dict(os.environ, CONTACT_EMAIL="legacy@example.org", OPENALEX_CONTACT_EMAIL="",
                        CROSSREF_CONTACT_EMAIL="cr@example.org"), patch("librarian._open_http", side_effect=open_url):
            librarian._get("https://api.openalex.org/works")
            librarian._get("https://api.crossref.org/works")
        self.assertNotIn("legacy@example.org", calls[0].get_header("User-agent"))
        self.assertNotIn("mailto:", calls[0].get_header("User-agent"))
        self.assertIn("cr@example.org", calls[1].get_header("User-agent"))
        with patch.dict(os.environ, CONTACT_EMAIL="legacy@example.org", CROSSREF_CONTACT_EMAIL=""):
            with patch.object(librarian, "_json", return_value={"message": {"items": [], "total-results": 0}}) as get:
                librarian._make_fetch(librarian.DEFAULT_BACKENDS["crossref"])("test", 1)
            self.assertNotIn("mailto=", get.call_args[0][0])

    def test_unpaywall_uses_independent_identification_and_redacts_it(self):
        with patch.dict(os.environ, CONTACT_EMAIL="legacy@example.org", UNPAYWALL_EMAIL="up@example.org"):
            with patch.object(librarian, "_json", return_value={"is_oa": True, "best_oa_location": {
                    "url_for_pdf": "https://papers.example/a?email=up@example.org"}}) as get:
                result = librarian.unpaywall("10.5555/a")
            self.assertIn("up%40example.org", get.call_args[0][0])
            self.assertNotIn("up@example.org", json.dumps(result))
        with patch.dict(os.environ, CONTACT_EMAIL="legacy@example.org", UNPAYWALL_EMAIL=""):
            with patch.object(librarian, "_json") as get:
                with self.assertRaisesRegex(RuntimeError, "UNPAYWALL_EMAIL"):
                    librarian.unpaywall_cached([], None)
                get.assert_not_called()

    def test_provider_overrides_are_in_redaction_secrets(self):
        with patch.dict(os.environ, CONTACT_EMAIL="legacy@example.org", OPENALEX_CONTACT_EMAIL="oa-private@example.org"):
            secrets = librarian._provider_secrets(librarian.DEFAULT_BACKENDS["openalex"])
            self.assertIn("oa-private@example.org", secrets)
            self.assertNotIn("oa-private@example.org", json.dumps(librarian._safe_response({"title": "echo oa-private@example.org"}, secrets)))

    def test_contact_and_credentials_do_not_follow_a_redirect(self):
        captured = []
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): self.close()
        def open_url(req, **kw):
            captured.append(req)
            return Response(b"{}")
        with patch.dict(os.environ, CROSSREF_CONTACT_EMAIL="source@example.org"), \
                patch("librarian._open_http", side_effect=open_url):
            librarian._get("https://api.crossref.org/works", headers={"Authorization": "Bearer private"})
        original, = captured
        redirected = HTTPRedirectHandler().redirect_request(original, None, 302, "Found", {}, "https://different.example/works")
        self.assertEqual(original.get_header("Authorization"), "Bearer private")
        self.assertNotIn("Authorization", redirected.headers)
        self.assertNotIn("source@example.org", str(redirected.header_items()))

    def test_journal_metrics_follow_the_openalex_contact_override(self):
        with patch.dict(os.environ, OPENALEX_CONTACT_EMAIL="", OPENALEX_API_KEY=""), patch.object(librarian, "CONTACT", "legacy@example.org"):
            with patch.object(librarian, "_json", return_value={"results": []}) as get:
                journals.fetch_openalex("Journal", ["1234-5678"])
            self.assertNotIn("mailto=", get.call_args[0][0])
        with patch.dict(os.environ, OPENALEX_CONTACT_EMAIL="journal+contact@example.org", OPENALEX_API_KEY=""):
            with patch.object(librarian, "_json", return_value={"results": []}) as get:
                journals.fetch_openalex("Journal", ["1234-5678"])
            self.assertIn("journal%2Bcontact%40example.org", get.call_args[0][0])

    def test_driver_contacts_are_redacted_from_provider_evidence(self):
        with patch.dict(os.environ, ARXIV_CONTACT_EMAIL="arxiv-private@example.org"):
            secrets = librarian._provider_secrets(librarian.DEFAULT_BACKENDS["arxiv"])
            evidence = librarian._safe_response({"title": "echo arxiv-private@example.org", "error": "arxiv-private@example.org"}, secrets)
            self.assertNotIn("arxiv-private@example.org", json.dumps(evidence))

    def test_configured_provider_mirror_honors_suppression_in_query_templates(self):
        import copy
        definition = copy.deepcopy(librarian.DEFAULT_BACKENDS["crossref"])
        definition["request"]["url"] = "https://institution.example/crossref/works"
        with patch.object(librarian, "CONTACT", "legacy@example.org"), patch.dict(os.environ, CROSSREF_CONTACT_EMAIL=""):
            fetch, _, _ = librarian.compile_backends({"crossref": definition})["crossref"]
            with patch.object(librarian, "_json", return_value={"message": {"items": [], "total-results": 0}}) as get:
                fetch("test", 1)
            self.assertNotIn("mailto=", get.call_args[0][0])
            self.assertNotIn("legacy%40example.org", get.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
