# SciTech Librarian command reference

Use the researcher's chosen query file, project directory and databases. Pass the agreed sources with `--backends` or save them with `project.py init --backends NAME ...`. Ask before expanding the search. The [agent workflow](SKILL.md) covers collaboration and the [researcher's manual](docs/USER_MANUAL.md) walks through a complete review.

Keep credentials, queries and research exports in the researcher's workspace. Use documented APIs and permitted exports. Distinguish reported hits, retrieved records and unique records in every summary. Keep failed calls and unknown screening totals visible.

## Search

| Task | `librarian.py` options |
| --- | --- |
| Select the query and its sources | `--queries FILE`, `--blocks ID ...`, `--backends NAME ...`, `--skip NAME ...` |
| Inspect configuration or test live access | `--list`, `--selftest --backends NAME ...` (or the project’s approved sources). Add `--pdfs` to test Unpaywall. |
| Retrieve counts or limit records per block and provider | `--counts-only`, `--limit N`, `--timeout SECONDS` |
| Archive a pilot outside formal project totals | `--exploratory` for counts-only or full retrieval |
| Retry a finalized partial search | Repeat the original acquisition command with `--retry-of RUN_ID` in the same project. The retry gets its own archive. |
| Retain records normally discarded by the venue filter | `--keep-junk` |
| Look up open-access links with Unpaywall | `--pdfs`, optionally `--pdf-blocks ID ...` |
| Save an editable provider configuration or use an overlay | `--init-backends`, `--backends-file FILE` |
| Choose an automatic report | `--report-level`, `--report-format`, `--report-lang`, or `--no-report` |
| Finalize an interrupted run offline after its worker exits | `--recover-run RUN_ID --outdir DIR` |
| Replay saved count history offline | `--publish-history RUN_DIR` |

Offline recovery verifies the saved scope, page checkpoints and existing records, then publishes the evidenced counts. Missing observations remain unknown. Repeat the command to publish the same history. For an older running archive without a writer lock, first verify that its original worker has exited, then add `--confirm-stopped --who NAME --reason TEXT`. The archive records this attestation separately from the original search operator. An active writer or unsupported lock protocol prevents recovery.

Configured API endpoints use HTTP(S). Import local research exports with `project.py ingest`. Use an unambiguous hostname and port without URL userinfo. Let the HTTP client set the Host and proxy-authentication headers when credentials are present. Built-in credential variables are scoped to their shipped HTTPS origins. For a custom variable or endpoint, pass `--credential-host ENV=ORIGIN` for each exact scheme, host and port that should receive that credential. Supply grants on each invocation, including retries. A credentialed API request stops at a cross-origin redirect. Redaction covers known values and common encodings and cannot recognize every transformation a server might return.

Pass a saved `runs/<id>/backends.json` with `--backends-file` to reuse its provider definitions. If it contains redactions, supply the missing settings in a private copy before reuse.

IEEE Xplore is available as `ieee` with an approved `IEEE_API_KEY`. Select it with `--backends ieee` or include it in the researcher's approved database list. `--selftest --backends ieee` checks access; HTTP 403 can mean the developer account or key is inactive. [Setup and API references](docs/FUTURE_BACKENDS.md#ieee-xplore-built-in)

Older INSPIRE configurations capped author lists at 12. For new searches using a copy of an old configuration, remove `limit` from `inspire.parse.fields.authors` in the working copy. To verify older DOI-less matches, compare the author lists in the run's saved provider responses under `pages/` when available.

A returned row with no bibliographic fields makes a retrieval partial. Check the page and row in `errors.json` against the saved response in `pages/`. Count the provider's reported hits separately from the usable records retrieved.

If a provider repeats a whole result page during one query, retrieval stops for that call. Both responses stay in `pages/`. The later checkpoint names the earlier page in `repeat_of`. Use the reported hit count and the verified retrieval count separately.

A negative citation count also marks the run partial. Librarian continues retrieving papers and records the affected block and provider in `run.log`. The paper stays available for screening. An explicit `--min-citations` threshold requires a known count, including when the threshold is zero.

The default research directory is `lit/` under the working directory. A project with its own `tools/` installation also resolves its project-local folder. Use `--outdir DIR` for a different project. Logging options are `--verbose`, `--quiet` and `--log-dir DIR`. On scripts with subcommands, place these options after the subcommand. Use `--help` for accepted values.

## Manage a project

