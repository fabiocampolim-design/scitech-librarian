---
title: "scitech-librarian — Benutzerhandbuch"
subtitle: "Version 3.7.1"
date: "2026-12-10"
lang: "de"
source-digest: "709d56630860bdb4"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · **Deutsch** · [Français](USER_MANUAL.fr.md)

# 1. Recherche einrichten

Nutzen Sie Python 3.9+ im geklonten Repository und einen Ordner pro Projekt. Standard ist `lit/`. Andere Pfade geben Sie mit `--outdir` bei jedem Befehl an.

Kopieren und bearbeiten Sie `queries.example.json` als `queries.json`. Zugangsdaten kommen aus der Umgebung oder der Datei `.env` neben den Skripten. Die Umgebung hat Vorrang. `--list` zeigt die Quellen, `--selftest` sendet Anfragen. Geben Sie Ihren Namen (`LIBRARIAN_ACTOR` oder `--who`) und den Grund an.

Wenn Software und Forschungsdaten in getrennten Ordnern liegen sollen, folgen Sie dem [Schnellstart für CLI und Agenten](CLI_AND_AGENT_QUICKSTART.md).

```sh
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --list
```

Wählen Sie für jede Suche und Zugangsprüfung die Datenbanken mit `--backends` oder speichern Sie die genehmigte Liste mit `project.py init --backends`. Für Änderungen dient `approve-backends`. Entscheidungen erfordern den tatsächlichen Namen und Grund mit `--who` und `--reason`. Für ein eigenes Ziel für Zugangsdaten geben Sie bei jedem Aufruf `--credential-host ENV=ORIGIN` an. In der Anbieterkonfiguration steht nur der Variablenname. Geben Sie den genauen HTTPS-Ursprung ohne URL-Pfad an.

# 2. Suche formulieren und ausführen

Speichern Sie den Block mit ID, Titel und Begriffsgruppen als `queries.json`. Innerhalb einer Gruppe gilt OR, zwischen Gruppen AND. Librarian übersetzt die Abfrage für jeden Anbieter.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Mit `--exploratory` bleibt eine Testsuche im Archiv und außerhalb der formalen Projektzahlen. Ergänzen Sie `--counts-only` für reine Trefferzahlen. `--limit` begrenzt die Datensätze je Block und Anbieter in Lieferreihenfolge. Wenige Treffer allein belegen keine Forschungslücke.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv \
  --counts-only --exploratory
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Belege finden

Prüfen Sie im angegebenen Laufordner `state.json` und `errors.json`. Bei Teilergebnissen bleiben empfangene Seiten erhalten. Suchanfragen stehen in `queries.json`, gemeldete Treffer in `counts.json` und angeforderte Unpaywall-Ergebnisse in `oa.json`. Übernommene Datensätze liegen in `records/`, nach Publikationsort verworfene in `junk.json`. Öffnen Sie `all_records.ris` in Ihrer Literaturverwaltung.

`meta.json` speichert die Lauf-ID aus Zeitstempel und UUID, die auch den Ordner benennt. Alte IDs bleiben gültig. In `counts_history.csv` steht `timestamp` für den Startzeitpunkt, `run_id` unterscheidet gleichzeitige Läufe. Für einen neuen Versuch ergänzen Sie `--retry-of RUN_ID`. Beide Archive bleiben erhalten. Wiederholte Treffer derselben Suche zählen einmal.

Bei einem Verlaufsfehler beheben Sie die Ursache und übernehmen die gespeicherten Zahlen offline. Ersetzen Sie `RUN_DIR` durch den Archivpfad.

```sh
python librarian.py --publish-history RUN_DIR
```

Wird eine Suche nach Ende ihres Prozesses noch als laufend geführt, schließen Sie die gespeicherten Belege offline mit `python librarian.py --recover-run RUN_ID --outdir lit` ab. Dabei werden Schreibsperre und gespeicherte Seiten geprüft. Bei älteren Archiven ohne Sperrprotokoll prüfen Sie zuerst, ob der Prozess beendet ist, und ergänzen `--confirm-stopped --who NAME --reason TEXT`. Die ursprüngliche Bedienperson bleibt verzeichnet. `--publish-history` veröffentlicht den gespeicherten Verlauf erneut. `--retry-of` startet einen neuen zugeordneten Versuch.

# 4. Externe Quellen hinzufügen

Exportieren Sie RIS, BibTeX, CSV oder JSON aus Ihrer Literaturverwaltung. `--name` bezeichnet die Quelle. Jeder Import erhält eine dauerhafte ID und bewahrt die Originaldateien, auch wenn Sie denselben Namen verwenden. Nutzen Sie `--method citation` für Literaturverzeichnisse und `--method database` für Datenbankexporte. `project.py status` zeigt die ID.

Für einen weiteren Export derselben Suche verwenden Sie `--same-search-as ID`. Identische Dateien zählen für diese Suche einmal zum Abruf. Eine Korrektur kennzeichnen Sie mit `--supersedes ID --who NAME --reason TEXT`. Beide Originale bleiben im Archiv.

Unterstützte Publikationstypen, bibliografische Felder und Grenzen des Datenaustauschs beschreibt der [Bibliografieleitfaden](BIBLIOGRAPHY_METADATA.md).

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Geben Sie Suchdatum und gemeldete Trefferzahl an. Der Bericht weist die importierten Datensätze gesondert aus.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Web of Science unterstützt einen berechtigten Starter-API-Schlüssel oder den manuellen Ablauf mit `wos_manual.py prep`, `walk` und `ingest`. Für Testsuchen nutzen Sie `walk --exploratory`, für Pilotexporte `project.py ingest --exploratory`. Verknüpfte Importe übernehmen die Kennzeichnung.

