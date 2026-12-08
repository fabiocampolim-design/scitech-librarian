# scitech-librarian
<!-- source-digest: 7086ecb3cd992e91 -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md) · [Deutsch](README.de.md) · **Français**

Interrogez les bases bibliographiques et conservez la requête envoyée à chacune pour retrouver les éléments de la recherche lors d’une mise à jour. SciTech Librarian produit un diagramme de flux PRISMA 2020 et une liste de contrôle PRISMA-S pour une recherche ou un projet entier.

## Lancer une première recherche

Utilisez Python 3.9 ou ultérieur. Cet exemple récupère jusqu’à cinq notices dans arXiv pour le bloc sur les cellules solaires du fichier de requêtes fourni. Exécutez les commandes dans un terminal. arXiv fonctionne sans clé API.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Remplacez `Reviewer` et le motif de l’exemple par le nom de la personne et le motif réel. Le nom peut aussi être défini dans `LIBRARIAN_ACTOR`.

Ouvrez le rapport HTML dans le répertoire indiqué par la dernière commande. Sous `lit/runs/`, chaque recherche conserve ses requêtes, ses décomptes et les notices récupérées. Ouvrez `all_records.ris` dans votre logiciel de gestion bibliographique.

Pour votre revue, copiez `queries.example.json`, adaptez les termes et indiquez la copie avec `--queries`. Choisissez les bases avec `--backends`. Utilisez le même `--outdir` pour les recherches et les imports du projet.

### Configurer les clés et vérifier l’accès

Pour une base nécessitant une clé, copiez le [modèle d’identifiants](.env.example) vers `.env` à côté de `librarian.py`. Utilisez `cp .env.example .env` sous macOS/Linux ou `Copy-Item .env.example .env` sous PowerShell. Dans la copie privée, remplacez les valeurs d’exemple pour les services utilisés. Les variables d’environnement déjà définies ont priorité. Le modèle fournit les liens pour obtenir les clés.

```dotenv
SCOPUS_API_KEY=your-scopus-key
WOS_STARTER_KEY=your-web-of-science-key
ADS_TOKEN=your-nasa-ads-token
OPENALEX_API_KEY=your-openalex-key
CONTACT_EMAIL=you@example.org
```

Vérifiez l’accès avec, par exemple, `python librarian.py --selftest --backends scopus`. Si votre abonnement exige un accès depuis le campus, connectez-vous d’abord au VPN de votre établissement. Librarian signale les clés manquantes, les refus d’accès et les pannes réseau. Il ne détecte pas l’état du VPN. Un refus peut aussi indiquer une clé invalide ou une autorisation API manquante.

## Reprendre et enrichir une revue

Un bloc de recherche rassemble les synonymes avec OR et relie les concepts avec AND. Choisissez les bases qui couvrent votre discipline. Librarian adapte le bloc à chaque base et archive la requête exacte envoyée. Les chercheurs et les étudiants peuvent exécuter les scripts ou confier à leur agent le dossier du projet et les consignes de recherche.

Conservez le dossier pour la prochaine mise à jour. Vous pouvez relancer une recherche ou importer les références d’un collègue en consignant leur origine et la date. La mise à jour retient la première apparition de chaque référence dans le projet. Si ADS a repéré un article en janvier et que Scopus le retrouve en février, il compte parmi les notices récupérées en février. Sa découverte remonte à janvier.

## Lire les diagrammes PRISMA

| Une recherche dans les bases | Un projet avec des références importées |
| --- | --- |
| [![Diagramme d’une recherche avec 5 722 résultats et 1 230 notices uniques](samples/img/simple_p3.png)](samples/simple/report.pdf) | [![Diagramme du projet avec huit références supplémentaires issues de la recherche par citations](samples/img/project_prisma.png)](samples/project/report.pdf) |

Dans l’exemple d’une recherche, les bases ont signalé **5 722 résultats** pour l’ensemble des requêtes. Librarian a récupéré **1 325 notices** dans les limites fixées. Après filtrage des sources de publication et dédoublonnage, **1 230 notices uniques** restaient à examiner. Le diagramme du projet compte aussi **huit références** repérées par recherche de citations. Sélectionnez une figure pour ouvrir le rapport complet en PDF.

L’exemple utilise le nombre de notices uniques comme effectif provisoire des notices examinées. Dans les nouveaux rapports, l’effectif examiné reste inconnu tant que les valeurs observées pour cette population ne sont pas saisies. Saisissez vos effectifs réels de sélection, d’exclusion et d’inclusion dans `prisma.json` pour une recherche ou dans `screening.json` pour le projet, puis générez à nouveau le rapport. La liste PRISMA-S documente la conduite de la recherche. [Diagrammes PRISMA 2020](https://www.prisma-statement.org/prisma-2020-flow-diagram) · [Guide PRISMA-S](https://www.prisma-statement.org/prisma-search)

## Pour aller plus loin

- [Manuel d’utilisation](docs/USER_MANUAL.fr.md) ([HTML](docs/USER_MANUAL.fr.html) · [PDF](docs/USER_MANUAL.fr.pdf)) · [Exemple de recherche](docs/WALKTHROUGH.md)
- [Instructions pour agents](SKILL.md) · [CLI](AGENTS.md)
- [Exemple de rapport de projet](samples/project/report.md). Les rapports illustrés ont été produits avec la version 3.6.0. L’[exemple de mise à jour de février](samples/project/report_diff.md) utilise des notices fictives.

## Évolutions envisagées

Les sources candidates comprennent Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo et ClinicalTrials.gov. [Évaluation des sources](docs/FUTURE_BACKENDS.md) · [Architecture actuelle](docs/DESIGN.md) · [Décisions de maintenance](docs/MAINTENANCE_BASELINE.md)

## Licence

Les liens ci-dessous précisent les conditions d’utilisation et la manière de citer le logiciel. Chaque base fixe ses propres conditions pour ses notices. [Apache-2.0](LICENSE) · [Citation](CITATION.cff) · [Conditions des sources](docs/THIRD_PARTY.md) · [Sécurité](SECURITY.md)

### Exclusion de garantie

Le logiciel est fourni en l’état, sans garantie. Les sections 7 et 8 de la licence Apache limitent la responsabilité en cas de dommage, sous réserve de la loi applicable ou d’un accord écrit.

Ce projet est indépendant et sans affiliation avec les fournisseurs suivants — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago, IEEE.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
