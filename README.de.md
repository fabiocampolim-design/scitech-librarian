# scitech-librarian
<!-- source-digest: bcdfda5e4980b20b -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · **Deutsch** · [Français](README.fr.md)

Durchsuchen Sie wissenschaftliche Datenbanken und speichern Sie die jeweilige Suchanfrage. So können Sie bei einer Aktualisierung auf die ursprünglichen Belege zurückgreifen. SciTech Librarian erstellt PRISMA-2020-Flussdiagramme und PRISMA-S-Checklisten für einzelne Suchen und ganze Projekte.

## Die erste Suche starten

Sie benötigen Python ab Version 3.9. Dieses Beispiel ruft für den Suchblock zu Solarzellen aus der mitgelieferten Datei bis zu fünf Datensätze von arXiv ab. Führen Sie die Befehle in einem Terminal aus. arXiv funktioniert ohne API-Schlüssel.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Ersetzen Sie `Reviewer` und die Beispielbegründung durch den tatsächlichen Namen und Grund. Der Name kann auch in `LIBRARIAN_ACTOR` stehen.

Öffnen Sie den HTML-Bericht im Verzeichnis, das der letzte Befehl ausgibt. Unter `lit/runs/` liegen für jeden Lauf die Suchanfragen, Trefferzahlen und abgerufenen Datensätze. Öffnen Sie `all_records.ris` in Ihrer Literaturverwaltung.

Kopieren Sie für Ihre eigene Recherche `queries.example.json`, passen Sie die Suchbegriffe an und übergeben Sie die Kopie mit `--queries`. Wählen Sie Datenbanken mit `--backends`. Nutzen Sie für Suchen und Importe eines Projekts dasselbe `--outdir`.

### Schlüssel einrichten und Zugriff prüfen

Für Datenbanken mit Schlüssel kopieren Sie die [Zugangsdatenvorlage](.env.example) nach `.env` neben `librarian.py`. Verwenden Sie unter macOS/Linux `cp .env.example .env` und in PowerShell `Copy-Item .env.example .env`. Ersetzen Sie in der privaten Kopie die Platzhalter für die benötigten Dienste. Bereits gesetzte Umgebungsvariablen haben Vorrang. Die Vorlage verlinkt die Seiten der Anbieter für API-Schlüssel.

```dotenv
SCOPUS_API_KEY=your-scopus-key
WOS_STARTER_KEY=your-web-of-science-key
ADS_TOKEN=your-nasa-ads-token
OPENALEX_API_KEY=your-openalex-key
CONTACT_EMAIL=you@example.org
```

Prüfen Sie den Zugang etwa mit `python librarian.py --selftest --backends scopus`. Erfordert Ihr Abonnement einen Zugang über das Campusnetz, verbinden Sie sich zuerst mit dem VPN Ihrer Einrichtung. Librarian meldet fehlende Schlüssel, verweigerten Zugriff und Netzwerkfehler. Den VPN-Status kann das Programm nicht erkennen. Auch ein ungültiger Schlüssel oder eine fehlende API-Berechtigung kann zur Ablehnung führen.

## Eine Literaturrecherche fortführen

Ein Suchblock verbindet Synonyme mit OR und verschiedene Konzepte mit AND. Wählen Sie Datenbanken, die Ihr Fachgebiet abdecken. Librarian übersetzt den Block in die jeweilige Suchsyntax und archiviert die tatsächlich übermittelte Anfrage. Forschende und Studierende können die Skripte selbst ausführen oder ihrem Agenten den Projektordner und die Suchanleitung geben.

Bewahren Sie den Ordner für die nächste Aktualisierung auf. Sie können erneut suchen oder Literaturhinweise von Kollegen mit Herkunft und Datum importieren. Für jeden Nachweis gilt der erste Fund im gesamten Projekt. Findet ADS einen Artikel im Januar und Scopus denselben Artikel im Februar, zählt er im Februar als abgerufener Datensatz. Sein Erstfund liegt im Januar.

## Die PRISMA-Flussdiagramme lesen

| Ein Suchlauf in Datenbanken | Zwei unabhängige Suchen in einem Projekt |
| --- | --- |
| [![Ein Suchlauf mit 5.705 Treffern und 1.228 eindeutigen Nachweisen](samples/img/simple_p3.png)](samples/simple/report.pdf) | [![Projekt mit 5.944 Treffern und 1.228 eindeutigen Nachweisen](samples/img/project_prisma.png)](samples/project/report.pdf) |

Die spätere Suche ergab **5.705 gemeldete Treffer** und **1.323 gespeicherte Datensätze**. Nach dem Entfernen von 37 Datensätzen aufgrund der Publikationsquelle und 58 Dubletten blieben **1.228 eindeutige Nachweise**. Beide unabhängigen Suchen zusammen ergaben **5.944 gemeldete Treffer**, **1.328 gespeicherte Datensätze** und dieselben **1.228 eindeutigen Nachweise**. Für MLP/OpenAlex sind mehr Zeilen gespeichert als Treffer gemeldet wurden. Die Abruflücke bleibt daher unbekannt.

Die Zahlen für Screening und Volltextbeschaffung bleiben unbekannt. Tragen Sie beobachtete Werte für einen Lauf in `prisma.json` und für ein Projekt in `screening.json` ein. Die Hinweise zu den Beispielen nennen Archive, Umfang und Berichtsgenerator. [Hinweise zu den Beispielen](samples/README.md) · [PRISMA-2020-Flussdiagramme](https://www.prisma-statement.org/prisma-2020-flow-diagram) · [PRISMA-S-Leitfaden](https://www.prisma-statement.org/prisma-search)

## Weiterlesen

- [Benutzerhandbuch](docs/USER_MANUAL.de.md) ([HTML](docs/USER_MANUAL.de.html) · [PDF](docs/USER_MANUAL.de.pdf)) · [Recherchebeispiel](docs/WALKTHROUGH.md)
- [Anleitung für Agenten](SKILL.md) · [CLI](AGENTS.md)
- [Beispiel eines Projektberichts](samples/project/report.md). Die abgebildeten Berichte wurden mit Version 3.7.0 erstellt. Das [Beispiel für das Februar-Update](samples/project/report_diff.md) verwendet fiktive Datensätze.

## Geplante Erweiterungen

Zu den möglichen Quellen gehören Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo und ClinicalTrials.gov. [Bewertung der Quellen](docs/FUTURE_BACKENDS.md) · [Aktueller Entwurf](docs/DESIGN.md) · [Wartungsentscheidungen](docs/MAINTENANCE_BASELINE.md)

## Lizenz

Nutzungsbedingungen und Zitierhinweise finden Sie unten. Für die Datensätze gelten die Bedingungen der jeweiligen Datenbank. [Apache-2.0](LICENSE) · [Zitierhinweise](CITATION.cff) · [Datennutzung](docs/THIRD_PARTY.md) · [Sicherheit](SECURITY.md)

### Gewährleistung und Haftung

Die Software wird ohne Gewähr bereitgestellt. Die Abschnitte 7 und 8 der Apache-Lizenz beschränken die Haftung für Schäden, soweit gesetzlich zulässig und schriftlich nichts anderes vereinbart wurde.

Das Projekt ist unabhängig und mit keinem der folgenden Anbieter verbunden — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago, IEEE.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
