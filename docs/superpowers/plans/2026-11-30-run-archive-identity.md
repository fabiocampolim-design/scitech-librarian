# Run archive identity implementation plan

> For agentic workers, use the Superpowers executing-plans or subagent-driven-development workflow once the maintainer authorizes implementation. Check off each step as its verification passes.

**Goal.** Every automated search owns a permanent archive, even when two processes start in the same second. Its records, reports and history must all refer to that archive.

**Architecture.** Keep the folder-based project. Separate run identity from start time, publish history from saved evidence under a project-local lock, and use common ordering rules in reports and diagnostics.

**Tech stack.** Python 3.9+ standard library, filesystem directories, JSON and CSV, stdlib `unittest`, and the existing GitHub Actions matrix. [Approved design](../specs/2026-11-30-run-archive-identity-design.md)

## Global constraints

- ID format is `YYYYMMDDTHHMMSS-<full lowercase UUIDv4>`. Keep local time at second precision. The entire directory name is the ID.
- Preserve existing CLI entry points, timestamp-only archives, four-column history, old labels and exclusions. Opening an archive never migrates its stored evidence.
- Keep the seven-file runtime distribution. Automated run identity is the scope of this change. Manual import IDs and linked retrieval retries have separate design work.

## Review focus

| Risk | Evidence required |
| --- | --- |
| A UUID collision or permission error at reservation | Task 1 proves retry-on-collision and zero provider calls on other allocation errors. |
| First writers race or finish in reverse order | Tasks 2 and 4 prove one header, both run IDs and isolated archives. |
| A writer exits or existing history is malformed | Task 2 proves the prior table survives and recovery reads saved evidence. |
| Two runs tie, or a newer directory is only an empty reservation | Task 3 verifies both latest-selection entry points and historical comparisons. |
| A project mixes old and new archives and moves to another path | Tasks 2 and 4 verify dates, lookups, membership and provenance before and after relocation. |

## Files and verification

Use [librarian.py](../../../librarian.py) for reservation, archive metadata and history publication, [project.py](../../../project.py) for member identity and dates, and [report.py](../../../report.py) for history and latest selection. Add focused tests in `tests/test_run_archives.py`. Run them on all existing CI platforms alongside the [offline suite](../../../tests/test_librarian.py). Each task starts with a failing behavior test, ends with the same test passing, and receives a separate local commit.

### 1. Reserve a run and propagate its ID

- [ ] Add `RunIdentityTests` to the new test file and wire `python tests/test_run_archives.py -v` into [.github/workflows/tests.yml](../../../.github/workflows/tests.yml). Give two launches the same clock and controlled UUIDs. Precreate the first candidate with a sentinel file. Assert `first_id != second_id`, equal timestamp prefixes, unchanged sentinel bytes and zero provider calls if reservation raises a permission error. Run `python tests/test_run_archives.py RunIdentityTests -v` and verify it fails on the old behavior.
- [ ] In `librarian.py`, introduce `reserve_run(outdir: Path, stamp: str) -> Path`. Create the shared parent as needed and exclusively create each candidate run directory. Retry only a collision at the candidate. Capture the clock once in `main`. Extend `run_meta` with a trailing optional `run_id` argument to preserve existing callers. Pass the full ID into logs and record provenance, the timestamp into `stamp`, and the real date into `started`, `member_date` and `first_seen`. Assert all of these independently on a full run.
- [ ] Rerun `RunIdentityTests` and existing `run_meta` checks. Commit the reservation and metadata change.

### 2. Publish count history safely and recover from failure

