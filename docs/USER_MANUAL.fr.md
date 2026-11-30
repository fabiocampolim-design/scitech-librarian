---
title: "scitech-librarian — Manuel utilisateur"
subtitle: "version 3.6.1"
date: "2026-09-07"
lang: "fr"
source-digest: "9c85fc297ec042b2"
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

Ouvrez le répertoire indiqué à la fin de l’exécution. Consultez `queries.json` pour les requêtes envoyées, `counts.json` pour les décomptes et `errors.json` pour les échecs. `records/` contient les notices récupérées après filtrage des sources. Les notices écartées figurent, le cas échéant, dans `junk.json`. Ouvrez `all_records.ris` dans Zotero, Mendeley ou EndNote.

Dans la version de développement, `meta.json` conserve un identifiant composé d’un horodatage et d’un UUID. Le nom complet du dossier identifie l’exécution même après déplacement du projet. Les anciennes archives identifiées par le seul horodatage restent lisibles. Dans `counts_history.csv`, `timestamp` indique le début et `run_id` distingue les recherches simultanées.

Si l’écriture de l’historique échoue, corrigez le problème signalé. Remplacez `RUN_DIR` ci-dessous par le chemin de l’archive. La commande lit les décomptes enregistrés hors ligne et peut être répétée.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Ajouter une source externe

Exportez des données RIS, BibTeX, CSV ou JSON depuis votre logiciel bibliographique. Attribuez un `--name` distinct à chaque import. La réutilisation d’un nom peut écraser des données antérieures. Utilisez `--method citation` pour une bibliographie et `--method database` pour un export de base. `project.py status` affiche les sources du projet.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Pour Web of Science, `wos` utilise une clé autorisée de l’API Starter. En recherche manuelle, `wos_manual.py prep` prépare les requêtes, `walk` guide la saisie dans l’interface et `ingest` importe le RIS exporté.

# 5. Produire et actualiser le rapport

Utilisez `--latest` pour la dernière recherche automatisée et `--project` pour regrouper les recherches et les sources manuelles retenues. Les niveaux sont `simple`, `intermediate` et `full`. Les formats disponibles sont Markdown, HTML, texte, LaTeX et PDF. `--lang` fixe la langue du rapport. Les notices et les requêtes conservent leur texte original.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
```

Consignez les effectifs de sélection observés dans `prisma.json` pour une exécution ou `screening.json` pour le projet, puis régénérez le rapport. L’effectif examiné par défaut peut correspondre au nombre de notices uniques. Vérifiez-le à partir des décisions de sélection avant publication. Avec un filtre de date, `--diff` peut compter à nouveau des notices déjà repérées. Vérifiez la première occurrence dans l’ensemble de l’archive.

Utilisez `project.py oa` avec `CONTACT_EMAIL` pour obtenir des liens en accès ouvert. `journals.py fetch` récupère les indicateurs de revues. Vous pouvez aussi importer des données JCR sous licence. Précisez le fournisseur et l’année de chaque valeur citée.

[Référence des commandes et fichiers](../AGENTS.md) · [Import JCR](JCR_IMPORT.md) · [Exemple de recherche](WALKTHROUGH.md) · [Limites connues](CODE_REVIEW_v3.6.1.md)
