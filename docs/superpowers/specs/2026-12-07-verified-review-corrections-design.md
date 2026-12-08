# Verified review corrections design

## Intent and authorization

The maintainer approved fixing all necessary corrections after an independent
verification of the December review. The accepted scope is the reproduced
correctness and safety failures, including documentation and privacy safeguards.
The review's unsupported or policy-breaking proposals are not requirements.
The public implementation starts at 539b785. Private reviews, research, credentials
and local historical notes stay outside the public tree and its ancestry.

## Constraints

- Python 3.9+ and standard-library runtime; Linux, macOS and Windows.
- Preserve raw acquisition and import evidence, attributed history, corrections,
  report receipts, explicit database selection, failed calls and unknown counts.
- Independent searches remain independent; only explicit links combine attempts
  or batches. Never infer a duplicate, author order, study count or missing result.
- Keep legacy and standalone archives usable without requiring project.json.
- Record-level report filters are presentation views of the selected acquisition
  population. Provider/block/member/date selection defines that population.
- Data supplied in bibliography, diagnostics or provider files must remain data.
- No live research/provider requests or real study/credential changes to test fixes.
- Existing source files and interfaces stay focused; no unrelated restructuring.
- The maintainer's prior request authorizes local commits and publication of the
  reviewed software to the named upstream, after verification and privacy checks.

## Approach

Apply regression-driven repairs in ten coherent batches on a clean public-base
branch, with a scoped independent review after each batch and a whole-branch
review at completion. Use existing parsers, audit stores and command workflows.
A broad rewrite would discard valuable compatibility/evidence behavior; applying
all review suggestions literally would break independent searches and legacy
projects. The verified correction approach preserves those contracts.

## Behavior contracts

### Literal output and truthful files

Bibliography text cannot become TeX, HTML or Markdown structure. Link targets
permit HTTP/HTTPS and are encoded safely for each output context. Unsupported
schemes remain inert text. Arbitrary diagnostic blocks cannot terminate their
literal representation. Pandoc is invoked with raw TeX/HTML disabled.

PDF success must not silently omit characters. Detect missing-glyph diagnostics
and try a faithful renderer or an explicit builtin fallback. A builtin fallback
that refers to original UTF-8 text must publish and receipt that companion.
Preserve unrelated existing files, and explain any fallback without hiding it
under quiet mode. Keep existing renderer entry points compatible where possible.

### Decisions and project inputs

Superseded events never become authoritative again after identity groups split.
Resolve earlier decisions across confirmed identity groups when correcting them;
record prior values and all applicable correction evidence. Ambiguous or orphaned
historical decisions require visible re-review, not automatic reassignment.

Resolve bare and portable member references against actual archives, including
excluded members when restoring them. Reject nonexistent/ambiguous operands
before mutation. Block aliases resolve transitively and cycles are refused.
Clarifications append unless an actual clarification correction is explicit.
A damaged event remains preserved and is identified in read-only diagnostics.

Preserve explicit original/correction inclusion decisions, legacy projects,
project-wide provenance, independent acquisitions and reviewer-authored reasons.
Explain their scope and any withheld totals. Status shows stage progress without
turning incomplete observations into final screening totals. Unknown studies stay
unknown until supported. One report may describe multiple studies.

### Acquisition and chronology

Default queries resolve from the working research directory before installation
fallbacks. A bundled example fallback is unmistakable and cannot silently become
an unintended formal search. Validate blocks, skip names, PDF blocks, timeouts and
portable archive filenames before reserving a run.

Short offset pages advance by received rows only where the provider contract
supports that. Unrecoverable page-number gaps remain partial. S2 bulk continuation
tokens are followed within received-row caps with repeated-token/page detection.
Optional null name components do not discard usable names. Preserve bounded,
redacted diagnostic response evidence where parsing fails. Interrupts across
persistence and finalization preserve a partial/recoverable archive; an offline
recovery operation validates saved evidence and never resumes provider retrieval.

New acquisition times include an explicit offset/UTC instant and recorded local
calendar date. Ordering uses known instants; calendar filters use the stated
acquisition date convention. Preserve legacy IDs and naive timestamps, explicitly
marking unknown timezone/order rather than retroactively inventing an offset.
Regressions compare like providers, blocks and query definitions.

### Reporting population and conservation

Keep selected acquisition observations separate from presentation filters.
Example: 1500 reported database hits, 6 acquired rows, 1 venue removal and 1
duplicate produce 4 unique acquired database references. The unacquired 1494 are
an acquisition-coverage gap, never invented full-text retrieval failures or
screening exclusions. Record filters leaving one displayed reference retain
those acquisition figures and show three unique references removed from display.

