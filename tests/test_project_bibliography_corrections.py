# SPDX-License-Identifier: Apache-2.0
"""Synthetic bibliography interchange and original-evidence regressions."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import librarian
import project


class BibliographyCorrections(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_provider_labels_and_unknown_venue(self):
        for label, bib, csl, field in (
                ("Article", "article", "article-journal", "journal"),
                ("Review", "article", "article-journal", "journal"),
                ("Conference Paper", "inproceedings", "paper-conference", "booktitle"),
                ("Regional Record", "misc", "document", "journal")):
            with self.subTest(label=label):
                row, = project.parse_csv(f"Document Type,Title,Source Title\n{label},Study,Venue\n")
                path = self.root / "out.bib"
                librarian.write_bibtex([row], path)
                if label in ("Article", "Review", "Conference Paper"):
                    self.assertEqual(row.get("publication_type_raw"), label)
                self.assertTrue(path.read_text().startswith(f"@{bib}{{"), path.read_text())
                self.assertIn(f"{field} = {{Venue}}", path.read_text())
                path = self.root / "out.json"
                librarian.write_csl([row], path)
                self.assertEqual(json.loads(path.read_text())[0]["type"], csl)
        self.assertEqual(project.norm_rec({"publication_type": "article"})["publication_type"], "article")
        self.assertEqual(project.parse_ris("TY  - EJOUR\nTI  - Study\nER  -")[0]["publication_type"], "article-journal")

    def test_native_provider_labels_without_retyping_generic_csl_article(self):
        for label, expected in (("Article", "article-journal"), ("Review", "article-journal"),
                                ("Conference Paper", "paper-conference")):
            with self.subTest(label=label):
                row = librarian._json_record({"title": "Study", "kind": label}, {"title": "title", "publication_type": "kind"})
                self.assertEqual((row["publication_type"], row.get("publication_type_raw")), (expected, label))
        csl, = project.parse_json('[{"title":"Study","type":"article"}]')
        self.assertEqual(csl["publication_type"], "article")

    def test_provider_and_csv_primary_and_electronic_identifiers(self):
        ids = ["0959-8138", "1756-1833"]
        for backend, item in (
                ("openalex", {"display_name": "Study", "primary_location": {"source": {"issn_l": ids[0], "issn": ids}}}),
                ("scopus", {"dc:title": "Study", "prism:issn": ids[0], "prism:eIssn": ids[1]}),
                ("wos", {"title": "Study", "identifiers": {"issn": ids[0], "eissn": ids[1]}})):
            with self.subTest(backend=backend):
                row = librarian._json_record(item, librarian.DEFAULT_BACKENDS[backend]["parse"]["fields"])
                self.assertEqual((row["issn"], row.get("issns")), (ids[0], ids))
        row, = project.parse_csv("Title,ISSN,eISSN\nStudy,0959-8138,1756-1833\n")
        self.assertEqual(row.get("issns"), ids)

    def test_date_formats_and_unresolved_year_evidence(self):
        for supplied, expected in (("03/15/2021", "2021"), ("May 2020", "2020"),
                                   ("2020-05-12", "2020"), ("2022/3/5/", "2022"),
                                   ("2023///", "2023"), ("2023/06//", "2023"),
                                   ("2023-06/", ""), ("2020–2021", ""), ("20x0", ""), ("2021-02-30", "")):
            with self.subTest(supplied=supplied):
                csv_row, = project.parse_csv(f"Title,Date\nStudy,{supplied}\n")
                native, = project.parse_json(json.dumps([{"title": "Study", "year": supplied}]))
                for row in (csv_row, native):
                    self.assertEqual(row["year"], expected)
                    if not expected:
                        self.assertEqual(row["year_raw"], supplied)

    def test_csl_structured_dates_keep_validity_and_unresolved_range_evidence(self):
        for parts, expected in (([[2020, 5, 2], [2020, 6]], "2020"),
                                ([[2020], [2021]], ""), ([[2021, 2, 30]], "")):
            with self.subTest(parts=parts):
                row, = project.parse_json(json.dumps({"type": "article", "title": "Study",
                                                      "issued": {"date-parts": parts}}))
                self.assertEqual(row["year"], expected)
                if not expected:
                    self.assertEqual(json.loads(row["year_raw"]), parts)

    def test_doi_only_original_and_correction_survive_unusable_year(self):
        path = self.root / "export.ris"
        raw = b"TY  - JOUR\r\nDO  - 10.1234/sole\r\nPY  - 20x0\r\nER  -\r\n"
        path.write_bytes(raw)
        with self.assertLogs("project", "WARNING") as diagnostics:
            source = project.ingest(self.root, [path])
        self.assertIn("year", " ".join(diagnostics.output))
        archive = self.root / "manual" / source["import_id"]
        self.assertEqual(source["inputs"][0]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual((archive / source["inputs"][0]["path"]).read_bytes(), raw)
        old_rows = (archive / "records.json").read_bytes()
        row, = json.loads(old_rows)
        self.assertEqual((row["title"], row["doi"], row["year"], row["year_raw"]), ("", "10.1234/sole", "", "20x0"))
        path.write_bytes(raw.replace(b"20x0", b"2020"))
        corrected = project.ingest(self.root, [path], supersedes=source["import_id"], who="Reviewer", reason="Correct date")
        self.assertEqual(corrected["search_id"], source["search_id"])
        self.assertEqual((archive / "records.json").read_bytes(), old_rows)
        self.assertEqual(json.loads((archive / "source.json").read_bytes())["records_sha256"], source["records_sha256"])

    def test_ris_preferred_tags_are_order_independent(self):
        fields = ["JA  - Abbrev", "JF  - Full Journal", "PY  - ", "DA  - 2023/07/05"]
        for ordered in (fields, reversed(fields)):
            row, = project.parse_ris("\r".join(["TY  - JOUR", *ordered, "ER  -"]))
            self.assertEqual((row["journal"], row["year"]), ("Full Journal", "2023"))

    def test_semicolon_delimited_byline_preserves_organizations(self):
        row = project.norm_rec({"authors": "Procter and Gamble; Ada Sim",
                                "editors": "Research and Development; Émile"})
        self.assertEqual(row["authors"], ["Procter and Gamble", "Ada Sim"])
        self.assertEqual(row["editors"], ["Research and Development", "Émile"])
        self.assertEqual(project.norm_rec({"authors": "Smith and Jones"})["authors"], ["Smith", "Jones"])

    def test_accented_tex_names_and_formatting_match_literal_identity(self):
        bib = r"""@article{k, title={\textit{E. coli} in Montr\'eal},
          author={M{\"u}ller and Garc{\'i}a and {Research and Development}}, year=2020}"""
        row, = project.parse_bibtex(bib)
        literal = {"title": "E. coli in Montréal", "authors": ["Müller", "García", "Research and Development"], "year": "2020"}
        self.assertEqual(row["authors"], literal["authors"])
        self.assertEqual(row["title"], literal["title"])
        self.assertEqual(project.rec_key(row), project.rec_key(literal))

    def test_comments_and_parenthesized_entries(self):
        for newline in ("\r", "\r\n"):
            text = newline.join(["% @ignored{bad,", "@comment{ignore @article{x}}",
                                 "@article(key, % @ignored again",
                                 'title="A {quoted} (title)", author={Ada and Émile})'])
            row, = project.parse_bibtex(text)
            self.assertEqual((row["publication_type"], row["title"], row["authors"]),
                             ("article-journal", "A quoted (title)", ["Ada", "Émile"]))

    def test_nested_comment_text_cannot_introduce_a_reference(self):
        text = "@comment(source (note) @article(fake,title={Spurious}))\n@article(real,title={Real})"
        self.assertEqual([r["title"] for r in project.parse_bibtex(text)], ["Real"])

    def test_ris_identifier_note_can_precede_the_ordinary_tags(self):
        row, = project.parse_ris('TY  - CHAP\nTI  - Chapter\n'
                                 'N1  - librarian:{"issn":"0959-8138","issns":["0959-8138","1756-1833"]}\n'
                                 'SN  - 0959-8138\nSN  - 1756-1833\nER  -')
        self.assertEqual((row["issn"], row["issns"]), ("0959-8138", ["0959-8138", "1756-1833"]))

    def test_unsupported_expressions_and_unbalanced_entries_are_refused(self):
        for text, diagnostic in (
                ("@article{k,title={Paper},author={Ada} # { and Ben}}", "concatenation"),
                ("@string{team={Ada and Ben}}\n@article{k,title={Paper},author=team}", "string"),
                ("@article{k,title={Paper, author={Ada}, year=2020}", "unclosed"),
                ('@article(k,title="Paper)', "unclosed"),
                ("@article{k,title={Paper} extra}", "expected")):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, diagnostic):
                project.parse_bibtex(text)

    def test_incomplete_bibtex_author_expression_cannot_publish_a_partial_batch(self):
        original = b"@article{ok,title={Good}}\n@article{x,title={Study},author={Ada} # { and Sam}}"
        path = self.root / "input.bib"
        path.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "concatenation in author"):
            project.ingest(self.root, [path])
        self.assertEqual(project.members(self.root), [])
        self.assertEqual(path.read_bytes(), original)

    def test_csv_abstract_identifiers_and_ris_paragraphs_roundtrip(self):
        row = project.norm_rec({"title": "Study", "abstract": "One line.\n\nTY  - prose", "issn": "1756-1833"})
        for suffix, writer in (("csv", librarian.write_csv), ("ris", librarian.write_ris)):
            with self.subTest(suffix=suffix):
                path = self.root / ("out." + suffix)
                writer([row], path)
                restored, = project.parse_records(path)
                self.assertEqual((restored["abstract"], restored["issn"]), ("One line.\n\nTY  - prose", "1756-1833"))
        for newline in ("\r", "\r\n"):
            ris = newline.join(["TY  - JOUR", "AB  - Wrapped", "  first.", "", "  Second.", "ER  -"])
            self.assertEqual(project.parse_ris(ris)[0]["abstract"], "Wrapped first.\n\nSecond.")

    def test_identifier_lists_preserve_one_source_and_primary_across_formats(self):
        ids = ["0959-8138", "1756-1833"]
        csv_row, = project.parse_csv('Title,ISSN\nStudy,"0959-8138, 1756-1833"\n')
        ris, = project.parse_ris("TY  - JOUR\nTI  - Study\nSN  - 0959-8138\nSN  - 1756-1833\nER  -")
        csl, = project.parse_json(json.dumps([{"title": "Study", "type": "article-journal", "ISSN": ids}]))
        provider = librarian._json_record({"title": ["Study"], "ISSN": ids},
                                          librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        for row in (csv_row, ris, csl, provider):
            self.assertEqual((row["issn"], row.get("issns")), (ids[0], ids))
        for suffix, writer in (("csv", librarian.write_csv), ("ris", librarian.write_ris),
                               ("bib", librarian.write_bibtex), ("json", librarian.write_csl)):
            with self.subTest(suffix=suffix):
                path = self.root / ("out." + suffix)
                writer([ris], path)
                restored, = project.parse_records(path)
                self.assertEqual((restored["issn"], restored.get("issns")), (ids[0], ids))

    def test_distinct_sources_cannot_supply_a_synthetic_identifier_pair(self):
        a = project.norm_rec({"doi": "10.1234/shared", "journal": "First", "issn": "2049-3630"})
        b = project.norm_rec({"doi": "10.1234/shared", "journal": "Second",
                              "issn": "0959-8138,1756-1833"})
        merged, = project.merge([dict(a, backend="first"), dict(b, backend="second")])
        self.assertEqual(merged["issn"], "2049-3630")
        self.assertFalse(merged.get("issns"))
        self.assertEqual(merged["bibliography_evidence"]["issns"],
                         [{"source": "second@?", "value": ["0959-8138", "1756-1833"]}])

    def test_merged_source_lists_remain_evidence_without_a_chosen_pair(self):
        first = project.norm_rec({"doi": "10.1234/s", "journal": "First", "issn": "2049-3630"})
        second = project.norm_rec({"doi": "10.1234/s", "journal": "Second", "issn": "0959-8138,1756-1833"})
        third = project.norm_rec({"doi": "10.1234/s", "journal": "Third", "issn": "0007-1447,0007-1448"})
        interim, = project.merge([dict(first, backend="first"), dict(second, backend="second")])
        merged, = project.merge([interim, dict(third, backend="third")])
        self.assertEqual(merged["bibliography_evidence"]["issns"],
                         [{"source": "second@?", "value": ["0959-8138", "1756-1833"]},
                          {"source": "third@?", "value": ["0007-1447", "0007-1448"]}])

    def test_changing_preprint_venue_selects_that_venues_identifiers(self):
        preprint = project.norm_rec({"doi": "10.1234/s", "journal": "arXiv", "issn": "0007-1447,0007-1448"})
        published = project.norm_rec({"doi": "10.1234/s", "journal": "Journal", "issn": "0959-8138,1756-1833"})
        merged, = project.merge([preprint, published])
        self.assertEqual((merged["journal"], merged["issn"], merged.get("issns")),
                         ("Journal", "0959-8138", ["0959-8138", "1756-1833"]))
        different = project.norm_rec({"doi": "10.1234/s", "journal": "Other"})
        merged, = project.merge([different, published])
        self.assertEqual((merged["journal"], merged["issn"], merged.get("issns")), ("Other", "", None))

    def test_raw_labels_remain_linked_to_their_selected_type_or_year(self):
        book = project.norm_rec({"doi": "10.1234/shared", "publication_type": "book", "year": "2020"})
        review = project.norm_rec({"doi": "10.1234/shared", "publication_type": "Review", "year": "20x0"})
        merged, = project.merge([book, review])
        self.assertEqual(merged["publication_type"], "book")
        self.assertNotIn("publication_type_raw", merged)
        self.assertNotIn("year_raw", merged)
        self.assertEqual(merged["bibliography_evidence"]["year_raw"][0]["value"], "20x0")
        merged, = project.merge([review, book])
        self.assertEqual(merged["year"], "2020")
        self.assertNotIn("year_raw", merged)

    def test_invalid_issns_remain_evidence_with_diagnostics(self):
        path = self.root / "in.csv"
        path.write_text('Title,ISSN\nStudy,"abc12345678def;1234-5678"\n')
        with self.assertLogs("project", "WARNING") as diagnostics:
            source = project.ingest(self.root, [path])
        row, = json.loads((self.root / "manual" / source["import_id"] / "records.json").read_bytes())
        self.assertEqual(row["issns"], ["abc12345678def", "1234-5678"])
        self.assertIn("format", " ".join(diagnostics.output))
        self.assertIn("check digit", " ".join(diagnostics.output))

    def test_automatic_search_reports_identifier_diagnostics_and_preserves_records(self):
        import test_project_acquisition_corrections as fixtures
        from unittest.mock import patch

        harness = fixtures.Corrections()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        response = fixtures.cross([{"title": ["Work"], "ISSN": ["abc12345678def", "1234-5678"]}], total=1)
        with patch.object(librarian, "_json", return_value=response):
            code, message = harness.search(harness.root)
        self.assertEqual(code, 0, message)
        run, = (harness.root / "runs").iterdir()
        log = (run / "run.log").read_text()
        self.assertIn("A/crossref: unexpected ISSN format", log)
        self.assertIn("A/crossref: ISSN check digit mismatch", log)
        row, = json.loads((run / "records/A_crossref.json").read_bytes())
        self.assertEqual(row["issns"], ["abc12345678def", "1234-5678"])

    def test_recovery_requires_the_exact_archived_venue_projection(self):
        import test_project_acquisition_corrections as fixtures
        from unittest.mock import patch

        harness = fixtures.Corrections()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        response = fixtures.cross([{"DOI": "10.1234/shared", "title": ["Work"], "container-title": ["First"]},
                                   {"DOI": "10.1234/shared", "title": ["Work"], "container-title": ["Second"],
                                    "ISSN": ["1756-1833"]}])
        with patch.object(librarian, "_json", return_value=response):
            code, message = harness.search(harness.root)
        self.assertEqual(code, 0, message)
        run, = (harness.root / "runs").iterdir()
        combined = run / "all_records.json"
        current = combined.read_bytes()
        rows = json.loads(current)
        state, meta = run / "state.json", run / "meta.json"
        original_state, original_meta = state.read_bytes(), meta.read_bytes()
        for file in (state, meta):
            self.assertEqual(json.loads(file.read_bytes()).get("bibliography_version"), 2)
        self.assertEqual(rows[0]["issn"], "")
        code, message = harness.recover(run)
        self.assertEqual(code, 0, message)
        self.assertEqual(combined.read_bytes(), current)
        for state_version, meta_version in ((3, 3), (True, True), ("2", "2"), (2, None), (None, 2)):
            with self.subTest(state_version=state_version, meta_version=meta_version):
                for file, content, value in ((state, original_state, state_version), (meta, original_meta, meta_version)):
                    payload = json.loads(content)
                    if value is None:
                        payload.pop("bibliography_version")
                    else:
                        payload["bibliography_version"] = value
                    file.write_text(json.dumps(payload))
                before = [file.read_bytes() for file in (state, meta, combined)]
                code, _ = harness.recover(run)
                self.assertEqual(code, 1)
                self.assertEqual([file.read_bytes() for file in (state, meta, combined)], before)
        state.write_bytes(original_state)
        meta.write_bytes(original_meta)
        # The previous merge filled a missing scalar ISSN from the other
        # source even when the first venue won. Its saved bytes are immutable.
        for filename in ("state.json", "meta.json"):
            path = run / filename
            document = json.loads(path.read_bytes())
            document.pop("bibliography_version", None)
            path.write_text(json.dumps(document))
        rows[0]["issn"] = "1756-1833"
        combined.write_text(json.dumps(rows))
        original = combined.read_bytes()
        code, message = harness.recover(run)
        self.assertEqual(code, 0, message)
        self.assertEqual(combined.read_bytes(), original)
        rows[0]["issn"] = "unrelated"
        combined.write_text(json.dumps(rows))
        code, _ = harness.recover(run)
        self.assertEqual(code, 1)

    def test_legacy_response_replay_recovers_the_original_bibliography_projection(self):
        # This provider definition was saved by a writer which kept one ISSN,
        # retained its original type vocabulary and split unstructured editor names.
        definition = {"request": {"url": "https://example.invalid/archive"},
                      "parse": {"total": "count", "items": "works", "fields": {
                          "title": "title", "issn": "identifiers", "publication_type": "kind", "editors": "editors"}}}
        for labels, primary in ((["0959-8138", "1756-1833"], "0959-8138"),
                                ("0959-8138, 1756-1833", "0959-8138, 1756-1833")):
            item = {"title": "Study", "identifiers": labels, "kind": "Review", "editors": "Research and Data; Ana"}
            page = {"page": 1, "reported_hits": 1, "response": {"count": 1, "works": [item]}}
            rows, error = librarian._legacy_page_rows(page, definition, 1, {})
            self.assertIsNone(error)
            self.assertEqual((rows[0]["issn"], rows[0].get("issns"), rows[0]["publication_type"],
                              rows[0].get("publication_type_raw"), rows[0]["editors"]),
                             (primary, None, "Review", None, ["Research", "Data", "Ana"]))

    def test_csv_formula_warning_keeps_exact_cells(self):
        path = self.root / "out.csv"
        with self.assertLogs(level="WARNING") as diagnostics:
            librarian.write_csv([{"title": "  =1+1", "journal": "@venue"}], path)
        self.assertIn("spreadsheet", " ".join(diagnostics.output).lower())
        with path.open(newline="") as stream:
            row, = csv.DictReader(stream)
        self.assertEqual((row["title"], row["journal"]), ("  =1+1", "@venue"))

    def test_empty_inputs_warn_and_preserve_observed_or_unknown_counts(self):
        path = self.root / "empty.ris"
        path.write_bytes(b"")
        for kwargs in ({}, {"reported_hits": 0}):
            with self.subTest(kwargs=kwargs):
                with self.assertLogs("project", "WARNING") as diagnostics:
                    source = project.ingest(self.root, [path], method="database", **kwargs)
                self.assertIn("no records", " ".join(diagnostics.output))
                self.assertEqual((source.get("reported_hits"), source["n_records"]), (kwargs.get("reported_hits"), 0))

    @unittest.skipUnless(shutil.which("pandoc"), "pandoc bibliography reader unavailable")
    def test_external_biblatex_reader_keeps_doi_url_and_anonymous_key(self):
        row = project.norm_rec({"title": "Study", "doi": "10.1234/a_b",
                                "url": "https://example.org/a_b?p=x%20y&v=1#part"})
        path = self.root / "out.bib"
        librarian.write_bibtex([row], path)
        for reader in ("bibtex", "biblatex"):
            with self.subTest(reader=reader):
                result = subprocess.run(["pandoc", "-f", reader, "-t", "csljson", str(path)],
                                        check=True, stdout=subprocess.PIPE)
                item, = json.loads(result.stdout)
                self.assertEqual((item["id"], item["DOI"], item["URL"]), ("anonnd", row["doi"], row["url"]))


if __name__ == "__main__":
    unittest.main()
