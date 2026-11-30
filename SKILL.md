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
3. A counts-only run can help refine a query. For the full run, omit
   `--counts-only`. Record the databases, exact queries, retrieval limits and
   failures. A count or citation ranking alone cannot establish a research gap.
4. Import external references with their origin and method. Save the import ID.
   Use `--same-search-as ID` when the researcher identifies a repeat export from the same search. Review the retrieved
   titles and abstracts, including recent work. When reference lists lead to
   foundational papers, record that route as citation searching.
5. Use a date-bounded project `--diff` to report first discoveries. Include the
   retrieval total so the researcher can also see repeat finds. Supply known screening totals
   from their evidence. Leave unknown values for the researcher to resolve.

```sh
python project.py init --outdir study/lit --name Study
python librarian.py --queries study/lit/queries.json --outdir study/lit --backends openalex --counts-only
python librarian.py --queries study/lit/queries.json --outdir study/lit --backends openalex
python project.py ingest references.ris --outdir study/lit --name snowball --method citation
python report.py --project --outdir study/lit --level full --format md
```

Each automated search prints its archive path. Use its full folder name to
identify it later. Project reports discover saved runs and imports automatically.
For Web of Science, use the licensed API or the manual export workflow.
Access databases through documented APIs, and look up legal open-access links
through Unpaywall. Keep credentials and research exports private.

[CLI and file reference](AGENTS.md) · [Researcher's manual](docs/USER_MANUAL.md)
