---
title: "scitech-librarian — Manual del usuario"
subtitle: "versión 3.6.1"
date: "2026-09-07"
lang: "es"
source-digest: "25eab9eec181dbb1"
---

[English](USER_MANUAL.md) · [Português (Brasil)](USER_MANUAL.pt-BR.md) · **Español** · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Prepara la revisión

Ejecuta los scripts desde el clon con Python 3.9 o posterior. Usa un directorio por proyecto. Los ejemplos utilizan el predeterminado, `lit/`. Para otra ubicación, pasa el mismo `--outdir` a cada comando.

Copia `queries.example.json` a `queries.json` y edita la copia. Configura las credenciales en el entorno o en el archivo opcional `.env` junto a los scripts. Las variables de entorno tienen prioridad. `--list` muestra las fuentes configuradas. `--selftest` envía peticiones reales.

```sh
python project.py init --name "Solar cell review"
python librarian.py --list
```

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

Elige las fuentes explícitamente. Una ejecución de recuento ayuda a verificar el vocabulario y la cobertura. Elimina `--counts-only` para recuperar registros. `--limit` limita la recuperación por bloque y proveedor en el orden de entrega. Un recuento bajo por sí solo no demuestra una laguna en la literatura.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --counts-only
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Localiza las evidencias

Abre el directorio indicado al terminar la búsqueda. Consulta `queries.json` para las consultas enviadas, `counts.json` para los recuentos y `errors.json` para los fallos. `records/` contiene los registros que superaron el filtro de fuentes. Si se descartaron registros, aparecen en `junk.json`. Abre `all_records.ris` en Zotero, Mendeley o EndNote. Comprueba `state.json` antes de usar una búsqueda. Una ejecución parcial conserva las páginas recibidas. Consulta `errors.json` para los fallos de recuperación y, si solicitaste Unpaywall, `oa.json` para las consultas sin resolver.

`meta.json` registra un identificador formado por la fecha, la hora y un UUID. El nombre completo de la carpeta identifica la ejecución incluso tras mover el proyecto. Los archivos antiguos identificados solo por la marca temporal siguen siendo válidos. En `counts_history.csv`, `timestamp` indica el inicio y `run_id` distingue búsquedas simultáneas.

Si falla la escritura del historial, corrige el problema indicado. Sustituye `RUN_DIR` por la ruta del archivo de la ejecución. El comando lee los recuentos guardados sin conexión y se puede repetir.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Añade una fuente externa

Exporta RIS, BibTeX, CSV o JSON desde tu gestor bibliográfico. `--name` identifica la fuente. Cada importación recibe un ID permanente y conserva sus archivos originales aunque se repita el nombre. Usa `--method citation` para una bibliografía o `--method database` para una exportación de base de datos. Consulta el ID con `project.py status`.

Para otra exportación de la misma búsqueda, usa `--same-search-as ID`. Los archivos idénticos de esa búsqueda cuentan una vez en el total recuperado. Para registrar una corrección, usa `--supersedes ID --who NAME`. Se conservan ambos originales.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Si la base indicó 37 resultados, registra esa cifra y la fecha de búsqueda al importar los registros exportados. El informe distingue el total observado del número de registros importados.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Para Web of Science, `wos` utiliza una clave autorizada de la API Starter. En una búsqueda manual, `wos_manual.py prep` prepara las consultas, `walk` guía la introducción en la interfaz e `ingest` importa el RIS exportado.

# 5. Genera y actualiza el informe

Usa `--latest` para la búsqueda automática más reciente o `--project` para combinar ejecuciones y fuentes manuales incluidas. Los niveles son `simple`, `intermediate` y `full`. Hay salida en Markdown, HTML, texto, LaTeX y PDF. `--lang` selecciona el idioma del informe. Los registros y consultas conservan el texto original.

La actualización siguiente muestra las referencias cuya primera aparición en todo el proyecto fue en febrero. El total recuperado incluye los registros localizados de nuevo ese mes. Una importación manual anterior también establece la fecha del primer hallazgo.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Anota los totales de cribado observados en `prisma.json` para una ejecución o en `screening.json` para el proyecto. Regenera el informe sin filtros para esa población. Los informes filtrados dejan sin determinar las etapas de cribado.

Usa `project.py oa` con `CONTACT_EMAIL` para obtener enlaces de acceso abierto. Usa `journals.py fetch` para consultar métricas de revistas o importa datos JCR con licencia. Indica el proveedor y el año al citar un valor.

[Referencia de comandos y archivos](../AGENTS.md) · [Importación de JCR](JCR_IMPORT.md) · [Ejemplo práctico](WALKTHROUGH.md) · [Limitaciones conocidas](CODE_REVIEW_v3.6.1.md)
