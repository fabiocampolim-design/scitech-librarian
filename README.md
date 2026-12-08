# scitech-librarian

**English** · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · [Deutsch](README.de.md) · [Français](README.fr.md)

Search scholarly databases, save the query sent to each one, and return to the same evidence when a review is updated. SciTech Librarian creates PRISMA 2020 flow diagrams and PRISMA-S checklists for a single search or a research project.

## Run your first search

With Python 3.9 or newer, run these commands in a terminal to retrieve up to five arXiv records about solar cells. This example needs no API key.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Replace `Reviewer` and the example reason with the actual decision maker and rationale. You can set `LIBRARIAN_ACTOR` in your environment.

Open the HTML report in the directory printed by the last command. In `lit/runs/`, each search keeps its query strings, counts and retrieved records. Open `all_records.ris` in your reference manager.

For your own review, copy `queries.example.json`, edit its terms, and pass the copy with `--queries`. Select your databases with `--backends`. Use the same `--outdir` across searches and imports for that project.

### Configure keys and check access

For a keyed database, copy the [credential template](.env.example) to `.env` beside `librarian.py`. Use `cp .env.example .env` on macOS/Linux or `Copy-Item .env.example .env` in PowerShell. Open the private copy and fill only the services you use. For example, replace the placeholders below. Existing environment variables take precedence. The template links to the providers’ key pages.

```dotenv
SCOPUS_API_KEY=your-scopus-key
WOS_STARTER_KEY=your-web-of-science-key
ADS_TOKEN=your-nasa-ads-token
OPENALEX_API_KEY=your-openalex-key
CONTACT_EMAIL=you@example.org
```

Check the selected provider before a search, for example with `python librarian.py --selftest --backends scopus`. If your subscription requires campus access, connect to your institution’s VPN first. Librarian reports missing keys, access refusals and network failures. It cannot detect whether your VPN is connected. A refusal can also indicate an invalid key or missing API entitlement.

## How a review grows

A query block groups synonyms with OR and joins concepts with AND. Choose the databases that cover your field. Librarian translates the block for each database and archives the exact query it sent. Researchers and students can run the scripts themselves or give their agent the same project folder and search instructions.

Keep the folder when you return to the question. You can add another search or import a colleague’s references with their origin and date. A project update uses the earliest recorded appearance of each reference. If ADS found a paper in January and Scopus finds it again in February, it counts as a February retrieval and a January discovery.

## Reading the PRISMA figures

| One search run across databases | A project with imported references |
| --- | --- |
| [![Sample run flow showing 5,722 database hits and 1,230 unique records](samples/img/simple_p3.png)](samples/simple/report.pdf) | [![Sample project flow showing eight additional records from citation searching](samples/img/project_prisma.png)](samples/project/report.pdf) |

In the single-run example, the databases reported **5,722 hits** across the queries. Librarian retrieved **1,325 records** within the search limits. After venue filtering and deduplication, **1,230 unique records** were available for screening. The project figure also shows **eight references** found through citation searching. Select either figure to read the full sample PDF.

The sample uses the unique-record count as a provisional screened total. New reports leave screening unknown until you enter observed totals for the population shown. Enter your actual screening, exclusion and inclusion figures in `prisma.json` for a run or `screening.json` for a project, then regenerate the report. The accompanying PRISMA-S checklist records how the search was conducted. [PRISMA 2020 flow diagrams](https://www.prisma-statement.org/prisma-2020-flow-diagram) · [PRISMA-S guidance](https://www.prisma-statement.org/prisma-search)

## Where to go next

- [Researcher’s manual](docs/USER_MANUAL.md) ([HTML](docs/USER_MANUAL.html) · [PDF](docs/USER_MANUAL.pdf)) · [Worked search](docs/WALKTHROUGH.md)
- [Agent instructions](SKILL.md) · [CLI](AGENTS.md)
- [Sample project report](samples/project/report.md). The illustrated reports were produced by version 3.6.0. The [February update example](samples/project/report_diff.md) uses synthetic records.

## Roadmap

Candidate sources include Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo and ClinicalTrials.gov. [Provider evaluation](docs/FUTURE_BACKENDS.md) · [Current design](docs/DESIGN.md) · [Maintenance decisions](docs/MAINTENANCE_BASELINE.md)

## Licence

See the software licence and citation details below. Each database sets the terms for its records. [Apache-2.0](LICENSE) · [Citation](CITATION.cff) · [Data terms](docs/THIRD_PARTY.md) · [Security](SECURITY.md)

### Disclaimer

The software is provided as is, without warranties. Liability is limited under sections 7 and 8 of the Apache License. The authors are not liable for damages except as required by law or agreed in writing.

This is an independent project. It is not affiliated with OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago, IEEE.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
