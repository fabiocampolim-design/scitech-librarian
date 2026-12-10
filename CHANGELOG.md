# Changelog

All notable changes to scitech-librarian. Dates are release dates.

## 3.7.1 - 2026-12-10

- Use CORE's canonical search URL so requests reach the provider with their authorization and client identity intact. Existing editable provider configurations should use `https://api.core.ac.uk/v3/search/works/` for CORE's `request.url`; keep archived provider definitions unchanged.

- Synchronize the vendored conformance checker with its canonical source.

## 3.7.0 - 2026-12-08

### Migration

- Select databases explicitly for searches and access checks, for example `librarian.py --selftest --backends arxiv`, or use the researcher's stored approval. Record changes with `project.py approve-backends NAME ... --who NAME --reason TEXT`. The same actor and reason are required for project decisions. Review agents need a recorded authorization.
- Keep explicit manual WoS search IDs with each RIS batch. Use `ingest --search-id ID` when multiple sessions are possible. Guided exports retain the editions, query and observed dates when supplied.
- Add a repeatable `--credential-host ENV=ORIGIN` grant for a custom endpoint or credential. PDF downloads default to public addresses. An initial `--allow-local-network` opt-in carries through a retry.
- After a regular search stops, `--recover-run RUN_ID` validates saved evidence offline. Legacy running archives need an attributed stopped-worker confirmation. Dates retain their recorded time zone when known. Unknown older offsets remain visible.
- New archives identify how the writer merged retrieved records. Recovery of a project-merged bibliography requires the compatible project companions. Recovery checks older unmarked bibliographies against the supported historical results before publishing.
- PDF retry manifests list the parent record numbers and portable PDF references for each current target. After a duplicate confirmation, several pending parent records can share one transfer.
- Acquisition totals retain the selected members, blocks and providers when filtering the bibliography. Screening requires observed evidence. A report receipt can include a UTF-8 companion for a PDF and now records the current renderer separately from the acquisition.
- Review corrections across identity groups preserve all superseded decisions. Read those projects with this release or later. Interchange preserves source-supported identifiers and names. PDF and DOI progress may refer to immutable recipes as well as full blobs. Keep the entire audit directory when moving a project.


- BibTeX imports normalize Windows and legacy Mac line endings while preserving paragraph breaks, literal backslashes and archived original bytes.

