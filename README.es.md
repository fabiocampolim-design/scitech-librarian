# scitech-librarian
<!-- source-digest: 7072865c489efdeb -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **Español** · [Deutsch](README.de.md) · [Français](README.fr.md)

Busca en bases académicas, guarda la consulta enviada a cada una y vuelve a las mismas evidencias al actualizar tu revisión. SciTech Librarian genera diagramas de flujo PRISMA 2020 y listas de verificación PRISMA-S para una búsqueda o un proyecto.

## Ejecuta tu primera búsqueda

Usa Python 3.9 o posterior. Este ejemplo recupera hasta cinco registros de arXiv para el bloque sobre células solares del archivo de consultas incluido. Ejecuta los comandos en una terminal.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Abre el informe HTML en el directorio indicado por el último comando. Cada búsqueda guarda en `lit/runs/` sus consultas, recuentos y registros recuperados. Abre `all_records.ris` en tu gestor bibliográfico.

Para tu revisión, copia `queries.example.json`, edita los términos e indica la copia con `--queries`. Selecciona las bases con `--backends`. Utiliza el mismo `--outdir` para las búsquedas e importaciones del proyecto.

## Más información

- [Manual de uso](docs/USER_MANUAL.es.md) ([HTML](docs/USER_MANUAL.es.html) · [PDF](docs/USER_MANUAL.es.pdf)) · [Ejemplo de búsqueda](docs/WALKTHROUGH.md)
- [Instrucciones para agentes](SKILL.md) · [CLI](AGENTS.md)
- [Ejemplo de informe de proyecto](samples/project/report.md). Los informes de ejemplo se generaron con la versión 3.6.0.

## Próximas fuentes

Las fuentes candidatas incluyen Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo y ClinicalTrials.gov. [Evaluación de las fuentes](docs/FUTURE_BACKENDS.md) · [Diseño actual](docs/DESIGN.md) · [Decisiones de mantenimiento](docs/MAINTENANCE_BASELINE.md)

## Licencia

Consulta las condiciones de uso y los datos para citar el software. Cada base establece las condiciones de uso de sus registros. [Apache-2.0](LICENSE) · [Cita](CITATION.cff) · [Condiciones de los datos](docs/THIRD_PARTY.md) · [Seguridad](SECURITY.md)

### Garantías y responsabilidad

El software se proporciona tal cual, sin garantías. Las secciones 7 y 8 de la licencia Apache limitan la responsabilidad por daños, salvo obligación legal o acuerdo escrito.

Este proyecto es independiente y carece de afiliación con los siguientes proveedores — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
