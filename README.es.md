# scitech-librarian
<!-- source-digest: 7086ecb3cd992e91 -->

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **Español** · [Deutsch](README.de.md) · [Français](README.fr.md)

Busca en bases académicas, guarda la consulta enviada a cada una y vuelve a las mismas evidencias al actualizar tu revisión. SciTech Librarian genera diagramas de flujo PRISMA 2020 y listas de verificación PRISMA-S para una búsqueda o un proyecto.

## Ejecuta tu primera búsqueda

Usa Python 3.9 o posterior. Este ejemplo recupera hasta cinco registros de arXiv para el bloque sobre células solares del archivo de consultas incluido. Ejecuta los comandos en una terminal. arXiv funciona sin clave de API.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Sustituye `Reviewer` y el motivo del ejemplo por el nombre de quien decidió y el motivo real. También puedes configurar `LIBRARIAN_ACTOR`.

Abre el informe HTML en el directorio indicado por el último comando. Cada búsqueda guarda en `lit/runs/` sus consultas, recuentos y registros recuperados. Abre `all_records.ris` en tu gestor bibliográfico.

Para tu revisión, copia `queries.example.json`, edita los términos e indica la copia con `--queries`. Selecciona las bases con `--backends`. Utiliza el mismo `--outdir` para las búsquedas e importaciones del proyecto.

### Configura las claves y comprueba el acceso

Para una base que requiera clave, copia la [plantilla de credenciales](.env.example) a `.env` junto a `librarian.py`. Usa `cp .env.example .env` en macOS/Linux o `Copy-Item .env.example .env` en PowerShell. En la copia privada, sustituye los valores de ejemplo solo para los servicios que uses. Las variables de entorno ya definidas tienen prioridad. La plantilla enlaza las páginas para obtener las claves.

```dotenv
SCOPUS_API_KEY=your-scopus-key
WOS_STARTER_KEY=your-web-of-science-key
ADS_TOKEN=your-nasa-ads-token
OPENALEX_API_KEY=your-openalex-key
CONTACT_EMAIL=you@example.org
```

Comprueba el acceso con, por ejemplo, `python librarian.py --selftest --backends scopus`. Si la suscripción exige acceso desde el campus, conéctate primero a la VPN institucional. Librarian informa de claves ausentes, denegaciones de acceso y fallos de red. No puede detectar el estado de la VPN. Una denegación también puede deberse a una clave inválida o a la falta de permiso para la API.

## Cómo dar continuidad a una revisión

Un bloque de búsqueda agrupa sinónimos con OR y combina conceptos con AND. Elige las bases que cubren tu disciplina. Librarian adapta el bloque a cada base y archiva la consulta exacta que envió. Investigadores y estudiantes pueden ejecutar los scripts o facilitar a su agente la carpeta del proyecto y las instrucciones de búsqueda.

Conserva la carpeta para retomar la revisión. Puedes repetir la búsqueda o importar las referencias de un colega con su origen y fecha. La actualización toma la primera aparición de cada referencia en todo el proyecto. Si ADS encontró un artículo en enero y Scopus vuelve a encontrarlo en febrero, cuenta como recuperado en febrero y descubierto en enero.

## Cómo leer los diagramas PRISMA

| Una ronda de búsqueda en bases de datos | Proyecto con referencias importadas |
| --- | --- |
| [![Diagrama de una búsqueda con 5.722 resultados y 1.230 registros únicos](samples/img/simple_p3.png)](samples/simple/report.pdf) | [![Diagrama del proyecto con ocho referencias adicionales localizadas mediante búsqueda de citas](samples/img/project_prisma.png)](samples/project/report.pdf) |

En el ejemplo de una ronda, las bases comunicaron **5.722 resultados** para las consultas. Librarian recuperó **1.325 registros** dentro de los límites de búsqueda. Tras el filtrado por medio de publicación y la eliminación de duplicados, quedaron **1.230 registros únicos** para el cribado. El diagrama del proyecto incluye además **ocho referencias** localizadas mediante búsqueda de citas. Selecciona una figura para abrir el informe completo en PDF.

El ejemplo usa el número de registros únicos como total provisional de registros cribados. Los informes nuevos dejan el total cribado como desconocido hasta que se introducen las cifras observadas de esa población. Introduce los totales reales de cribado, exclusión e inclusión en `prisma.json` para una búsqueda o en `screening.json` para el proyecto y vuelve a generar el informe. La lista PRISMA-S documenta cómo se realizó la búsqueda. [Diagramas PRISMA 2020](https://www.prisma-statement.org/prisma-2020-flow-diagram) · [Guía PRISMA-S](https://www.prisma-statement.org/prisma-search)

## Más información

- [Manual de uso](docs/USER_MANUAL.es.md) ([HTML](docs/USER_MANUAL.es.html) · [PDF](docs/USER_MANUAL.es.pdf)) · [Ejemplo de búsqueda](docs/WALKTHROUGH.md)
- [Instrucciones para agentes](SKILL.md) · [CLI](AGENTS.md)
- [Ejemplo de informe de proyecto](samples/project/report.md). Los informes ilustrados se generaron con la versión 3.6.0. El [ejemplo de actualización de febrero](samples/project/report_diff.md) usa registros ficticios.

## Próximas fuentes

Las fuentes candidatas incluyen Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo y ClinicalTrials.gov. [Evaluación de las fuentes](docs/FUTURE_BACKENDS.md) · [Diseño actual](docs/DESIGN.md) · [Decisiones de mantenimiento](docs/MAINTENANCE_BASELINE.md)

## Licencia

Consulta las condiciones de uso y los datos para citar el software. Cada base establece las condiciones de uso de sus registros. [Apache-2.0](LICENSE) · [Cita](CITATION.cff) · [Condiciones de los datos](docs/THIRD_PARTY.md) · [Seguridad](SECURITY.md)

### Garantías y responsabilidad

El software se proporciona tal cual, sin garantías. Las secciones 7 y 8 de la licencia Apache limitan la responsabilidad por daños, salvo obligación legal o acuerdo escrito.

Este proyecto es independiente y carece de afiliación con los siguientes proveedores — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago, IEEE.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
