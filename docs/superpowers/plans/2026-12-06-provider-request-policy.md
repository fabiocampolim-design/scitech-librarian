# Provider Request Policy Implementation Plan

> **For agentic workers:** Implement inline with test-driven-development and verification-before-completion; request a fresh scoped review after the repair.

**Goal:** Implement the missing shared Semantic Scholar pacing and exponential HTTP retries before using approved keys.

**Architecture:** Keep the HTTP implementation in `librarian.py` so standalone use remains supported. Gate Semantic Scholar attempts with a private per-user OS-locked timing file; handle retries at the same boundary.

**Tech Stack:** Python 3.9+, standard library, unittest; POSIX/Windows file locks.

**Spec:** [Design](../specs/2026-12-06-provider-request-policy-design.md).

## Global constraints and review focus

No live requests with new keys until tested and requirements checked. No keys,
headers or query text in limiter state. Other local processes share cooldowns.
Fail closed on invalid/unwritable state. Preserve immediate authentication and
query errors, existing daily-budget behavior, partial archives and redaction.
Test clock changes/reboot fallback, last-attempt behavior, long Retry-After,
and concurrent request admission. Keep unrelated working-tree changes intact.

## Task 1: Shared request and retry policy

Files: `librarian.py`, `citation_search.py`, `tests/test_project_http_policy.py`.

- [x] Add failing behavior tests for exponential delays, Retry-After, terminal failures and shared pacing across routes/threads/processes.
- [x] Observe meaningful failures against current code before writing implementation.
- [x] Implement bounded exponential retries and the shared Semantic Scholar queue; remove the redundant citation-only S2 sleep.
- [x] Pass the new suite, Python 3.9/3.13 compatibility checks, complete CI commands, source lint and whitespace checks.
- [x] Obtain a fresh scoped review and fix material findings with regressions.
- [x] Correct the access guide/handoff and record remaining credential/instruction/live-verification work.
- [x] When Fabio supplies local keys and redacted emailed requirements, run the existing bounded S2/CORE diagnostics; retain all failures and separate counts.

## Execution record

Authorization comes from the ongoing request to resolve the remaining checks
and this explicit correction. Work remains on the existing maintenance branch
because the earlier recovery changes are uncommitted dependencies. A private
pre-edit snapshot is retained under `lit/provider-request-policy/`. No account
message, commit or publication is authorized by this plan.

## Verified implementation record

The full suite passes 828 checks with one private-reference skip. All 26 HTTP
tests also passed on Python 3.9.25 and 3.13 before the Ubuntu restart. Five
fresh-review findings were reproduced and fixed: redirects, ambiguous completion
writes, older macOS clock origins, slow error-body completion, and relative cache
paths. A redirect response-close regression was also reproduced and repaired.
The missing-key CLI fixture was made independent of a real private `.env`.

## Key-specific requirements and verification

Review the requirements issued with each key before use. A cumulative one-request-per-second ceiling with a below-threshold requirement is enforced by the 1.1-second completion interval. Both below-ceiling/older-state regressions failed before the change and passed after it; all 28 HTTP tests pass on Python 3.13 and 3.14. Full offline verification and compatibility evidence are recorded above. Provider-specific live outcomes and support correspondence are retained privately.
