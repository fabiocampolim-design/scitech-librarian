# SciTech Librarian command reference

Use the researcher's chosen query file, project directory and databases. Pass the agreed sources with `--backends`. Ask before expanding the search. The [agent workflow](SKILL.md) covers collaboration and the [researcher's manual](docs/USER_MANUAL.md) walks through a complete review.

Keep credentials, queries and research exports in the researcher's workspace. Use documented APIs and permitted exports. Distinguish reported hits, retrieved records and unique records in every summary. Keep failed calls and unknown screening totals visible.

## Search

| Task | `librarian.py` options |
| --- | --- |
| Select the query and its sources | `--queries FILE`, `--blocks ID ...`, `--backends NAME ...`, `--skip NAME ...` |
| Inspect configuration or test live access | `--list`, `--selftest` |
| Retrieve counts or limit records per block and provider | `--counts-only`, `--limit N`, `--timeout SECONDS` |
| Retain records normally discarded by the venue filter | `--keep-junk` |
| Look up open-access links with Unpaywall | `--pdfs`, optionally `--pdf-blocks ID ...` |
| Save an editable provider configuration or use an overlay | `--init-backends`, `--backends-file FILE` |
| Choose an automatic report | `--report-level`, `--report-format`, `--report-lang`, or `--no-report` |
| Replay saved count history offline | `--publish-history RUN_DIR` |

The default research directory is `lit/`. Use `--outdir DIR` for a different project. Logging options are `--verbose`, `--quiet` and `--log-dir DIR`. On scripts with subcommands, place these options after the subcommand. Use `--help` for accepted values.

## Manage a project

| `project.py` command | Purpose |
| --- | --- |
| `init --name NAME [--description TEXT]` | Create the project index. |
| `status` | List members, labels and the latest project report. |
| `ingest FILE ...` or `ingest --inbox` | Use `--name` as a source label. The import ID identifies this action. Set `--kind` and `--block` when needed. Link exports from the same search with `--same-search-as ID`. Record a correction with `--supersedes ID --who NAME`. Use `exclude ID` if the earlier action should be omitted from reports. Record provenance with `--method`, `--who`, `--origin` and `--note`. |
| `label ID TEXT`, `exclude ID`, `include ID` | Label a member, hide it in project reports, or restore it. |
| `alias OLD NEW` | Map a renamed query block. |
| `oa [--members ID ...]` | Look up open-access links for saved records. |

For a manual Web of Science export, run `python wos_manual.py prep --queries FILE`. Follow the generated checklist, use `walk` for guided entry, and `ingest` for the exported RIS. `status` shows progress.

## Report

`python report.py RUN_DIR` reads one archive. `--latest` selects the newest run. `--project` combines included members. Adding `--latest` to project mode selects its newest member, which can be a manual import.

| Task | `report.py` options |
| --- | --- |
| Output | `--level simple/intermediate/full`, `--format md html tex pdf txt`, `--lang en/pt-BR/es/de/fr`, `--out DIR`, `--basename NAME` |
| Project members | `--since DATE`, `--until DATE`, `--sources auto/manual/all` |
| Records | `--blocks`, `--backends`, `--year-from`, `--year-to`, `--min-citations`, `--oa-only` |
| Metric threshold and display | `--metric NAME`, `--min-metric N`, `--sort cited/year/metric`, `--top N` |
| Additional inputs | `--records FILE ...` adds records to this report. In project mode `--diff` lists references first seen anywhere in the project during the selected period. Retrieval totals include repeat finds. |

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
| `runs/<run-id>/` | `blocks.json`, exact queries, counts, errors, retrieved records, combined exports, run metadata and log |
| `manual/<import-id>/` | `originals/` preserves the input files. `records.json` contains parsed rows. `source.json` records acquisition details, file hashes and links to related imports. Older named directories remain readable |
| `project.json` | Labels, member exclusions, block aliases and report defaults |
| `counts_history.csv` | `timestamp,block,backend,count,run_id` on the development branch. Older four-column rows retain timestamp IDs. |
| `prisma.json` in a run, `screening.json` at project level | Researcher-supplied screening totals |
| `journals/metrics.json`, `reports/`, `logs/` | Saved metrics, project reports and invocation logs |

Merged records carry a source tag in `found_by` and a date in `first_seen`. The tool currently uses DOI or a normalized title prefix to identify duplicates. Review ambiguous matches and keep original inputs. [Known issues and supporting evidence](docs/CODE_REVIEW_v3.6.1.md)
