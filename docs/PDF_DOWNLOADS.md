# Download saved open-access PDFs

After a search or `project.py oa` has saved direct OA PDF links, request local
copies with a bounded project command:

```sh
python project.py download-pdfs --outdir study/lit --limit 25 \
  --who Reviewer --reason "Read the saved open-access papers"
```

By default, the command uses included formal members. `--members ID ...` restricts
the sources and can explicitly select an included pilot. `--keys KEY ...` selects
portable keys printed by `project.py records`. Unknown or excluded members and
unknown record keys are rejected before contact. Eligible records are ordered by
stable key; the default cap is 25, with the number beyond the cap recorded.

The command follows saved direct `oa_pdf` links with positive OA evidence. It
deduplicates occurrences using the existing bibliographic rules and can try other
saved positive PDF links for that record after a failure. Missing links, closed
access and conflicting OA observations are listed as skipped. Landing pages do
not become PDF URLs, and title searches or access-control workarounds are not
part of this command.

Public HTTP(S) addresses are the default. For a researcher-approved repository on a private network, add `--allow-local-network` to the initial command. This opt-in applies to the selected invocation, including resolved addresses and redirect hops. A retry inherits it and the original member scope and limits. The downloader connects directly, bypassing environment proxy settings. The timeout spans DNS, connection, TLS, headers, redirects and body transfer.

The default network timeout is 45 seconds and the per-transfer byte ceiling is
100 MiB. Set `--timeout SECONDS` or `--max-bytes N` for other limits. Streaming
bounds memory use; a missing size header does not disable the byte ceiling.
HTTP(S) redirects are recorded and limited to ten hops. Redirect bodies are
closed without buffering, and each hop starts with only the downloader's headers.
Embedded URL credentials and masked links are rejected, and provider API keys are
not sent to PDF hosts. URL queries and fragments are masked or removed in download
manifests, audit checkpoints and console output. The download command applies the same masking
to actor and reason text in its invocation log, transfer events and completion event. Staged files are created with
owner-only permissions on platforms that enforce POSIX file modes.

The download check requires a PDF header, final `startxref` and `%%EOF`, a plausible
cross-reference table or stream at the indicated offset, and agreement with the
HTTP content length when supplied. Partial responses and ambiguous framing are
rejected. It supports classic tables, cross-reference
streams and incremental updates. MIME alone cannot establish a PDF. These are
structural transfer checks, not full PDF conformance validation or a review of
the paper's contents. The file-structure rules are described in
[PDF 32000-1:2008, sections 7.5.5 and 7.5.8](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf#page=50).

Each invocation has an ID under `pdfs/downloads/`. Its `state.json` records actor,
reason, selected members, record keys, saved-link identities, limits, attempts,
HTTP observations, failures and checksums. Versioned audit checkpoints preserve
earlier states. Some data-rich record keys in PDF evidence appear as `pdf-record:` followed by a SHA-256 digest. Scoped commands accept that reference or the original canonical key when unambiguous. The source record keeps its original identity. A completed invocation adds a `pdf_download` event to project
history. `project.py status` lists download IDs and outcome counts.

Verified files live in `pdfs/files/`, named with the SHA-256 of their portable
record key and PDF bytes. Titles cannot collide, and different content versions
coexist. A cached file is reused only when record/link identity, size, checksum
and structure verify again. Damaged cache files are preserved under
`pdfs/corrupt/` when their generated destination is repaired. Existing verified
files can be reused without another transfer, including with a lower transfer
ceiling on a later invocation.

After a failure or interruption, retry the printed ID:

```sh
python project.py download-pdfs --outdir study/lit --retry PDF_DOWNLOAD_ID \
  --who Reviewer --reason "Retry the unfinished downloads"
```

A retry is a new invocation linked to the old one. It uses the original member
scope, re-resolves saved OA links for the failed/unfinished record keys, and
leaves successful verified files alone. Missing or excluded source evidence is
an explicit failure rather than an expanded search. A live worker holds the
publication lock; the retry waits until it exits. Fully verified staged files
can recover without another request even if the worker stopped immediately
before or after the final file rename. A separate audit-backed transfer receipt
also covers interruption before the prepared manifest is published. Partial
response files never become cache hits; on a scoped retry they are preserved in
`pdfs/corrupt/`. Prepared files outside the selected scope remain untouched.
Retry selection and transfer options cannot be mixed with a new scope;
start a new command when changing that scope.

When a reviewer confirms that previously distinct records are duplicates, one retry target may cover several pending parent records. Each target's `parent_records` lists the one-based record numbers in the immediately preceding manifest and the corresponding portable `pdf-record:` references. The summary gives both `pending_parent_records` and the number of distinct `retry_targets`. The original selection and cap remain available across successive retries.

A saved positive transfer needs a durable transfer receipt. A failure to publish it leaves the invocation incomplete and retryable. `status` reports the original selection and the retry targets separately. Damaged unrelated manifests are diagnosed. Unknown OA coverage, including a dated Unpaywall 404, stays distinct from a closed-access observation.

Copy the complete project, including `audit/` and `pdfs/`, to preserve verified
cache reuse and download history. Downloading does not change archived records,
screening decisions, full-text retrieval decisions or PRISMA totals. Record those
reviewer decisions separately when supported by the researcher's evidence.

The tests use synthetic PDF structures, fake transports and a local HTTP server.
They exercise transfer failures, redirects, limits, cache integrity, concurrency,
process interruption, scoped retries, moved projects and unchanged project
counts. Live publisher access is outside this verification.
