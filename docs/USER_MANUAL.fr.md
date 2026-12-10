---
title: "scitech-librarian — Manuel utilisateur"
subtitle: "version 3.7.1"
date: "2026-12-10"
lang: "fr"
source-digest: "709d56630860bdb4"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · **Français**

# 1. Préparer une revue

Exécutez les scripts depuis le dépôt cloné avec Python 3.9 ou ultérieur. Utilisez un répertoire de recherche par projet. Les exemples utilisent `lit/`, le répertoire par défaut. Pour un autre emplacement, passez le même `--outdir` à chaque commande.

Copiez `queries.example.json` vers `queries.json` et modifiez la copie. Configurez les identifiants dans l’environnement ou dans le fichier facultatif `.env` placé à côté des scripts. Les variables d’environnement sont prioritaires. `--list` affiche les sources configurées. `--selftest` envoie des requêtes réelles. Remplacez `Reviewer` et le motif de l’exemple par le nom de la personne et le motif réel. Le nom peut aussi être défini dans `LIBRARIAN_ACTOR`.

Pour séparer l’installation des dossiers de recherche, suivez le [guide de démarrage de la CLI et de l’agent](CLI_AND_AGENT_QUICKSTART.md).

```sh
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --list
```

Pour chaque recherche et test d’accès, sélectionnez les bases avec `--backends` ou enregistrez la liste approuvée avec `project.py init --backends`. Modifiez-la avec `approve-backends`. Une décision exige le nom et le motif réels dans `--who` et `--reason`. Pour envoyer un identifiant à une destination personnalisée, passez `--credential-host ENV=ORIGIN` à chaque invocation. Dans la configuration du fournisseur, indiquez seulement le nom de la variable. Utilisez l’origine HTTPS exacte, sans chemin.

# 2. Définir et lancer la recherche

Donnez à chaque bloc un identifiant, un titre et des groupes de termes. Librarian relie les termes d’un groupe par OR et les groupes par AND. L’exemple recherche les cellules solaires ET l’humidité. Chaque fournisseur reçoit la requête dans sa propre syntaxe.
Enregistrez cet exemple sous `queries.json` pour exécuter les deux commandes ci-dessous.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Utilisez `--exploratory` pour archiver un essai hors des totaux officiels. Ajoutez `--counts-only` pour un simple décompte. `--limit` plafonne les notices par bloc et par fournisseur, dans l’ordre de livraison. Peu de résultats ne suffisent pas à établir une lacune.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv \
  --counts-only --exploratory
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Retrouver les éléments de preuve

Dans le dossier indiqué, vérifiez `state.json` et `errors.json`. Une recherche partielle conserve les pages reçues. Consultez les requêtes dans `queries.json`, les décomptes annoncés dans `counts.json` et, le cas échéant, les réponses d’Unpaywall dans `oa.json`. Les notices retenues figurent dans `records/`, celles écartées selon leur source dans `junk.json`. Ouvrez `all_records.ris` dans votre logiciel bibliographique.

`meta.json` conserve l’identifiant de la recherche (horodatage et UUID), qui donne son nom au dossier. Les anciens identifiants restent valides. Dans `counts_history.csv`, `timestamp` indique le début et `run_id` distingue les recherches simultanées. Pour reprendre une recherche partielle, ajoutez `--retry-of RUN_ID` à la commande initiale. Les deux tentatives restent archivées. Une notice reçue deux fois compte une seule fois dans cette recherche.

Si l’enregistrement de l’historique échoue, corrigez l’erreur et relisez les décomptes hors ligne. Remplacez `RUN_DIR` par le chemin du dossier.

```sh
python librarian.py --publish-history RUN_DIR
```

Si une recherche figure encore comme active après l’arrêt de son processus, finalisez les éléments sauvegardés hors ligne avec `python librarian.py --recover-run RUN_ID --outdir lit`. La récupération vérifie le verrou d’écriture et les pages sauvegardées. Pour une ancienne archive sans ce protocole, vérifiez d’abord l’arrêt du processus puis ajoutez `--confirm-stopped --who NAME --reason TEXT`. L’opérateur initial reste enregistré. `--publish-history` republie l’historique sauvegardé. `--retry-of` lance une nouvelle tentative attribuée.

# 4. Ajouter une source externe

Importez un fichier RIS, BibTeX, CSV ou JSON. Chaque import conserve ses originaux sous un identifiant propre, même si le nom de source (`--name`) est réutilisé. Précisez `--method citation` pour une bibliographie ou `--method database` pour une base. `project.py status` affiche les identifiants.

Reliez les exports d’une même recherche avec `--same-search-as ID` pour compter une fois les fichiers identiques. Signalez une correction avec `--supersedes ID --who NAME --reason TEXT`. Les deux originaux restent disponibles.

