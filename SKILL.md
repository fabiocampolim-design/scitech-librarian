---
name: literature-search
description: Use SciTech Librarian to run or update a researcher's literature search, import references, or report a search using PRISMA 2020 and PRISMA-S.
---

# Literature search

Run the scripts from the researcher's SciTech Librarian installation. Pass the same
research directory to each command with `--outdir`. The examples below assume the
current directory contains the scripts and the research project uses `study/lit`.

1. Agree on the research question, query blocks and databases. Honor a named
   source with an explicit `--backends` argument. If more sources would help,
   ask the researcher before adding them. Use `--list` to inspect configuration.
2. For a new project, initialize the directory and copy `queries.example.json`
   to `study/lit/queries.json`. Edit the copy with the researcher. Reuse the
   project directory for updates. Term groups are joined by AND, terms within
   each group by OR.
3. For an agreed vocabulary trial, use `--exploratory` in the study's research
   directory. Add `--counts-only` if only counts are needed. For formal retrieval,
   omit both flags. Record the databases, exact queries, retrieval limits and
   failures. A count or citation ranking alone cannot establish a research gap.
   If arXiv repeatedly returns HTTP 429, stop querying arXiv for the rest of
   the session. In the search summary, mark coverage for the affected arXiv
   queries as pending and report any counts or records already received.
   When a researcher authorizes retrying a partial run, repeat its search options
   with `--retry-of RUN_ID`. Keep both attempt IDs. An independent search uses a new run without this flag.
4. Import external references with their origin and method. Mark pilot exports
   with `project.py ingest --exploratory` or start a guided pilot with
   `wos_manual.py walk --exploratory`. Save the import ID. Linked batches inherit the designation.
   Use `--same-search-as ID` when the researcher identifies a repeat export from the same search. Review the retrieved
   titles and abstracts, including recent work. When reference lists lead to
   foundational papers, record that route as citation searching. For automated
   citation searching, agree on seed DOIs, providers, direction and a per-call
   retrieval cap before running `project.py snowball`. It follows one generation
   and never expands seeds automatically. Report partial coverage and preserve
   its acquisition ID. After the worker exits, `snowball --publish ID` publishes
   saved pages offline without repeating the search.
   When local OA copies are requested, agree on members, record keys and a cap
   before using `project.py download-pdfs`. It follows saved positive PDF links
   and records failures. Use `--retry DOWNLOAD_ID` for unfinished files. Record
   full-text and screening decisions separately from download outcomes.
   For requested metadata/status checks, select `verify-dois --backends` explicitly.
   Inspect dated notices and disagreements. DOI candidates remain unassigned until
   a reviewer checks them. For optional rule suggestions or false-negative QA,
   use `suggest-screening` and `sample-screening`; keep their artifact IDs and
   finalize actual decisions with the attributed screening commands.
5. Use a date-bounded project `--diff` to report first discoveries. Include the
   retrieval total so the researcher can also see repeat finds. Supply known screening totals
   from their evidence. Check the project form’s `members` list against the
   researcher’s screening log before applying totals to a selection. Leave
   unknown values for the researcher to resolve.
6. Attribute project changes with `--who` and the actual `--reason`. For screening,
   act as an agent only after the researcher runs `project.py authorize NAME`.
   Use your own name and `--agent`. Read the decision history before correcting an entry.
   Preserve a report's receipt ID so the researcher can recover the version they cited.

```sh
python project.py init --outdir study/lit --name Study --who Reviewer --reason Protocol
python librarian.py --queries study/lit/queries.json --outdir study/lit --backends openalex --counts-only --exploratory
python librarian.py --queries study/lit/queries.json --outdir study/lit --backends openalex
python project.py ingest references.ris --outdir study/lit --name snowball --method citation
python report.py --project --outdir study/lit --level full --format md
```

Each automated search prints its archive path. Use its full folder name to
identify it later. Project reports discover saved runs and imports automatically.
For Web of Science, use the licensed API or the manual export workflow.
Access databases through documented APIs, and look up legal open-access links
through Unpaywall. Keep credentials and research exports private.

[CLI and file reference](AGENTS.md) · [Researcher's manual](docs/USER_MANUAL.md) · [Citation searching](docs/CITATION_SEARCH.md) · [PDF downloads](docs/PDF_DOWNLOADS.md)
