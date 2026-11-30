# scitech-librarian

**English** · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · [Deutsch](README.de.md) · [Français](README.fr.md)

Search scholarly databases, save the query sent to each one, and return to the same evidence when a review is updated. SciTech Librarian creates PRISMA 2020 flow diagrams and PRISMA-S checklists for a single search or a research project.

## Run your first search

Use Python 3.9 or newer. This example retrieves up to five arXiv records for the solar-cell block in the supplied query file. Run the commands from a terminal.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Open the HTML report in the directory printed by the last command. In `lit/runs/`, each search keeps its query strings, counts and retrieved records. Open `all_records.ris` in your reference manager.

For your own review, copy `queries.example.json`, edit its terms, and pass the copy with `--queries`. Select your databases with `--backends`. Use the same `--outdir` across searches and imports for that project.

## Where to go next

- [Researcher’s manual](docs/USER_MANUAL.md) ([HTML](docs/USER_MANUAL.html) · [PDF](docs/USER_MANUAL.pdf)) · [Worked search](docs/WALKTHROUGH.md)
- [Agent instructions](SKILL.md) · [CLI](AGENTS.md)
- [Sample project report](samples/project/report.md). The sample reports were produced by version 3.6.0.

## Roadmap

Candidate sources include Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo and ClinicalTrials.gov. [Provider evaluation](docs/FUTURE_BACKENDS.md) · [Current design](docs/DESIGN.md) · [Maintenance decisions](docs/MAINTENANCE_BASELINE.md)

## Licence

See the software licence and citation details below. Each database sets the terms for its records. [Apache-2.0](LICENSE) · [Citation](CITATION.cff) · [Data terms](docs/THIRD_PARTY.md) · [Security](SECURITY.md)

### Disclaimer

The software is provided as is, without warranties. Liability is limited under sections 7 and 8 of the Apache License. The authors are not liable for damages except as required by law or agreed in writing.

This is an independent project. It is not affiliated with OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
