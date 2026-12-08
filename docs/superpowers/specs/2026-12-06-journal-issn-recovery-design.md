# Recover metrics through known journal identifiers

Fabio asked to resolve the remaining live provider failures and guide him through
steps requiring his accounts. A bounded Scopus request for BMJ's known electronic
ISSN `1756-1833` succeeds; its print ISSN `0959-8138` returns 404. OpenAlex already
links both identifiers in one source record. The current metrics workflow
enriches its journal entry with that evidence, then tries only the first ISSN.

The chosen small repair tries each identifier already attached to that journal
entry, stopping at the first successful match. A 404 or empty response permits
the next identifier. Other errors stop that journal's Scopus lookup and retain
existing diagnostics. A title lookup is used only when no ISSN is known.
This preserves current exact-identity behavior and avoids guessing a similarly
named journal. The alternative of using just the electronic ISSN fixes this
example but fails other legitimate identifier orders; a title fallback can
confuse distinct venues. No credentials, dependencies or research records change.

Use Python 3.9-compatible standard-library code. Reproduce the first-ISSN failure
in an offline test of the complete metrics-fetch workflow, verify 404 and empty
fallback, stop on success, and retain authentication/rate/network failures.
Validate the repair against the saved live BMJ evidence and a new bounded live
metrics fetch. Keep the blocked original URL and the repository PDF outcome
separate; do not claim publisher access has been restored.
