# Screening assistance

Screening assistance saves optional rule suggestions and reproducible review
samples in the researcher's project directory. The researcher supplies the
rules. Librarian ships no scientific inclusion criteria or automatic exclusion
rules. A label, a rule match, or an unmatched record never becomes a screening
decision.

Use the ordinary `project.py screen` command to record a reviewed decision,
following the project's reviewer and agent authorization rules. Suggestions and
samples do not change archived records, the project decision ledger,
`screening.json`, study assignments, database-hit totals, retrieval totals,
unique-record totals, or PRISMA figures. Their attributed operation receipts
appear in `project.py history`.

## Rule suggestions

Save a UTF-8 JSON file in the researcher's workspace. Version 1 accepts exactly
`version` and `rules` at the top level. Each rule has a distinct nonempty `label`
and at least one criterion in `all`, `any`, or both:

```json
{
  "version": 1,
  "rules": [
    {
      "label": "Read topic and method together",
      "all": [
        {"field": "title", "regex": "topic"},
        {"field": "abstract", "regex": "method|measurement"}
      ],
      "any": [
        {"field": "title", "regex": "comparison"},
        {"field": "abstract", "regex": "validation"}
      ]
    }
  ]
}
```

This is a schema example; substitute the researcher's agreed terms. A rule
matches only when every `all` criterion and at least one supplied `any`
criterion match. Either list can be omitted or empty, provided the other has
criteria. Each criterion accepts exactly `field` (`title` or `abstract`) and a
nonempty Python regular expression in `regex`. Matching uses Unicode and
case-insensitive regular expressions. Invalid JSON, repeated JSON fields,
unsupported fields, duplicate labels, empty rule sets and invalid expressions
are rejected before creating assistance artifacts. Regular expressions run
locally using Python's standard library and have no execution timeout.

```sh
python project.py suggest-screening --outdir study/lit \
  --rules study/lit/review-rules.json \
  --who Reviewer --reason "Apply the protocol's candidate-reading rules"
```

The artifact includes every selected unique reference, all matched labels, and
the outcome of every criterion. Match evidence includes the field, expression,
first matched text and its zero-based `[start, end]` character span in the saved
field. Blank fields have `status: "missing"`; a missing abstract is also flagged
on the record and counted in the summary. Missing text cannot satisfy a
criterion. An unmatched record may reflect missing text or an incomplete rule
set and carries no exclusion decision.

The exact input rules bytes are retained as `rules.json` with their SHA-256,
alongside the parsed rules, timestamp, actor, rationale, member scope and
bibliographic input fingerprint. The source file can subsequently change
without changing the archived rules.

## Samples for reviewing potential misses

Sample current title exclusions to check earlier screening:

```sh
python project.py sample-screening --outdir study/lit \
  --population excluded --size 25 --seed protocol-2026 \
  --who Reviewer --reason "Review a reproducible sample of title exclusions"
```

The `excluded` population contains only unique references whose current,
consolidated title-screening decision is `exclude`. It does not use aggregate
exclusion counts or infer individual decisions from a screening form. Unknown,
unreviewed and conflicting decisions remain unknown and are counted separately.
The selected records retain the supporting decision event IDs, dates, actors,
reasons and outcomes, including decisions made by an authorized agent.

Alternatively, explicitly sample records that matched no rule in a saved
suggestions artifact:

```sh
python project.py sample-screening --outdir study/lit \
  --population unmatched --suggestions-id screen-suggest-EXAMPLE \
  --size 25 --seed protocol-2026 \
  --who Reviewer --reason "Check unmatched candidates against the review protocol"
```

Replace the example ID with the ID printed by `suggest-screening`. `unmatched`
requires a suggestions artifact and includes unmatched candidates with missing
abstracts. By default it inherits that artifact's member scope. A supplied scope
must be identical. Changed titles, abstracts, portable record identities,
confirmed duplicate aliases or member scope require new suggestions. New
screening decisions do not themselves invalidate the rule evidence.

Samples retain the full eligible population and its keys and checksum, requested
size, actual size, seed, algorithm and selected keys. The size must be a positive
integer. A request larger than the population selects all eligible references;
an empty population produces an explicit zero-size result. Selection sorts
unique portable keys by the SHA-256 of compact UTF-8 JSON `[seed, key]`, breaking
ties by key (`sha256-json-seed-key-v1`). Repeating the same seed and population
reproduces the same selection independently of file enumeration or Python's
random-number implementation. The Python API accepts integer or nonempty string
seeds; those types are distinct. CLI seeds are strings.

These samples are review tasks. Until a reviewer assesses their relevance,
false-negative outcomes and recall remain unknown. Artifacts set
`recall_estimate` to `null` and do not turn an unlabeled sample into a recall
estimate. Record any adjudicated screening corrections through the normal
review commands, with their actual rationale.

## Scope, evidence and portability

Both operations default to included formal archives. `--members` optionally
selects a narrower set, accepting bare member IDs or portable `runs/ID` and
`manual/ID` references. Excluded archives, exploratory archives, unknown IDs,
ambiguous bare IDs and repeated IDs are rejected. Query-block aliases and
confirmed duplicate groups use the same project identity rules as reports.
Sparse references retain their distinct portable occurrence keys. Assistance
does not merge records by a shortened title.

Artifacts live under
`screening_assistance/<assistance-id>/artifact.json`; each invocation gets a new
ID. Rules and artifacts also have content-addressed copies in `audit/blobs/`.
Operation receipts use actions `screening_suggestions` and `screening_sample`.
The input fingerprint covers sorted selected members and each unique record's
key, aliases, source members, title and abstract. Sample population evidence
additionally retains the current individual decisions.

Reusing suggestions verifies the artifact bytes against their operation receipt
and audit blob and verifies the exact rules checksum and blob. Missing or
modified evidence is refused. Project-relative paths and portable keys survive
moving the whole project directory. Archive symlinks are refused. Damaged
selected record archives are rejected instead of silently narrowing the
population. Legacy imports whose original evidence is unavailable and partial
acquisition calls remain visible in artifact notes; assistance cannot recover
records that were never retrieved.

Supply `--who` and `--reason`, or use `LIBRARIAN_ACTOR` and
`LIBRARIAN_REASON`. Assistance creates no new authority to screen.

The standard-library Python API is:

```python
import screening_assistance

suggestions = screening_assistance.suggest(
    outdir, rules_file, member_ids=None, who=None, reason=None)
sample = screening_assistance.sample(
    outdir, size=25, seed="protocol-2026", population="excluded",
    suggestions_id=None, member_ids=None, who=None, reason=None)
verified = screening_assistance.load_artifact(outdir, suggestions["id"])
```

The functions return portable dictionaries. They perform no live requests and
require Python 3.9 or newer.
