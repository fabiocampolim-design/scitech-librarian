# HTTP pacing and retry policy

All HTTP routes use exponential retry delays. Semantic Scholar additionally
uses a shared local-user queue to enforce pacing across endpoints and processes.

## Shared Semantic Scholar queue

The `_get` HTTP boundary now uses one queue per local OS user, shared across
Librarian installations, projects, endpoints, threads and processes. Keyword
search, citation seed resolution/traversal and retries all pass through it,
with or without a key. Separate keys also share this conservative queue.
Other computers or OS users using the same key need external coordination.

The next request starts at least 1.1 seconds after the previous HTTP operation
finishes, including reading/closing an error response. An OS lock prevents
queued workers from starting together. A longer server cooldown also applies
to waiting workers. This implements the published introductory limit in the
[Semantic Scholar API overview](https://webflow.semanticscholar.org/product/api).
The `S2_API_KEY` setting is sent as `x-api-key`. The 1.1-second interval stays
below a cumulative one-request-per-second ceiling, including when reading older
completed timing state that reserved only one second. Review the requirements
issued with your own key before use; coordinate limits across other machines
and users separately.

Automatic redirects involving Semantic Scholar, including incoming redirects
from other providers, stop visibly before a second physical HTTP request.
Configure the intended documented endpoint explicitly. Other providers can redirect within their credential scope. Credentialed cross-origin redirects stop before sending another request.

## Credential destinations

An environment-backed credential belongs to the shipped provider's HTTPS origin. A custom environment name or destination needs an invocation-specific grant. Keep the value in the environment or a private configuration file. Pass the environment **name** and the approved origin (scheme, host and effective port, without a path) on the command line. The overlay can name the credential and its header. It cannot grant destination authority. For an approved proxy at `https://catalogue.example/api` that takes `S2_API_KEY` in `X-Key`, use the actual overlay backend name in place of `catalogue`.

```sh
python librarian.py --outdir study/lit --queries study/lit/queries.json \
  --backends-file study/lit/proxy.json --backends catalogue \
  --credential-host S2_API_KEY=https://catalogue.example \
  --who Reviewer --reason "Approved catalogue proxy for this search"
```

Repeat the grant on each new invocation, including retries. Credentialed cross-origin redirects stop visibly. PDF downloads use a direct connection with their own address checks. [PDF downloads](PDF_DOWNLOADS.md)

## Retry timing

HTTP 429/500/502/503/504 responses wait 5, 10, 20, 40, then at most 60 seconds.
Network failures wait 2, 4, 8 seconds and continue doubling up to 60 seconds.
The arXiv network minimum remains three seconds; default attempts remain three.

A valid `Retry-After` seconds value or HTTP date supplies a longer minimum.
A wait longer than 60 seconds returns a visible deferral instead of retrying
early or sleeping indefinitely. Semantic Scholar cooldowns are saved even on
the final failed attempt. That call does not sleep when no attempts remain.
Authentication/query errors and known exhausted OpenAlex daily budgets stop
immediately. Existing status codes, categories, redaction and unknown failed
retrieval totals remain intact.

The archived [maintainer FAQ](https://github.com/allenai/s2-folks/blob/main/FAQ.md)
recommends exponential backoff for transient server failures, but is no longer
maintained; the current emailed requirements take precedence.

## Timing state and recovery

State lives under `scitech-librarian/http/` in `XDG_CACHE_HOME`, Windows
`LOCALAPPDATA`, or `~/.cache`. A configured base must be absolute, so changing
working directories cannot create independent queues. Private files contain
timings and a pending marker, never keys, headers or queries.

POSIX uses explicit shared `CLOCK_MONOTONIC`; Windows uses the shared monotonic
clock. This avoids Python 3.9's process-relative macOS clock, whose behavior
changed in 3.10 according to the [Python documentation](https://docs.python.org/3/library/time.html#time.monotonic).
A wall-clock deadline supplies reboot fallback.

Invalid/unwritable state fails before HTTP admission. A pending request is
recorded atomically before dispatch. If completion cannot be saved, that marker
remains and later calls fail closed, preserving uncertainty about the server
response and its cooldown.

For an interrupted-request warning, stop other workers, inspect the affected
invocation and any `Retry-After`, and establish that the provider cooldown has
expired before backing up/resetting the named timing file. If the outcome is
unknown, resolve that uncertainty with the provider before resetting it.
Completed calls need no manual state management; `.env` is separate and unchanged.

## Verification

The 28 HTTP tests cover exponential/capped waits, numeric/date/invalid headers,
terminal failures, long deferrals, shared endpoints/cooldowns, response completion,
actual concurrent threads/processes, genuine urllib redirects, relative cache
rejection, independent clock origins, reboot fallback, corrupt state and failed
completion writes. They use fixture transports without external networking.

Initial regressions failed before implementation. A fresh scoped review found
five material gaps; each was reproduced and repaired with a regression. A
redirect-response resource leak was also reproduced and fixed. All 26 tests
passed on Linux with Python 3.9.25, 3.13 and 3.14 before the final margin update.
The two additional below-ceiling/older-state regressions bring the suite to 28,
all passing on Python 3.13 and 3.14. Native Windows/macOS validation
is not claimed here and remains part of the supported-platform CI.

The missing-key CLI fixture explicitly supplies an empty key so a legitimate
private `.env` does not invalidate its missing-key scenario. CI runs the public
offline suites on Linux, macOS and Windows with Python 3.9 and 3.13.

[Implementation plan](superpowers/plans/2026-12-06-provider-request-policy.md)
· [Provider configuration](../.env.example)
