---
title: "scitech-librarian — User Manual"
subtitle: "version 3.6.1"
date: "2026-09-07"
lang: "en"
---

**English** · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Set up a review

Run the scripts from the clone with Python 3.9 or newer. Keep one research directory per project. The examples use the default, `lit/`. For another location, pass the same `--outdir` to each command.

Copy `queries.example.json` to `queries.json` and edit the copy. Set provider credentials in your environment or the optional `.env` file next to the scripts. Environment variables take precedence. `--list` shows configured sources. `--selftest` sends live requests.

```sh
python project.py init --name "Solar cell review"
python librarian.py --list
```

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

Select sources explicitly. A counts-only run helps check vocabulary and coverage. Remove `--counts-only` to retrieve records. `--limit` caps retrieval per block and provider in the order the provider returns results. A small count alone cannot establish a research gap.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --counts-only
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Find the evidence

Open the run directory printed on completion. Use `queries.json` for the strings sent, `counts.json` for reported hits and `errors.json` for failed calls. `records/` contains retrieved records that passed the venue filter. `junk.json` holds removed records when present. Open `all_records.ris` in Zotero, Mendeley or EndNote. Check `state.json` before using a run. A partial run keeps the pages received. Inspect `errors.json` for retrieval failures and `oa.json` for unresolved Unpaywall lookups when requested.

`meta.json` records a timestamp-plus-UUID run ID. The full folder name identifies the run even after moving the project. Older timestamp-only archives still work. In `counts_history.csv`, `timestamp` records the start time and `run_id` distinguishes simultaneous searches.

If writing history fails, correct the reported problem. Replace `RUN_DIR` below with the archive path. The command reads saved counts offline and can be repeated.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Add an external source

Export RIS, BibTeX, CSV or JSON from your reference manager. `--name` labels the source. Each import has a permanent ID and keeps its original files, even if you reuse a name. Use `--method citation` for a reference list and `--method database` for a database export. Find the ID with `project.py status`.

For another export from the same search, pass `--same-search-as ID`. Identical files in that search count once toward retrieval. To record a correction, use `--supersedes ID --who NAME`. Both originals remain in the archive.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

For a database that reported 37 hits, record the count and search date when importing the rows you exported. The report shows the observed hits and the number of records actually imported separately.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

For Web of Science, the `wos` backend uses an entitled Starter API key. For a manual search, `wos_manual.py prep` prepares queries, `walk` guides entry in the interface and `ingest` imports the exported RIS.

# 5. Report and update

Use `--latest` for the newest automated run. Use `--project` to combine included runs and manual sources. Report levels are `simple`, `intermediate` and `full`. Markdown, HTML, text, LaTeX and PDF are available. `--lang` sets the report language. Records and query strings keep their original text.

The update below lists references first seen anywhere in the project during February. Its retrieval totals include records found again in February. An earlier manual import also establishes a first appearance.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Enter observed screening totals in `prisma.json` for a run or `screening.json` for the project. Regenerate the unfiltered report for that population. Filtered reports leave screening stages unknown.

Use `project.py oa` with `CONTACT_EMAIL` for open-access links. Use `journals.py fetch` for venue metrics or import licensed JCR data. Keep the provider and year with any value you cite.

[Command and file reference](../AGENTS.md) · [JCR import](JCR_IMPORT.md) · [Worked example](WALKTHROUGH.md) · [Known limitations](CODE_REVIEW_v3.6.1.md)
