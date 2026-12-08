# Saved Open-access PDF Downloads Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for inline implementation and one scoped fresh review at the end. Steps use test-driven development.

**Goal:** Deliver approved recovery item 4 with recoverable, validated PDF downloads from saved OA links.

**Architecture:** `pdf_downloads.py` selects verified project records, streams and validates files, checkpoints outcomes and recovers publication. `project.py` exposes the command; existing audit events preserve its history. Bibliographic and screening data stay separate.

**Tech Stack:** Python 3.9+ standard library, unittest, local HTTP fixtures.

**Spec:** `docs/superpowers/specs/2026-12-05-pdf-downloads-design.md`.

## Global constraints

- Preserve all existing uncommitted maintenance work. Do not commit or publish it.
- Only saved direct OA PDF links; no provider search or access-control bypass.
- Keep requests bounded, private URL parameters redacted, failures and unknowns visible.
- Preserve original archives and screening totals; retain past download versions and attempts.

## Review focus

- Downloading HTML or truncated/mismatched bodies must not create a cached PDF.
- Cache corruption, title collisions and source changes must not return another paper's file.
- Interrupted publication and concurrent workers must preserve recoverable evidence without duplicate requests.
- Retry must retain the original scope and exclude successful verified work.
- Tampered paths and redirects must not read/write files outside the project or leak credentials.

### Task 1: Download command and durable outcomes

Create `pdf_downloads.py` and `tests/test_project_pdfs.py`; modify `project.py` CLI/status and `librarian.py` source fingerprint. Update AGENTS, workflow, roadmap, changelog, maintenance baseline and recovery checklist, plus `docs/PDF_DOWNLOADS.md`.

- [x] Write failing tests for selection, bounded transport, structural validation, file identity, caching and failures; watch them fail.
- [x] Implement `download(outdir, member_ids=None, keys=None, limit=25, *, timeout=45, max_bytes=104857600, who=None, reason=None)` and `retry(outdir, run_id, *, who=None, reason=None)`.
- [x] Add versioned per-attempt state, staged publication recovery and scoped retries; exercise graceful/abrupt interruption and process concurrency.
- [x] Add CLI/status integration and tests for moved projects, audit attribution and unchanged PRISMA/screening totals.
- [x] Document accepted links, limits, structural-validation scope, outcomes and retry commands; keep network examples out of the executable offline skill block.
- [x] Run dedicated tests on Python 3.9, 3.13 and working Python; run the four full CI commands, pyflakes and diff checks.
- [x] Request scoped review; reproduce material findings as failing tests and repair them in one pass, then rerun checks.
- [x] Record completed recovery item 4 and ask about item 5 individually.

Execution notes and verification results will follow here. The feature is already approved; routine implementation decisions follow the existing inline workflow.


## Execution record — 2026-12-05

Task 1: complete locally. The new command, evidence and documentation remain uncommitted with the existing maintenance work.

The missing module and command initially failed, followed by failing integration tests for status/CLI. Additional regressions exposed interrupted chunked bodies, manifest tampering and an unstarted archive blocking later work before their fixes. Dedicated tests then passed before fresh review.

The final scoped reviewer reported nine findings. The repair pass covered each with regression tests, including tests observed failing before repair:

- Select URLs only from individual positive OA observations; unknown links cannot borrow another row's status.
- Bound and close redirect responses without draining them, rebuild safe headers on each hop, and enforce a ten-hop limit.
- Guard project/member metadata, record files, manual originals and legacy OA cache paths before source readers follow them.
- Sanitize all URL capabilities, fragments and userinfo, including rejected schemes, errors and extensionless audit blobs; preserve raw URL hashes for identity.
- Reject partial content and ambiguous HTTP length/transfer framing.
- Create staged PDFs exclusively with mode 0600 on POSIX systems.
- Persist stage identity before contact and an audit-backed completion receipt before projecting prepared state; recover only within the current scope. Preserve incomplete parts outside the cache on retry.
- Retry positive observations surviving in the original member set after another member is excluded.
- Apply confirmed duplicate and verified acquisition-retry equivalences, retaining portable selection aliases. Tests exercise automatic linked-run archives as well as manual imports.

No review findings were deferred. Dedicated PDF suite: 38 tests pass on Python 3.14, 3.13 and 3.9.25. Full CI commands: core 376 assertions pass; archive 21 tests pass; project 319 tests pass (including the 30 citation tests); conformance one pass and one private-reference comparison skipped. Total: 717 checks pass. Pyflakes and git diff --check pass. Logs are /tmp/librarian-pdfs-{tests,core,archive,project,conformance,py39,py313}.log.

All PDF verification used synthetic bodies or loopback HTTP. No live publisher request or research-data download was made. Existing bibliographic inputs and screening/PRISMA totals are unchanged by the command; a regression compares them before and after downloading. Existing unrelated working changes were preserved. DOI verification is documented in docs/DOI_VERIFICATION.md.
