# Provider request pacing and retries

Fabio reported receipt of Semantic Scholar and CORE keys and correctly identified
that the existing linear retries and route-local sleeps did not implement the
intended request policy. Approved keys must not be used until the relevant
requirements and behavior are checked. The emailed requirements have been
requested without secrets; public Semantic Scholar documentation currently
specifies one request per second across endpoints.

Use a single Semantic Scholar queue shared by Librarian threads, processes,
installations and projects for the same local OS user. Apply it at `_get` for
every attempt, including retries, keyword search and citation lookup/traversal.
Keep the lock through the HTTP operation and require a full second after its
completion before another Semantic Scholar request. This is conservative but
avoids queued requests starting together. A per-route sleep or process-local
mutex cannot meet the shared requirement. Other computers/OS users using the
same key need external coordination and are outside this local guarantee.

Store only timing state, never keys, query text or headers, under the user's
cache directory (`XDG_CACHE_HOME`, Windows `LOCALAPPDATA`, or `~/.cache`) in
`scitech-librarian/http/`. Use OS file locking on POSIX and Windows, private
permissions, atomic state replacement, and monotonic timing with a wall-clock
fallback after reboot. Unavailable/corrupt limiter state must fail before an
HTTP request, rather than silently bypassing the limit. No new dependency or
companion module is required; `librarian.py` must still work as one file.

For retryable HTTP 429/500/502/503/504 responses, use delays of 5, 10, 20, 40,
then at most 60 seconds. Network failures use 2, 4, 8, then at most 60 seconds.
Honor a valid `Retry-After` seconds value or HTTP date when longer. Do not
retry authentication/query failures or a known exhausted OpenAlex daily budget.
Do not sleep merely because the final attempt failed. For server-directed
waits longer than 60 seconds, return a visible deferral rather than retry early
or block the CLI for an unbounded time. Publish Semantic Scholar cooldowns to
the shared queue, including terminal failures, so another process cannot bypass
them. Preserve failure codes, redaction and partial-result evidence.

Implement the shared policy at the existing HTTP boundary. The citation route's
extra Semantic Scholar sleep can then be removed; its OpenAlex pause remains.
Test real HTTP-driver behavior with fake transports and clocks, plus real-clock
thread/process concurrency without external networking. Keep all new keys
private and do not change the existing dirty branch or commit unrelated work.

After tests/review, verify the user's redacted email requirements against this
policy, detect local keys by presence only, and perform the previously approved
bounded diagnostics only when the new credentials and requirements are available.
