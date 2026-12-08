# Verified review corrections implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Correct verified review defects without breaking evidence, identity, scope or compatibility policies.

**Architecture:** Ten sequential, reviewed batches preserve existing entry points and share documented data contracts. Use regression cases from the independent verification and focused helper functions, not a broad rewrite.

**Tech Stack:** Python 3.9+ standard library; unittest, synthetic loopback fixtures, optional existing TeX/Pandoc for rendering validation.

**Spec:** `docs/superpowers/specs/2026-12-07-verified-review-corrections-design.md`

## Global Constraints

- Python 3.9+ standard-library runtime; Linux, macOS and Windows.
- Preserve raw evidence, attributed decisions, receipt replay and unknown totals.
- Independent searches stay independent; identity/group corrections require evidence.
- Legacy/standalone archives stay usable without project.json.
- Provider/block/member/date selection defines acquisition scope; record filters are presentation views.
- No live provider calls, real study edits, credential changes or private publication.
- All public commits descend from clean public base 539b785; do not merge the private branch.
- New product behaviors must have observed failing regressions and reviewed passing evidence.

## Review Focus

- Metadata gaps and display filters cannot fabricate screening decisions or full-text failures (Task4).
- Alias/group/correction changes cannot resurrect superseded decisions or guess sparse identity (Task2).
- Interrupts and receipt errors cannot report complete work without durable evidence (Tasks3,5,8).
- Text, URL and credential configuration must stay inside explicit output/destination boundaries (Tasks1,5,9).
- New chronology, parser and audit representations must retain legacy reports, originals and replay (Tasks6,8,10).

---

### Task 1: Literal rendering and faithful PDF artifacts

**Files:**
- Modify/create: `render.py`
- Modify/create: `report.py`
- Modify/create: `tests/test_project_render_safety.py`
- Modify/create: `tests/test_project_report_receipts.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** S1, S2, S3, S4, R7, R8, R10, R16, R17, R18.

**Required behavior and acceptance cases:**

Preserve renderer APIs. Use one safe HTTP(S) link normalization/encoding boundary per format and inert unsupported targets; do not interpret bibliography prose as structure. Make diagnostic code blocks literal even with terminators. Disable Pandoc raw TeX/HTML and shell escape. Detect missing glyphs and surface fallback. Publish/receipt the UTF-8 companion required by builtin PDFs without overwriting unrelated outputs. Tests: benign local markers must not execute/read through links or diagnostic text; ordinary &,%,_,# and URL parameters round-trip; unsafe schemes inert; structural Markdown text remains literal; missing glyphs lead to explicit faithful/fallback output; PDF-only Unicode report delivers its referenced companion and receipt replay restores both.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 2: Decision history, member operations and project clarity

**Files:**
- Modify/create: `review_decisions.py`
- Modify/create: `project.py`
- Modify/create: `report.py`
- Modify/create: `librarian_audit.py`
- Modify/create: `tests/test_project_review_corrections.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** J1, J2, J3, J4, J5, J6, J7, J8, J9, J10, J11, J12, J13, J17, P1, P2, P3, P5, P6, P9, P10, P12, P15, P20, P21, P22, P24, P27.

**Required behavior and acceptance cases:**

Keep existing command return codes: invalid inputs exit2 before mutation. Make supersession durable across duplicate revocation and correct prior links through any confirmed group key. Historical groups that no longer apply require visible re-review. Normalize bare/manual/ID/runs/ID members including restoration, transitive aliases and cycle rejection. Resolve evidence roots through symlinks and identify damaged event IDs. Preserve append-only clarifications, explicit correction inclusion and independent-search counts. Inherit established source/block/date for linked batches. Diagnose sparse correction orphans with a reviewer-confirmed historical correspondence path, not automatic row matching. Show form member drift and included correction pairs; status distinguishes reported/retrieved/retained, partial/retry/search links and incomplete screening progress. Refuse explicit files+inbox ambiguity and normalize DOI operands. Protect typo-created empty read-only projects while retaining real legacy/standalone projects. Do not create a new role/permission model for attribution-only operations. Tests: A include -> duplicate A/B -> exclude -> revoke cannot resurrect include; cross-key correction links correct prior; typo/portable exclusions affect exactly intended archive; cycle and files+inbox fail unchanged; linked metadata inherited; forms remain immutable; orphan decision flagged and explicit correspondence verifiable; legacy records still report.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 3: Reliable query selection, paging and interruption recovery

