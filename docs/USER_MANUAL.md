---
title: "scitech-librarian — User Manual"
subtitle: "version 3.7.0"
date: "2026-12-08"
lang: "en"
---

**English** · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Set up a review

Run the scripts from the clone with Python 3.9 or newer. Keep one research directory per project. The examples use the default, `lit/`. For another location, pass the same `--outdir` to each command.

Copy `queries.example.json` to `queries.json` and edit the copy. Set provider credentials in your environment or the optional `.env` file next to the scripts. Environment variables take precedence. `--list` shows configured sources. `--selftest` sends live requests. Replace `Reviewer` and the example reason with the actual decision maker and rationale. You can set `LIBRARIAN_ACTOR` in your environment.

For separate software and research folders, follow the [CLI and agent quickstart](CLI_AND_AGENT_QUICKSTART.md).

```sh
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --list
```

Choose each search and access check with `--backends`, or save the approved list with `project.py init --backends`. Change it with `approve-backends`. Decisions require the actual `--who` and `--reason`. For a custom credential destination, pass `--credential-host ENV=ORIGIN` on each invocation. Store only the variable name in the provider overlay. Use the exact HTTPS origin without a URL path.

# 2. Define and run a search

Give each block an ID, a title and groups of search terms. Librarian joins terms within a group with OR and joins groups with AND. The example searches for solar cells AND moisture. Each provider receives its own query syntax.
Save this example as `queries.json` to run the two commands below.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Mark a vocabulary trial with `--exploratory` to archive it outside formal totals. Add `--counts-only` to skip retrieval. `--limit` caps records per block and provider in provider order. A low count alone cannot establish a research gap.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv \
  --counts-only --exploratory
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Find the evidence

In the printed run folder, check `state.json` and `errors.json`. Partial runs keep received pages. Read `queries.json` for search strings, `counts.json` for reported hits and `oa.json` for Unpaywall results when requested. Kept records are in `records/`, venue removals in `junk.json`. Open `all_records.ris` in your reference manager.

`meta.json` stores the run ID (timestamp plus UUID), also the folder name. Older timestamp-only IDs still work. In `counts_history.csv`, `timestamp` is the start time and `run_id` distinguishes simultaneous runs. To retry a partial search, repeat its command with `--retry-of RUN_ID`. Both attempts stay archived. A record returned by both counts once in that search.

If history publication fails, correct the error and replay saved counts offline. Replace `RUN_DIR` with the archive path.

```sh
python librarian.py --publish-history RUN_DIR
```

If a regular search still says running after its worker exits, finalize the saved evidence offline with `python librarian.py --recover-run RUN_ID --outdir lit`. Recovery checks the writer lock and saved pages. A legacy archive without the locking protocol also requires `--confirm-stopped --who NAME --reason TEXT` after you establish that its worker has stopped. The original operator remains recorded. `--publish-history` replays saved history. `--retry-of` starts a new attributed attempt.

# 4. Add an external source

Export RIS, BibTeX, CSV or JSON from your reference manager. `--name` labels the source. Each import has a permanent ID and keeps its original files, even if you reuse a name. Use `--method citation` for a reference list and `--method database` for a database export. Find the ID with `project.py status`.

For another export from the same search, pass `--same-search-as ID`. Identical files in that search count once toward retrieval. To record a correction, use `--supersedes ID --who NAME --reason TEXT`. Both originals remain in the archive.

Supported publication types, bibliography fields and interchange limits are described in the [bibliography guide](BIBLIOGRAPHY_METADATA.md).

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

For a database that reported 37 hits, record the count and search date when importing the rows you exported. The report shows the observed hits and the number of records actually imported separately.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

For Web of Science, use an entitled Starter API key or the manual helper. Run `wos_manual.py prep`, then `walk` and `ingest`. For a pilot, use `walk --exploratory` or mark a direct export with `project.py ingest --exploratory`. Linked batches inherit the designation.

To follow cited references or citing papers, use `project.py snowball` with explicitly selected seed DOIs, providers, direction and a limit. It follows one generation and archives a citation import. [Citation-search workflow](CITATION_SEARCH.md)

Member, date, database and block selection define the acquisition population. Year, citations, OA and metric filters select the bibliography. For 1,500 hits and six acquired rows, one venue removal and one duplicate leave four unique references. An OA view can show one and omit three. The 1,494 unacquired hits concern coverage. Actual screening and full-text outcomes stay unknown. Calendar filters use the original local recording day. Older timestamps with unknown offsets leave cross-zone order uncertain. The search date on a manual export describes the database search.

# 5. Report and update

Use `--latest` for the newest automated run. Use `--project` to combine included runs and manual sources. Report levels are `simple`, `intermediate` and `full`. Markdown, HTML, text, LaTeX and PDF are available. `--lang` sets the report language. Records and query strings keep their original text.

The update below lists references first seen anywhere in the project during February. Its retrieval totals include records found again in February. An earlier manual import also establishes a first appearance.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Record observed counts with `project.py aggregate FIELD N --who NAME --reason TEXT`. By default they cover all included formal archives. Use `--members` to name a specific population. Legacy forms remain readable: `prisma.json` for a run and `screening.json` for a project. Check the form’s `members` list against the screening log. A filtered population needs its own evidence.

For individual decisions, list keys with `project.py records`. Use `screen KEY title include` or `screen KEY fulltext exclude` with the reviewer and reason. Agents need a recorded grant from `authorize NAME` and use `--agent`. Correct a decision by repeating its command. Use `history` to trace the original and correction, `reconcile` for conflicting totals and `link-study` for publications from one study. Restore a cited report with `report.py --replay ID --out DIR`.

Optional `project.py suggest-screening` and `project.py sample-screening` save researcher-authored rule suggestions and reproducible review samples. Reviewers record actual decisions separately. [Screening assistance](SCREENING_ASSISTANCE.md)

Use `project.py oa` with `UNPAYWALL_EMAIL` for open-access links. `CONTACT_EMAIL` remains a fallback when `UNPAYWALL_EMAIL` is unset; an explicitly empty `UNPAYWALL_EMAIL` prevents lookup. [Provider contact settings](PROVIDER_CONTACTS.md)

Use `project.py download-pdfs` to download saved positive OA PDF links within a selected scope and cap. Record full-text retrieval and screening decisions separately from download outcomes. [PDF downloads](PDF_DOWNLOADS.md)

Use `project.py verify-dois` with explicitly selected providers for dated metadata and publication-status observations. DOI candidates require reviewer approval and do not replace saved records. [DOI verification](DOI_VERIFICATION.md)

Use `journals.py fetch` for venue metrics or import licensed JCR data. Keep the provider and year with any value you cite.

For an approved private PDF repository, add `--allow-local-network` to the initial download. Its retry inherits that choice and the original limits. The timeout covers the transfer from DNS through the response body. Keep any UTF-8 companion named by a fallback PDF with the PDF itself. Receipt replay restores both. The receipt can contain local paths, command arguments and study data. Review each derivative before sharing and keep the complete research directory private.

[Command and file reference](../AGENTS.md) · [JCR import](JCR_IMPORT.md) · [Worked example](WALKTHROUGH.md) · [Historical review of v3.6.1](CODE_REVIEW_v3.6.1.md)