For project decisions, supply `--who NAME --reason TEXT`. Scripts can set `LIBRARIAN_ACTOR` and `LIBRARIAN_REASON` for an invocation. Use the actual decision maker and rationale. These options also identify searches, manual imports, enrichment and reports. `project.py history --json` includes event IDs, dates, evidence, corrections and unknown legacy attribution.

| `project.py` command | Purpose |
| --- | --- |
| `init --name NAME [--description TEXT] [--backends NAME ...]` | Create the project index. |
| `status` | List members, labels and the latest project report. |
| `ingest FILE ...` or `ingest --inbox` | Use `--name` as a source label. The import ID identifies this action. Set `--kind` and `--block` when needed. Link exports from the same search with `--same-search-as ID`. Record a correction with `--supersedes ID --who NAME --reason TEXT`. Use `exclude ID` if the earlier action should be omitted from reports. Use `--reported-hits N` and `--search-date YYYY-MM-DD` for an observed database count and search date. Supply the original platform and search string with `--platform` and `--search-query`. Without an observed hit count, the database total stays unknown. Record provenance with `--method`, `--who`, `--origin` and `--note`. |
| `label ID TEXT`, `exclude ID`, `include ID` | Label a member, hide it in project reports, or restore it. |
| `approve-backends NAME ...` | Record a researcher-approved change to the project's database list. |
| `authorize NAME`, `revoke NAME` | A researcher grants or withdraws a named agent's authority to review. Agents pass `--agent --who NAME` for decisions. |
| `records`, `screen KEY title include/exclude`, `screen KEY fulltext sought/include/exclude/not-retrieved` | List portable record keys. Record a screening or retrieval decision and its reason. Use the same command for a correction. |
| `aggregate FIELD VALUE`, `reconcile FIELD --use records/aggregate/form` | Record observed screening totals, or choose the evidence supporting a disputed figure. Use `--members runs/ID manual/ID ...` for a specific set of formal archives. |
| `confirm-duplicate A B`, `reject-duplicate A B`, `revoke-duplicate A B` | Confirm, reject or withdraw a record match using the two keys. Both originals remain available. |
| `link-study STUDY_ID KEY ...`, `unlink-study KEY` | Assign included publications to a study or withdraw a link. Each publication remains citable. |
| `clarify EVENT_ID TEXT`, `verify-evidence FILE` | Append a clarification or record verification of the contents of a project-relative evidence file. |
| `alias OLD NEW` | Map a renamed query block. |
| `oa [--members ID ...]` | Look up open-access links for saved records. |
| `download-pdfs [--members ID ...] [--keys KEY ...] [--limit N]` | Download saved positive `oa_pdf` links. Defaults to included formal members and at most 25 eligible records. Use `--timeout SECONDS` and `--max-bytes N` to bound transfers. |
| `download-pdfs --retry DOWNLOAD_ID` | Create a new attributed invocation for failed/unfinished files or damaged prior successes. Uses the original member scope and limits. |
| `verify-dois --backends crossref/openalex ... [--members ID ...] [--keys KEY ...]` | Save dated metadata and publication-status observations without changing records. Defaults to 25 unique records; `--notice-limit N`, `--candidate-limit N` and `--timeout SECONDS` bound lookups. |
| `suggest-screening --rules FILE [--members ID ...]` | Save rule suggestions, evidence and missing abstracts from researcher-authored JSON. Suggestions do not finalize screening. |
| `sample-screening --size N --seed TOKEN [--population excluded/unmatched]` | Save a reproducible review sample. `unmatched` requires `--suggestions-id ID` and unchanged input scope. Samples do not estimate recall or finalize decisions. |
| `snowball --seeds DOI ... --backends openalex semanticscholar --direction backward/forward/both --limit N` | Follow one generation of indexed citation links. Explicitly select seeds, providers, direction and maximum received rows per seed/provider/direction. Add `--exploratory` for a pilot. |

Citation searches use the existing `OPENALEX_API_KEY` and `S2_API_KEY` settings. OpenAlex requires its key after the first cursor page. Keep reported hits, received rows, retrieved records and unique references separate. Retrieved records retain repeat finds across seeds, directions and providers; merged records retain all `citation_links`. These imports use `method=citation` and do not increase database-hit totals. A partial search returns a nonzero status, preserves usable rows and lists failures in the report.

After an interruption, inspect `status` and `history`. Once the worker exits, use `project.py snowball --publish SEARCH_ID` to publish the saved pages offline. This command never resumes retrieval and is safe to repeat. [Citation-search workflow and API limits](docs/CITATION_SEARCH.md)

