# Candidate databases and features

The engine is declarative (see the `DEFAULT_BACKENDS` section of `librarian.py`
and `--init-backends`): most databases below can be added as a `backends.json`
entry, no code. **API details re-verified 2026-09-04 against live endpoints —
re-check again before wiring.** The August 2026 edition of this list had four
entries that had gone wrong; see "Corrections" at the end.

The measurements below describe September 2026. Offline 3.7.0 regressions exercise saved formats, paging and partial responses. They do not remeasure these services, establish current access for an individual key, or validate future provider behavior.

## The test a candidate must pass

This tool is a counting instrument, so the question is never "does the API
answer" but "does it answer the query I sent". A backend that turns `A AND B`
into a relevance search returns a number that looks like evidence and is not —
which is why `crossref` ships as `default_exclude`. Every candidate below was
sent the same four queries and passes only if the conjunction falls **below**
both singletons and the disjunction rises **above** both.

| Probe (2026-09-04) | graphene | photosynthesis | A AND B | A OR B | Verdict |
|---|---:|---:|---:|---:|---|
| Europe PMC | 172,093 | 174,455 | 2,730 | 343,818 | boolean |
| PubMed | 103,820 | 70,965 | 193 | 174,592 | boolean |
| CORE | 227,999 | 105,584 | 241 | 333,342 | boolean |
| OpenAIRE | 349,531 | 148,154 | 344 | 497,341 | boolean |
| DOAJ | 28,469 | 20,306 | 38 | 48,737 | boolean |
| Zenodo | 5,006 | 3,335 | 18 | 8,323 | boolean |
| EconBiz | 406 | 233 | 1 | 638 | boolean |
| ERIC | 23 | 476 | 0 | 499 | boolean |
| ClinicalTrials.gov | 16 | 8 | 0 | 24 | boolean |
| GBIF literature | 2 | 249 | 0 | 0 | **phrase only** |
| NASA NTRS | 216 | 663 | 0 | 0 | **phrase only** |
| USGS Publications | 0 | 265 | 0 | 0 | **phrase only** |
| OSF preprints | 73 | 12 | 0 | 0 | **field filter only** |

Run this test on any new candidate before adding it. Counts are that day's
index state and will drift; the *shape* of the four numbers is what matters.

## Databases ready to configure — no key, boolean honoured

| Backend | Endpoint | Notes |
|---|---|---|
| **Europe PMC** | `https://www.ebi.ac.uk/europepmc/webservices/rest/search` | 33 M records: MEDLINE/PubMed, Agricola, preprints (`SRC:"PPR"`), EPO patent abstracts, NICE guidelines. Field tags (`TITLE:`, `ABSTRACT:`, `PUB_YEAR:`), `NOT`, cursor paging on `cursorMark`/`nextCursorMark` starting `*`. Total `hitCount`, items `resultList.result`. **The single biggest coverage gain available.** Full entry below. |
| **OpenAIRE** | `https://api.openaire.eu/graph/v1/researchProducts` | Graph API v1: clean JSON, `search` param, total `header.numFound`, items `results[]` with `mainTitle`, `publicationDate`, `authors`. The European repository layer — EGU, Copernicus, national institutes. |
| **DOAJ** | `https://doaj.org/api/search/articles/{query}` | Query goes in the URL **path**, not a parameter — needs param-in-path support or a two-line driver. Elasticsearch grammar with `bibjson.title:`-style scoping and `.exact`; wildcards, regex, fuzzy and proximity are disabled. Total `total`, items `results[].bibjson.*`. Rate limit 2 req/s. |
| **ERIC** | `https://api.ies.ed.gov/eric/` | Education, ~1.5 M records. Solr grammar with real field scoping (`title:`, `subject:`, `author:`). `format=json`, `rows`; total `response.numFound`, items `response.docs`. |
| **EconBiz** | `https://api.econbiz.de/v1/search` | Economics and business (ZBW): working papers and EconStor grey literature Scopus never sees. Total `hits.total`, items `hits.hits`. |
| **Zenodo** | `https://zenodo.org/api/records` | Deposited datasets, software and preprints with DOIs. Total `hits.total`, items `hits.hits[].metadata`. |
| **ClinicalTrials.gov** | `https://clinicaltrials.gov/api/v2/studies` | Not literature: registered trials. Answers "has anyone tried this in humans", which no bibliographic count can. `countTotal=true` → `totalCount`; items `studies[].protocolSection`. |

### Europe PMC, written out

Save this example as `europepmc.json`. Run
`python librarian.py --backends-file europepmc.json --list` to check that the
source loads. Use the four probes above to check live search behaviour.

