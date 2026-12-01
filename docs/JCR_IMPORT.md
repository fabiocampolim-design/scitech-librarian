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

Librarian reads the year from a column such as `2024 JIF`. Supply `--year 2024` only when you have verified the year. Use the same `--outdir` on each command for a project outside the default `lit/` directory.

Values are stored in `journals/metrics.json`. Importing the same journal, metric and year again can replace its value. JCR and SCImago quartiles are stored separately by metric and year. Older archives can contain a quartile with an unknown provider. Reimport the relevant source export to recover a provider-specific value. [Metric storage and review findings](CODE_REVIEW_v3.6.1.md)
