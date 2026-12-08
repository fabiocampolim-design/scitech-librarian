# Citation searching

Follow references backward or find citing papers forward from agreed seed DOIs:

```sh
python project.py snowball --outdir study/lit \
  --seeds 10.5555/seed-one 10.5555/seed-two \
  --backends openalex semanticscholar --direction both --limit 300 \
  --who Reviewer --reason "Follow seeds selected in the protocol"
python report.py --project --outdir study/lit --level full --format md html
```

Replace the example DOIs with the researcher's seeds. Select `backward`, `forward`
or `both`, and explicitly name the providers. The limit applies to received rows
for each seed/provider/direction, including unusable rows. The command follows
one generation; returned papers do not become seeds automatically. Use
`--exploratory` to keep a pilot outside formal report totals.

The existing environment or private `.env` supplies `OPENALEX_API_KEY` and
`S2_API_KEY`. OpenAlex allows its first cursor page without a key; following
pages require a key. Semantic Scholar accepts optional authentication, subject
to provider rate limits and entitlement. Requests use the existing HTTP retry
handling and wait between calls. No provider fallback expands the agreed scope.

An acquisition saves settings and each seed lookup or result page beneath
`citation_searches/citation-.../`. It then publishes one permanent manual import
with `method=citation`. Its checksum-protected original JSON contains the response
evidence, normalized records and acquisition summary. Copying the project folder
preserves these inputs and its report receipts. The seed lookup itself is not a
retrieved reference. Merged records retain every `citation_links` observation.

Read the report's citation table separately from database-hit totals. Reported
hits describe provider observations, received rows include malformed and repeated
responses, and retrieved records retain repeat finds across calls. Project
deduplication determines unique references. Unknown reported totals appear as
`--`; failures remain in Diagnostics. Retaining a paper does not mark it screened.
The citation table describes the complete acquisition, including when record
filters narrow the rest of a report.

A partial acquisition returns status 1 and preserves usable records. Malformed
rows, negative citation counts, contradictory totals, repeated pages and failed
requests remain visible. After interruption, `project.py status` lists unpublished
acquisitions. Once the worker has exited, publish the saved pages offline:

```sh
python project.py snowball --outdir study/lit --publish CITATION_SEARCH_ID
```

Publication never contacts a provider or resumes retrieval. It marks unfinished
calls partial and can be repeated safely, including after interruption just after
an import was published. A fresh acquisition requires a new explicit search
command and remains a separate search.

OpenAlex uses DOI lookup and its `cited_by` filter for backward links and
`referenced_works` for forward links, with 100-row cursor pages. These are indexed
links and can omit references printed in a paper. Semantic Scholar uses DOI lookup
and its paged `references`/`citations` endpoints. Its reported per-seed counts,
when supplied, remain distinct from the records actually retrieved. Provider
coverage and updates can explain differences between the sources.

API contracts were checked against [OpenAlex filtering](https://help.openalex.org/api/filtering/),
[paging](https://help.openalex.org/api/paging/) and
[citation coverage](https://help.openalex.org/data/works/citations/), and the
[Semantic Scholar Graph API](https://api.semanticscholar.org/api-docs/graph).
The regression suite uses synthetic responses without external database calls.
It exercises paging, caps, both sources and directions, raw evidence, redaction,
malformed responses, duplicate links, interruptions, concurrent publication,
copied projects, import integrity, report replay and PRISMA route accounting.
Live provider access is not verified by those tests.