```json
{
  "europepmc": {
    "syntax": {"term": "always", "term_join": " OR ", "group_join": " AND "},
    "request": {
      "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
      "params": {"query": "{q}", "format": "json", "pageSize": "{n}",
                 "cursorMark": "{cursor}", "resultType": "core"},
      "paging": {"style": "cursor", "next": "nextCursorMark",
                 "start": "*", "size": 100, "sleep": 0.2}
    },
    "parse": {
      "total": "hitCount",
      "items": "resultList.result",
      "fields": {
        "title":    "title",
        "year":     "pubYear",
        "doi":      "doi",
        "journal":  "journalInfo.journal.title",
        "issn":     "journalInfo.journal.issn",
        "authors":  {"path": "authorString", "aslist": true},
        "url":      {"template": "https://europepmc.org/article/{src}/{id}",
                     "vars": {"src": "source", "id": "id"}},
        "abstract": "abstractText",
        "cited":    "citedByCount"
      }
    }
  }
}
```

Note `journalInfo.journal.title` — there is **no** `journalTitle` key in a
`resultType=core` record, whatever an older version of this file said.

## IEEE Xplore (built-in)

IEEE Xplore now ships as `ieee`. Set `IEEE_API_KEY` in the environment or a private `.env` beside the scripts, then select it explicitly:

```sh
python librarian.py --selftest --backends ieee
python librarian.py --queries study/lit/queries.json --outdir study/lit --backends ieee --limit 201
```

