# Remaining recovery items

Fabio approved all remaining items (5–10) on 2026-12-05, retaining the earlier requirement for proper testing. This supersedes the earlier requirement to ask separately about these items. Existing maintenance changes remain local and uncommitted.

5. Add an explicit-provider `project.py verify-dois` command. Save dated raw responses and per-record observations, metadata discrepancies, candidate DOI matches and correction/retraction notices. Crossref metadata and updating notices and OpenAlex DOI metadata are separate observations; unavailable/failed/unqueried status remains unknown. Title-search matches are suggestions and never assign a DOI or change records. Keep historical attempts, provenance, missing totals and pagination failures. Use synthetic tests and documented APIs, without live research queries.

6. Add optional rule-based screening suggestions and deterministic false-negative review samples. Rules belong to the researcher's workspace, record their exact content/hash, identify matching evidence and missing abstracts, and never become final screening decisions. Samples use reviewer exclusions or explicit unmatched candidates and retain population, size, seed and selected keys. Use project identity rules; history and PRISMA totals are unchanged by suggestions.

7. Preserve source-supported bibliography types and metadata through normalization, imports, merges and exports. Include books, chapters, proceedings, reports and theses with appropriate BibTeX/CSL types and volume/issue/pages/publisher/ISBN/editor/container fields. Do not guess author order, thesis degree or unsupported publication status. Existing minimal records and identity rules retain their behavior.

8. Separate optional contact information by provider. Keep CONTACT_EMAIL as a documented backward-compatible fallback; allow a provider-specific override or explicitly blank setting to suppress optional disclosure. Unpaywall identification is independently configurable and required by that service. Saved credentials/contact values stay masked; ordinary PDF hosts receive no provider credentials. Test environment precedence, URL parameters, shared HTTP headers and redaction.

9. Recover the old Example project privately into the local default research workspace, preserving originals, exclusions and legacy unknowns without overwriting any current archives. Correct the handoff's mistaken description. Verify every copied file by SHA-256. Do not publish licensed/raw records.

10. Recover inventoried research archives and Git-only deleted study archives into private folders associated with the owning studies. Keep each original source/archive root separate. Use existing owner folders when unambiguous and private owner-named salvage folders otherwise. Never merge independent review totals or overwrite existing research data. Preserve files, failures and missing attribution; create source/destination/hash manifests. Do not change the read-only NTFS source or run recovered scripts.

Implementation uses Python 3.9+ and the standard library. Independent implementation/recovery tasks may run in parallel with explicit file ownership; root owns shared CLI integration. Full offline verification, compatibility checks, recovery hashes and a scoped fresh review gate completion. The durable checklist records remaining work and verification limits.
