# scitech-librarian
<!-- source-digest: 7072865c489efdeb -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · **Deutsch** · [Français](README.fr.md)

Durchsuchen Sie wissenschaftliche Datenbanken und speichern Sie die jeweilige Suchanfrage. So können Sie bei einer Aktualisierung auf die ursprünglichen Belege zurückgreifen. SciTech Librarian erstellt PRISMA-2020-Flussdiagramme und PRISMA-S-Checklisten für einzelne Suchen und ganze Projekte.

## Die erste Suche starten

Sie benötigen Python ab Version 3.9. Dieses Beispiel ruft für den Suchblock zu Solarzellen aus der mitgelieferten Datei bis zu fünf Datensätze von arXiv ab. Führen Sie die Befehle in einem Terminal aus.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Öffnen Sie den HTML-Bericht im Verzeichnis, das der letzte Befehl ausgibt. Unter `lit/runs/` liegen für jeden Lauf die Suchanfragen, Trefferzahlen und abgerufenen Datensätze. Öffnen Sie `all_records.ris` in Ihrer Literaturverwaltung.

Kopieren Sie für Ihre eigene Recherche `queries.example.json`, passen Sie die Suchbegriffe an und übergeben Sie die Kopie mit `--queries`. Wählen Sie Datenbanken mit `--backends`. Nutzen Sie für Suchen und Importe eines Projekts dasselbe `--outdir`.

## Weiterlesen

- [Benutzerhandbuch](docs/USER_MANUAL.de.md) ([HTML](docs/USER_MANUAL.de.html) · [PDF](docs/USER_MANUAL.de.pdf)) · [Recherchebeispiel](docs/WALKTHROUGH.md)
- [Anleitung für Agenten](SKILL.md) · [CLI](AGENTS.md)
- [Beispiel eines Projektberichts](samples/project/report.md). Die Beispielberichte wurden mit Version 3.6.0 erstellt.

## Geplante Erweiterungen

Zu den möglichen Quellen gehören Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo und ClinicalTrials.gov. [Bewertung der Quellen](docs/FUTURE_BACKENDS.md) · [Aktueller Entwurf](docs/DESIGN.md) · [Wartungsentscheidungen](docs/MAINTENANCE_BASELINE.md)

## Lizenz

Nutzungsbedingungen und Zitierhinweise finden Sie unten. Für die Datensätze gelten die Bedingungen der jeweiligen Datenbank. [Apache-2.0](LICENSE) · [Zitierhinweise](CITATION.cff) · [Datennutzung](docs/THIRD_PARTY.md) · [Sicherheit](SECURITY.md)

### Gewährleistung und Haftung

Die Software wird ohne Gewähr bereitgestellt. Die Abschnitte 7 und 8 der Apache-Lizenz beschränken die Haftung für Schäden, soweit gesetzlich zulässig und schriftlich nichts anderes vereinbart wurde.

Das Projekt ist unabhängig und mit keinem der folgenden Anbieter verbunden — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
