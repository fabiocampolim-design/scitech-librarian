# How SciTech Librarian works

SciTech Librarian is a set of Python scripts around a research directory. The researcher owns the folder and can reopen a search or generate a report offline. A live search queries the provider's current index, so its results can change even when the query stays the same.

## From a question to a report

1. **Describe the search.** A named query block contains groups of synonyms. `librarian.py` renders each block in the selected provider's syntax. Backend definitions describe endpoints, paging, authentication and field mappings. arXiv has a dedicated driver. A local `backends.json` can override or extend the built-in definitions. [Provider configuration and examples](FUTURE_BACKENDS.md)
2. **Save what came back.** When a provider finishes a block, the search checkpoints its counts and saves any retrieved records. A retrieval interrupted during pagination can lose pages still in memory. Each run also saves the exact queries, errors, filter exclusions and settings needed to interpret the results.
3. **Assemble the project.** `project.py` discovers saved runs and manual imports. Its merge uses a DOI or a lower-cased title prefix and records sources and first-seen dates. `project.json` stores labels, exclusions, aliases and defaults. `wos_manual.py` brings exported Web of Science records into this same project.
4. **Generate a report.** `report.py` reads an archive or assembles the selected project members. `i18n.py` supplies translated report text and `render.py` writes the output formats. `journals.py` provides optional venue metrics by year. Human screening totals come from the project's or run's screening form.

## Identity and history

In the development version, each automated run exclusively reserves a directory named with its local start timestamp and a UUIDv4. The full name identifies the run in records, reports and history. A legacy timestamp is still a valid archive ID.

Librarian publishes counts after saving the run evidence. A project-local OS lock serializes writers while a temporary CSV replaces the history file atomically. Retrying publication reads the saved archive. Comparison requires a strictly earlier start and comparable counts. [Approved archive design](superpowers/specs/2026-11-30-run-archive-identity-design.md)

Each manual import gets its own directory and manifest. The manifest records a stable action ID, the source label and hashes of the archived inputs. Linking two imports to the same search lets an exact repeat count once toward retrieval. An independent search can legitimately return the same file.

A project update looks up the earliest archived occurrence of each reference before applying report filters. The selected searches supply the retrieval totals. A record first found before the period can be retrieved again during the period.

## Dependencies and boundaries

Python 3.9+ and its standard library provide the runtime. Optional PDF tools and platform-specific clipboard commands support rendering and manual searches. External requests go through the configured APIs. Review custom backend endpoints before using credentials with them. Data redistribution depends on the source. [Dependency and licence inventory](THIRD_PARTY.md) · [Platform notes](platforms.md)

Outstanding requirements include an audit history for screening decisions and optional per-record screening. [Maintenance decisions](MAINTENANCE_BASELINE.md) · [Review findings for v3.6.1](CODE_REVIEW_v3.6.1.md)

## Design history and credit

Fabio Campolim defined the research workflow, access constraints and requirements, validated searches, and reviewed the documentation. Claude contributed the original implementation and draft documentation. The detailed original account includes the CRediT roles and the trade-offs behind each design decision. [Original design account](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/docs/DESIGN.md) · [Original contribution table](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/README.md#how-it-was-built) · [Research directory design, v3.2](DESIGN_RESEARCH_DIRECTORY.md)