- Semantic Scholar requests share a local-user queue across endpoints, threads and processes, waiting 1.1 seconds after completion. HTTP retries use capped exponential delays and honor `Retry-After`; interrupted or invalid timing state blocks further calls until reviewed.
- Journal-metrics lookups try other source-supported ISSNs after an empty response or HTTP 404, retaining failures and stopping on other errors.
- Linked retries that enrich a paper’s metadata preserve its earlier screening, study and duplicate decisions. Conflicting matches stay separate.
- `project.py verify-dois` saves dated Crossref/OpenAlex metadata and correction/retraction observations, with notices paging and review-only DOI candidates. Provider failures and unknown status remain explicit; records and screening decisions are unchanged.
- `suggest-screening` saves researcher-authored rule suggestions and evidence; `sample-screening` creates deterministic review samples of exclusions or unmatched candidates without finalizing decisions or estimating recall.
- Bibliographic normalization and imports/exports retain publication types, containers, editors, volume/issue/pages, publisher and other source-supported fields, with provenance and conflict evidence. Books, chapters, proceedings, reports and theses use appropriate supported export types.
- Optional contacts can be overridden or suppressed per provider. Unpaywall has independent `UNPAYWALL_EMAIL` identification; the legacy `CONTACT_EMAIL` fallback remains supported. Contact/credential headers are not forwarded to redirect targets.
- `project.py download-pdfs` downloads saved positive OA PDF links with bounded streaming, structural checks, stable record/content filenames and verified cache reuse. Attributed manifests preserve per-URL failures and interrupted work; `--retry DOWNLOAD_ID` retries its unfinished scope without changing screening or PRISMA totals.
- `project.py snowball` follows one generation of OpenAlex or Semantic Scholar citation links from explicit seed DOIs. It archives each response, preserves seed/direction links on merged records, and reports citation-route totals separately. Interrupted acquisitions can publish their saved pages offline with `--publish SEARCH_ID`, without duplicate imports.
- IEEE Xplore metadata search is available as the optional `ieee` backend with `IEEE_API_KEY`. It uses Boolean queries, one-based pagination, complete returned author lists and the shared evidence, error and credential-redaction workflow. Existing project approvals are unchanged.
- CLI commands load companion modules from their installation under Python's safe-path and isolated modes. An automatic report import failure now returns a nonzero status while preserving the acquired records.
- `--retry-of RUN_ID` links a fresh attempt to a partial search. The project counts overlapping retrievals once and preserves each attempt's evidence.
- Project history records attributed decisions and corrections. It covers screening, agent authorization, reconciled totals, confirmed duplicates and links between publications from one study. Report receipts can restore cited outputs offline after a project changes or moves.
- Automated searches and manual exports accept `--exploratory`. Pilot evidence stays in the project archive and in first-discovery history. Formal project reports omit pilot hits and records.
- Project screening forms record the runs and imports their totals cover. PRISMA reports can now show confirmed screening counts after exclusions when the selected archives match.
- New search archives and exports mask credentials echoed in bibliographic fields and open-access links. A masked DOI is omitted from exports and open-access lookups.
- Scopus journal-metrics lookups by ISSN and title now send `SCOPUS_INSTTOKEN` when configured, using the same authentication as Scopus literature searches.
- Venue tables count papers by journal ISSN, including known print and electronic ISSNs for the same journal. Papers with an ambiguous journal name stay unrated in reports and metric filters.
- Searches retain usable evidence when optional open-access lookup fails. Access checks use the selected providers and explain possible credential, entitlement and institutional VPN problems.
- Imports validate bibliographic fields before publication. CSL-JSON and RIS round-trips preserve identity, and duplicate references retain corroborating bibliographic and open-access information.
- Per-source and combined RIS exports preserve each record’s journal ISSN when supplied. BibTeX exports now include available abstracts and retain their text on re-import.
- Manual imports checksum their parsed records. Project reports flag discrepancies and leave affected record totals unknown. Open-access updates validate the records before lookup and preserve verification across interrupted writes.
- Project drafts identify damaged evidence, distinguish cross-route duplicates and flag contradictory screening totals. Multi-year JCR imports and SJR values keep their source and year.

- Each manual import preserves its original files under a permanent action ID. Explicitly linked imports of an identical export from one search count once in retrieval totals.
- Project updates report first discoveries across archived searches and imports. A previously seen reference still contributes to retrieval totals when a later search finds it again.
- Restored the single-run and project PRISMA figures to all five README editions, with a guide to interpreting their counts.

- Shortened the README and researcher’s manual in all five languages. The command
  reference now holds the full option list.

- Automated searches reserve unique archive directories. The count history records
  the full run ID and can be recovered offline with `--publish-history RUN_DIR`.
  Existing timestamp-only archives remain readable.
- Reports compare counts with strictly earlier runs. The researcher and agent guides
  now describe provider retrieval order and use tested project commands.

## 3.6.1 - 2026-09-07

- **The `wos` backend has now been run against a real key.** It shipped in
  3.0 and had never been exercised: no Web of Science Starter key existed
  until Clarivate issued one. `--selftest` reports all ten sources reachable
  — openalex, arxiv, inspire, semanticscholar, crossref, core, ads, scopus,
  wos, unpaywall — and a three-block run returned 85 / 121 / 946 hits with
  records, DOIs and RIS export. The generated nested form,
  `TS=((a OR b) AND (c OR d))`, is accepted by the Starter API; the tool's
  own hint that Starter rejects complex queries describes the auth error,
  not this grammar. No code change: the backend worked as written.
- CI actions bumped by Dependabot, which the 3.6.0 `dependabot.yml` set
  running: `actions/checkout` v4 → v7, `actions/setup-python` v5 → v7.
- **`samples/` regenerated with 3.6.0** (run of 2026-09-07). They had been
  built across 3.2 and 3.2.2 and were four releases behind. For the four
  blocks in `queries.example.json`, the three CC0 databases reported 5,722 hits.
  Librarian retrieved 1,325 records. The venue filter removed 36, leaving
  1,289 records before deduplication. Removing 59 duplicates left 1,230 unique
  records for screening. The `simple`, `intermediate` and `full` PDFs have 6,
  69 and 434 pages respectively, with journal metrics on file for 448 venues.
  The six page screenshots were re-rendered from the new PDFs.
