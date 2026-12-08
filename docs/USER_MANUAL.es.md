---
title: "scitech-librarian — Manual del usuario"
subtitle: "versión 3.7.0"
date: "2026-12-08"
lang: "es"
source-digest: "709d56630860bdb4"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · **Español** · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Prepara la revisión

Ejecuta los scripts desde el clon con Python 3.9 o posterior. Usa un directorio por proyecto. Los ejemplos utilizan el predeterminado, `lit/`. Para otra ubicación, pasa el mismo `--outdir` a cada comando.

Copia `queries.example.json` a `queries.json` y edita la copia. Configura las credenciales en el entorno o en el archivo opcional `.env` junto a los scripts. Las variables de entorno tienen prioridad. `--list` muestra las fuentes configuradas. `--selftest` envía peticiones reales. Sustituye `Reviewer` y el motivo del ejemplo por el nombre de quien decidió y el motivo real. También puedes configurar `LIBRARIAN_ACTOR`.

Para separar la instalación de las carpetas de investigación, sigue la [guía rápida de la CLI y del agente](CLI_AND_AGENT_QUICKSTART.md).

```sh
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --list
```

Seleccione las bases de cada búsqueda y prueba de acceso con `--backends`, o guarde la lista aprobada mediante `project.py init --backends`. Modifíquela con `approve-backends`. Las decisiones requieren la identidad y el motivo reales en `--who` y `--reason`. Para un destino personalizado de credenciales, indique `--credential-host ENV=ORIGIN` en cada ejecución. En la configuración del proveedor, escriba solo el nombre de la variable. Use el origen HTTPS exacto sin la ruta de la URL.

# 2. Define y ejecuta una búsqueda

Asigna a cada bloque un identificador, un título y grupos de términos. Librarian combina con OR los términos de un grupo y con AND los grupos. El ejemplo busca células solares Y humedad. Cada proveedor recibe la consulta en su propia sintaxis.
Guarda el ejemplo como `queries.json` para ejecutar los dos comandos siguientes.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Usa `--exploratory` para archivar una prueba fuera de los totales formales. Añade `--counts-only` si solo necesitas recuentos. `--limit` limita los registros por bloque y proveedor en el orden de entrega. Pocos resultados por sí solos no demuestran una laguna.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv \
  --counts-only --exploratory
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Localiza las evidencias

En el directorio indicado, revisa `state.json` y `errors.json`. Una búsqueda parcial conserva las páginas recibidas. Consulta las cadenas en `queries.json`, los totales observados en `counts.json` y, si usaste Unpaywall, sus resultados en `oa.json`. Los registros conservados están en `records/` y los descartados por fuente en `junk.json`. Abre `all_records.ris` en tu gestor bibliográfico.

`meta.json` guarda el ID de la ejecución (marca temporal y UUID), también usado como nombre del directorio. Los ID antiguos siguen siendo válidos. En `counts_history.csv`, `timestamp` indica el inicio y `run_id` distingue búsquedas simultáneas. Para repetir una búsqueda parcial, añade `--retry-of RUN_ID` al comando original. Ambas tentativas se conservan. Un registro recuperado en ambas cuenta una vez en esa búsqueda.

Si falla el historial, corrige el error y recupera los recuentos sin conexión. Sustituye `RUN_DIR` por la ruta de la ejecución.

```sh
python librarian.py --publish-history RUN_DIR
```

Si una búsqueda sigue figurando como activa después de que termine el proceso, finalice la evidencia guardada sin conexión con `python librarian.py --recover-run RUN_ID --outdir lit`. La recuperación comprueba el bloqueo de escritura y las páginas guardadas. Para un archivo antiguo sin ese protocolo, confirme que el proceso ha terminado y añada `--confirm-stopped --who NAME --reason TEXT`. Se conserva la identidad del operador original. `--publish-history` vuelve a publicar el historial guardado. `--retry-of` inicia otro intento con atribución.

# 4. Añade una fuente externa

Exporta RIS, BibTeX, CSV o JSON desde tu gestor bibliográfico. `--name` identifica la fuente. Cada importación recibe un ID permanente y conserva sus archivos originales aunque se repita el nombre. Usa `--method citation` para una bibliografía o `--method database` para una exportación de base de datos. Consulta el ID con `project.py status`.

Para otra exportación de la misma búsqueda, usa `--same-search-as ID`. Los archivos idénticos de esa búsqueda cuentan una vez en el total recuperado. Para registrar una corrección, usa `--supersedes ID --who NAME --reason TEXT`. Se conservan ambos originales.

Los tipos de publicación, campos bibliográficos y límites de intercambio admitidos se describen en la [guía bibliográfica](BIBLIOGRAPHY_METADATA.md).

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Si la base indicó 37 resultados, registra esa cifra y la fecha de búsqueda al importar los registros exportados. El informe distingue el total observado del número de registros importados.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Web of Science admite una clave autorizada de la API Starter o la vía manual: `wos_manual.py prep`, `walk` e `ingest`. Para una prueba, usa `walk --exploratory` o marca el archivo con `project.py ingest --exploratory`. Los lotes vinculados heredan la clasificación.