The [metadata API](https://developer.ieee.org/docs/read/Searching_the_IEEE_Xplore_Metadata_API) requires a key on every request. [Apply through the developer portal](https://developer.ieee.org/getting_started); account approval, permitted use and quotas depend on IEEE's licence and your account. HTTP 403 may indicate an inactive key or missing approval. This integration has been verified with offline fixtures; the recovered prototype's saved access attempts ended with “Developer Inactive,” so live access remains unverified.

The backend sends the full Boolean query in `querytext`, requests JSON, and sorts by article number. IEEE documents [AND/OR/NOT](https://developer.ieee.org/docs/read/metadata_api_details/Leveraging_Boolean_Logic), [pages of up to 200 records beginning at record 1](https://developer.ieee.org/docs/read/metadata_api_details/Sorting_and_Paging_Parameters), and the [returned bibliographic fields](https://developer.ieee.org/docs/read/Metadata_API_responses). The shared engine's `paging.offset_base: 1` translates its internal zero-based offset without changing retrieval limits. Counts-only requests ask for one record and add no retrievals. Archives retain the provider's reported total separately from retrieved and unique records, preserve article numbers and full returned author lists, and flag failures or repeated pages. Missing citation counts stay unknown.

Adding this backend does not change a study's approved databases. Agree on IEEE coverage with the researcher before selecting it for a search. Saved results remain subject to the [IEEE API terms](https://developer.ieee.org/API_Terms_of_Use2); do not put them in public samples.

## Ready to configure — other keyed providers

*CORE v3 left this table in 3.5.0: it ships as the `core` backend, key optional.*

| Backend | Key | Endpoint | Notes |
|---|---|---|---|
| **Springer Nature Meta** | free non-commercial key | `https://api.springernature.com/meta/v2/json` | Real boolean grammar, but largely redundant against OpenAlex and Crossref. Low marginal value — add last, if at all. Returned 401 without a key, as expected. |

## Config-only, but `"default_exclude": true`

These answer well and are worth having for a targeted record pull with
`--backends`, but they simplify or ignore Boolean operators. With an explicitly selected
source such as `crossref`, Librarian reports the hits for the query actually sent.
Inspect that archived query before including the source in a review. Its hit
count cannot establish coverage of the full Boolean strategy or support a novelty claim.

| Backend | Endpoint | Why excluded |
|---|---|---|
| **GBIF literature** | `https://api.gbif.org/v1/literature/search` | Papers citing GBIF-mediated occurrence data, with the datasets they used — a genuinely different axis. `q` is a phrase match: two terms return zero. |
| **NASA NTRS** | `https://ntrs.nasa.gov/api/citations/search` | NASA technical reports back to NACA. Phrase-only `q`. Total `stats.total`. |
| **USGS Publications** | `https://pubs.usgs.gov/pubs-services/publication/` | USGS series reports — earth-science grey literature no journal index holds. Phrase-only `q`. Total `recordCount`. |
| **OSF preprints** | `https://api.osf.io/v2/preprints/` | The one door to PsyArXiv (63,498), SocArXiv (24,755), EarthArXiv (1,649), engrXiv (2,033) via `filter[provider]`. But `filter[title]` is a substring filter, not a query language. |
| **DBLP** | `https://dblp.org/search/publ/api` | Computer science, exhaustive and impeccably clean. Implicit AND of prefix tokens, no `OR`, no `NOT`, and it reset the connection under four rapid queries. A records source, not a counts one. |

## Need a small engine change first

| Backend | What is missing | Sketch |
|---|---|---|
| **OSTI** (US DOE) | The total exists **only** in the `X-Total-Count` response header; the body is a bare list. National-laboratory reports, theses and accepted manuscripts with contract numbers. | A `"total": {"header": "X-Total-Count"}` form in the parse spec. Probably lands other backends too. |
| **PubMed E-utilities** | Two-step: `esearch.fcgi` returns ids, `esummary.fcgi` returns records. Worth it for MeSH explosion and the echoed `querytranslation`, not for coverage — Europe PMC already carries MEDLINE. | One reusable id-then-fetch driver, in the shape of the existing arXiv driver. Optional key raises 3 → 10 req/s. |
| **SciELO** | Latin American and Iberian scholarship, heavily social-science, largely invisible to Scopus. The search endpoint refuses programmatic clients (403); ArticleMeta answers but returns identifiers. | The same id-then-fetch driver as PubMed. |
| **J-STAGE** | Japanese society journals, much of it not in Scopus. Returns Atom/PRISM **XML**. | A driver in the shape of the arXiv XML one. |

## Patents

A separate world, and the one place where a missed hit is not an embarrassment
but prior art. None is keyless; all three answered with an auth challenge
rather than a refusal, which is the good outcome.

| Source | Auth | Notes |
|---|---|---|
| **EPO OPS 3.2** | OAuth2 client credentials, free "non-paying" tier | Espacenet's engine: ~130 M documents, worldwide. CQL with real field operators (`ti=`, `ab=`, `pa=`, `ic=`, `pd>=`) and boolean. **The one to build if only one gets built.** Needs a token-refresh step the current auth block cannot express, plus a CQL generator beside the existing per-backend syntax rules. Register at `developers.epo.org`. |
| **USPTO Open Data Portal** | free ODP key | US grants and applications, rich JSON query language. PatentsView's legacy `api.patentsview.org` is **gone** (it serves the ODP's HTML now) and the original endpoints migrated to `data.uspto.gov` in March 2026. |
| **Lens.org** | token on application | Patents *and* scholarly works in one index with the citations between them — the only source here that answers "who patented the thing this paper describes". Free for non-commercial research on application; not self-service. |

Europe PMC already indexes EPO patent **abstracts**, so the keyless backend
above touches patent text before any of this is built.

## Assessed and rejected

| Source | Reason |
|---|---|
| BASE | API requires IP whitelisting per organisation; refused an anonymous call outright. |
| GeoRef | The earth sciences' real abstracting service, licensed by AGI through ProQuest and EBSCO only. |
| Embase, CINAHL, PsycINFO | Licensed per seat by Elsevier and EBSCO; no API a laptop can reach. |
| JSTOR, ProQuest, Sociological Abstracts | No public API at any price an individual can pay. |
| Dimensions | Token-gated; DSL endpoint 404s without one. Commercial. |
| bioRxiv / medRxiv | Their own API answers by DOI and date interval only — no term search. Europe PMC indexes both already. |
| ChemRxiv, PhilPapers | Returned 403 to a plain documented client. |
| PubChem, NASA CMR, PANGAEA | Answer well, but index compounds, satellite collections and datasets — objects, not publications. A `project.py ingest` path at most. |
| Wikidata SPARQL | Works, and holds scholarly-article items, but it is a graph query surface, not a search backend. |
| Google Patents, WIPO PATENTSCOPE | BigQuery-only and no public API respectively. Scraping either breaches the terms this tool's own rules forbid crossing. |
| Google Scholar | No API; scraping breaches ToS — against this tool's stance. |

## Before adding a source

Record the provider's search syntax, key requirements and redistribution terms.
Add an offline response fixture that checks counts, record fields and pagination.

## Corrections to the August 2026 edition of this list

Recorded so the same mistakes are not re-derived:

- **DBLP was listed as ready to configure.** It honours no boolean operators;
  it belongs in the `default_exclude` set, not the default run.
- **Europe PMC's journal was mapped to `journalTitle`.** That key does not
  exist in the response; it is `journalInfo.journal.title`. Wiring it as
  written yields an empty journal on every record.
- **OpenAIRE pointed at the old `search/publications` endpoint** described as
  "XML-ish JSON, may need a driver". The Graph v1 API returns clean JSON and
  needs no driver.
- **Lens was rejected as commercial.** It is free for non-commercial research
  on application.

## Features assessed as feasible (roadmap candidates)

- **Zotero Web API push** (a run straight into a collection) -- still open.
  What 3.2.1 shipped instead: `project.py oa` (post-hoc Unpaywall pass),
  BibTeX / CSL-JSON output, and `block:<name>` keywords so imports arrive
  pre-tagged.
- **Post-hoc de-duplication rule for repeated searches** — collapse runs with
  identical query strings in PRISMA "identified" instead of summing them
  (pilots can already be marked with `--exploratory`; an older pilot can be
  omitted with `project.py exclude ID`).

- **OA PDF downloading is implemented locally** — `project.py download-pdfs`
  follows saved positive OA PDF links and preserves validated files, attributed
  outcomes and retry history. It does not guess links or bypass access controls.
  [Usage and validation scope](PDF_DOWNLOADS.md)
- **Snowballing is implemented locally** — `project.py snowball` follows one
  generation from explicit seed DOIs using OpenAlex or Semantic Scholar. It
  preserves citation provenance, per-page evidence and partial coverage. Recursive
  expansion remains outside this implementation. [Usage and verification](CITATION_SEARCH.md)
- **Citation graphs** — with snowball data in hand, emit edges among the
  result set as DOT/GraphML from the same run directory.

[Release history](../CHANGELOG.md)
