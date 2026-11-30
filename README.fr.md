# scitech-librarian
<!-- source-digest: 7072865c489efdeb -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · [Deutsch](README.de.md) · **Français**

Interrogez les bases bibliographiques et conservez la requête envoyée à chacune pour retrouver les éléments de la recherche lors d’une mise à jour. SciTech Librarian produit un diagramme de flux PRISMA 2020 et une liste de contrôle PRISMA-S pour une recherche ou un projet entier.

## Lancer une première recherche

Utilisez Python 3.9 ou ultérieur. Cet exemple récupère jusqu’à cinq notices dans arXiv pour le bloc sur les cellules solaires du fichier de requêtes fourni. Exécutez les commandes dans un terminal.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Ouvrez le rapport HTML dans le répertoire indiqué par la dernière commande. Sous `lit/runs/`, chaque recherche conserve ses requêtes, ses décomptes et les notices récupérées. Ouvrez `all_records.ris` dans votre logiciel de gestion bibliographique.

Pour votre revue, copiez `queries.example.json`, adaptez les termes et indiquez la copie avec `--queries`. Choisissez les bases avec `--backends`. Utilisez le même `--outdir` pour les recherches et les imports du projet.

## Pour aller plus loin

- [Manuel d’utilisation](docs/USER_MANUAL.fr.md) ([HTML](docs/USER_MANUAL.fr.html) · [PDF](docs/USER_MANUAL.fr.pdf)) · [Exemple de recherche](docs/WALKTHROUGH.md)
- [Instructions pour agents](SKILL.md) · [CLI](AGENTS.md)
- [Exemple de rapport de projet](samples/project/report.md). Les rapports d’exemple ont été produits avec la version 3.6.0.

## Évolutions envisagées

Les sources candidates comprennent Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo et ClinicalTrials.gov. [Évaluation des sources](docs/FUTURE_BACKENDS.md) · [Architecture actuelle](docs/DESIGN.md) · [Décisions de maintenance](docs/MAINTENANCE_BASELINE.md)

## Licence

Les liens ci-dessous précisent les conditions d’utilisation et la manière de citer le logiciel. Chaque base fixe ses propres conditions pour ses notices. [Apache-2.0](LICENSE) · [Citation](CITATION.cff) · [Conditions des sources](docs/THIRD_PARTY.md) · [Sécurité](SECURITY.md)

### Exclusion de garantie

Le logiciel est fourni en l’état, sans garantie. Les sections 7 et 8 de la licence Apache limitent la responsabilité en cas de dommage, sous réserve de la loi applicable ou d’un accord écrit.

Ce projet est indépendant et sans affiliation avec les fournisseurs suivants — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
