# Security policy

## Reporting a vulnerability

Report privately through GitHub's **[Report a vulnerability][advisory]** form
on this repository (Security → Advisories). That opens a private advisory
visible only to the maintainer.

Please do not open a public issue for a vulnerability, and do not include a
working exploit in the first message — a description of the class of problem
and the conditions that trigger it is enough to start.

[advisory]: https://github.com/fabiocampolim-design/scitech-librarian/security/advisories/new

**What to expect.** This is a one-maintainer project, worked on in
research time: an acknowledgement within about a week, and a fix or a clear
"won't fix, here is why" once the report is understood. Only the latest
release is supported; fixes ship in a new release rather than as patches to
older tags.

## Scope

In scope: anything in this repository — `librarian.py`, `project.py`,
`report.py`, `render.py`, `i18n.py`, `journals.py`, `wos_manual.py`,
`docs/build_manual.py`, the test suite and the CI workflow.

Out of scope: the bibliographic APIs themselves (report those to OpenAlex,
Elsevier, Clarivate, NASA ADS, CORE, Semantic Scholar, Crossref, arXiv,
INSPIRE-HEP or Unpaywall), and anything you install to render PDFs (pandoc,
TeX Live).

## What this tool touches

Useful context for judging impact — the design notes in
[`docs/DESIGN.md`](docs/DESIGN.md) carry the full threat note.

- **Credentials and destinations.** The process environment takes precedence over the private `.env` beside the scripts. Built-in credential settings have specific HTTPS origins. An explicitly approved custom origin needs an invocation grant. Known credential spellings are masked in selected export and diagnostic fields. Original imports, historical archives, locally supplied paths and arbitrary transformations can still disclose sensitive information. [HTTP request policy](docs/HTTP_REQUEST_POLICY.md)
- **Network and local caches.** Searches contact the selected providers. Enrichment can contact Unpaywall, DOI or journal services. The PDF downloader connects directly to saved positive links and checks resolved addresses at each redirect. Private destinations require an explicit `--allow-local-network` on the initial download. Provider requests can use environment proxies. Semantic Scholar pacing uses a shared per-user cache outside an individual project. [PDF downloads](docs/PDF_DOWNLOADS.md)
- **Files and processes.** Logs, original exports, cached PDFs, temporary transfers, audit evidence and report receipts can contain sensitive study material. Report output and replay destinations may be outside the project. Back up the entire private research directory. For sharing, inspect selected report derivatives, embedded source data, metadata, absolute paths and applicable licences. A full report may reproduce queries, abstracts, logs and project settings.
- **Document content.** The renderers escape bibliography text, restrict explicit link targets to HTTP(S) and preserve literal diagnostics. Links inferred from free prose can have ambiguous boundaries around quotes or apostrophes. Use the canonical URL field when an exact destination matters. Typesetters and PDF readers have their own security boundaries. Report PDFs can include a reference to a separate UTF-8 text file when the built-in font cannot represent the original. Spreadsheet software may interpret formula-like CSV text. Import untrusted columns as text.
- **External programs.** Report generation can invoke TeX or Pandoc. The WoS helper uses the platform clipboard command. The application has no telemetry or listening service.

## Repository hardening

Dependabot alerts and security updates, secret scanning with push
protection, and private vulnerability reporting are enabled on this
repository. The tool itself has no runtime dependencies — the standard
library only — so `.github/dependabot.yml` watches the GitHub Actions used
by CI.

A local pre-push guard can check newly reachable history against generic private paths and an additional private policy. From a default-hook checkout, run `python3 tools/install_hooks.py --denylist /path/to/local-policy.json`. The policy is a JSON array of repository-relative paths. Keep a private backup. Linked worktrees share the installation.

For an existing hook or custom hooks directory, use `python3 tools/install_hooks.py --prepare-only --denylist /path/to/local-policy.json` and follow the printed integration instructions for the existing hook. An explicit `[]` selects generic-only rules. Supply your backed-up policy when restoring a lost installation. If every trace of it is lost, the installer cannot infer the previous rules. The guard checks paths and reachable history. Review file contents separately.

CI uses read-only repository permissions and pinned action commits and lint version. For an update, verify the official action release tag and its commit before changing the pin and version comment.
