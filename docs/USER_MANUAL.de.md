---
title: "scitech-librarian — Benutzerhandbuch"
subtitle: "Version 3.6.1"
date: "2026-09-07"
lang: "de"
source-digest: "25eab9eec181dbb1"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · **Deutsch** · [Français](USER_MANUAL.fr.md)

# 1. Recherche einrichten

Führen Sie die Skripte mit Python ab Version 3.9 im geklonten Repository aus. Verwenden Sie pro Projekt ein Forschungsverzeichnis. Die Beispiele nutzen den Standard `lit/`. Für einen anderen Speicherort geben Sie bei jedem Befehl dasselbe `--outdir` an.

Kopieren Sie `queries.example.json` nach `queries.json` und bearbeiten Sie die Kopie. Hinterlegen Sie Zugangsdaten in der Umgebung oder in der optionalen Datei `.env` neben den Skripten. Umgebungsvariablen haben Vorrang. `--list` zeigt konfigurierte Quellen an. `--selftest` sendet echte Anfragen.

```sh
python project.py init --name "Solar cell review"
python librarian.py --list
```

# 2. Suche formulieren und ausführen

Jeder Block enthält eine ID, einen Titel und Gruppen von Suchbegriffen. Librarian verknüpft Begriffe innerhalb einer Gruppe mit OR und die Gruppen mit AND. Das Beispiel sucht nach Solarzellen UND Feuchtigkeit. Jeder Anbieter erhält die Abfrage in seiner eigenen Syntax.
Speichern Sie das Beispiel als `queries.json`, um die beiden folgenden Befehle auszuführen.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Wählen Sie die Quellen ausdrücklich aus. Ein Lauf mit reiner Trefferzählung hilft, Wortwahl und Abdeckung zu prüfen. Entfernen Sie `--counts-only`, um Datensätze abzurufen. `--limit` begrenzt den Abruf je Block und Anbieter in der Reihenfolge des Anbieters. Eine geringe Trefferzahl allein belegt keine Forschungslücke.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --counts-only
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Belege finden

Öffnen Sie das am Ende ausgegebene Laufverzeichnis. `queries.json` enthält die gesendeten Abfragen, `counts.json` die gemeldeten Trefferzahlen und `errors.json` fehlgeschlagene Aufrufe. Unter `records/` liegen die abgerufenen Datensätze nach dem Quellenfilter. Entfernte Datensätze stehen gegebenenfalls in `junk.json`. Öffnen Sie `all_records.ris` in Zotero, Mendeley oder EndNote. Prüfen Sie vor der Auswertung `state.json`. Bei einem Teilergebnis bleiben die empfangenen Seiten erhalten. Abruffehler stehen in `errors.json`, ungeklärte Unpaywall-Abfragen bei angeforderter Abfrage in `oa.json`.

`meta.json` führt eine Lauf-ID aus Zeitstempel und UUID. Der vollständige Ordnername identifiziert den Lauf auch nach einem Umzug. Ältere Archive mit reinem Zeitstempel bleiben lesbar. In `counts_history.csv` gibt `timestamp` den Startzeitpunkt an, `run_id` unterscheidet gleichzeitige Suchen.

Schlägt das Speichern des Verlaufs fehl, beheben Sie den gemeldeten Fehler. Ersetzen Sie unten `RUN_DIR` durch den Archivpfad. Der Befehl liest die gespeicherten Trefferzahlen offline und kann wiederholt werden.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Externe Quellen hinzufügen

Exportieren Sie RIS, BibTeX, CSV oder JSON aus Ihrer Literaturverwaltung. `--name` bezeichnet die Quelle. Jeder Import erhält eine dauerhafte ID und bewahrt die Originaldateien, auch wenn Sie denselben Namen verwenden. Nutzen Sie `--method citation` für Literaturverzeichnisse und `--method database` für Datenbankexporte. `project.py status` zeigt die ID.

Für einen weiteren Export derselben Suche verwenden Sie `--same-search-as ID`. Identische Dateien zählen für diese Suche einmal zum Abruf. Eine Korrektur kennzeichnen Sie mit `--supersedes ID --who NAME`. Beide Originale bleiben im Archiv.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Hat die Datenbank 37 Treffer gemeldet, geben Sie beim Import der exportierten Datensätze die Trefferzahl und das Suchdatum an. Der Bericht weist gemeldete Treffer und tatsächlich importierte Datensätze getrennt aus.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Für Web of Science nutzt `wos` einen berechtigten Schlüssel der Starter API. Für die manuelle Suche bereitet `wos_manual.py prep` die Abfragen vor, `walk` führt durch die Eingabe und `ingest` importiert die exportierte RIS-Datei.

# 5. Bericht erstellen und aktualisieren

Mit `--latest` wählen Sie den jüngsten automatischen Lauf, mit `--project` führen Sie die einbezogenen Läufe und manuellen Quellen zusammen. Verfügbar sind `simple`, `intermediate` und `full` sowie Markdown, HTML, Text, LaTeX und PDF. `--lang` legt die Berichtssprache fest. Datensätze und Suchanfragen behalten ihren Originaltext.

Die folgende Aktualisierung listet Nachweise auf, die im gesamten Projekt erstmals im Februar auftauchten. Die Abrufzahlen enthalten auch im Februar erneut gefundene Datensätze. Ein früherer manueller Import bestimmt ebenfalls das Datum des Erstfunds.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Tragen Sie beobachtete Screeningzahlen für einen Lauf in `prisma.json` oder projektweit in `screening.json` ein. Erstellen Sie den ungefilterten Bericht für diese Population erneut. In gefilterten Berichten bleiben die Screeningzahlen unbekannt.

Mit `project.py oa` und `CONTACT_EMAIL` finden Sie Open-Access-Links. `journals.py fetch` ruft Zeitschriftenkennzahlen ab. Lizenzierte JCR-Daten können Sie importieren. Nennen Sie zu jeder zitierten Kennzahl den Anbieter und das Jahr.

[Befehls- und Dateireferenz](../AGENTS.md) · [JCR-Import](JCR_IMPORT.md) · [Recherchebeispiel](WALKTHROUGH.md) · [Bekannte Einschränkungen](CODE_REVIEW_v3.6.1.md)
