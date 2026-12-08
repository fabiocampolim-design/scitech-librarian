# Citation Search Implementation Plan

> **For agentic workers:** Implement inline using superpowers:executing-plans and test-driven-development; request a scoped code review after verification.

**Goal:** Deliver the approved citation-searching command with portable acquisition evidence and correct project reporting.

**Architecture:** `citation_search.py` owns provider traversal, checkpointing and offline publication. Existing `project.ingest` publishes the finalized JSON export as a citation-method import. Project records retain citation links; report output reads the imported acquisition summary.

**Tech Stack:** Python 3.9+ standard library; existing offline unittest suites.

**Spec:** `docs/superpowers/specs/2026-12-05-citation-search-design.md`.

## Global constraints

- Preserve the existing uncommitted maintenance work; implement locally without publishing or committing other work.
- Use explicit sources, preserve observations and unknown totals, and retain failed calls.
- Keep runtime standard-library-only and keep credentials/private research out of public fixtures.

## Review focus

- Missing or inconsistent API totals must not erase usable records or imply zero coverage.
- Cursor/page repetition must stop without counting the repeated response twice.
- Interruptions and publication races must preserve evidence and avoid duplicate imports.
- Duplicate papers must retain every seed/direction link while database and citation routes remain distinct.
- A copied project and its report receipt must retain usable provenance offline.

### Task 1: Citation acquisition and publication

Files: new `citation_search.py`, new `tests/test_project_citations.py`; modify `project.py`, `report.py`, `i18n.py`, `librarian.py` source fingerprint, and supporting command/design/changelog documentation.

- [x] Add failing offline tests for provider traversal, provenance, pagination/caps, failures and publication.
- [x] Implement `citation_search.search(outdir, seeds, backends, direction, limit, *, who, reason, exploratory, timeout)` and `publish(outdir, search_id)`.
- [x] Add `project.py snowball`, portable citation metadata and merged citation-link preservation.
- [x] Display citation call summaries and diagnostics in reports; retain existing PRISMA route accounting.
- [x] Exercise graceful/abrupt interruption, idempotent publication, integrity, moved projects and mixed-route reports.
- [x] Update command reference, workflow, roadmap and maintenance decisions.
- [x] Run full offline CI commands, lint and diff checks; run citation tests on Python 3.9 and 3.13.
- [x] Request scoped code review; reproduce and repair material findings with failing tests.
- [x] Record completed recovery item and ask about the next candidate individually.

Execution notes and verification results will be appended here. No external database calls are needed for these tests.


## Execution record — 2026-12-05

Task 1: complete locally; changes remain uncommitted with the existing maintenance work.

The original missing module/command and report integration tests failed before implementation. Additional regressions reproduced credential echoes, summary removal, unstable repeated-page metadata and export reimport errors before their fixes. The citation suite now has 30 tests, including a real abruptly exiting Python process, concurrent offline publication, publication interrupted after import rename, UTF-16 originals, portable evidence and receipt replay.

The final scoped reviewer reported eight issues. Each received a failing regression and passed after the single repair pass:

- Earlier observed totals survive later pages that omit totals; short retrieval remains partial.
- Conflicting Semantic Scholar seed and page totals retain both observations and stay partial.
- Reimported pilot exports retain their exploratory designation and reject promotion.
- Ordinary and citation JSON originals retain UTF-16 support.
- Reports withhold citation summaries whose protected originals fail verification.
- Missing required summary fields fail archive validation before publication.
- Known seed counts survive first-page failures and offline publication after interruption.
- Oversized responses retain usable rows within the user's cap and expose the contract violation.

No review findings were deferred. Full verification: core 376 assertions pass; archive 21 tests pass; project 281 tests pass; conformance one pass and one private-reference comparison skipped. Total: 679 checks pass. The 30 citation tests also pass separately on Python 3.9.25 and 3.13. Pyflakes and git diff --check pass. Logs: /tmp/librarian-citations-{core,archive,project,conformance,py39,py313}.log.

One initial documentation smoke-test run executed the new example against a placeholder DOI, because that existing test runs project commands from the skill verbatim. Removed the network command from the offline example block; the final full run passes. No research query or live coverage validation was performed. Citation regression responses are synthetic and direct network access is blocked in their parent process; the abrupt-exit child supplies its own fake transport.

The raw-row cap bounds requests even when rows are malformed. The complete response stays in the checkpoint, while only rows within the user's remaining cap enter the import. Existing database approvals and screening decisions remain unchanged. The PDF download workflow is documented in docs/PDF_DOWNLOADS.md.
