# Known-ISSN Metrics Recovery Implementation Plan

> **For agentic workers:** Execute this small repair inline using the test-driven-development and verification-before-completion workflows.

**Goal:** Recover Scopus metrics when the first known journal ISSN is unavailable and another provider-linked ISSN works.

**Architecture:** Keep `fetch_scopus(issn, name)` and its authentication unchanged. Iterate the entry's known identifiers in `journals._fetch`; permit fallback only for 404 or empty results.

**Tech Stack:** Python 3.9+, standard library, unittest.

**Spec:** [Design](../specs/2026-12-06-journal-issn-recovery-design.md).

## Constraints and review focus

Use only provider-linked identifiers; preserve current title-only behavior for
entries with no ISSN. Stop on success, auth errors, rate limits and network
errors. Keep the existing dirty branch and unrelated work intact. This repair
is within Fabio's request to resolve the remaining checks; no commit, release,
account submission or network change is part of it.

## Task 1: Fetch metrics using the available known identifier

Files: `journals.py`, `tests/test_project_journal_identifiers.py`.

- [x] Write integration regressions through `journals.fetch`, mocking only external transport and waits.
- [x] Observe 404/empty-result regressions fail before the repair; baseline metric suite must pass.
- [x] Try known ISSNs in order, stopping on success and preserving errors other than 404.
- [x] Pass the new tests, the project CI test commands, lint and whitespace checks.
- [x] Verify a bounded live BMJ metrics workflow and independently review the scoped diff.
- [x] Record the recovered PDF and journal outcome, plus account actions still requiring Fabio.

## Execution record

The authorized existing working tree contains the prior recovery implementation;
isolating only HEAD would omit those dependencies. Work stays on
`fix/research-readiness`, with a private pre-edit snapshot for the scoped review.
No other branch content is staged or committed.

Validation: six journal tests pass on Python 3.9.25 and 3.13; both original fallback regressions were observed failing before the code change. Full CI commands pass 802 checks with one private-reference skip. A fresh scoped review found no blocking defect; the suggested exhausted-identifier guard and title-only guard were added. The live BMJ metrics workflow succeeds. Core source lint checks all 47 non-ignored Python files. The local credential file is private and Git-ignored; account submissions remain Fabio’s action.