- **The project sample's manual source is now a real reference list.** It is
  eight entries from the bibliography of doi:10.1021/acs.energyfuels.1c02190
  (*Mini-Review on Efficiency and Stability of Perovskite Solar Cells with
  Spiro-OMeTAD Hole Transport Layer*, Energy & Fuels 2021), read from
  OpenAlex; the review's DOI is in the ingested source's provenance and in
  the README. All eight are new to the search, which is what citation
  searching is for.
- The samples carry no Diagnostics section, and the README says why: nothing
  is wrong with that run. Every database answers, and the one block that
  returns zero everywhere is the novelty-check example.
- New guard: the version the README claims produced the samples must equal
  the version the sample reports carry. The 3.6.0 review found the README
  naming one version for a set built across two.

## 3.6.0 - 2026-09-06

- **The run diagnoses itself.** A zero is only evidence if the database was
  actually asked, and until now a failed call was one word in the counts
  table (`ERR`) with no cause. Every failure is now classified where it
  happens -- `auth` (401/403), `rate` (429), `query` (400/422), `server`
  (5xx), `network`, `config` -- archived with its HTTP code in the run's new
  `errors.json`, and turned into a plain statement of what went wrong and
  what to do about it. The findings are printed under `DIAGNOSIS` at the end
  of the run and open every report as a **Diagnostics** section, placed
  before the counts and translated into the report language.
- **Four things it detects**: calls refused as unauthorised, named as a
  credential or an entitlement problem and not as a query problem (on Scopus,
  usually the institutional VPN); a database that answered in the previous
  run and answers nothing now, caught by comparing `counts_history.csv`; a
  database returning 0 on every block while the others find records; and a
  block that several *healthy* databases return exactly 0 for -- which is the
  query vocabulary, not an empty field.
- **The novelty-check advice is withheld where it would mislead.** A block
  flagged for vocabulary no longer gets "only N hits -- novelty-check
  territory. Read every record by hand before claiming a gap": a 2026-09-06
  run had a block return 0 on OpenAlex, INSPIRE, ADS and Scopus while the
  same backends answered other blocks with thousands, and the report invited
  reading a broken synonym group as a gap.
- `--selftest` and `--list` now report a missing `CONTACT_EMAIL` the way every
  other credential is reported; it was the one setting that stayed silent
  until `--pdfs` refused (rule 28).
### Also in 3.6.0 — the review of 3.5.2

A line-by-line read of every module. Each finding became a failing test first.

- **`--format pdf` no longer destroys a `report.md` or `report.tex` an
  earlier run wrote.** The Markdown and LaTeX a PDF is built from are
  intermediates; they were written under the report's own name and deleted
  afterwards, so asking for a PDF silently removed the Markdown report
  `librarian.py` writes at the end of every run. Intermediates now get their
  own name and only their own name is cleaned up.
- **A run records the query file it actually read.** `meta.json` and
  `--list` said `queries.json` whichever file `load_blocks` had found, so a
  fresh clone -- which falls back to `queries.example.json` -- archived a
  PRISMA provenance record naming a file that does not exist.
- **`project.py oa` refuses cleanly without `CONTACT_EMAIL`** instead of
  ending in a traceback, and closes its audit log on every exit path. 3.5.1
  had taught only `librarian.py --pdfs` to refuse.
- **The venue filter no longer removes MIT Press's peer-reviewed journal
  *Open Mind*** (ISSN 2470-2986). OpenAlex carries both an uncurated
  repository "Open MIND" and that journal; the case-insensitive substring
  matched both and dropped the journal before screening in any
  cognitive-science search. Repository names are now word-anchored, and the
  one ambiguous name is matched case-sensitively.
- `librarian.py` pointed readers at `docs/ADDING_A_DATABASE.md` and
  `SEARCH_QUERIES.md`; neither ever shipped. A guard now checks that every
  repo document a module names exists.
- **New: `SECURITY.md`** (private reporting route, and what the tool
  touches), **`docs/THIRD_PARTY.md`** (every dependency, data source and
  standard, with the terms each comes under and what may be redistributed),
  **`docs/platforms.md`** (dated rows for platforms actually run), a
  **threat note** in `docs/DESIGN.md`, and **`.github/dependabot.yml`**
  watching the GitHub Actions -- the tool itself has no runtime
  dependencies.
