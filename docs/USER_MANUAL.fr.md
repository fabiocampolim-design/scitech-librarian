---
title: "scitech-librarian — Manuel utilisateur"
subtitle: "version 3.6.1"
date: "2026-09-07"
lang: "fr"
source-digest: "25eab9eec181dbb1"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · **Français**

# 1. Préparer une revue

Exécutez les scripts depuis le dépôt cloné avec Python 3.9 ou ultérieur. Utilisez un répertoire de recherche par projet. Les exemples utilisent `lit/`, le répertoire par défaut. Pour un autre emplacement, passez le même `--outdir` à chaque commande.

Copiez `queries.example.json` vers `queries.json` et modifiez la copie. Configurez les identifiants dans l’environnement ou dans le fichier facultatif `.env` placé à côté des scripts. Les variables d’environnement sont prioritaires. `--list` affiche les sources configurées. `--selftest` envoie des requêtes réelles.

```sh
python project.py init --name "Solar cell review"
python librarian.py --list
```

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

Choisissez explicitement les sources. Une recherche limitée aux décomptes aide à vérifier le vocabulaire et la couverture. Retirez `--counts-only` pour récupérer des notices. `--limit` plafonne la récupération par bloc et par fournisseur, dans l’ordre de livraison. Un faible nombre de résultats ne suffit pas à établir une lacune dans la littérature.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --counts-only
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Retrouver les éléments de preuve

Dans le dossier indiqué en fin de recherche, `queries.json` contient les requêtes envoyées, `counts.json` les résultats chiffrés et `errors.json` les erreurs. Les notices conservées figurent dans `records/`, celles écartées dans `junk.json` si ce fichier existe. Importez `all_records.ris` dans Zotero, Mendeley ou EndNote. Vérifiez `state.json` avant d’interpréter une recherche. Une recherche partielle conserve les pages reçues. Consultez `errors.json` pour les échecs de récupération et, si vous avez demandé Unpaywall, `oa.json` pour les DOI sans réponse concluante.

`meta.json` contient l’horodatage et l’UUID de la recherche. Le nom du dossier reste son identifiant après déplacement. Les anciennes archives restent lisibles. Dans `counts_history.csv`, `timestamp` indique le début et `run_id` distingue les recherches simultanées.

En cas d’échec, corrigez l’erreur signalée puis remplacez `RUN_DIR` par le dossier de la recherche. Cette commande peut relire plusieurs fois les décomptes hors ligne.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Ajouter une source externe

Importez un fichier RIS, BibTeX, CSV ou JSON. Chaque import conserve ses originaux sous un identifiant propre, même si le nom de source (`--name`) est réutilisé. Précisez `--method citation` pour une bibliographie ou `--method database` pour une base. `project.py status` affiche les identifiants.

Reliez les exports d’une même recherche avec `--same-search-as ID` pour compter une fois les fichiers identiques. Signalez une correction avec `--supersedes ID --who NAME`. Les deux originaux restent disponibles.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Si la base a indiqué 37 résultats, consignez ce total et la date de recherche lors de l’import des notices exportées. Le rapport distingue le total observé du nombre de notices importées.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Pour Web of Science, `wos` utilise une clé autorisée de l’API Starter. En recherche manuelle, `wos_manual.py prep` prépare les requêtes, `walk` guide la saisie dans l’interface et `ingest` importe le RIS exporté.

# 5. Produire et actualiser le rapport

Utilisez `--latest` pour la dernière recherche automatisée et `--project` pour regrouper les recherches et les sources manuelles retenues. Les niveaux sont `simple`, `intermediate` et `full`. Les formats disponibles sont Markdown, HTML, texte, LaTeX et PDF. `--lang` fixe la langue du rapport. Les notices et les requêtes conservent leur texte original.

La mise à jour de février liste les références apparues ce mois-là pour la première fois dans le projet, imports manuels compris. Le total récupéré inclut les notices retrouvées en février.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Consignez les effectifs de sélection observés dans `prisma.json` pour une recherche ou dans `screening.json` pour le projet. Régénérez le rapport sans filtre pour cette population. Dans les rapports filtrés, les effectifs de sélection restent inconnus.

Pour les liens en accès ouvert, utilisez `project.py oa` avec `CONTACT_EMAIL`. Pour les indicateurs, utilisez `journals.py fetch` ou importez les données JCR sous licence. Citez la source et l’année.

[Référence des commandes et fichiers](../AGENTS.md) · [Import JCR](JCR_IMPORT.md) · [Exemple de recherche](WALKTHROUGH.md) · [Limites connues](CODE_REVIEW_v3.6.1.md)
