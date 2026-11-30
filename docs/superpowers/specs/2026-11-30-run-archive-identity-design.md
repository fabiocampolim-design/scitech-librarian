# Run archive identity

**Status: approved by the maintainer on 2026-11-30.** This design addresses the same-second archive collision in v3.6.1. The [implementation plan](../plans/2026-11-30-run-archive-identity.md) records the approved scope and verification.

**Acceptance example.** A full search for block A and a counts-only search for block B start in the same second, in the same project. In v3.6.1 both can write into one folder. With this change the researcher can reopen A and recover A’s queries, counts and records, reopen B and recover B’s queries and counts, and trace each history entry to the right run. [Current run creation](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/librarian.py#L1296)

## Approaches considered

A numeric suffix added on collision would preserve the existing naming convention for most runs. Two independently used copies of a project could still assign the same ID to different runs. The selected approach gives every new run a readable time prefix and an independently generated UUID. Copying a project preserves all existing IDs.

## Creating and reading an archive

- Capture the start time once. Keep the existing local-time prefix and add a full, lowercase UUIDv4. An example folder is `runs/20261130T143205-5dbe7d04-c40f-43b6-a703-577407849fa1/`. The entire folder name is the permanent run ID.
- Create the run directory exclusively before issuing a search. If the candidate already exists, generate a fresh UUID and retry with the same captured start time. Any other allocation error stops the search and identifies the failing path. Only the process that successfully created the directory may write that run.
- Store the full ID in a new `meta.json` field, `run_id`. Keep `stamp` as the timestamp prefix and `started` as the human-readable start time. Use the full ID in record provenance, project membership, labels, exclusions, logs and report references. Keep actual dates in `member_date` and `first_seen`. [Metadata writer](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/librarian.py#L943) · [Record provenance](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/librarian.py#L1435) · [Project members](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/project.py#L378)
- A legacy timestamp-only folder keeps its existing ID. If metadata is missing, recover the date from the timestamp portion of either folder format. Opening an old project must preserve its archived files. Previously mixed archives can only be separated when independent evidence identifies the original runs.

## History and ordering

Keep `counts_history.csv` readable as a single table. Append a fifth column, `run_id`, after the existing `timestamp,block,backend,count` columns. The timestamp continues to hold a date that existing readers can parse. A four-column legacy row takes its timestamp as its run ID. On the first new history write, carry those rows forward with their original values and IDs. A read alone never converts the file.

Persist the run evidence before publishing its history. Serialize writers with a project-local lock shared by Librarian processes and released by the operating system on process exit. Hold it across the complete history update, including the first-header check. Read the latest table under the lock, write a complete temporary file beside it, then atomically replace the table. A repeated publication of the same run is idempotent by run ID, block and backend. A failed publication must be reported and leave the archive available to finish the history update without reissuing the search. An unreadable existing table must be preserved and reported. This approach rewrites the table once per completed history update. [Current history writer](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/librarian.py#L1456)

Group history by run ID. Order runs by recorded start time. For the same recorded second, use the full ID as a stable tie-breaker for display and `--latest`; it conveys no subsecond chronology. An “earlier run” comparison requires a strictly earlier start time. Preserve the existing distinction between the newest run and the newest project member, which may be a manual import. An empty run-directory reservation is ineligible for either selection. [Single-run selection](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/report.py#L1280) · [Project selection](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/report.py#L205) · [History comparisons](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/report.py#L618)

## Checks required before release

1. Start two independent CLI processes with the same clock, distinct synthetic results and a fresh research directory. Verify two archives, one CSV header, distinct run IDs in the history and provenance, and separately reproducible reports. Have them finish in reverse order.
2. Force a candidate UUID collision with an existing archive. Verify that the existing files remain byte-identical and the new run receives a different ID.
3. Open a project with a legacy run lacking metadata and a four-column history. Verify that inspection changes no archived bytes. Add a new run, then check that old labels, exclusions, citations and history still resolve. Relocate the project and repeat the lookups.
4. With two same-second runs, check that both latest-selection paths resolve tied runs consistently and neither run is described as earlier than its peer. Include an empty reservation and a dated manual member.
5. Interrupt history publication before replacement and retry publication from saved evidence. Verify that the prior table stays readable, the other run’s rows survive, and the recovered run appears exactly once per block and backend. Exercise concurrent history writing on the supported operating systems.

This design covers automated search-run identity. The approved rules for manual import IDs and linked retrieval retries have their own design work. The existing CLI commands remain the entry points for this fix.