**Files:**
- Modify/create: `librarian.py`
- Modify/create: `wos_manual.py`
- Modify/create: `tests/test_project_acquisition_corrections.py`
- Modify/create: `tests/test_run_archives.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** C1, C2, C3, C4, C5, C6, C7, C8, C9, C10, C11, M6, P8, P19.

**Required behavior and acceptance cases:**

Match default query lookup to working-directory help while preserving project-local installations. Bundled examples must not silently become an unintended formal search. Validate selected/skip/PDF block names, duplicate args, positive timeout and portable case-folded archive filenames before calls. Render literal reserved operator terms; reject/represent embedded quotes per documented provider grammar before a broader query can run. Advance rank offsets by received rows where supported and flag page-number gaps. Support bounded S2 bulk continuation tokens, repeated-token/page evidence and correct cap metadata. Preserve bounded redacted malformed-response evidence; treat optional null name parts as absent when usable names remain. Distinguish Unpaywall not-found from transport failure and keep unknown OA. Diagnose like-for-like block/query observations and call stages. Catch interruption at acquisition/persistence/finalization boundaries and provide offline evidence-validated finalization when a worker has exited. Tests: local LOCAL block makes only LOCAL calls; 150/200 short page nextoffset150 with cap300 or explicit partial gap; 1100/1000+token fetches remainder; 17 injected interrupt boundaries preserve recoverable evidence; repeated finalize idempotent/noHTTP; null given retains family; 404 OA dated notfound; typo timeout/blocks rejected before archive; examples explicitly classified.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 4: Acquisition scope and PRISMA conservation

**Files:**
- Modify/create: `report.py`
- Modify/create: `render.py`
- Modify/create: `review_decisions.py`
- Modify/create: `report_archive.py`
- Modify/create: `i18n.py`
- Modify/create: `tests/test_project_prisma_corrections.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** R1, R2, R3, R4, R5, R6, R9, R11, R12, R13, R14, R15, R19, R20, P4, P7, P11, P13, P14, P17, P23, P26.

**Required behavior and acceptance cases:**

Implement the spec acquisition/presentation separation, retaining source-selection semantics. stats/prisma fields describe selected acquisition population; add separate display selection/removal fields rather than replacing acquisition counts with filtered rows. Preserve scoped screening evidence and explicitly label population. Add database acquired/coverage gap figures distinct from full-text notretrieved. Separate per-route and cross-route duplicates and database hits vs citation rows in summaries/receipts. Validate conservation bounds and remove studies<=reports. Known zero exclusions render0; unknown studies stayunknown with explanation; other-route title exclusions accounted. ISO dates and ranges validated; unknown metrics and negative top rejected; top0 unlimited. Unify diff first-discovery behavior with preserved pilot history. PRISMA-S distinguishes search filters, manual provenance/query/date and dated query versions, and unknown active other-route totals. Fix scoped suggestions to use --retry-of and obtain approval before scope expansion. Use localized formatting/scaffolding, preserving backend names/flags verbatim. Tests pin each labelled box:1500hits/6acquired/1junk/1duplicate/4unique and1494unacquired; recordfilter leaves1displayed while those figures stay; 1000databasehits+3citationrows never1003databasehits; impossible sequences provisional;2studies/1report accepted; full ledger no exclusions displays0; missing study links unknown; manual dates preserved; malformed date exits2 before receipt.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 5: Workflow finalization, scoped access and bounded transfers

**Files:**
- Modify/create: `pdf_downloads.py`
- Modify/create: `doi_verification.py`
- Modify/create: `screening_assistance.py`
- Modify/create: `librarian.py`
- Modify/create: `project.py`
- Modify/create: `provider_contacts.py`
- Modify/create: `tests/test_project_workflow_corrections.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** W1, W2, W3, W4, W5, W6, W7, W8, W9, W10, W11, W12, W14, S5, S6, S13.

**Required behavior and acceptance cases:**

Fix completion/receipt failure so selected unfinished PDFs cannot report complete/exit0. Preserve interruption recovery/retry semantics, original scope/cap vs retry target and notselected evidence. Validate OA members; separate unknown from closed; isolate damaged manifests visibly without unsafe reuse. Keep strict PDF structure and distinct withdrawal/removal meaning. Validate Crossref date components before conversion and record source/runtime identity on assistance artifacts. Mask URL capabilities without corrupting the bibliographic title display. Document row-cap help. Enforce a whole transfer deadline in addition to read inactivity and recheck redirects/resolved destinations. Default to public HTTP(S) PDF targets with explicit local-network opt-in, preserving institutional use through that option. For configured credentials, permit built-in names only at their registered HTTPS origins by default; introduce repeatable --credential-host ENV=ORIGIN for explicit nondefault environment/origin grants outside provider JSON; untrusted JSON cannot grant itself access. Preserve no-auth custom providers and existing fixed enrichment routes. No arbitrary DOI-encoding or notice reclassification changes. Tests: injected receipt failure produces partial/nonzero/no false success then retry recovers; malformed unrelated manifest remains diagnostic; localhost/metadata validation denied bydefault and ownedloopback works onlyoptin; slowdrip exceeding deadline fails; redirect destination validated; dummykey notsent to ungrantedorigin; explicit exact grant works; no real secrets.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 6: Interoperable bibliography and import validation

**Files:**
- Modify/create: `bibliography.py`
- Modify/create: `project.py`
- Modify/create: `librarian.py`
- Modify/create: `wos_manual.py`
- Modify/create: `tests/test_project_bibliography_corrections.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** M2, M5, M8, M9, M10, M15, M16, M17, M18, P18, S7, J14.