Semantic Scholar calls share a local-user request queue across search, citation routes, retries and processes. The client enforces a 1.1-second interval after completion to stay below the key's cumulative one-request-per-second ceiling, uses exponential retry delays and honors `Retry-After`. Review any emailed key-specific requirements before live use. [HTTP pacing, deferral and interrupted-state recovery](docs/HTTP_REQUEST_POLICY.md)

PDF downloads connect directly to public HTTP(S) destinations, bypassing environment proxies so each resolved address and redirect can be checked. Use `--allow-local-network` for an institutional destination with private addresses. A retry retains the original network choice. The timeout covers the whole network transfer, including DNS and redirects. Strict PDF checks can reject a reader-tolerated preface or trailing junk. PDF downloads use saved direct links and keep bibliographic acquisition and screening counts unchanged. Closed, missing or conflicting OA evidence is skipped visibly. A failed download returns a nonzero status. `status` lists download IDs and outcomes; `history` retains attributed checkpoints and completed summaries. Cache reuse verifies record identity, link identity, content checksum and PDF structure. [Download workflow and validation scope](docs/PDF_DOWNLOADS.md)

PDF manifests mask recognized link capabilities echoed in titles. When a project key or alias contains the value, the manifest uses `pdf-record:<SHA-256>` of the exact UTF-8 project key. Use this reference with `download-pdfs --keys`. To recover the original title, match that digest against the project record keys in the recorded members, then consult their archived records. Screening commands continue to use the project key. PDF invocation logs display key selectors as PDF references.

DOI verification records withdrawal and removal as status updates and retains the provider’s notice type. DOI verification requires explicit providers. Missing DOIs remain unqueried unless `--find-candidates` explicitly requests Crossref candidates; even an exact match requires reviewer approval. A false retraction flag or no returned notice is a dated observation, not proof that no correction or retraction exists. Failed calls, partial notice coverage and provider disagreements remain visible. [DOI/status checks](docs/DOI_VERIFICATION.md)

Screening rules and samples belong in the research workspace. Keep the saved rules, exact selection and sample seed with the review evidence. Use the existing attributed `screen` command for actual reviewer decisions. [Screening assistance](docs/SCREENING_ASSISTANCE.md)

`CONTACT_EMAIL` is the legacy fallback. `<PROVIDER>_CONTACT_EMAIL` overrides a provider's optional contact, including an explicitly empty value to suppress it. `UNPAYWALL_EMAIL` independently identifies Unpaywall; its explicit empty value prevents OA lookup. Environment values, including empty values, win over `.env`. [Contact settings](docs/PROVIDER_CONTACTS.md)

For a pilot export, use `project.py ingest --exploratory`. Linked batches and corrections inherit the search designation. For an older unmarked pilot, review its ID in `status` and use `project.py exclude ID` to omit it from formal reports.

For a manual Web of Science export, run `python wos_manual.py prep --queries FILE`. Use `walk` for guided entry, adding `--exploratory` for a pilot. Pass `--editions EDITION ...` to record the editions selected for a walk or to print them in a new prep checklist. An existing checklist keeps its edits. Use `status` to find the saved search ID and distinguish a RIS file on disk from an ingested export. For each RIS batch, run `ingest --search-id ID` before saving the next batch at the same path. Each ingest rebuilds `manual_wos/all_wos.json` and `all_wos.csv` from included formal batches. Use `ingest --map-ris FILE BLOCK` for an unrecognized filename. FILE is relative to `manual_wos/ris/` and can include the saved session directory. A known block filename must map to its own block. An explicit mapping of renamed, identical bytes records the new filename and reuses the archived import. A changed payload under that name needs its own mapping. Start a distinct search with `walk --new-search` when repeating a query. Project reports list pending formal WoS counts in Diagnostics until a matching search ID is archived. Acquisition totals cover published archives. Date filters use the recording day for pending counts, with unknown dates marked.

If imports linked to one search disagree on its hit count, the project report lists each observed count and import ID under Diagnostics. The affected identified totals stay unknown. Retrieved rows and unique references remain available.

If a provider reports zero hits and returns records, Librarian keeps the zero and the response, marks the search partial and records the discrepancy in `errors.json`. A counts-only probe saves a contradictory sample in the page checkpoint. For manual exports, Diagnostics identifies the zero observation and the imports containing rows from that search. Check the original evidence before interpreting the zero.