- The README now says which version produced the committed samples (3.2.2),
  and points at the three new documents.
- Smaller: the project timeline read each run's `counts.json` once per block
  instead of once; the sources table rebuilt the member-date map once per
  record; `journals.py` asked "no subcommand?" twice.
- Suite: 374 offline checks, including a guard that every translation keeps
  exactly the placeholders of its English message. CI now runs pyflakes over
  every `.py` in the repo -- the hand-written module list had omitted
  `i18n.py` -- and runs the vendored checker's wiring test, which had never
  run in CI at all. Vendored checker re-synced to 1.6.5; `.gitattributes`
  pins `* text=auto eol=lf` repo-wide.

## 3.5.2 - 2026-09-04

- **Suite fix, no behaviour change.** 3.5.1's CI was red on all six runners:
  the new Unpaywall refusal fired inside the suite's own canned open-access
  checks, which run with no keys and no `CONTACT_EMAIL` -- exactly the
  environment CI has and the release machine did not. The suite now supplies
  a contact address for those checks and clears it only where the refusal
  itself is under test. Nothing in the tool changed; 3.5.1's fixes stand.

## 3.5.1 - 2026-09-04

The independent review of 3.5.0 read every module line by line; these are
its findings, each with a failing-first check.

- **`--pdfs` without `CONTACT_EMAIL` no longer ends in a silent `0/0`.**
  Unpaywall answers only callers who identify themselves; without the address
  every lookup failed and was swallowed as "retry next time", so the pass
  reported `open access: 0/0` and nothing else. The run now says
  `CONTACT_EMAIL not set in the environment or .env` and skips the pass;
  `unpaywall_cached` (and so `project.py oa`) refuses up front with the same
  message instead of writing an empty cache.
- **`.env` values may be quoted.** `KEY="value"` and `KEY='value'` lose their
  quotes, as every dotenv dialect allows; 3.5.0 kept them, so a quoted key
  reached the API with its quotes and failed auth with no hint. An unbalanced
  quote is kept as typed.
- **RIS: a preprint is `TY  - UNPB`, not `JOUR`.** BibTeX (`@misc`) and CSL
  (`article`) already distinguished preprints; the RIS writer did not.
- **`journals.py` no longer rebuilds the alias index per journal.** `_entry`
  takes a shared index; `fetch` and the three importers pass one, so a fetch or
  a SCImago import over thousands of journals is linear, not quadratic.
- **LaTeX: `%` inside an `\href` target is escaped.** A DOI URL with an
  encoded character (`10.1/a%2Fb`) started a TeX comment and silently ate the
  rest of its table row.
- `wos_manual.py` reaches the research directory as a plain module global;
  `project.py` no longer checks the sub-command twice.
- Suite: 325 checks (was 313).

## 3.5.0 - 2026-09-04

- **CORE is now a shipped backend** — the ninth. ~300 M open-access outputs
  harvested from ~10 000 repositories: theses, technical reports and
  institutional deposits, the grey literature no journal index holds. It was
  documented as "if configured in `backends.json`", which meant it did not
  exist: `CORE_API_KEY` bought nothing and no entry shipped. It now ships in
  `DEFAULT_BACKENDS`, and the key is **optional** — CORE answers anonymous
  callers and rate-limits them, so a key raises the ceiling rather than
  unlocking the backend. Boolean is honoured (the four-query differential of
  `docs/FUTURE_BACKENDS.md`); paging is `limit`/`offset`; `totalHits` is the
  count and `results` the records.
- Repository records routinely carry **no DOI and an empty `journals` list**;
  the field paths tolerate both, and the failing-first test pins exactly that
  case alongside a record that has them. Live shape confirmed against the API
  on 2026-09-04, not inferred from documentation.
- Six of the nine backends now need no key at all (OpenAlex, arXiv,
  INSPIRE-HEP, Semantic Scholar, Crossref, CORE). README, User Manual,
  `AGENTS.md`, `.env.example` and all four translations updated.

## 3.4.3 - 2026-09-04