**Required behavior and acceptance cases:**

Preserve raw originals and canonical record identity. Normalize supported provider/RIS publication-type aliases without guessing unfamiliar types; retain known venue data on export. Parse supported year formats unambiguously; malformed/ambiguous dates remain raw evidence with clear diagnostics. Decode common LaTeX bibliography text/accents without executing TeX. Support comments/parenthesized entries and bounded strings/concatenation or reject unsupported values visibly instead of truncating authors. Prefer full journal over abbreviations and nonempty year tags over blanks. Preserve semicolon-delimited organizational names containing and. Parse multiple source-supported ISSNs with explicit ownership constraints; no guessed joins or retroactive dropping on check-digit policy. Add/document compatible CSV abstract/ISSN fidelity and preserve RIS paragraph structure when conveyable. Test DOI/URL output against external bibliography readers; anonymous key remains sensible. Warn on spreadsheet formula-like export cells or add explicit safe mode without changing canonical evidence silently. Empty inputs require an explained outcome; preserve explicit zero-hit evidence and DOI-only records. Tests use literal accented/organizational names, CRLF/CR, malformed syntax, date variants, identifier lists, external DOI/URL roundtrip and exact original hashes.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 7: Resilient journal metrics and guided WoS evidence

**Files:**
- Modify/create: `journals.py`
- Modify/create: `wos_manual.py`
- Modify/create: `project.py`
- Modify/create: `report.py`
- Modify/create: `tests/test_project_enrichment_corrections.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** M1, M3, M4, M5, M7, M11, M12, M13, M14, M19, P16.

**Required behavior and acceptance cases:**

Detect ISSN ownership conflicts before mutation, retain independent fetched results and report partial enrichment. Recognize custom stored metrics and reject typos; validate fourdigit metric years and order them numerically. Expose explicit numeric convention for ambiguous custom imports while retaining documented SCImago decimal commas. Preserve electronic ISSNs when supplied and corroborated; do not infer editions. Keep omitted quartiles on reimport, expose quartile-column selection, retain capitalization and visibly handle bounded unsupported JIF values; do not assign a yearless quartile across years. WoS input reprompts grouped counts/invaliddates without losing work; prep/walk preserve edited checklists and save researcher-selected editions; validate block filenames and unmapped RIS imports; distinguish file presence from ingestion. Surface pending formal counts and reconcile laterRIS bysearchID withoutdouble counting. Tests:24 successful metrics persist despite conflict; custommetric missinglist correct; bogusyear rejected;1,234 convention explicit; pending13hits/0rows visible, then13/1/1 afteringest; pilot/exclusion respected; checklist survives prep.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 8: Offset-aware chronology and efficient immutable audit

**Files:**
- Modify/create: `librarian.py`
- Modify/create: `project.py`
- Modify/create: `report.py`
- Modify/create: `librarian_audit.py`
- Modify/create: `pdf_downloads.py`
- Modify/create: `doi_verification.py`
- Modify/create: `tests/test_project_chronology_audit.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** C12, J16, P25, W13, J17.

**Required behavior and acceptance cases:**

Record known UTC instants/offsets and original local acquisition dates for new observations while preserving legacy IDs/naive values as unknown-zone evidence. Use known instants for chronology with deterministic ties; explain calendar-filter convention and uncertainty rather than asserting legacy naiveUTC. Preserve discovery/retry/screening semantics across dateviews. Reduce retained audit data for progress-only workflow checkpoints to linear per-record observations plus periodic complete checkpoints while preserving immutable response evidence, hash verification, interrupted-state recovery and report receipt replay. Do not add a claimed tamper-proof hash chain. Tests: opposite offsets order byinstant, DSTfallback records remainordered, legacyzoneunknownnotinvented, localdayfilter documented; doublingN synthetic workflow records does not quadruple retained audit payload; crash/failure replay controls remain valid.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 9: Publication safeguards and private local protection

