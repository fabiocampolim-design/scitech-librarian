# Bibliography metadata

Librarian retains supplied publication types and citation fields through record
normalization, supported imports, merging and bibliography exports. Metadata is
evidence from a source, rather than a correction to that source. No bibliography
field establishes screening eligibility, publication status, or retraction status.

## Optional record fields

The existing title, ordered `authors`, year, DOI, journal, URL, abstract and ISSN
fields keep their meanings. These additional fields are optional; normalization
does not add empty fields to older records.

| Field | Value and meaning |
| --- | --- |
| `publication_type` | Text: `article-journal`, `article`, `book`, `chapter`, `paper-conference`, `proceedings`, `report`, `thesis`, or `document`. Recognized source aliases are normalized; an unfamiliar source label is retained verbatim. |
| `container_title` | Text: a containing book, proceedings volume or other source container. Older `journal` values remain available for compatibility. |
| `volume`, `issue`, `pages` | Text, preserving labels, supplements, electronic locators, Roman numerals and supplied page-range punctuation. Integer labels are converted to text during normalization. |
| `publisher` | Text naming the publisher supplied by the source. |
| `isbn` | Text containing the supplied ISBN. It is separate from the existing `issn` field. |
| `editors` | An ordered list of names, separate from `authors`. Editor-only publications retain an empty author list. |
| `author_names`, `editor_names` | Optional ordered name snapshots. Each object stores `display` matching the corresponding author/editor string, plus the source's CSL `literal` or structured name parts and name flags. These retain source identity without changing the existing display byline. |
| `institution` | Text naming the issuing institution or thesis school when supplied. |
| `genre` | The supplied thesis/report description or other explicit subtype. |
| `number` | A supplied report/thesis identifier, separate from journal issue. |
| `bibliography_evidence` | Merged metadata observations, grouped by field. Each observation is `{"value": ..., "source": "backend@member"}`. |
| `bibliography_conflicts` | The same observation structure for fields with differing supplied values. |

Names retain their source order. CSL names with explicit family and given parts
can be represented as `Family, Given`; both dropping and non-dropping particles
are retained, together with the original structured name. Source literal names
remain literal, including organizational names containing commas. Older records
without source name snapshots retain the exporter's established comma-name
convention. A thesis degree
is retained only when explicit in the source, including a BibTeX `phdthesis` or
`mastersthesis` entry.

Metadata does not participate in record identity. DOI matching and the existing
full title/year/ordered-author rules are unchanged. Editors are never substituted
for missing authors to manufacture a match.

## Imports and provider responses

- Native JSON preserves the optional fields and merged evidence maps.
- CSL-JSON reads type, container, volume, issue, page, publisher, ISBN, ISSN,
  editor, genre and number. Source author/editor objects retain particles,
  suffixes, literal identity and name flags. For theses and reports, CSL's publisher variable
  supplies the institution. Namespaced export metadata preserves a separately
  supplied publisher and institution when both exist.
- BibTeX reads article, book, collection/chapter, proceedings, conference paper,
  report and thesis entries, retaining volume, number, pages, publisher,
  booktitle, ISBN, editor, school/institution and type. `number` supplies issue
  for ordinary entries and the report/thesis number for those types. Nested
  braced text and braced organizational names are supported. The parser decodes
  the literal escapes emitted by Librarian; it is not a full TeX interpreter
  and does not expand BibTeX string macros or concatenated expressions.
- RIS reads publication type, editors (`A2`/`ED`), container (`T2`/`BT`), volume,
  issue, pagination, publisher and genre. `AU`/`A1` are authors. `T2`/`BT`
  retains a container or series for every publication type. An `SN` value with
  the form of an ISSN or ISBN retains that identifier kind. For ambiguous labels,
  book/chapter/proceedings types supply the ISBN fallback and other types supply
  ISSN. Native exports retain exact identifier kinds in a namespaced note when
  the ordinary tags could lose the distinction. This does not validate ISBN/ISSN
  check digits or establish an edition match.
- CSV reads the optional field names, common aliases such as `booktitle`,
  `document type` and `school`, ordered `editors_json`, and structured-name
  `author_names_json`/`editor_names_json`. Rich CSV exports add
  those columns; legacy records retain the existing CSV header. JSON name
  columns preserve organizations containing punctuation or the word “and”.