Les types de publication, champs bibliographiques et limites d’échange pris en charge sont décrits dans le [guide bibliographique](BIBLIOGRAPHY_METADATA.md).

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Si la base a indiqué 37 résultats, consignez ce total et la date de recherche lors de l’import des notices exportées. Le rapport distingue le total observé du nombre de notices importées.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Pour Web of Science, utilisez une clé autorisée de l’API Starter ou la procédure manuelle avec `wos_manual.py prep`, `walk` et `ingest`. Pour un essai, utilisez `walk --exploratory` ou marquez l’export avec `project.py ingest --exploratory`. Les lots associés héritent de ce statut.

Pour suivre les références citées ou les articles citants, utilisez `project.py snowball` avec des DOI de départ, des fournisseurs, un sens et une limite choisis explicitement. La commande suit une seule génération et archive un import par citations. [Procédure de recherche par citations](CITATION_SEARCH.md)

Les archives, dates, bases et blocs sélectionnés définissent la population acquise. Les filtres d’année, de citations, de libre accès et de métrique sélectionnent la bibliographie. Sur 1 500 résultats signalés et six notices récupérées, un retrait lié au support de publication et un doublon laissent quatre références uniques. Un filtre de libre accès peut en afficher une et en omettre trois. Les 1 494 résultats non récupérés concernent la couverture. La sélection et la récupération des textes intégraux restent inconnues. Les filtres calendaires utilisent le jour local de saisie. Sans décalage horaire connu, l’ordre entre fuseaux reste incertain pour les anciens horodatages. La date de recherche d’un export manuel désigne la consultation de la base.

# 5. Produire et actualiser le rapport

`--latest` choisit la dernière recherche automatisée ; `--project` regroupe les recherches et sources manuelles retenues. Niveaux : `simple`, `intermediate`, `full`. Formats : Markdown, HTML, texte, LaTeX, PDF. `--lang` fixe la langue du rapport ; notices et requêtes gardent leur texte original.

La mise à jour de février liste les références apparues ce mois-là pour la première fois dans le projet, imports manuels compris. Le total récupéré inclut les notices retrouvées en février.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Consignez les décomptes observés avec `project.py aggregate FIELD N --who NAME --reason TEXT`. Ils couvrent par défaut toutes les recherches formelles incluses. Utilisez `--members` pour préciser une autre population. Les anciens formulaires restent lisibles : `prisma.json` pour une recherche et `screening.json` pour le projet. Vérifiez la liste `members` dans le registre de sélection. Une population filtrée exige ses propres données.

Pour une décision individuelle, relevez la clé avec `project.py records`. Utilisez `screen KEY title include` ou `screen KEY fulltext exclude` avec le nom et le motif. Les agents doivent être autorisés avec `authorize NAME` et utiliser `--agent`. Répétez la commande pour corriger une décision. `history` conserve la décision et la correction. Utilisez `reconcile` pour les décomptes contradictoires et `link-study` pour les publications d’une même étude. Restaurez un rapport cité avec `report.py --replay ID --out DIR`.

Les commandes facultatives `project.py suggest-screening` et `project.py sample-screening` enregistrent des suggestions fondées sur les règles du chercheur et des échantillons reproductibles à examiner. Les évaluateurs consignent les décisions effectives séparément. [Aide à la sélection](SCREENING_ASSISTANCE.md)

Pour les liens en accès ouvert, utilisez `project.py oa` avec `UNPAYWALL_EMAIL`. `CONTACT_EMAIL` reste une solution de repli lorsque `UNPAYWALL_EMAIL` n’est pas définie ; une valeur explicitement vide de `UNPAYWALL_EMAIL` empêche la requête. [Contacts par fournisseur](PROVIDER_CONTACTS.md). Utilisez `project.py download-pdfs` pour télécharger les liens positifs vers des PDF en accès ouvert déjà enregistrés, selon le périmètre et la limite choisis. Consignez les décisions d’obtention du texte intégral et de sélection séparément des résultats de téléchargement. [Téléchargement de PDF](PDF_DOWNLOADS.md)

Utilisez `project.py verify-dois` avec des fournisseurs choisis explicitement pour des observations datées sur les métadonnées et le statut des publications. Les DOI candidats nécessitent l’approbation d’un évaluateur et ne remplacent pas les notices enregistrées. [Vérification des DOI](DOI_VERIFICATION.md)

Pour les indicateurs, utilisez `journals.py fetch` ou importez les données JCR sous licence. Citez la source et l’année.

Pour un dépôt privé de PDF approuvé, ajoutez `--allow-local-network` au téléchargement initial. La nouvelle tentative hérite de ce choix et des limites d’origine. Le délai maximal couvre le transfert de la résolution DNS à la fin de la réponse. Conservez avec le PDF tout fichier UTF-8 indiqué par le moteur de secours. La restauration à partir du reçu restitue les deux fichiers. Le reçu peut contenir des chemins locaux, des arguments et des données d’étude. Examinez les fichiers avant de les partager et gardez le répertoire de recherche complet privé.

[Référence des commandes et fichiers](../AGENTS.md) · [Import JCR](JCR_IMPORT.md) · [Exemple de recherche](WALKTHROUGH.md) · [Revue historique de la v3.6.1](CODE_REVIEW_v3.6.1.md)