**Files:**
- Modify/create: `.gitignore`
- Modify/create: `.github/workflows/tests.yml`
- Modify/create: `.githooks/pre-push`
- Modify/create: `tools/pre_push_guard.py`
- Modify/create: `tools/install_hooks.py`
- Modify/create: `tests/test_project_push_guard.py`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** S8, S9, S10, T12.

**Required behavior and acceptance cases:**

Ignore standard private config/review/query/export names with explicit shipped-example/test-fixture exceptions. Add an opt-in portable prepush guard that scans incoming reachable commits, not only the final tree. Owner-specific private paths are supplied only in a local denylist, never in published source. Test both fixture-private ancestors and deletion-at-tip scenarios, safepublicupdates, newrefs and localbare remotes; never push realprivatehistory. Installer resolves commonGitdir, preserves existing hooks and supports all linked worktrees. Root will install the verified guard locally using existing private path metadata. Pin official action versions to verified immutable commits, set contents:read and pin compatible pyflakes. Do not mutate hosted branch-protection settings or add unneeded CI versions. Tests use throwaway Git repos and fake fixture paths; no realcredential content in testoutputs.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.

### Task 10: Guides, samples and final integration

**Files:**
- Modify/create: `render.py`
- Modify/create: `tests/test_project_render_safety.py`
- Modify/create: `tests/test_project_report_receipts.py`
- Modify/create: `AGENTS.md`
- Modify/create: `SKILL.md`
- Modify/create: `CHANGELOG.md`
- Modify/create: `README*.md`
- Modify/create: `SECURITY.md`
- Modify/create: `CITATION.cff`
- Modify/create: `docs/USER_MANUAL*`
- Modify/create: `docs/CLI_AND_AGENT_QUICKSTART.md`
- Modify/create: `docs/HTTP_REQUEST_POLICY.md`
- Modify/create: `docs/PDF_DOWNLOADS.md`
- Modify/create: `docs/BIBLIOGRAPHY_METADATA.md`
- Modify/create: `docs/FUTURE_BACKENDS.md`
- Modify/create: `samples/`

**Interfaces:**
- Consumes: existing CLI/module interfaces and the spec contracts; prior tasks retain backwards-compatible archive readers.
- Produces: the corrected behavior below, with public interfaces and any new fields documented in the task report for later consumers.

**Findings:** R8, R16, D1, D2, D3, D4, D5, D6, D7, D8, D9, D10, D11, D12, R21, T1, T2, T3, T4, T5, T6, T7, T8, T9, T10, T11, T13, T14, S11, S12, C13, J15.

**Required behavior and acceptance cases:**

Resolve the carried mixed-quote prose boundary gap so an unsupported outer reference cannot expose its nested HTTP(S) spelling. Preserve complete explicit URL fields and all prior rendering regressions. Document ambiguous free-prose quotation rather than inventing an author intent. Capture expected fallback warnings in tests without suppressing product warnings. These integration follow-ups do not reopen the bounded Task1 review loop.

Document changed contracts and migration in allfive guides and machine instructions, including source scopes, attribution, credential destinations, local PDF optin, receipt/Unicode files, recovery and timing. Preserve dated historical facts; root updates private handoff/currentverification locally and neverpublishesprivatepathnotes. Fix knownanchors and provider credential table; preserve accurate historical CORE/quartile explanations. Regenerate shareable sample reports offline from existing CC0 archives without changing original acquisition evidence or source version. Distinguish current renderer from archived acquisition revision, preserve unknown screening and corrected figures, refresh screenshots and language digests/builds. Add targeted tests for demonstrated gaps, retain real concurrency and childprocess coverage; do not rewrite tests to improve parent-only percentages or hide privatecomparison skips. Verify labelled boxes and output files, full3.9/3.13suite/lint/whitespace, inspect generateddocs/samples, freshwholebranchreview, scanpublictree/newhistoryandvalidateprivate guard. Root integrates locally, commits/publishes authorizedsoftware and verifies6nativeCIjobs. Qualify pendingprovider/live/native-contention evidence explicitly.

- [ ] **Step1:** Convert the named acceptance cases into persistent behavior regressions with literal expected outcomes.
- [ ] **Step2:** Run the focused tests on the pre-fix code; record the expected failing output.
- [ ] **Step3:** Implement the minimal coherent correction in the listed component boundaries, preserving all global constraints.
- [ ] **Step4:** Run focused tests, relevant existing suites and the full configured offline suite once. Record passing commands, Python version and any genuine unresolved limitation; run pyflakes and whitespace checks.
- [ ] **Step5:** Self-review and commit explicit task files, then write the full report. Root performs scoped independent spec/quality review before the next task.