- [ ] Add `HistoryPublicationTests`. Cover an absent table, a four-column table, two concurrent first writers, an existing malformed table and interruption before replacement. Assert `headers == ["timestamp", "block", "backend", "count", "run_id"]`, one row per new `(run_id, block, backend)`, unchanged legacy values (including `ERR` and empty counts), and unchanged bytes on failure. Terminate a test writer while it holds the lock and verify a subsequent writer can acquire it. Run `python tests/test_run_archives.py HistoryPublicationTests -v` and confirm the failures.
- [ ] In `librarian.py`, implement `publish_run_history(run: Path) -> None` for both normal completion and offline recovery. Rebuild that run’s rows from finalized `meta.json` and `counts.json`, retaining the current handling of interrupted blocks and unqueried backends. Publish only after records, queries, counts, run log and metadata have been saved. Use a stable sibling lock file with an OS-managed exclusive lock (`fcntl.flock` on POSIX, `msvcrt.locking` on Windows). Serialize the entire read/validate/merge/replace operation. Keep the lock file in place between processes. Close the same-directory temporary CSV before `os.replace`. Report lock, parse and filesystem failures with the relevant path.
- [ ] Accept both specified headers, preserve legacy row order and values, and populate legacy IDs from their timestamp. An exact repeat publication is idempotent. A conflicting value for an already-published new-format key is an integrity error. Preserve the existing table on that error. Older duplicate legacy rows remain evidence.
- [ ] **Proposed recovery interface:** add `librarian.py --publish-history RUN_DIR` to replay history publication from a finalized new-format run. Resolve the owning project from that archive. Handle the option before query loading, provider selection or allocation of a new run. After a failed publication, print a nonzero outcome and this recovery command. Verify the command can run twice with network access blocked, preserves the original record files, and creates no second run.
- [ ] Rerun `HistoryPublicationTests` and commit the writer and recovery path.

### 3. Read both identity formats and order reports consistently

- [ ] Add `ArchiveReaderTests`. Create a timestamp-only run without metadata, two same-second UUID runs, a later empty reservation, and a dated manual member. Assert the legacy ID and derived date, full IDs in project sources and single-run reports, independent history totals for the UUID runs, and zero same-second peers counted as earlier. Run `python tests/test_run_archives.py ArchiveReaderTests -v` and verify the old readers fail.
- [ ] Extend `project._stamp_to_date` and the date fallback in `report.load_run` to recognize both folder formats. Prefer `meta.run_id` for new runs and the existing legacy identity otherwise. Share the run ordering key `(start time, full ID)` wherever runs are selected or displayed. Preserve project exclusions and manual-member selection in project mode and retain the established handling of ties involving manual members. Single-run `report.py --latest` considers runs with a counts file and ignores empty reservations.
- [ ] Normalize historical rows in memory to expose both timestamp and ID. Use identity for grouping and display, time for date filtering and strictly-earlier comparisons. Apply this to `librarian._prev_counts`, `report._drift`, the full report’s history table and the PRISMA-S updates row. If multiple runs tie at the most recent strictly earlier time, use the approved ID tie-breaker to choose a single comparison run. Preserve supported fallback imports for drop-in installations.
- [ ] Rerun `ArchiveReaderTests` and the existing legacy/latest/differential checks. Commit the reader changes.

### 4. Verify the public workflow and document the change

- [ ] Write `ConcurrentCliTests` using two Python processes invoking the real CLI with a frozen start time, canned provider responses and synchronization events. Use distinct blocks A (full) and B (counts-only). Make B finish first. Enforce bounded waits and surface child stderr on failure. Verify separate queries and counts, A’s records exclusively under A, one history header and both IDs in history. Render both reports by path and check both latest-selection modes. Copy the mixed-format fixture to a different path and verify old labels, exclusions and provenance still resolve. Check the reservation and history failure cases against the unchanged v3.6.1 baseline and the candidate in temporary projects.
- [ ] Update `AGENTS.md`, the affected README/manual passages, translations and the CLI help for archive paths, the history column and offline recovery. Follow [CONTRIBUTING.md](../../../CONTRIBUTING.md) to stamp translations and rebuild affected manuals. Document the full-ID lookup in language intended for researchers operating scripts directly.
- [ ] Run `python tests/test_run_archives.py -v`, `python tests/test_librarian.py`, `python tests/test_githubify_conformance.py -v` and `python -m pyflakes .`. Require passing behavior checks and no lint findings. Record explicit skips. Verify the concurrency tests on Linux, macOS and Windows with Python 3.9 and 3.13 through the existing CI matrix when a remote run is authorized. Commit the end-to-end coverage and documentation.