- `docs/FUTURE_BACKENDS.md` rebuilt from a live survey of 30 candidate APIs
  (2026-09-04). Every candidate now has to pass a four-query boolean
  differential before it is listed: a backend whose `A AND B` is not below both
  singletons returns a number that looks like evidence and is not, which is why
  `crossref` already ships excluded. Corrections to the August 2026 list, all
  found by probing: **DBLP honours no boolean operator** and moves to the
  excluded set; Europe PMC's journal is `journalInfo.journal.title`, not the
  `journalTitle` the file claimed, so the pinned mapping would have produced an
  empty journal on every record; OpenAIRE has a Graph v1 API that needs no
  driver; Lens is free for non-commercial research, not commercial-only.
- New in the list, keyless and boolean-confirmed: Europe PMC (MEDLINE, Agricola,
  preprints, EPO patent abstracts and NICE in one index), OpenAIRE, DOAJ, ERIC,
  EconBiz, Zenodo and ClinicalTrials.gov; plus what OSTI, PubMed, SciELO and
  J-STAGE would each need from the engine, and the three patent offices with
  their auth models. The README roadmap follows, in all five languages.
- Suite: 305 checks (+4), a roadmap guard that keeps the README's roadmap and
  `docs/FUTURE_BACKENDS.md` one list -- it fails if a backend the roadmap file
  marks excluded is advertised in the README as config-only, which is exactly
  how DBLP survived.

## 3.4.2 — 2026-09-04

- Keys are read from the process environment; `.env` is one way to fill it in,
  never the only one. Every message that said a key was missing "in .env" now
  names both routes (`--selftest`, `--list`, the auth error), `load_env` says in
  its docstring that it uses `setdefault` and never overrides a variable already
  set, and the Scopus and WoS hints say where to *get* the key instead of
  repeating where to put it. README, User Manual, `AGENTS.md`, `SKILL.md` and
  `.env.example` document both routes; the four translations were redone.
- Suite: 301 checks (+7), including a guard that no source file or English doc
  tells the user a key must live in `.env`.

## 3.4.1 — 2026-09-02