To reparse an archived export, use `project.py ingest FILE --supersedes ORIGINAL_ID --who NAME --reason TEXT`. The correction gets its own import ID and keeps the original search ID, source, method, block, observed hits and search date by default. Supply an option such as `--reported-hits` when correcting that value. Check the new records before excluding the earlier import from reports. If a correction made with an older version lost search details, use the import that still has those details as `ORIGINAL_ID`.

When both `--same-search-as` and `--supersedes` are supplied, an explicit `--search-date` wins, including an empty value that withdraws the date. Otherwise a correction on the explicitly linked search branch supplies its recorded date, including a withdrawal. Other branches cannot establish that default. New batches need their own observed hit count.

Use `runs/ID` or `manual/ID` for membership decisions. An older bare ID resolves only when unique. `records --pending` lists both review stages. When decisions move across confirmed identities, the event retains the prior decision IDs and values. Older releases may be unable to interpret those corrections. Review orphaned keys against original evidence before confirming a duplicate. Agent authorization covers review decisions. Acquisition attribution identifies the operator and rationale.

## Report

Each project report and each report on a run in the project's `runs/` directory has a receipt under `audit/reports/`. Find its ID with `project.py history`. Use `report.py --outdir DIR --replay RECEIPT_ID --out RESTORE_DIR` to restore the saved output files after a correction. Use an empty destination to keep restored files together.
`python report.py RUN_DIR` reads one archive, including a pilot's own results. `--latest` selects the newest run. `--project` combines included formal searches and lists the omitted pilot IDs. Adding `--latest` to project mode selects its newest formal member, which can be a manual import. A finalized partial search is eligible. Check its diagnostics. The default project report folder is unique per invocation.

| Task | `report.py` options |
| --- | --- |
| Output | `--level simple/intermediate/full`, `--format md html tex pdf txt`, `--lang en/pt-BR/es/de/fr`, `--out DIR`, `--basename NAME` |
| Project members | `--since DATE` and `--until DATE` include both endpoints and use the run start date or manual import date. `--sources auto/manual/all` selects member types. |
| Records | `--blocks`, `--backends`, `--year-from`, `--year-to`, `--min-citations`, `--oa-only` |
| Metric threshold and display | `--metric NAME`, `--min-metric N`, `--sort cited/year/metric`, `--top N` |
| Additional inputs | `--records FILE ...` adds records to this report. In project mode `--diff` lists references first seen anywhere in the project during the selected period. Retrieval totals include repeat finds. |

Record filters select the bibliography. Acquisition and screening totals cover the selected sources and blocks. `--top 0` lists every matching reference. A metric threshold, sort order and displayed values use the same metric. Supply `--metric` to override the project default.

An older `screening.json` without `members` supplies screening totals only to an unrestricted project report with no exclusions. To use those totals after an exclusion, first verify which archives they describe and enter that list in the form.

Calendar filters use the run start or import day at the original recording location. New archives save the local timestamp and its UTC instant. Known instants order searches across offset changes. Older wall times retain their original spelling and unknown offset, so their displayed position across zones is provisional. A manual database search date describes the search itself.

`verify-evidence` retains the file bytes and their dated checksum. Repeating verification preserves each observation, and `clarify` appends the reviewer's note. Checksums can detect differences against retained evidence. Detecting deletion or replacement of the entire local history requires an independent retained copy.

A search with 1,500 reported hits and six acquired rows has a coverage gap of 1,494 when the counts are comparable. One venue removal and one duplicate leave four unique references available for screening. An OA view showing one reference omits three from display. Actual screening and full-text figures remain unknown until recorded. Reports separate database, other-method and cross-route overlap. Citation rows retain their acquisition route. Counts-only searches provide no observed screening population.

For `--diff`, first discovery uses project-wide evidence. Date and source selection determine which archived retrievals enter the report. Omitted pilot or excluded discoveries retain their original credit. Legacy unescaped `provider@member` tags can have two plausible splits when names contain `@`. A damaged archive may then leave the selected scope unverified.

Save reported PDF and UTF-8 companion files together when the built-in PDF font lacks a character. The named companion and PDF are both included in the receipt. The report header names the renderer. Archived run metadata preserves the acquisition version, and newer receipts also identify the installed renderer source. Store receipts privately because arguments, files and inputs may expose study details or local paths.

Counts from different databases depend on their coverage and query grammar. A retrieval cap applies in provider order. Compare saved queries when interpreting changes over time.

