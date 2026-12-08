# Remaining Recovery Implementation Plan

> **For agentic workers:** Apply test-driven development. Independent domains use scoped parallel agents, followed by root integration, full verification and a fresh review.

**Goal:** Complete approved items 5–10 without changing research decisions or mixing owning studies.

**Architecture:** Focused DOI-verification and screening-assistance modules feed the existing project CLI/audit pipeline. Bibliography metadata extends existing parsers/exporters. Contact selection remains in the HTTP/provider layer. Recovery copies retain immutable source trees and private manifests.

**Tech Stack:** Python 3.9+ standard library; offline unittest and SHA-256 recovery checks.

**Spec:** `docs/superpowers/specs/2026-12-05-remaining-recovery-design.md`.

## Global constraints

- Preserve the dirty maintenance tree and every source archive; no commit, publish, destructive restore or live research request.
- Keep provider selection explicit, screening authority unchanged, unknown/failed observations visible and research data private.
- Do not merge independent study archives or overwrite existing research workspaces.

## Review focus

- A failed/partial metadata or notices lookup cannot imply a clean retraction status.
- Suggested DOI matches and screening outcomes cannot alter authoritative records or PRISMA counts.
- Bibliography fields and author identity survive interchange without unsupported guesses.
- Explicitly blank contact overrides must suppress every optional path of disclosure while Unpaywall remains identifiable.
- Recovery must be complete and hash-verifiable while preserving source separation, exclusions and legacy unknowns.

### Tasks

- [x] Item 5: DOI metadata/status observations with dated evidence, notices paging, candidate matching and offline tests.
- [x] Item 6: Screening suggestions and reproducible false-negative samples with isolated tests and immutable inputs.
- [x] Item 7: Type-aware metadata preservation and BibTeX/CSL/import round-trip tests.
- [x] Item 8: Provider contact precedence, Unpaywall configuration and privacy regression tests.
- [x] Items 9–10: Private, non-overwriting recovery and hash manifests, including deleted Git-only archives; correct handoff.
- [x] Integrate CLI/status/history/source fingerprints, documentation and durable checklist.
- [x] Run full CI checks and new suites on Python 3.9/3.13; obtain scoped review, reproduce/fix findings, verify again.

Execution notes and verification results will follow here.


## Integration checkpoint

Items 5–8 are implemented locally; items 9–10 recovered all readable archive contents. Initial integrated verification passed 785 checks (376 core assertions, 21 archive tests, 387 project tests and one conformance check), with one private-reference comparison skipped. All 68 new tests passed on Python 3.9.25 and 3.13. Fresh review then reproduced eight additional DOI/contact/bibliography edge cases. DOI/contact repairs have new RED→GREEN regressions; bibliography repairs are in progress in their owned regions. Rerun full verification after all repairs before claiming completion.

Recovery independently verified all 39 destination trees (38 filesystem roots plus one Git-history tree), 6,595 files / 1,732,052,385 bytes. Source/destination/hash manifests and independent verification are retained privately, outside the public repository. The reviewer independently checked those manifests and rehashed every destination file; all match. One unreadable NTFS reparse target remains explicitly unknown. No readable file was skipped.


## Final completion record

All approved items 5–10 are handled locally. The final eight review findings received observed failing regressions and passed after repair: combined DOI absence stays unknown if any requested provider failed; explicit Crossref author components prevent false order-format discrepancies; RIS preserves identifier kinds and series; BibTeX preserves container/issue/native number; CSL preserves particles and literal identity; Crossref organization names survive both roles; arXiv contact overrides enter archive redaction; configured mirrored endpoints honor provider contact suppression.

Final full verification: 376 core assertions +21 archive tests +398 project tests +one conformance check =796 passing checks; one private-reference comparison skipped. New DOI14/contact9/CLI3/bibliography34/screening19 suites total79 and all pass on Python3.9.25 and3.13. Pyflakes and git diff --check pass. Logs: /tmp/librarian-remaining-{core,archive,project,conformance,py39,py313}.log. No review findings were deferred and no live research requests were made.

Recovery: all readable files recovered and repeatedly hash-verified, including by the fresh reviewer (6,595 files/1,732,052,385bytes across39 separate trees). The one unreadable NTFS reparse target remains an explicitly recorded source limitation. The recovered Example project opens read-only in the current report reader with exclusions retained and screening still unknown. The handoff and durable checklist are corrected. Source trees remain read-only and research/decision data unchanged; changes remain uncommitted in the existing maintenance tree.