Um zitierte Referenzen oder zitierende Arbeiten zu finden, verwenden Sie `project.py snowball` mit ausdrücklich gewählten Ausgangs-DOIs, Anbietern, Suchrichtung und Abrufgrenze. Der Befehl folgt einer Generation und archiviert einen Zitationsimport. [Ablauf der Zitationssuche](CITATION_SEARCH.md)

Archive, Zeitraum, Datenbanken und Blöcke bestimmen die erfasste Population. Filter für Jahr, Zitationen, Open Access und Metriken bestimmen die Bibliografie. Bei 1.500 Treffern und sechs abgerufenen Datensätzen verbleiben nach einem Ausschluss der Publikationsquelle und einer Dublette vier eindeutige Nachweise. Ein Open-Access-Filter kann einen anzeigen und drei ausblenden. Die 1.494 nicht abgerufenen Treffer betreffen die Abdeckung. Screening und Volltextbeschaffung bleiben unbekannt. Kalenderfilter verwenden den ursprünglichen lokalen Erfassungstag. Bei älteren Zeiten ohne UTC-Abstand ist die Reihenfolge über Zeitzonen hinweg ungewiss. Das Suchdatum eines manuellen Exports bezeichnet die Datenbankabfrage.

# 5. Bericht erstellen und aktualisieren

Mit `--latest` wählen Sie den jüngsten automatischen Lauf, mit `--project` führen Sie die einbezogenen Läufe und manuellen Quellen zusammen. Verfügbar sind `simple`, `intermediate` und `full` sowie Markdown, HTML, Text, LaTeX und PDF. `--lang` legt die Berichtssprache fest. Datensätze und Suchanfragen behalten ihren Originaltext.

`--diff` zeigt die Erstfunde im Februar. Frühere Importe bestimmen den Erstfund mit. Erneut gefundene Datensätze zählen zum Abruf.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Erfassen Sie beobachtete Zahlen mit `project.py aggregate FIELD N --who NAME --reason TEXT`. Sie gelten für alle einbezogenen formalen Suchen. Mit `--members` wählen Sie andere Archive. Alte Formulare bleiben lesbar: `prisma.json` für einen Lauf und `screening.json` für das Projekt. Prüfen Sie `members` anhand des Screeningprotokolls. Eine gefilterte Auswahl braucht eigene Belege.

Für Einzelentscheidungen zeigt `project.py records` die Schlüssel. Verwenden Sie `screen KEY title include` oder `screen KEY fulltext exclude` mit Namen und Grund. Agenten brauchen eine Freigabe mit `authorize NAME` und nutzen `--agent`. Wiederholen Sie den Befehl zur Korrektur. `history` zeigt Original und Korrektur. `reconcile` klärt Widersprüche, `link-study` ordnet Publikationen einer Studie zu. Mit `report.py --replay ID --out DIR` stellen Sie einen zitierten Bericht wieder her.

Die optionalen Befehle `project.py suggest-screening` und `project.py sample-screening` speichern Vorschläge anhand selbst verfasster Regeln sowie reproduzierbare Stichproben zur Prüfung. Die Prüfenden erfassen die eigentlichen Entscheidungen separat. [Screening-Unterstützung](SCREENING_ASSISTANCE.md)

Mit `project.py oa` und `UNPAYWALL_EMAIL` finden Sie Open-Access-Links. Wenn `UNPAYWALL_EMAIL` nicht gesetzt ist, dient `CONTACT_EMAIL` weiterhin als Ersatz; ein ausdrücklich leerer Wert für `UNPAYWALL_EMAIL` verhindert die Abfrage. [Kontakteinstellungen je Anbieter](PROVIDER_CONTACTS.md)

Mit `project.py download-pdfs` laden Sie bereits gespeicherte positive Open-Access-PDF-Links innerhalb der gewählten Auswahl und Abrufgrenze herunter. Erfassen Sie Entscheidungen zum Volltextabruf und Screening getrennt von den Download-Ergebnissen. [PDF-Downloads](PDF_DOWNLOADS.md)

Verwenden Sie `project.py verify-dois` mit ausdrücklich gewählten Anbietern für datierte Beobachtungen zu Metadaten und Publikationsstatus. DOI-Kandidaten benötigen die Zustimmung einer prüfenden Person und ersetzen keine gespeicherten Datensätze. [DOI-Prüfung](DOI_VERIFICATION.md)

`journals.py fetch` ruft Zeitschriftenkennzahlen ab. Lizenzierte JCR-Daten können Sie importieren. Nennen Sie zu jeder zitierten Kennzahl den Anbieter und das Jahr.

Für ein genehmigtes privates PDF-Repositorium ergänzen Sie beim ersten Download `--allow-local-network`. Ein erneuter Versuch übernimmt diese Einstellung und die ursprünglichen Grenzen. Das Zeitlimit umfasst den Transfer von der DNS-Auflösung bis zum Ende der Antwort. Bewahren Sie eine vom PDF benannte UTF-8-Begleitdatei zusammen mit dem PDF auf. Über den Beleg lassen sich beide wiederherstellen. Belege können lokale Pfade, Argumente und Studiendaten enthalten. Prüfen Sie die Ausgabe vor der Weitergabe und halten Sie das vollständige Forschungsverzeichnis privat.

[Befehls- und Dateireferenz](../AGENTS.md) · [JCR-Import](JCR_IMPORT.md) · [Recherchebeispiel](WALKTHROUGH.md) · [Historische Prüfung von v3.6.1](CODE_REVIEW_v3.6.1.md)