- The 3.4.0 post-release review's one finding: `docs/build_manual.py
  --stamp-translations` reported a translation as stamped even when it had
  no digest marker to rewrite, so the suite's staleness check kept failing on
  a file the command had just called done. It now says which file it cannot
  stamp and why, and returns only the files it stamped (test).
- Community pathways: `CONTRIBUTING.md` (what is welcome, the ground rules,
  how the suite and the translations are kept honest), `CODE_OF_CONDUCT.md`
  (Contributor Covenant 2.1; contact through issues or the maintainer's
  GitHub profile) and `docs/DESIGN.md`, the design account — the problem
  framing, each decision with its trade-offs and what was rejected, and who
  decided what. Vendored publication checker updated to 1.5.1.
- Suite: 294 checks (one check tightened, none added).

## 3.4.0 — 2026-09-01

- The README and the User Manual in Brazilian Portuguese, Spanish, German
  and French: `README.pt-BR.md`, `README.es.md`, `README.de.md`,
  `README.fr.md` beside the English README, `docs/USER_MANUAL.<lang>.md`
  beside the English manual, each built to `USER_MANUAL.<lang>.html` and
  `.pdf` by `docs/build_manual.py`, with a language switch line at the top
  of every README and manual. English is the source of truth; a translation
  keeps the English heading skeleton and section numbering, every fenced
  code block verbatim (commands, file names, flags and their comments are
  never translated), every flag and every link target, quotes the live
  check count, and records the digest of the English text it was made from
  — the suite fails on any of these until the translation is redone, so a
  translation can never silently describe an older tool. After redoing one,
  `python docs/build_manual.py --stamp-translations` records the digests.
- `docs/build_manual.py` builds every manual, syncs the check count into the
  translations too, and takes each manual's language and titles from its
  own front matter (`lang:` drives babel hyphenation in the PDF).
- Suite: 294 checks (65 new).

## 3.3.3 — 2026-09-01

- The Claude Code skill ships with the tool: `SKILL.md` at the repository
  root (portable — the clone is found through `SCITECH_LIBRARIAN_HOME` or by
  searching for `librarian.py`, never by a hard-coded path), installed by
  copying it to `~/.claude/skills/literature-search/SKILL.md`; the suite
  checks an installed copy stays byte-identical, so the skill can no longer
  describe a CLI the release has moved past (the 3.3.0 lesson).
- `docs/build_manual.py` builds a reproducible `USER_MANUAL.pdf`: pandoc and
  the TeX engine receive `SOURCE_DATE_EPOCH` derived from the manual's
  front-matter `date`, so CreationDate and the PDF trailer `/ID` come from
  the manual, not the wall clock, and lualatex is now preferred to xelatex
  because xdvipdfmx draws the font subset tags at random on every run while
  LuaTeX derives them from the font data — an unchanged manual rebuilds to
  identical bytes (a rebuild on the released 3.3.2 tree used to dirty the PDF
  by two bytes). The manual's `date` must now equal `CITATION.cff`
  `date-released` (suite check).
- Suite: 229 checks (six new).

## 3.3.2 — 2026-08-31

- The 3.3.1 post-release review, all six findings: a non-dict `defaults`
  in `project.json` (`null`, a bare string) is repaired once in
  `project.load_project`, so project-mode reports no longer crash on it
  (3.3.1 had guarded only `default_lang`); `librarian.py --report-lang`
  validates through `i18n.normalize` as an argparse `type`, so the aliases
  `report.py --lang` accepts (`pt`, `PT-br`, `fr_FR`) work here too, still
  refused before any backend call, and `i18n` is imported lazily on use
  instead of at module load; the built-in PDF writer encodes cp1252 to
  match its `WinAnsiEncoding`, so dashes, curly quotes, ellipses, `œ` and
  `€` render instead of `?`; `i18n.date` writes `1er août` / `1º de
  setembro`; the suite's no-translation guard now asserts that
  `librarian.py`'s only i18n use is `normalize` (any spelling of a
  translator call fails it). All suite-guarded.

## 3.3.1 — 2026-08-31

- The 3.3.0 post-release review, all five findings: the dependency-free PDF
  writer (no TeX, no pandoc) now declares `WinAnsiEncoding`, so accented
  letters in the four new languages render instead of showing as blanks or
  wrong glyphs; `librarian.py --report-lang` takes `choices` from
  `i18n.LANGS`, so a typo is refused by argparse before any backend is
  queried (previously it surfaced only after the whole search, as "report
  generation failed"); an invalid or `null` `defaults.lang` in
  `project.json` warns on stderr and writes English instead of crashing;
  the LaTeX/PDF title block dates a translated report in its own language
  (`31 de agosto de 2026`; English keeps `\today`) via `render_tex(...,
  lang)` and `i18n.date`; a `_` rebinding in `_svg_flow` renamed so the
  translator cannot be shadowed. All suite-guarded.

## 3.3.0 — 2026-08-31

- Report languages: `report.py --lang` and `librarian.py --report-lang`
  (or `"defaults": {"lang": ...}` in `project.json`) write the report in
  English (default), Brazilian Portuguese (`pt-BR`), Spanish (`es`), German
  (`de`) or French (`fr`). Only the report's own wording is translated —
  headings, table headers, the PRISMA 2020 stages and flow diagram (ASCII,
  SVG and TikZ), the PRISMA-S checklist, explanatory paragraphs and
  suggestions — with the language's thousands separator. Everything the
  tool found or was given stays exactly as it is: record titles, abstracts,
  authors, venues, block names and notes, the exact query strings, backend
  names, flags quoted in prose, file names, JSON dumps and the embedded run
  log. `run.log`, the audit logs and console output remain English.
  New stdlib module `i18n.py` (catalogue keyed by the English text, so the
  English report is byte-identical to 3.2.10). Suite-guarded: every
  catalogue entry has all four translations, no English scaffolding leaks
  into a translated report, data survives untranslated, the project default
  is honoured and an explicit `--lang` wins.

## 3.2.10 — 2026-08-31

- Hotfix: 3.2.9's `rewrite_count` used `Path.write_text(newline=...)`, a
  Python 3.10+ keyword, so the suite crashed on Python 3.9 (caught by CI's
  3.9 jobs on all three platforms). Now written via `open(..., newline="\n")`,
  which works on every supported Python.

## 3.2.9 — 2026-08-31

- Check-count sync hygiene (the 3.2.8 review's three notes): the sync writes
  docs back LF (`newline="
