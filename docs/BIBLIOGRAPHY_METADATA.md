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
| `publication_type_raw` | Original display label for a normalized alias, such as Scopus `Review` or RIS `EJOUR`. |
| `year_raw` | Unresolved publication date. Manual imports keep the supplied text, or serialized CSL date parts, and log the input file and row. |
| `invalid_ris_dates` | Ordered observations of nonempty unusable RIS date values. Each item contains the original tag (`PY`, `Y1` or `DA`) and its text `value`. These observations can coexist with a usable publication year. |
| `issns` | Ordered distinct ISSN labels supplied together by one source, including the first label stored in `issn`. Present when multiple labels were supplied. |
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
  braced text and braced organizational names are supported. Entries can use
  braces or parentheses. Percent-line comments between fields and entries,
  delimited `@comment` blocks and single-literal preambles are skipped. A
  preamble must enclose its entire quoted or braced literal before its closing
  delimiter. Other preamble expressions produce an import error. Supported values are
  braced or quoted literals and bare nonnegative integers. Expand string macros
  and concatenations to literals before import. Invalid delimiters, repeated
  fields, string declarations and unsupported expressions produce an import error.
  Text decoding supports common accents (such as acute, umlaut and cedilla),
  letter commands such as `\ss` and `\ae`, and grouped text styling such as
  `\emph{...}` and `\textit{...}`. Unknown alphabetic commands produce an
  error. TeX commands are never executed.
- RIS reads publication type, editors (`A2`/`ED`), container (`T2`/`BT`), volume,
  issue, pagination, publisher and genre. `AU`/`A1` are authors. `T2`/`BT`
  retains a container or series for every publication type. An `SN` value with
  the form of an ISSN or ISBN retains that identifier kind. For ambiguous labels,
  book/chapter/proceedings types supply the ISBN fallback and other types supply
  ISSN. Native exports retain exact identifier kinds in a namespaced note when
  the ordinary tags could lose the distinction. This does not validate ISBN/ISSN
  check digits for matching or establish an edition match. Repeated ISSN tags
  retain source order. Separated paragraphs in `AB`/`N2` survive import and
  export. Every emitted tag indents its physical continuation lines. Single
  continuation lines are joined with spaces on import. Multiline ISSN/ISBN
  labels also carry their exact text in the restricted namespaced note. Full
  journal tags (`JF`, `JO`) take precedence over abbreviated tags (`JA`, `J9`).
  The first usable year is selected in `PY`, `Y1`, `DA` priority order,
  including repeated values of each tag. Each invalid date observation is
  retained and diagnosed. A tag outside a `TY` through `ER` record produces
  an import error.
- CSV reads the optional field names, common aliases such as `booktitle`,
  `document type` and `school`, ordered `editors_json`, and structured-name
  `author_names_json`/`editor_names_json`. Rich CSV exports add
  those columns. Exports append an `abstract` or `issn` column when any row
  supplies the field. Rows with unusable RIS date observations also get an
  ordered JSON column named `invalid_ris_dates_json`. The basic header stays compatible for rows without
  additional metadata. Structured bylines preserve punctuation and “and”.
  Semicolons in plain author/editor cells delimit whole names. Without
  semicolons the legacy “and” separator applies. Spreadsheet applications can
  evaluate formula-like cell text. The writer warns once per affected CSV.
  Import its cells as text to retain the original values.

Manual imports recognize a four-digit year, year-first calendar dates with
hyphens or slashes, slash-separated day/month dates ending in a four-digit year,
RIS dates with empty trailing components, and English month names followed by
a year. CSL date ranges must have valid endpoints in the same year to supply
one publication year. When no usable publication date is available the year
remains empty.
An empty recognized export produces a warning and retains its observed row
count. A database hit count requires a separate observation. A DOI alone can
identify a usable record.

A source-supplied ISSN list, comma/semicolon-delimited field, repeated RIS
tag, or separate CSV ISSN and eISSN columns can supply related labels. The
first stays in the scalar `issn` for existing readers. Manual import warns
about malformed labels and check-digit mismatches and preserves the labels.
Automated runs summarize these diagnostics and unresolved publication years
by block and provider in `run.log`.
Multiple ISBN editions still require the original export.

The built-in Scopus mapping reads `subtypeDescription` and the whole
`prism:coverDate`. A valid supported date supplies its year and an unusable
date retains its original text in `year_raw`. Saved provider definitions
continue to specify the interpretation of their own responses.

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

Scopus-style `Article` and `Review` map to journal articles, `Conference Paper`
to conference papers, and RIS `EJOUR` to journal articles. The canonical CSL
`article` keeps its generic meaning. A BibTeX conference paper or chapter uses
`booktitle` for its container. An unknown type with a known venue retains the
venue in `journal`. BibTeX DOI and URL fields preserve ordinary URI punctuation,
including underscores and percent escapes, for BibTeX/BibLaTeX readers.
Literal braces and backslashes require Librarian's text escapes and have
reader-specific behavior. RIS writes one `SN` tag per ISSN. BibTeX, CSL-JSON
and CSV use a comma-separated ISSN field.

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

Merging keeps the identifiers and export container associated with the chosen
venue. Selecting a published venue in place of an arXiv label also selects
the published record's container or falls back to that venue. A source's
multi-identifier observation remains available in bibliography evidence even
when a different venue is selected. Conflicting sets stay separate. Venue
names alone cannot establish that identifiers from different records belong to
the same journal.

Merging fills missing fields and keeps the first supplied nonempty value when
sources disagree. Ordered editor lists are kept intact rather than combined
into an invented order. Structured names can fill missing evidence only when
their snapshots match the chosen ordered byline. Import validation rejects
misaligned snapshots; exports of corrected display names discard stale snapshots
rather than reusing their old identity. `bibliography_conflicts` exposes disagreements, and
`bibliography_evidence` retains their actual source tags across repeated merges.
For older already-merged records that cannot attribute a field to one member,
the observation's source is `unknown`.

New automated runs record `bibliography_version: 2` in `state.json` and
`meta.json`. Offline run recovery uses the recorded interpretation. Absence
selects the historical scalar ISSN and type/byline behavior. The worker
locking protocol and archive format keep their existing version numbers.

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

Automated archive state and metadata use `bibliography_version: 2` for the current interpretation of source-supported fields. Older archives without this marker retain their original interpretation on recovery. Archive layout and writer coordination have separate version fields. A missing or unsupported combination can prevent certification. Keep the archived files together. CSV fields can contain spreadsheet formulas as source text. Import untrusted columns as text before inspecting them in a spreadsheet.

An arXiv versioned URL and native identifier remain source evidence. A journal DOI can support an exact match. A first author or a preprint identifier alone cannot establish publication equivalence. Separate observations retain the bylines actually supplied.
