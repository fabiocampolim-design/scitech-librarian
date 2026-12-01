# SciTech Librarian command reference

Use the researcher's chosen query file, project directory and databases. Pass the agreed sources with `--backends` or save them with `project.py init --backends NAME ...`. Ask before expanding the search. The [agent workflow](SKILL.md) covers collaboration and the [researcher's manual](docs/USER_MANUAL.md) walks through a complete review.

Keep credentials, queries and research exports in the researcher's workspace. Use documented APIs and permitted exports. Distinguish reported hits, retrieved records and unique records in every summary. Keep failed calls and unknown screening totals visible.

## Search

| Task | `librarian.py` options |
| --- | --- |
| Select the query and its sources | `--queries FILE`, `--blocks ID ...`, `--backends NAME ...`, `--skip NAME ...` |
| Inspect configuration or test live access | `--list`, `--selftest --backends NAME ...` (or the project’s approved sources). Add `--pdfs` to test Unpaywall. |
| Retrieve counts or limit records per block and provider | `--counts-only`, `--limit N`, `--timeout SECONDS` |
| Retain records normally discarded by the venue filter | `--keep-junk` |
| Look up open-access links with Unpaywall | `--pdfs`, optionally `--pdf-blocks ID ...` |
| Save an editable provider configuration or use an overlay | `--init-backends`, `--backends-file FILE` |
| Choose an automatic report | `--report-level`, `--report-format`, `--report-lang`, or `--no-report` |
| Replay saved count history offline | `--publish-history RUN_DIR` |

Pass a saved `runs/<id>/backends.json` with `--backends-file` to reuse its provider definitions. If it contains redactions, supply the missing settings in a private copy before reuse.

The default research directory is `lit/` under the working directory. A project with its own `tools/` installation also resolves its project-local folder. Use `--outdir DIR` for a different project. Logging options are `--verbose`, `--quiet` and `--log-dir DIR`. On scripts with subcommands, place these options after the subcommand. Use `--help` for accepted values.

## Manage a project

| `project.py` command | Purpose |
| --- | --- |
| `init --name NAME [--description TEXT] [--backends NAME ...]` | Create the project index. |
| `status` | List members, labels and the latest project report. |
| `ingest FILE ...` or `ingest --inbox` | Use `--name` as a source label. The import ID identifies this action. Set `--kind` and `--block` when needed. Link exports from the same search with `--same-search-as ID`. Record a correction with `--supersedes ID --who NAME`. Use `exclude ID` if the earlier action should be omitted from reports. Use `--reported-hits N` and `--search-date YYYY-MM-DD` for an observed database count and search date. Without an observed hit count, the database total stays unknown. Record provenance with `--method`, `--who`, `--origin` and `--note`. |
| `label ID TEXT`, `exclude ID`, `include ID` | Label a member, hide it in project reports, or restore it. |
| `alias OLD NEW` | Map a renamed query block. |
| `oa [--members ID ...]` | Look up open-access links for saved records. |

For a manual Web of Science export, run `python wos_manual.py prep --queries FILE`. Follow the generated checklist, use `walk` for guided entry, and `ingest` for the exported RIS. Start a distinct search with `walk --new-search` when repeating a query. `status` lists the saved search IDs. Use `ingest --search-id ID` to import an earlier session.

If an earlier import has blank CSV titles or a truncated RIS abstract, use its archived original for a corrective import. Link the correction with `--supersedes` and record the reviewer with `--who`. To use just the correction in reports, exclude the earlier import after checking the new records.

## Report

`python report.py RUN_DIR` reads one archive. `--latest` selects the newest run. `--project` combines included members. Adding `--latest` to project mode selects its newest member, which can be a manual import. A finalized partial search is eligible. Check its diagnostics. The default project report folder is unique per invocation.

| Task | `report.py` options |
| --- | --- |
| Output | `--level simple/intermediate/full`, `--format md html tex pdf txt`, `--lang en/pt-BR/es/de/fr`, `--out DIR`, `--basename NAME` |
| Project members | `--since DATE`, `--until DATE`, `--sources auto/manual/all` |
| Records | `--blocks`, `--backends`, `--year-from`, `--year-to`, `--min-citations`, `--oa-only` |
| Metric threshold and display | `--metric NAME`, `--min-metric N`, `--sort cited/year/metric`, `--top N` |
| Additional inputs | `--records FILE ...` adds records to this report. In project mode `--diff` lists references first seen anywhere in the project during the selected period. Retrieval totals include repeat finds. |

A metric threshold, sort order and displayed values use the same metric. Supply `--metric` to override the project default.

Counts from different databases depend on their coverage and query grammar. A retrieval cap applies in provider order. Compare saved queries when interpreting changes over time.

## Journal metrics

| `journals.py` command | Purpose |
| --- | --- |
| `fetch [--providers openalex scopus] [--refresh]` | Fetch available metrics for journals found in the project. |
| `import-scimago FILE --year Y [--all]` | Import a year's SCImago data. By default, import journals seen in the project. |
| `import-jcr FILE ... [--year Y]` | Import licensed JCR exports. [Import guide](docs/JCR_IMPORT.md) |
| `import-csv FILE` | Supply `--provider`, `--year`, `--name-col` and `--value-col`. Optional fields are `--issn-col` and `--delimiter`. |
| `list [--missing METRIC]`, `show [--metric NAME] [--limit N]` | Find missing values or inspect saved metrics by year. |

## Files researchers use

| Under the project directory | Contents |
| --- | --- |
| `runs/<run-id>/` | `blocks.json`, exact queries, selected provider definitions in `backends.json`, `state.json`, counts, per-page evidence under `pages/`, errors, Unpaywall results in `oa.json` when requested, retrieved records, combined exports, run metadata and log |
| `manual/<import-id>/` | `originals/` preserves the input files. `records.json` contains parsed rows. `source.json` records acquisition details, file hashes and links to related imports. Older named directories remain readable |
| `project.json` | Labels, member exclusions, block aliases and report defaults |
| `counts_history.csv` | `timestamp,block,backend,count,run_id` for current archives. Older four-column rows retain timestamp IDs. |
| `prisma.json` in a run, `screening.json` at project level | Researcher-supplied screening totals |
| `journals/metrics.json`, `reports/`, `logs/` | Saved metrics, project reports and invocation logs |

Merged records carry a source tag in `found_by` and a date in `first_seen`. Records match by DOI or by full normalized title, year and authors. With insufficient metadata, Librarian preserves separate occurrences. Review ambiguous records against the original inputs. [Known issues and supporting evidence](docs/CODE_REVIEW_v3.6.1.md)
