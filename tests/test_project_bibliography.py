# SPDX-License-Identifier: Apache-2.0
"""Offline evidence and interchange tests for richer bibliography metadata."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import librarian
import project


class BibliographyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def test_normalization_preserves_only_supplied_rich_metadata(self):
        record = project.norm_rec({"title": "Chapter", "publication_type": "chapter",
                                   "container_title": "Collected essays", "volume": "II",
                                   "issue": "Supplement A", "pages": "e12–e19", "publisher": "Press",
                                   "isbn": "978-1-2345-6789-0", "editors": ["Lee, Mei", "ATLAS Group"],
                                   "institution": "Institute", "genre": "Technical report", "number": "R-4"})
        for field, value in (("publication_type", "chapter"), ("container_title", "Collected essays"),
                             ("volume", "II"), ("issue", "Supplement A"), ("pages", "e12–e19"),
                             ("publisher", "Press"), ("isbn", "978-1-2345-6789-0"),
                             ("editors", ["Lee, Mei", "ATLAS Group"]), ("institution", "Institute"),
                             ("genre", "Technical report"), ("number", "R-4")):
            self.assertEqual(record.get(field), value, field)
        minimal = project.norm_rec({"title": "Legacy"})
        self.assertEqual(set(minimal), {"title", "year", "doi", "journal", "authors", "url",
                                        "abstract", "cited_by", "issn", "block", "backend"})

    def test_native_json_preserves_unknown_type_and_rich_fields(self):
        record, = project.parse_json(json.dumps([{"title": "A resource", "publication_type": "local-map",
                                                  "publisher": "Archive", "editors": ["Group"],
                                                  "pages": "sheet 1"}]))
        self.assertEqual((record.get("publication_type"), record.get("publisher"), record.get("editors"),
                          record.get("pages")), ("local-map", "Archive", ["Group"], "sheet 1"))

    def test_invalid_rich_metadata_cannot_enter_archives(self):
        for fields in ({"volume": {}}, {"editors": [4]}, {"publication_type": []},
                       {"isbn": ["978-1"]}, {"bibliography_conflicts": []}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                project._validate_records([dict(title="Resource", **fields)], "fixture.json")
        with self.assertRaises(ValueError):
            project.norm_rec({"title": "Resource", "editors": [4]})

    def test_provider_field_configuration_keeps_supported_metadata(self):
        row = librarian._json_record({"name": "Book", "kind": "book", "v": 3, "pub": "Press",
                                      "eds": ["Group"], "isbn": "978-1"},
                                     {"title": "name", "publication_type": "kind", "volume": "v",
                                      "publisher": "pub", "editors": "eds", "isbn": "isbn"})
        self.assertEqual((row.get("publication_type"), row.get("volume"), row.get("publisher"),
                          row.get("editors"), row.get("isbn")), ("book", "3", "Press", ["Group"], "978-1"))

    def test_builtin_crossref_mapping_keeps_book_and_chapter_evidence(self):
        row = librarian._json_record({"title": ["Chapter"], "type": "book-chapter", "volume": "2", "issue": "4",
                                      "page": "13-21", "publisher": "Press", "ISBN": ["978-1"],
                                      "container-title": ["Collected essays"],
                                      "editor": [{"given": "Ana", "family": "Costa"}]},
                                     librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        self.assertEqual({field: row.get(field) for field in ("publication_type", "volume", "issue", "pages",
                                                             "publisher", "isbn", "container_title", "editors")},
                         {"publication_type": "chapter", "volume": "2", "issue": "4", "pages": "13-21",
                          "publisher": "Press", "isbn": "978-1", "container_title": "Collected essays",
                          "editors": ["Ana Costa"]})

    def test_builtin_crossref_editor_literal_names_are_preserved(self):
        row = librarian._json_record({"title": ["Book"], "type": "edited-book",
                                      "editor": [{"literal": "Research Group"}, {"family": "Costa", "given": "Ana"}]},
                                     librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        self.assertEqual(row.get("editors"), ["Research Group", "Ana Costa"])

    def test_builtin_openalex_mapping_keeps_type_and_partial_pagination(self):
        for biblio, expected in (({"first_page": "e1", "last_page": "e9"}, "e1-e9"),
                                 ({"first_page": "e1"}, "e1")):
            with self.subTest(biblio=biblio):
                row = librarian._json_record({"title": "Work", "type": "book-chapter",
                                              "biblio": dict(biblio, volume="3", issue="1"),
                                              "primary_location": {"source": {"display_name": "Container"}}},
                                             librarian.DEFAULT_BACKENDS["openalex"]["parse"]["fields"])
                self.assertEqual((row.get("publication_type"), row.get("volume"), row.get("issue"), row.get("pages"),
                                  row.get("container_title")), ("chapter", "3", "1", expected, "Container"))

    def test_bibtex_import_preserves_chapter_container_and_editor_roles(self):
        record, = project.parse_bibtex(r'''@incollection{key,
          title={A {Nested {Title}}}, author={First, A. and Second, B.},
          booktitle={Collected Essays}, editor={Editor, E. and {Research and Development Group}},
          year={2024}, publisher={A \& B Press}, volume={2}, number={4},
          pages={10--24}, isbn={978-1}, doi={10.1234/chapter}}''')
        self.assertEqual(record["title"], "A Nested Title")
        self.assertEqual(record["authors"], ["First, A.", "Second, B."])
        for field, value in (("publication_type", "chapter"), ("container_title", "Collected Essays"),
                             ("publisher", "A & B Press"), ("volume", "2"), ("issue", "4"),
                             ("pages", "10--24"), ("isbn", "978-1"),
                             ("editors", ["Editor, E.", "Research and Development Group"])):
            self.assertEqual(record.get(field), value, field)

    def test_bibtex_thesis_degree_is_known_only_when_source_says_so(self):
        records = project.parse_bibtex('''@phdthesis{x,title={Doctoral work},school={University}}
          @mastersthesis{y,title={Masters work},school={College}}
          @thesis{z,title={Unspecified thesis},institution={Institute}}
          @techreport{r,title={Report},institution={Lab},type={Working paper},number={TR-5}}''')
        self.assertEqual([r.get("publication_type") for r in records], ["thesis", "thesis", "thesis", "report"])
        self.assertEqual([r.get("genre") for r in records], ["PhD thesis", "Master's thesis", None, "Working paper"])
        self.assertEqual([r.get("institution") for r in records], ["University", "College", "Institute", "Lab"])
        self.assertEqual(records[3].get("number"), "TR-5")

    def test_ris_import_keeps_editors_out_of_byline_and_book_isbn(self):
        record, = project.parse_ris("TY  - CHAP\nTI  - Chapter\nAU  - Author, A.\nA2  - Editor, E.\n"
                                    "ED  - Second Editor\nT2  - Book\nPB  - Press\nVL  - 2\nIS  - 1\n"
                                    "SP  - 12\nEP  - 28\nSN  - 978-1\nER  -\n")
        self.assertEqual(record["authors"], ["Author, A."])
        self.assertEqual(record.get("editors"), ["Editor, E.", "Second Editor"])
        for field, value in (("publication_type", "chapter"), ("container_title", "Book"),
                             ("publisher", "Press"), ("volume", "2"), ("issue", "1"),
                             ("pages", "12-28"), ("isbn", "978-1")):
            self.assertEqual(record.get(field), value, field)
        self.assertFalse(record["issn"])

    def test_csl_import_preserves_rich_fields_and_editor_only_book(self):
        record, = project.parse_json(json.dumps({"type": "chapter", "title": "Chapter", "volume": "3",
                                                 "issue": "2", "page": "12-20", "publisher": "Press",
                                                 "container-title": "Book", "ISBN": "978-1",
                                                 "editor": [{"family": "Costa", "given": "Ana"},
                                                            {"literal": "Research Group"}]}))
        self.assertEqual(record["authors"], [])
        self.assertEqual(record.get("editors"), ["Costa, Ana", "Research Group"])
        self.assertEqual({field: record.get(field) for field in ("publication_type", "volume", "issue", "pages",
                                                                "publisher", "container_title", "isbn")},
                         {"publication_type": "chapter", "volume": "3", "issue": "2", "pages": "12-20",
                          "publisher": "Press", "container_title": "Book", "isbn": "978-1"})

    def test_csv_import_and_export_preserve_rich_fields_and_ordered_editors(self):
        paper = project.norm_rec({"title": "Edited work", "publication_type": "book", "volume": "I",
                                  "publisher": "A, B & Co", "isbn": "978-1", "pages": "xii, 200",
                                  "editors": ["Research and Development; Group", "García, Ana"],
                                  "container_title": "Collection", "institution": "Institute",
                                  "genre": "Memo", "number": "R-2", "issue": "Suppl."})
        path = self.directory / "refs.csv"
        librarian.write_csv([paper], path)
        restored, = project.parse_records(path)
        expected = {"publication_type": "book", "volume": "I", "publisher": "A, B & Co", "isbn": "978-1",
                    "pages": "xii, 200", "editors": ["Research and Development; Group", "García, Ana"],
                    "container_title": "Collection", "institution": "Institute", "genre": "Memo",
                    "number": "R-2", "issue": "Suppl."}
        for field, value in expected.items():
            self.assertEqual(restored.get(field), value, field)

    def test_bibtex_and_csl_choose_types_without_inventing_a_thesis_degree(self):
        records = [project.norm_rec({"title": kind, "publication_type": kind}) for kind in
                   ("book", "chapter", "paper-conference", "proceedings", "report", "thesis", "local-map")]
        bib = self.directory / "refs.bib"
        csl = self.directory / "refs.json"
        librarian.write_bibtex(records, bib)
        librarian.write_csl(records, csl)
        self.assertEqual([kind for kind, _ in project._bib_entries(bib.read_text())],
                         ["book", "incollection", "inproceedings", "proceedings", "techreport", "misc", "misc"])
        self.assertEqual([item["type"] for item in json.loads(csl.read_text())],
                         ["book", "chapter", "paper-conference", "book", "report", "thesis", "document"])
        self.assertNotIn("phdthesis", bib.read_text())
        self.assertNotIn("mastersthesis", bib.read_text())
        self.assertEqual([r.get("publication_type") for r in project.parse_records(bib)],
                         ["book", "chapter", "paper-conference", "proceedings", "report", "thesis", "local-map"])
        self.assertEqual([r.get("publication_type") for r in project.parse_records(csl)],
                         ["book", "chapter", "paper-conference", "proceedings", "report", "thesis", "local-map"])

    def test_rich_export_roundtrips_escaped_text_and_editor_only_records(self):
        record = project.norm_rec({"title": r"A {book} & 10% \ sample", "publication_type": "chapter",
                                   "year": "2024", "container_title": r"A {collection} & essays",
                                   "publisher": r"A_# & B {Press}", "volume": "II", "issue": "2",
                                   "pages": "a1--a7", "isbn": "978-1",
                                   "editors": [r"Research and Development {Group}", "Costa, Ana"],
                                   "abstract": r"{Evidence} & \ text", "doi": "10.1234/metadata"})
        for extension, writer in (("bib", librarian.write_bibtex), ("json", librarian.write_csl),
                                  ("ris", librarian.write_ris)):
            with self.subTest(extension=extension):
                path = self.directory / ("rich." + extension)
                writer([record], path)
                restored, = project.parse_records(path)
                for field in ("title", "publication_type", "year", "container_title", "publisher", "volume",
                              "issue", "pages", "isbn", "editors", "authors", "abstract", "doi"):
                    self.assertEqual(restored.get(field), record.get(field), field)

    def test_csl_thesis_and_report_preserve_institution_and_explicit_genre(self):
        records = [project.norm_rec({"title": kind, "publication_type": kind, "institution": "University",
                                     "genre": "Technical memorandum", "number": "T-4"})
                   for kind in ("thesis", "report")]
        path = self.directory / "refs.json"
        librarian.write_csl(records, path)
        for item in json.loads(path.read_text()):
            self.assertEqual(item.get("publisher"), "University")
            self.assertEqual(item.get("genre"), "Technical memorandum")
            self.assertEqual(item.get("number"), "T-4")
        for record in project.parse_records(path):
            self.assertEqual(record.get("institution"), "University")
            self.assertEqual(record.get("genre"), "Technical memorandum")

    def test_merge_fills_missing_metadata_without_overwriting_or_hiding_disagreements(self):
        records = [{"doi": "10.1234/shared", "title": "Book", "publication_type": "book", "volume": "1",
                    "backend": "first", "member": "a", "authors": ["A", "B"]},
                   {"doi": "10.1234/shared", "title": "Book", "publication_type": "book", "volume": "2",
                    "publisher": "Press", "editors": ["E", "F"], "backend": "second", "member": "b"}]
        merged, = project.merge(records)
        self.assertEqual((merged.get("volume"), merged.get("publisher"), merged.get("editors")),
                         ("1", "Press", ["E", "F"]))
        self.assertEqual(merged.get("bibliography_conflicts", {}).get("volume"),
                         [{"value": "1", "source": "first@a"}, {"value": "2", "source": "second@b"}])
        self.assertEqual(merged["authors"], ["A", "B"])
        self.assertEqual(records[0]["volume"], "1")
        self.assertNotIn("publisher", records[0])

    def test_merging_a_previous_merge_retains_the_actual_metadata_source(self):
        first, = project.merge([{"doi": "10.1234/shared", "title": "Book", "backend": "a", "member": "1"},
                                {"doi": "10.1234/shared", "publisher": "Press", "backend": "b", "member": "2"}])
        merged, = project.merge([first, {"doi": "10.1234/shared", "publisher": "Other Press", "backend": "c", "member": "3"}])
        self.assertEqual(merged.get("bibliography_conflicts", {}).get("publisher"),
                         [{"value": "Press", "source": "b@2"}, {"value": "Other Press", "source": "c@3"}])

    def test_richer_metadata_does_not_change_record_identity(self):
        old = {"title": "Shared work", "year": "2024", "authors": ["Costa, Ana", "Lee, Mei"]}
        rich = project.norm_rec(dict(old, publication_type="book", publisher="Press", isbn="978-1",
                                     editors=["Third Person"]))
        self.assertEqual(project.rec_key(rich), project.rec_key(old))
        self.assertNotEqual(project.rec_key(rich), project.rec_key(dict(rich, authors=list(reversed(old["authors"])))))

    def test_minimal_legacy_exports_keep_existing_fallbacks(self):
        records = [project.norm_rec({"title": "Journal item", "journal": "Journal"}),
                   project.norm_rec({"title": "Preprint", "journal": "arXiv preprint"}),
                   project.norm_rec({"title": "Unknown"})]
        bib = self.directory / "legacy.bib"
        csl = self.directory / "legacy.json"
        librarian.write_bibtex(records, bib)
        librarian.write_csl(records, csl)
        self.assertEqual([kind for kind, _ in project._bib_entries(bib.read_text())], ["article", "misc", "misc"])
        self.assertEqual([item["type"] for item in json.loads(csl.read_text())],
                         ["article-journal", "article", "article-journal"])

    def test_explicit_generic_article_does_not_claim_unpublished_status(self):
        path = self.directory / "generic.ris"
        librarian.write_ris([project.norm_rec({"title": "Article", "publication_type": "article"})], path)
        self.assertIn("TY  - GEN\n", path.read_text())
        self.assertNotIn("UNPB", path.read_text())
        record, = project.parse_records(path)
        self.assertEqual(record.get("publication_type"), "article")

    def test_legacy_replay_allows_new_optional_evidence_without_ignoring_saved_changes(self):
        saved = project.norm_rec({"title": "Legacy book", "doi": "10.1234/legacy"})
        parsed = dict(saved, publication_type="book", publisher="Press", editors=["Editor"])
        self.assertTrue(project._matches_replay([saved], [parsed], self.directory))
        self.assertEqual(parsed.get("publisher"), "Press")
        self.assertFalse(project._matches_replay([dict(saved, publisher="Other Press")], [parsed], self.directory))
        self.assertFalse(project._matches_replay([dict(saved, doi="10.1234/wrong")], [parsed], self.directory))

    def test_checksummed_old_import_reads_without_rewriting_content(self):
        source = self.directory / "source.ris"
        source.write_text("TY  - BOOK\nTI  - Older book\nPB  - Press\nER  -\n")
        out = self.directory / "lit"
        imported = project.ingest(out, [source], name="old")
        archive = out / "manual" / imported["import_id"]
        legacy = project.norm_rec({"title": "Older book", "backend": "manual:old", "block": ""})
        # This fixture represents bytes/checksum produced before optional metadata existed.
        records = project.read_json(archive / "records.json", [])
        for field in ("publication_type", "publisher"):
            records[0].pop(field, None)
        self.assertEqual(records[0]["title"], legacy["title"])
        project.write_json(archive / "records.json", records)
        imported["records_sha256"] = project._records_sha256(records)
        project.write_json(archive / "source.json", imported)
        before = (archive / "records.json").read_bytes()
        restored = project.member_records(project.members(out)[0])
        self.assertEqual(restored[0]["title"], "Older book")
        self.assertNotIn("publication_type", restored[0])
        self.assertEqual((archive / "records.json").read_bytes(), before)

    def test_bibtex_abstract_line_breaks_and_literal_escapes_survive(self):
        path = self.directory / "escaped.bib"
        record = project.norm_rec({"title": "Record", "abstract": "First {line}.\n\nSecond \\textbackslash{} & ^ line."})
        librarian.write_bibtex([record], path)
        restored, = project.parse_records(path)
        self.assertEqual(restored["abstract"], "First {line}.\n\nSecond \\textbackslash{} & ^ line.")

    def test_bibtex_physical_newlines_normalize_without_changing_archived_input(self):
        path = self.directory / "physical-newlines.bib"
        record = project.norm_rec({"title": "A {chapter}", "publication_type": "chapter",
                                   "authors": ["Jones, A"], "editors": ["Lee, Mei"], "year": "2024",
                                   "journal": "Collection", "container_title": "Collection", "volume": "II",
                                   "issue": "Supplement A", "pages": "e12--e19", "publisher": "A & B Press",
                                   "isbn": "978-1", "issn": "1234-5678", "institution": "Institute",
                                   "genre": "Memo", "number": "R-4", "doi": "10.1234/newlines",
                                   "url": "https://example.org/paper",
                                   "abstract": "First {line}.\n\nSecond \\textbackslash{} & ^ line."})
        librarian.write_bibtex([record], path)
        text = path.read_text(encoding="utf-8")
        for ending in ("\r\n", "\r"):
            with self.subTest(ending=repr(ending)):
                data = text.replace("\n", ending).encode("utf-8")
                path.write_bytes(data)
                restored, = project.parse_records(path)
                for field, expected in record.items():
                    self.assertEqual(restored.get(field), expected, field)
                out = self.directory / ("crlf" if ending == "\r\n" else "cr")
                with self.assertLogs("project", "WARNING") as messages:
                    source = project.ingest(out, [path], who="Reviewer", reason="Import physical newlines")
                self.assertIn("ISSN check digit mismatch", " ".join(messages.output))
                archive = out / "manual" / source["import_id"]
                self.assertEqual((archive / source["inputs"][0]["path"]).read_bytes(), data)
                archived, = project.member_records(project.members(out)[0])
                self.assertEqual(archived["abstract"], "First {line}.\n\nSecond \\textbackslash{} & ^ line.")

    def test_bibtex_external_escaped_brace_does_not_swallow_the_next_entry(self):
        records = project.parse_bibtex(r'''@book{one,title={Left \{ brace},publisher={Press}}
            @book{two,title={Right \} brace},publisher={Second Press}}''')
        self.assertEqual([r["title"] for r in records], ["Left { brace", "Right } brace"])
        self.assertEqual([r.get("publisher") for r in records], ["Press", "Second Press"])

    def test_ris_bibliography_extension_cannot_replace_identity_fields(self):
        record, = project.parse_ris('TY  - RPRT\nTI  - Source title\nDO  - 10.1234/source\n'
                                    'N1  - librarian:{"doi":"10.1234/note", "title":"Note title", "institution":"Lab"}\nER  -\n')
        self.assertEqual(record["doi"], "10.1234/source")
        self.assertEqual(record["title"], "Source title")
        self.assertEqual(record.get("institution"), "Lab")

    def test_csv_writer_accepts_a_single_pass_iterator(self):
        path = self.directory / "iterator.csv"
        librarian.write_csv(iter([project.norm_rec({"title": "Book", "publication_type": "book"})]), path)
        records = project.parse_records(path)
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual((record["title"], record.get("publication_type")), ("Book", "book"))

    def test_lone_search_script_can_normalize_and_export_actual_rich_records(self):
        script = self.directory / "litscan.py"
        script.write_bytes((ROOT / "librarian.py").read_bytes())
        runner = '''
import runpy, sys
from pathlib import Path
lib = runpy.run_path(sys.argv[1])
record = lib["_json_record"]({"title": "Book", "kind": "book", "eds": ["Editor"]},
                             {"title": "title", "publication_type": "kind", "editors": "eds"})
for format, name in (("bibtex", "book.bib"), ("csl", "book.json"), ("csv", "book.csv"), ("ris", "book.ris")):
    lib["write_" + format]([record], Path(name))
'''
        result = subprocess.run([sys.executable, "-I", "-c", runner, str(script)], cwd=self.directory,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("book.bib", "book.json", "book.csv", "book.ris"):
            record, = project.parse_records(self.directory / name)
            self.assertEqual((record["title"], record.get("publication_type"), record.get("editors")),
                             ("Book", "book", ["Editor"]))

    def test_ris_book_roundtrip_retains_issn_without_inventing_isbn_and_keeps_series(self):
        record = project.norm_rec({"title": "Book", "publication_type": "book", "issn": "1234-5678",
                                   "container_title": "A series"})
        path = self.directory / "series.ris"
        librarian.write_ris([record], path)
        restored, = project.parse_records(path)
        self.assertEqual(restored.get("issn"), "1234-5678")
        self.assertFalse(restored.get("isbn"))
        self.assertEqual(restored.get("container_title"), "A series")

    def test_bibtex_keeps_container_issue_and_native_number_distinct(self):
        record = project.norm_rec({"title": "Study", "publication_type": "article-journal",
                                   "container_title": "Studies", "issue": "2", "number": "R-6"})
        path = self.directory / "number.bib"
        librarian.write_bibtex([record], path)
        restored, = project.parse_records(path)
        self.assertEqual((restored.get("container_title"), restored.get("issue"), restored.get("number")),
                         ("Studies", "2", "R-6"))
        self.assertEqual(path.read_text().count("  number ="), 1)

    def test_csl_roundtrip_preserves_particles_and_literal_editor_identity(self):
        source = {"type": "book", "title": "Source", "issued": {"date-parts": [[2024]]},
                  "author": [{"family": "Beethoven", "given": "Ludwig", "dropping-particle": "van"}],
                  "editor": [{"literal": "National Library, Research Division"}]}
        record, = project.parse_json(json.dumps(source))
        self.assertEqual(record["authors"], ["Beethoven, Ludwig van"])
        self.assertEqual(record.get("editors"), ["National Library, Research Division"])
        for suffix, writer in (("json", librarian.write_csl), ("csv", librarian.write_csv),
                               ("bib", librarian.write_bibtex), ("ris", librarian.write_ris)):
            with self.subTest(suffix=suffix):
                path = self.directory / ("names." + suffix)
                writer([record], path)
                restored, = project.parse_records(path)
                output = self.directory / "names-back.json"
                librarian.write_csl([restored], output)
                item, = json.loads(output.read_text())
                self.assertEqual(item.get("author"), source["author"])
                self.assertEqual(item.get("editor"), source["editor"])
                self.assertEqual(project.rec_key(restored), project.rec_key(record))

    def test_crossref_named_organizations_are_authors_and_editors_with_literal_identity(self):
        row = librarian._json_record({"title": ["Resource"], "type": "edited-book",
                                      "author": [{"name": "Council for Science"}],
                                      "editor": [{"name": "National Library, Research Division"}]},
                                     librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        self.assertEqual(row["authors"], ["Council for Science"])
        self.assertEqual(row.get("editors"), ["National Library, Research Division"])
        path = self.directory / "corporate.json"
        librarian.write_csl([row], path)
        item, = json.loads(path.read_text())
        self.assertEqual(item.get("author"), [{"literal": "Council for Science"}])
        self.assertEqual(item.get("editor"), [{"literal": "National Library, Research Division"}])

    def test_crossref_structured_name_roundtrip_keeps_original_display_identity(self):
        row = librarian._json_record({"title": ["Work"], "issued": {"date-parts": [[2024]]},
                                      "author": [{"given": "Ana", "family": "Costa"}]},
                                     librarian.DEFAULT_BACKENDS["crossref"]["parse"]["fields"])
        path = self.directory / "crossref.json"
        librarian.write_csl([row], path)
        restored, = project.parse_records(path)
        self.assertEqual(restored["authors"], ["Ana Costa"])
        self.assertEqual(project.rec_key(restored), project.rec_key(row))
        self.assertEqual(json.loads(path.read_text())[0]["author"], [{"given": "Ana", "family": "Costa"}])

    def test_corrected_display_names_do_not_reuse_stale_name_identity(self):
        row, = project.parse_json(json.dumps({"title": "Work", "author": [{"literal": "Original Organization"}]}))
        row["authors"] = ["Corrected Organization"]
        for suffix, writer in (("json", librarian.write_csl), ("bib", librarian.write_bibtex),
                               ("ris", librarian.write_ris), ("csv", librarian.write_csv)):
            with self.subTest(suffix=suffix):
                path = self.directory / ("corrected." + suffix)
                writer([row], path)
                try:
                    restored = project.parse_records(path)
                except ValueError as error:
                    self.fail(f"corrected export retained stale structured identity: {error}")
                self.assertEqual(restored[0]["authors"], ["Corrected Organization"])
                output = self.directory / "corrected-csl.json"
                librarian.write_csl(restored, output)
                self.assertEqual(json.loads(output.read_text())[0]["author"], [{"literal": "Corrected Organization"}])

    def test_structured_name_validation_and_merge_keep_the_chosen_byline(self):
        bad = self.directory / "bad-names.json"
        for details in ([{"display": "A", "literal": 3}], [{"display": "Different", "literal": "Different"}], {}):
            with self.subTest(details=details):
                bad.write_text(json.dumps([{"title": "Work", "authors": ["A"], "author_names": details}]))
                with self.assertRaises(ValueError):
                    project.parse_records(bad)
        incoming, = project.parse_json(json.dumps({"title": "Work", "DOI": "10.1234/names",
                                                   "author": [{"family": "Costa", "given": "Ana"}]}))
        merged, = project.merge([{"title": "Work", "doi": "10.1234/names", "authors": ["Unknown legacy name"]}, incoming])
        self.assertEqual(merged["authors"], ["Unknown legacy name"])
        self.assertNotIn("author_names", merged)


if __name__ == "__main__":
    unittest.main()