Para seguir referencias citadas o artículos que citan un trabajo, usa `project.py snowball` con DOI iniciales, proveedores, dirección y límite elegidos explícitamente. El comando sigue una generación y archiva una importación por citas. [Flujo de búsqueda por citas](CITATION_SEARCH.md)

Los archivos, las fechas, las bases y los bloques seleccionados definen la población adquirida. Los filtros por año, citas, acceso abierto y métricas seleccionan la bibliografía. Con 1.500 resultados y seis registros recuperados, una eliminación por medio de publicación y un duplicado dejan cuatro referencias únicas. Un filtro de acceso abierto puede mostrar una y omitir tres. Los 1.494 resultados sin recuperar corresponden a la cobertura. El cribado y la recuperación de textos completos siguen sin determinar. Los filtros de calendario usan el día local de registro. Las marcas antiguas sin zona dejan incierto el orden entre husos. La fecha de búsqueda en una exportación manual describe la consulta a la base.

# 5. Genera y actualiza el informe

`--latest` elige la última búsqueda automática; `--project` combina ejecuciones y fuentes manuales incluidas. Niveles: `simple`, `intermediate`, `full`. Formatos: Markdown, HTML, texto, LaTeX, PDF. `--lang` fija el idioma del informe; registros y consultas conservan su texto original.

La actualización siguiente muestra las referencias cuya primera aparición en todo el proyecto fue en febrero. El total recuperado incluye los registros localizados de nuevo ese mes. Una importación manual anterior también establece la fecha del primer hallazgo.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Registra los recuentos observados con `project.py aggregate FIELD N --who NAME --reason TEXT`. Por defecto abarcan todas las búsquedas formales incluidas. Usa `--members` para identificar otra población. Los formularios anteriores siguen siendo legibles: `prisma.json` para una búsqueda y `screening.json` para el proyecto. Contrasta la lista `members` con el registro de cribado. Una población filtrada requiere evidencia propia.

Para decisiones individuales, consulta las claves con `project.py records`. Usa `screen KEY title include` o `screen KEY fulltext exclude` con nombre y motivo. Los agentes requieren la autorización `authorize NAME` y usan `--agent`. Para corregir, repite el comando. Consulta la decisión y su corrección con `history`. Usa `reconcile` para resolver recuentos contradictorios y `link-study` para publicaciones del mismo estudio. Recupera un informe citado con `report.py --replay ID --out DIR`.

Los comandos opcionales `project.py suggest-screening` y `project.py sample-screening` guardan sugerencias basadas en reglas redactadas por el investigador y muestras reproducibles para revisión. Los revisores registran las decisiones efectivas por separado. [Asistencia al cribado](SCREENING_ASSISTANCE.md)

Usa `project.py oa` con `UNPAYWALL_EMAIL` para obtener enlaces de acceso abierto. `CONTACT_EMAIL` sigue siendo una alternativa cuando `UNPAYWALL_EMAIL` no está definida; un valor explícitamente vacío de `UNPAYWALL_EMAIL` impide la consulta. [Configuración de contacto por proveedor](PROVIDER_CONTACTS.md). Usa `project.py download-pdfs` para descargar enlaces positivos a PDF de acceso abierto ya guardados, dentro del alcance y límite seleccionados. Registra las decisiones de obtención del texto completo y de cribado por separado de los resultados de descarga. [Descarga de PDF](PDF_DOWNLOADS.md)

Usa `project.py verify-dois` con proveedores elegidos explícitamente para observaciones fechadas de metadatos y estado de publicación. Los DOI candidatos requieren la aprobación de un revisor y no sustituyen los registros guardados. [Verificación de DOI](DOI_VERIFICATION.md)

Usa `journals.py fetch` para consultar métricas de revistas o importa datos JCR con licencia. Indica el proveedor y el año al citar un valor.

Para un repositorio privado de PDF aprobado, añada `--allow-local-network` a la descarga inicial. El reintento hereda esa elección y los límites originales. El tiempo máximo abarca desde la resolución DNS hasta el fin de la respuesta. Guarde junto al PDF el archivo UTF-8 indicado por el generador alternativo. La restauración mediante el recibo recupera ambos. El recibo puede contener rutas locales, argumentos y datos del estudio. Revise los archivos antes de compartirlos y mantenga privado el directorio de investigación completo.

[Referencia de comandos y archivos](../AGENTS.md) · [Importación de JCR](JCR_IMPORT.md) · [Ejemplo práctico](WALKTHROUGH.md) · [Revisión histórica de la v3.6.1](CODE_REVIEW_v3.6.1.md)