Expose database-route acquired rows separately in two-route projects. Report
within-database, within-other-method and cross-route duplicates distinctly.
Results/receipts distinguish database hits from other-method received records.
A count of 1000 database hits plus 3 citation rows is not 1003 database hits.

Validate all known stage transition/subtraction bounds, retain submitted forms,
and leave contradicted counts unresolved with a diagnostic. A form's changed
member scope is explained, never silently enlarged. An included ledger with no
full-text exclusions has a known zero; absent study links do not imply a study
count. Other-route title exclusions remain visible in their proper stage.
Counts-only acquisition cannot imply zero papers require screening.

PRISMA-S distinguishes published search filters from local venue filtering,
retains manual search dates and platform/query provenance, and lists dated query
versions when they differ. Pending formal WoS searches with observed counts are
visible or explicitly diagnosed before ingestion, and their later exports do not
count that search twice. Validate real ISO dates, date ranges and metric names;
negative top limits are refused and zero remains documented unlimited.

### Workflow finalization and efficient audit

A selected PDF is successful only after a durable recoverable file/receipt exists.
A failed receipt or unfinished preparation makes the invocation partial/nonzero
and retryable. Unknown OA evidence is distinct from closed access. A damaged
unrelated download manifest is diagnosed without destroying or concealing it or
blocking independent evidence unnecessarily. Bound whole transfer time in
addition to socket inactivity, and default untrusted saved links to public HTTP(S)
destinations with an explicit local-network opt-in for legitimate institutional
repositories. Redirect/DNS destination checks enforce that policy.

Provider credentials read through configuration have an explicit destination
scope. Built-in credential variables default to their documented HTTPS origins;
non-default origins or environment names need an explicit invocation grant of
ENV=ORIGIN. A grant is not stored in an untrusted provider JSON file. No existing
legitimate custom-provider ability is silently removed; document the migration.

DOI observations validate optional dates and retain notice meanings. Screening
artifacts record tool/source/runtime identity. Retry summaries preserve original
selection/cap and distinguish retry-target counts. Avoid quadratic retained audit
snapshots for progress-only state while preserving evidence, replay and recovery;
use per-record immutable observations/events and bounded periodic full checkpoints.

### Interchange and enrichment

Repair supported document-type aliases and preserve known venue metadata. Decode
common bibliography text/accents without executing TeX. Support ordinary comments
and parenthesized entries; bounded string/concatenation support or clear rejection
prevents silently dropped authors. Parse unambiguous supported date years and
preserve raw ambiguous evidence. Preserve full/structured names and conjunctions.

Parse multiple ISSNs before normalizing individuals; retain source-supported
print/electronic relationships and detect conflicting ownership before merging.
Do not guess journal equivalence or silently rewrite/drop legacy identifiers on
check-digit grounds. Isolate journal lookup failures and persist independent
successes. Validate metric years and custom metrics, require explicit numeric
convention for ambiguous custom imports, retain omitted quartiles and disclose
unsupported metric bounds. Preserve supplied name capitalization and field order
priorities. Test DOI/URL interoperability with external consumers when available.

CSV formula-like data stays exact in canonical records. Provide a clear warning
or explicit safe export that does not silently change identity on re-import.
WoS guided input reprompts invalid counts/dates, preserves prior work and edited
checklists, records selected editions and refuses unsafe/unmapped block filenames.

### Documentation and publication

Update all five human guides and machine instructions for changed contracts and
migration, without broad speculative translation rewrites. Fix emitted scaffolding
and clarify duplicate scopes. Preserve historical observations as dated records;
refresh current handoff/verification separately. Regenerate redistributable sample
reports offline from archived CC0 evidence, keeping acquisition version distinct
from current renderer version and unknown screening stages visible.

Ignore standard private config/review/export names with explicit public-example
exceptions. Add a portable optional pre-push guard that examines new reachable
history, using a private local denylist for owner-specific paths. Never publish
that denylist or private fixture names. Install the local guard only after testing
it, preserving any existing hooks. Use minimal CI permissions and immutable
known action/tool versions; do not change hosted branch-protection policy here.

## Verification and closure

Convert the verified probes into behavior-based regression tests before fixes.
Each batch records observed RED/GREEN commands and gets a scoped spec/quality
review. The final gate includes the full offline suite on Python 3.9 and 3.13,
pyflakes, whitespace checks, representative full output inspection, a fresh
whole-branch review, public-tree/history credential/privacy scanning and six-job
native CI. Long native contention and provider-specific live behavior stay
explicitly qualified unless tested; existing pending provider support is separate.
