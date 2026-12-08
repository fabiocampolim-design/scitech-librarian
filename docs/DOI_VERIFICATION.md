# DOI metadata and publication-status observations

Record dated metadata and update observations from explicitly selected providers:

```sh
python project.py verify-dois --outdir study/lit --backends crossref openalex \
  --limit 25 --who Reviewer --reason "Check saved DOI metadata and updates"
```

The command reads included formal archives. Select a narrower population with
`--members ID ...` (also accepts `runs/ID` and `manual/ID`) or `--keys KEY ...`
using portable keys from `project.py records`. The default cap is 25 unique
records. Saved metadata, exclusions, screening decisions and PRISMA totals stay
unchanged. Damaged source evidence is rejected before verification.

Crossref supplies exact DOI metadata and a separate paged lookup for notices
updating that DOI. OpenAlex supplies exact DOI metadata and its reported
`is_retracted` flag. Saved artifacts retain the provider, date, exact request,
response, bibliographic discrepancies, notice links and unknown or failed calls.
Set `--notice-limit N` to bound incoming notices per DOI (default 100) and
`--timeout SECONDS` for network calls (default 45). Caps, inconsistent totals,
malformed rows, repeated pages and interrupted retrieval remain visible.

Missing DOIs are not searched by default. To request candidate metadata from
Crossref, explicitly select that provider and add `--find-candidates`. The
`--candidate-limit N` defaults to three and is limited to twenty per record.
Title similarity is a review aid; even an exact match remains a candidate. The
command never assigns a DOI or replaces the saved bibliographic fields. A
reviewer can use the existing corrective-import workflow after checking evidence.

Each invocation saves `verification/verify-.../artifact.json`, checkpointed
responses under `pages/`, a readable `report.md`, and versioned audit evidence.
An interruption leaves the running artifact and completed observations available.
A later invocation gets a new ID and preserves the earlier one. The command
returns a nonzero status for unresolved or incomplete verification.

Publication-status values describe observations:

- `retraction_reported`: a selected provider reported a retraction flag or linked notice.
- `status_updates_reported`: linked corrections or other update types were observed.
- `no_notice_observed`: the Crossref metadata and notices lookups completed without a returned notice.
- `not_marked_retracted_by_openalex`: an OpenAlex-only lookup returned its flag as false.
- `unknown`: the requested evidence does not support one of those observations.

These are not universal assurances about a paper. A false flag or an empty
notice result does not prove that no correction, retraction or other issue exists.
Conflicting provider observations remain separate. If a requested provider's
check fails, the combined absence-of-notice status remains unknown while any
positive notices and completed per-provider observations stay available. Author
comparisons recognize alternate renderings supported by explicit source name
components and still flag changes in contributor order. A record can itself be a
notice; its outgoing `update-to` links are preserved separately from notices
updating its own DOI. Reviewer decisions remain separate from these checks.

The API contracts were checked against the
[Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/),
[update filters](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/),
[update metadata schema](https://github.com/CrossRef/rest-api-doc/blob/master/api_format.md),
and [OpenAlex work attributes](https://help.openalex.org/data/works/attributes/).
Tests use synthetic responses without live research requests.