"`), so a contributor with `core.autocrlf=false`
  no longer gets a whole-file CRLF diff; a count phrase inside double quotes
  is treated as a quotation of a historical figure — never rewritten and not
  held to the current count (`count_mentions`/`rewrite_count`, shared by
  `build_manual.py` and the suite's guard); the built manual HTML is read
  once per suite run. All suite-guarded.

## 3.2.8 — 2026-08-31

- Check-count guard hardened end to end: `build_manual.py` refuses to sync
  the count from a suite run that crashed before its summary (a red but
  *complete* run still syncs); the count phrase pattern lives once, in
  `build_manual.CHECK_COUNT_RE`, and the suite imports it; the guard runs in
  the summary block (no "keep this last" fragility), holds each doc
  separately to the real count — README, manual, `AGENTS.md` (which now
  quotes the count) and the built `USER_MANUAL.html` — and a doc with no
  count sentence at all now fails instead of passing silently.
- The no-pandoc HTML fallback keeps the manual's front-matter title,
  subtitle and date, so the "HTML carries the version" guard holds on
  machines without pandoc too; guarded by the suite.

## 3.2.7 — 2026-08-31

- The v3.2.6 README quoted "189 checks" while the manual and the suite said
  190 (the count was re-synced by `build_manual.py` but not committed). The
  suite now guards that README, manual and `AGENTS.md` quote the real count,
  and `build_manual.py` syncs the count even when the suite is red (it counts
  PASS+FAIL lines), so the guard cannot block its own fix.
- LF-pin guard: git output is decoded as UTF-8 with replacement, so a
  localized git message can no longer abort the suite.
- Platform guard: "Linux and Windows" is rejected anywhere in the docs again
  (no legitimate use exists); the built `USER_MANUAL.html` must carry
  `VERSION` (catches a forgotten `build_manual.py` run).

## 3.2.6 — 2026-08-31

- The LF-pin guard added in 3.2.4 crashed the whole suite with
  `FileNotFoundError` on a machine without git, and false-failed for a
  `tools/` drop-in living inside another repository. It now judges only this
  repo's own checkout (a `.git` here): no `.git` → nothing to pin; in our own
  checkout a git error fails loudly instead of masking a missing pin.
- Platform guard: README must say "Linux, Windows and macOS" twice, any
  hard-wrap accepted; the negative match is anchored to the CI sentence.
- New guard: the manual's `subtitle: "version …"` must equal `VERSION`
  (CITATION.cff already was).

## 3.2.5 — 2026-08-31

- Post-release code-review fixes (same day): the manual and `AGENTS.md` still
  described CI as "Linux and Windows"; corrected, and the platform guard now
  covers README, manual and `AGENTS.md`. The LF-pin guard reads the effective
  attribute (`git check-attr eol`) instead of matching `.gitattributes` text,
  and passes outside a git checkout.

## 3.2.4 — 2026-08-31

- CI now runs the suite on macOS as well as Linux and Windows (Python 3.9
  and 3.13) — the only check a Windows-developed tool gets on that platform.
  The README's description of the CI platforms is updated to match, and the
  suite guards both (the matrix and the README wording).
- `.gitattributes` pins the vendored conformance checker and its wiring test
  to LF, so a Windows checkout with `core.autocrlf=true` keeps them
  byte-identical to the canonical copy; guarded by the suite.

## 3.2.3 — 2026-08-29

- Post-release code-review fixes (same day): `CITATION.cff` at 3.2.3; the
  non-affiliation note names Crossref; SPDX headers on the test suite and
  `docs/build_manual.py`; the suite now guards CITATION↔VERSION, the
  backend list in the note, the headers, and the operative liability clause.

- Licence: MIT → **Apache License 2.0** (`LICENSE`, `NOTICE`, SPDX headers,
  `CITATION.cff`). Same freedoms for users; adds an explicit patent grant, a
  contributor licence and a fuller limitation of liability. The README's
  Licence section carries the disclaimer and a non-affiliation note for every
  database queried, and the suite guards both.

## 3.2.2 — 2026-08-29 (whole-project review)

- arXiv driver pages as far as `--limit` asks (a hard 3-page cap silently
  truncated `--limit` > 300).
- The "hit the `--limit` cap" suggestion counts filtered venues per
  block/backend pair, not per backend.
- `--init-backends` writes `backends.json` next to `.env`/`queries.json`
  (the project root for a `tools/` drop-in); `wos_manual.py` closes its
  audit log; CI lints `render.py` too.
- `.env.example` rewritten (no stale script name or consortium-specific
  wording; `S2_API_KEY` / `CORE_API_KEY` placeholders); `.gitignore` covers
  `queries*.json` except the example, `.pytest_cache/`,
  `.claude/settings.local.json`.
- Docs: manual lists every CLI flag (`--queries`, `--backends-file`,
  `--timeout`, `--list`, `oa --members`, `import-csv --issn-col/--delimiter`,
  `wos_manual --queries`), sample sizes corrected to the CC0 sample,
  FUTURE_BACKENDS no longer claims the Zotero push is done. A docs-guard
  test now fails when a `--help` flag is missing from the manual or
  AGENTS.md. Samples regenerated under one version.

## 3.2.1 — 2026-08-28 (review follow-up)

- Code-review pass: BibTeX keys survive malformed author names and >26
  collisions; LaTeX specials escaped in `.bib`; CSL type agrees with BibTeX
  for preprints; `merge` keeps the provenance of already-merged records;
  one shared Unpaywall cache helper (failed lookups are retried, stats count
  unique DOIs); inbox ingest leaves no empty directory behind; lazy WoS
  blocks answer `in`/`get()`.

- `render.py` split out of `report.py` (renderers, PRISMA diagrams, PDF chain).
- One deduplication rule everywhere: runs now use `project.merge` (records
  carry `found_by` / `first_seen` from the first run on).
- `project.py oa`: post-hoc Unpaywall pass over runs and manual sources.
- BibTeX (`all_records.bib`) and CSL-JSON (`all_records.csl.json`) outputs;
  RIS/BibTeX/CSL carry the block as a keyword.
- Inbox ingest skips a malformed file instead of stopping; audit-log handles
  closed on exit; `wos_manual.py` loads queries lazily; identical-search
  suggestion in project reports; clearer OpenAlex snapshot note.
- Tests: pytest-collectable, CLI smoke tests, budget-stop, inbox and OA
  cases; pyflakes clean.

## 3.2 — 2026-08-28

- **Research directories** (`project.py`): `project.json` index (labels,
  exclusions, block aliases, defaults), members discovered from `runs/` and
  `manual/`, ingest of RIS / BibTeX / CSV / JSON with provenance and PRISMA
  method, inbox folder, merge with `found_by` / `first_seen`.
- **Project reports** (`report.py --project`): sources table with "new
  here", timeline, PRISMA 2020 flow with both identification columns,
  `screening.json`; filters `--since/--until/--latest/--diff/--year-from/
  --year-to/--backends/--blocks/--sources/--records/--metric/--min-metric/
  --min-citations/--oa-only/--top/--sort` in both modes.
- **Journal metrics** (`journals.py`): OpenAlex 2-year mean citedness,
  Scopus CiteScore / SJR / SNIP (by ISSN or title), SCImago CSV, Journal
  Citation Reports CSV (`import-jcr`), generic CSV; values per year;
  `list --missing`; metric column, venues-by-metric and evolution tables.
- Every script: `--outdir`, `--verbose`, `--quiet`, `--log-dir`,
  `--version`, an audit log per invocation; `wos_manual.py` registers Web
  of Science exports as manual sources.
- OpenAlex daily budget handled (clear error, `OPENALEX_API_KEY` support);
  `issn` field on records; published venue preferred over an arXiv label
  when merging.
- Docs: `AGENTS.md`, `docs/USER_MANUAL.{md,html,pdf}`, `docs/WALKTHROUGH.md`,
  `docs/JCR_IMPORT.md`, design and dev-plan notes; `samples/` rebuilt from
  CC0 sources only; `CITATION.cff`; pyflakes in CI.

## 3.1 — 2026-08-28

- Literature-search reports at three levels (simple / intermediate / full)
  in Markdown, HTML, LaTeX, PDF and plain text, with a PRISMA 2020 flow
  diagram, PRISMA-S checklist and rule-based suggestions; PDF via
  xelatex / lualatex / pdflatex → pandoc → built-in writer.
- Runs write `meta.json`, `blocks.json`, `junk.json`.
- OpenAlex abstracts keep repeated words (inverted-index rebuild fixed).

## 3.0 — 2026-08-26

- First public release: declarative backends (databases as JSON config),
  offline test suite, CI on Linux and Windows, ToS-compliance stance,
  manual Web of Science companion.