Crossref's built-in mapping retains its supplied type, container, volume, issue,
page, publisher, first ISBN and ordered author/editor name evidence. Crossref
organizations supplied as `name` or `literal` stay literal. OpenAlex's mapping retains its
type, container, volume, issue and supplied first/last page labels. A first page
without a last page remains a single supplied label. An institutional owner of
an OpenAlex source is not assumed to be its publisher. Other provider overlays
can map the optional field names in their `parse.fields` configuration. Provider
selection and acquisition limits are unchanged.

## Export types and interchange limits

| Record type | BibTeX | CSL-JSON | RIS |
| --- | --- | --- | --- |
| Journal article | `article` | `article-journal` | `JOUR` |
| Generic article | `misc` | `article` | `GEN` |
| Book | `book` | `book` | `BOOK` |
| Chapter | `incollection` | `chapter` | `CHAP` |
| Conference paper | `inproceedings` | `paper-conference` | `CPAPER` |
| Proceedings volume | `proceedings` | `book` | `CONF` |
| Report | `techreport` | `report` | `RPRT` |
| Thesis | `misc`, or an explicitly supported degree type | `thesis` | `THES` |
| Unrecognized type | `misc` | `document` | `GEN` |

An unspecified thesis exports as BibTeX `misc`; Librarian does not assume a PhD
or master's degree. The exact explicit `PhD thesis` and `Master's thesis` genres
enable `phdthesis` and `mastersthesis`, respectively. Legacy records without a
publication type retain the existing venue/preprint fallbacks.

Some interchange formats cannot distinguish all native fields. BibTeX's
`librarian_*` fields, CSL's `custom.librarian` object and RIS's `N1` note beginning
`librarian:` retain otherwise lossy native information, such as proceedings
versus a generic book, unfamiliar types, distinct institutions/publishers, and
structured/literal name snapshots. BibTeX exports at most one ordinary `number`
field: issue for ordinary publications, or report/thesis number for those types.
A separate native number/issue and explicit container are retained in extension
fields when needed. Source name snapshots also preserve the original display
byline when CSL's structured rendering would otherwise change record identity.
Citation software can ignore these extensions and still consume the ordinary
fields. Removing the extensions can lose those distinctions when reimporting.
The RIS extension is restricted to bibliography fields and cannot replace a
record's title, DOI or authors.

Native JSON archives retain metadata observations and conflicts. Citation
exports present the selected fields; they are not substitutes for the archived
originals or native provenance. The schema currently retains one ISBN rather
than a complete list of ISBN editions. Malformed or unsupported metadata remains
an import/provider diagnostic rather than an inferred citation field.

## Merging and old archives

Merging fills missing fields and keeps the first supplied nonempty value when
sources disagree. Ordered editor lists are kept intact rather than combined
into an invented order. Structured names can fill missing evidence only when
their snapshots match the chosen ordered byline. Import validation rejects
misaligned snapshots; exports of corrected display names discard stale snapshots
rather than reusing their old identity. `bibliography_conflicts` exposes disagreements, and
`bibliography_evidence` retains their actual source tags across repeated merges.
For older already-merged records that cannot attribute a field to one member,
the observation's source is `unknown`.

Checksums still cover the full ordered saved record content. Reading an older
checksummed archive does not rewrite it or add newly recoverable fields. For
older archives verified by reparsing their originals, newly supported optional
fields absent from the saved rows do not create a false disagreement. A field
that was saved still has to match. A parser correction affecting an existing
author list, such as recognizing RIS `A2` as an editor, can require review and
an attributed replacement import. Use `project.py ingest --supersedes ID` to
recover richer metadata into a new archive while preserving the earlier one.

The normalization helpers stay bundled in `librarian.py`; `bibliography.py`
provides their shared interface to project imports. A lone copy of the search
script can still normalize and export actual records without companion modules.

## Offline verification

`tests/test_project_bibliography.py` exercises rich imports and round trips,
literal escaping and names, editor-only records, type fallbacks, source conflicts,
repeat merging, identity stability, legacy replay/checksums and the lone-script
export path. The existing import-integrity and acquisition suites cover the
surrounding archive and provider workflows. All fixtures are synthetic; no live
research query is required.
