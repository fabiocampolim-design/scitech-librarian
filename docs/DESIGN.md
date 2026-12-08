# How SciTech Librarian works

SciTech Librarian is a set of Python scripts around a research directory. The researcher owns the folder and can reopen a search or generate a report offline. A live search queries the provider's current index, so its results can change even when the query stays the same.

## From a question to a report

1. **Describe the search.** A named query block contains groups of synonyms. `librarian.py` renders each block in the selected provider's syntax. Backend definitions describe endpoints, paging, authentication and field mappings. arXiv has a dedicated driver. A local `backends.json` can override or extend the built-in definitions. [Provider configuration and examples](FUTURE_BACKENDS.md)
2. **Save what came back.** Each run saves the effective definitions of its selected providers in `backends.json`, including request templates, pagination and field mappings. Credential values are omitted or redacted. Each received page is archived before fetching the next. A finalized run has state `complete` or `partial`. An unfinished run stays available for inspection and is omitted from reports. Unknown provider totals and missing pages appear in diagnostics. Each run also saves the exact queries, errors, filter exclusions and settings needed to interpret the results.
3. **Assemble the project.** `project.py` discovers saved runs and manual imports. Its merge uses a normalized DOI or a full normalized title, author list and year. Otherwise the archived occurrence keeps its own identity. The merge records sources and first-seen dates. `project.json` stores labels, exclusions, aliases and defaults. `wos_manual.py` brings exported Web of Science records into this same project.
4. **Generate a report.** `report.py` reads an archive or assembles the selected project members. `i18n.py` supplies translated report text and `render.py` writes the output formats. `journals.py` provides optional venue metrics by year. A screening form supplies observed totals for its unfiltered population. Unknown stages stay blank.

## Identity and history

An automated run stores its `exploratory` designation in `meta.json`. A manual export stores it in `source.json` and linked batches inherit it. An absent designation means formal. Project reports omit exploratory members from identification, retrieval and screening totals. An exploratory record still establishes when the project first saw a paper.

Each automated run exclusively reserves a directory named with its local start timestamp and a UUIDv4. The full name identifies the run in records, reports and history. A legacy timestamp is still a valid archive ID.

Librarian publishes counts after saving the run evidence. A project-local OS lock serializes writers while a temporary CSV replaces the history file atomically. Retrying publication reads the saved archive. Comparison requires a strictly earlier start and comparable counts. [Approved archive design](superpowers/specs/2026-11-30-run-archive-identity-design.md)

The acquisition writer records `combined_projection` in `state.json` and the final `meta.json`. The value `standalone-v1` identifies the lone script’s merge and `project-merge-v1` identifies the merge provided by the project companions. To recover a project-merged archive on another machine, supply compatible copies of `project.py` and its companions. For an older archive without this field, recovery checks the saved combined records against exact historical merge results and verifies any subsequent OA changes.

When recovery publishes an unfinished, unmarked archive, `recovery.combined_projection` identifies the merge selected for that publication. The original writer’s choice can remain unknown. During finalization, the version-2 `recovery_projection` checkpoint in running state binds the previous metadata checksum (or its absence) to the exact planned UTF-8 metadata bytes and their SHA-256. It retains up to 16 MiB of metadata, encoded as base64. Recovery verifies the source evidence again and publishes those bytes with the original planned recovery attribution and time. A version-1 checkpoint can finish when the metadata on disk already match its intended checksum. If only the earlier metadata or its absence survives, the missing target must be recovered from backup.

Each manual import gets its own directory and manifest. The manifest records a stable action ID, the source label and hashes of the archived inputs. Linking two imports to the same search lets an exact repeat count once toward retrieval. An independent search can legitimately return the same file.

A project update looks up the earliest archived occurrence of each reference before applying report filters. The selected searches supply the retrieval totals. A record first found before the period can be retrieved again during the period.

## Dependencies and boundaries

Python 3.9+ and its standard library provide the runtime. Optional PDF tools and platform-specific clipboard commands support rendering and manual searches. External requests go through the configured APIs. Review custom backend endpoints before using credentials with them. Data redistribution depends on the source. [Dependency and licence inventory](THIRD_PARTY.md) · [Platform notes](platforms.md)

A three-file installation of `report.py`, `render.py` and `i18n.py` reads saved automatic runs. Adding transient records with `--records FILE ...` requires `project.py` and its import companions. The reporter checks for the reader before publishing output.

Explicit retries preserve a parent attempt ID and the original search ID. Project reports match retrievals within one search, block and provider using provider work IDs or corroborating bibliographic evidence. Contradictory reported hit counts stay visible and unresolved.

Project settings and their decision events are saved together under a project lock. Each event records the actor, reason, date, prior value and correction link. Manual imports, search archives and Web of Science sessions supply their own acquisition evidence. Content-addressed files under `audit/blobs/` preserve versions of enrichment data and report evidence. A report receipt freezes its decision state, population, inputs and rendered output. Direct edits to an old form have unknown authorship unless independently documented. [Scope and acceptance examples](MAINTENANCE_BASELINE.md#implemented-requirements-in-the-local-checkout)

Python callers use `project.load_project(directory)` and `project.save_project(directory, settings, who=name, reason=text)` for settings changes. A stale writer must reload after another reviewer saves a decision. The CLI uses the same project lock to save decisions and settings atomically.

## Design history and credit

Fabio Campolim defined the research workflow, access constraints and requirements, validated searches, and reviewed the documentation. Claude contributed the original implementation and draft documentation. The detailed original account includes the CRediT roles and the trade-offs behind each design decision. [Original design account](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/docs/DESIGN.md) · [Original contribution table](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/README.md#how-it-was-built) · [Research directory design, v3.2](DESIGN_RESEARCH_DIRECTORY.md)
