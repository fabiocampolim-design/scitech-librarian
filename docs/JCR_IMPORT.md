# Import Journal Impact Factors

Use this workflow with a CSV exported from your licensed Journal Citation Reports account. Librarian stores imported Journal Impact Factors as `jcr_if`. Cite the metric's year and provider.

1. Find journals in your project that still need a value.

   ```sh
   python journals.py list --missing jcr_if
   ```

2. In JCR, export the relevant journals from **Browse journals**. Include journal name, ISSN or eISSN, and the year-specific JIF column. If an export is capped, split it by category or quartile and keep each original CSV.
3. Import one or more downloaded files, then check which journals still lack a value.

   ```sh
   python journals.py import-jcr JCR_part1.csv JCR_part2.csv
   python journals.py list --missing jcr_if
   python journals.py show --metric jcr_if
   ```

Librarian reads the year from a column such as `2024 JIF`. For a multi-year export, select the column with `--year 2024`. For an undated JIF column, supply the verified year explicitly. A year that conflicts with the column headings stops the import. Use the same `--outdir` on each command for a project outside the default `lit/` directory.

Values are stored in `journals/metrics.json`. Importing the same journal, metric and year again can replace its value. JCR and SCImago quartiles are stored separately by metric and year. A missing quartile column retains a previous observation for the same metric and year. An explicit blank in the applicable quartile column clears it. A yearless quartile in a table with several JIF years stays unassigned. Journal names retain their supplied capitalization. Bounded values such as `<0.1` are listed as skipped in the invocation log and import history. Older archives can contain a quartile with an unknown provider. Reimport the relevant source export to recover a provider-specific value. [Metric storage and review findings](CODE_REVIEW_v3.6.1.md)

Use `scimago_sjr` or `scopus_sjr` to select a specific SJR supplier. The existing `sjr` selector uses the most recent year and prefers SCImago when both suppliers have that year. After reimport, an older SJR of uncertain provenance can be inspected under `legacy_sjr`.