Check Diagnostics when a manual PRISMA figure shows `--`. The report compares records screened with unique database records available after filtering and deduplication. It checks included reports against assessments from all applicable routes when those counts are known. A contradiction leaves the affected figure unresolved and preserves the submitted values in the screening form.

## Journal metrics

| `journals.py` command | Purpose |
| --- | --- |
| `fetch [--providers openalex scopus] [--refresh]` | Fetch available metrics for journals found in the project. |
| `import-scimago FILE --year Y [--all]` | Import a year's SCImago data. By default, import journals seen in the project. |
| `import-jcr FILE ... [--year Y]` | Import licensed JCR exports. [Import guide](docs/JCR_IMPORT.md) |
| `import-csv FILE` | Supply `--provider`, `--year`, `--name-col` and `--value-col`. Use `--issn-col`, `--delimiter` and `--quartile-col` for those source columns. An omitted quartile column retains the prior observation. An explicitly selected blank cell clears it. For ambiguous numbers such as `1,234`, pass `--number-format decimal-point` for 1234 or `--number-format decimal-comma` for 1.234. |
| `list [--missing METRIC]`, `show [--metric NAME] [--limit N]` | Find missing values or inspect saved metrics by year. |

The metric registry keeps its established primary ISSN and order for lookup. Each source observation retains the supplied field names and identifier order. A registry position alone does not establish an edition or print/electronic role.

## Files researchers use

| Under the project directory | Contents |
| --- | --- |
| `runs/<run-id>/` | `blocks.json`, exact queries, selected provider definitions in `backends.json`, `state.json`, counts, per-page evidence under `pages/`, errors, Unpaywall results in `oa.json` when requested, retrieved records, combined exports, run metadata and log |
| `manual/<import-id>/` | `originals/` preserves the input files. `source.json` records acquisition details, original file hashes, a SHA-256 checksum of the ordered contents of `records.json` and links to related imports. |
| `citation_searches/<search-id>/` | Explicit seed/provider settings, checkpointed seed lookups and citation pages, publication state, and a finalized export. The citation import's archived original embeds these responses and its acquisition summary. |
| `pdfs/downloads/<download-id>/`, `pdfs/files/`, `pdfs/corrupt/` | Attributed download manifests and attempts, verified files named by record identity and content checksum, and preserved damaged cache files encountered during repair. |
| `verification/<verification-id>/` | Dated provider metadata, notices, DOI candidates requiring review, response checkpoints, a readable summary and audit evidence. |
| `screening_assistance/<artifact-id>/` | Exact rules, criterion evidence, missing metadata and reproducible review samples, separate from authoritative screening decisions. |
| `project.json` | Project description, approved backends, labels, member exclusions, block aliases, defaults and attributed project decision history |
| `audit/` | Report receipts, evidence blobs, operations and progress recipes. Preserve this directory with the project for replay, retries and verification. |
| `manual_wos/` | Guided queries, edited checklists, observed counts, session IDs, RIS batches and combined formal exports |
| `inbox/` | Exports waiting for `project.py ingest --inbox` |
| `counts_history.csv` | `timestamp,block,backend,count,run_id` for current archives. Older four-column rows retain timestamp IDs. |
| `prisma.json` in a run, `screening.json` at project level | Researcher-supplied screening totals. In the project form, `members` lists the archives covered, as `runs/<id>` or `manual/<id>`. Confirm the list against the screening log. |
| `journals/metrics.json`, `reports/`, `logs/` | Saved metrics, project reports and invocation logs |

`all_records.csv` and `all_wos.csv` store the ordered byline as a JSON list in the `authors_json` column. For older CSVs missing authors, use the accompanying JSON export to recover the names.

If a project report flags an import’s parsed records, compare them with its archived originals and use `ingest --supersedes ID --who NAME --reason TEXT` for a correction. For older imports without a parsed-record checksum, Librarian compares the saved rows with what its current parser reads from surviving originals. Parser updates can explain a difference. The report labels older named imports whose original evidence is unavailable.

Merged records carry a source tag in `found_by` and a date in `first_seen`. Records match by DOI or by full normalized title, year and authors. With insufficient metadata, Librarian preserves separate occurrences. Review ambiguous records against the original inputs. [Historical v3.6.1 review](docs/CODE_REVIEW_v3.6.1.md)

Optional publication types and richer bibliography fields survive supported imports, merges and BibTeX/CSL/RIS/CSV exports. Conflicting source values remain in bibliography evidence; no thesis degree or author order is guessed. [Bibliography schema and interchange limits](docs/BIBLIOGRAPHY_METADATA.md)
