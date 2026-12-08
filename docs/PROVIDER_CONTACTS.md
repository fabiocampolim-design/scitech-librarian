# Separate provider contact settings

`CONTACT_EMAIL` remains the legacy fallback for configured database services.
Each provider can use an independent address, or an explicitly empty override
to suppress optional contact disclosure:

```dotenv
CONTACT_EMAIL=general-contact@example.org
OPENALEX_CONTACT_EMAIL=
CROSSREF_CONTACT_EMAIL=crossref-contact@example.org
UNPAYWALL_EMAIL=oa-contact@example.org
```

Here OpenAlex receives no optional contact address, Crossref uses its override,
and Unpaywall uses its independent required identity. Unpaywall refuses a lookup
if `UNPAYWALL_EMAIL` is explicitly empty or both it and the fallback are absent.
Set only the overrides you want. A commented variable is unset and keeps the
fallback; an uncommented empty variable deliberately suppresses it.

Other built-ins follow `<PROVIDER>_CONTACT_EMAIL`: `ARXIV_CONTACT_EMAIL`,
`INSPIRE_CONTACT_EMAIL`, `SEMANTICSCHOLAR_CONTACT_EMAIL`, `CORE_CONTACT_EMAIL`,
`ADS_CONTACT_EMAIL`, `SCOPUS_CONTACT_EMAIL`, `WOS_CONTACT_EMAIL` and
`IEEE_CONTACT_EMAIL`. Environment values take precedence over `.env`, including
explicit empty values. As before, the legacy fallback is read at startup.

The selected contact controls both the shared HTTP User-Agent and built-in
contact query parameters. OpenAlex journal-metrics requests use the same
OpenAlex override. Unknown HTTP hosts do not receive a fallback contact in the
shared User-Agent. A custom backend's explicit contact template remains an
intentional configuration choice. Configured provider names retain their override
when an endpoint is changed to an institutional mirror. Provider contact and
credential headers are confined to the initial request and are not forwarded
to redirect targets. PDF downloading sends only its tool identity,
without provider API keys or contact email.

Contacts and credentials echoed in archived requests, provider fields or error
messages are masked by the existing evidence redaction. Configuration templates
contain variable names rather than real addresses or keys. Keep real settings in
the process environment or a private `.env`.
