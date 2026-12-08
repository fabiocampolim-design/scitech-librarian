# Use one Librarian installation for your research projects

Use Python 3.9 or later. Keep the software in one clone and give each review its own research directory. The CLI and an agent can use the same query file, archives and reports.

## 1. Set up the study

Open Bash in the **science project's root**. Adjust the clone path for your installation. Repeat the variable assignments when you start a new shell. The example uses OpenAlex and arXiv. Replace the list with the databases approved for your review.

```bash
export LIB="$HOME/Projects/scitech-librarian"
export STUDY="$PWD"
export LIT="$STUDY/lit"
export Q="$LIT/queries.json"
SOURCES=(openalex arxiv)
```

**Existing study:** point `LIT` and `Q` at the existing directory and query file. Run `python3 "$LIB/project.py" status --outdir "$LIT"` and check the approved sources in `$LIT/project.json` before searching.

**New study:** run the following once. Then save the JSON below as `$Q`, substituting your approved terms. Terms in one group are joined by OR. Groups are joined by AND.

```bash
export LIBRARIAN_ACTOR="Your name"  # Use your own identity.
python3 "$LIB/project.py" init --reason "Protocol approved" --name "Solar cell review" --outdir "$LIT" --backends "${SOURCES[@]}"
```

```json
{"SOLAR":{"title":"Moisture in solar cells","groups":[["solar cell","photovoltaic"],["moisture","humidity"]]}}
```

## 2. Configure and check access

For study-specific credentials, copy the template with `cp -n "$LIB/.env.example" "$STUDY/.env.librarian"`. Keep this private file outside version control and fill in only the services you use. In Bash, run `set -a`, then `source "$STUDY/.env.librarian"`, then `set +a` to export your settings to child processes. A separately launched agent needs those variables in its own environment. If you already have a private `.env` beside the cloned scripts, Librarian reads it automatically. Exported variables take precedence. [Credential template and key-provider links](../.env.example)

| Source | Backend | Setting |
| --- | --- | --- |
| Scopus | `scopus` | `SCOPUS_API_KEY` and, if issued, `SCOPUS_INSTTOKEN` |
| OpenAlex | `openalex` | `OPENALEX_API_KEY` for cursor paging beyond page one |
| Web of Science | `wos` | Entitled `WOS_STARTER_KEY`, or use a manual export |
| NASA ADS | `ads` | `ADS_TOKEN` |
| arXiv | `arxiv` | No key |
| IEEE Xplore | `ieee` | Approved `IEEE_API_KEY` |
| CORE | `core` | Optional `CORE_API_KEY` |
| Semantic Scholar | `semanticscholar` | Optional `S2_API_KEY`, also used for [citation searching](CITATION_SEARCH.md) |
| INSPIRE-HEP | `inspire` | No key |
| Crossref | `crossref` | No key |
| Unpaywall | Add `--pdfs` | `UNPAYWALL_EMAIL`, or legacy `CONTACT_EMAIL` fallback, for DOI-based open-access link lookups |

```bash
python3 "$LIB/librarian.py" --queries "$Q" --outdir "$LIT" --list
python3 "$LIB/librarian.py" --queries "$Q" --outdir "$LIT" --selftest --backends "${SOURCES[@]}"
```

`--list` checks local configuration. `--selftest` sends live probes. Add `--pdfs` to the probe if using Unpaywall. If campus access is required, connect your VPN first. Librarian reports access or network failures and may suggest checking the VPN. Only your VPN client confirms the connection.

## 3. Search, import and report

Keep a vocabulary trial in the study directory and mark it `--exploratory`. The project report lists its archive and omits its hits and records from the formal totals. The formal search below keeps every venue and retrieves up to 50 records per block per provider. Choose a cap and venue policy appropriate to your protocol.

```bash
# Optional trial
python3 "$LIB/librarian.py" --queries "$Q" --blocks SOLAR --backends "${SOURCES[@]}" \
  --outdir "$LIT" --counts-only --exploratory

# Formal search
python3 "$LIB/librarian.py" --queries "$Q" --blocks SOLAR --backends "${SOURCES[@]}" \
  --outdir "$LIT" --limit 50 --keep-junk
```

Open the printed run folder. Check `state.json`, `errors.json`, `queries.json` and `counts.json`. A partial run retains received pages. Keep unknown coverage visible. Record the run ID and the software revision (`git -C "$LIB" rev-parse HEAD`) in your study notes. Import `all_records.ris` into your reference manager.

To retry a partial search, repeat its command in the same project and append `--retry-of RUN_ID`, using the partial archive’s folder name. Both attempts remain available. If the first received 200 records and the retry returned the same 200 plus 150, the two attempts contribute 350 retrieved. For an independent repeat, omit the flag. Its retrievals count separately.

For a blank provider row, find its page and row number in `errors.json` and the original response in `pages/`. Five reported hits with three blank rows and two distinct references yield five identified, two retrieved and two unique. A DOI alone can establish a reference.

If a provider sends the same whole result page twice, Librarian saves both responses and stops that call as partial. For example, 50 reported hits and a repeated page of 25 distinct papers yield 25 retrieved and 25 unique. Use `repeat_of` in the later checkpoint to find the first copy. For older runs, regenerate the report with the updated package. It can reconcile repeats when the saved pages, provider definition and record positions agree. Check the original export if that evidence is missing.

If a provider supplies a negative citation count, retrieval continues and the run is marked partial. The paper remains available for screening with its citation count shown as unknown. The run log identifies the source, and the archived page preserves the value. An explicit `--min-citations 0` selects only papers with a known count.

For a manual database search, keep the export and record the count and date actually shown by the database. Omit either flag if unknown. Add `--exploratory` to the import for a pilot. For a later batch from **the same search**, use `--same-search-as ID` with the import ID from `status`. It inherits the designation. Give a new search its own identity. For reference lists use `--method citation`.

```bash
python3 "$LIB/project.py" ingest "$STUDY/exports/wos.ris" --outdir "$LIT" \
  --name WoS --block SOLAR --method database --reported-hits 37 --search-date 2026-12-01
python3 "$LIB/project.py" status --outdir "$LIT"
python3 "$LIB/report.py" --project --outdir "$LIT" --level intermediate --format md html
python3 "$LIB/report.py" --project --outdir "$LIT" --since 2026-12-01 --until 2026-12-31 --diff
```

For a guided Web of Science pilot, use `walk --exploratory`. Start the formal search with `walk --new-search`. Save each RIS batch at the printed path, then run the command below before replacing the file. Find the search ID with `wos_manual.py status`. Each ingest rebuilds `manual_wos/all_wos.json` and `all_wos.csv` with unique references from included formal batches. The per-block JSON keeps their retrieved occurrences.

```bash
python3 "$LIB/wos_manual.py" ingest --outdir "$LIT" --search-id SEARCH_ID
```

Read **reported hits**, **retrieved rows**, and **unique references** separately. An update lists references first seen anywhere in the project within the selected dates. Manual imports enter that window on their import date. Keep a private screening log of decisions, reasons and reviewers. Enter observed totals in the run’s `prisma.json` or the project’s `screening.json`. After an exclusion, check that the project form’s `members` list identifies the runs and imports covered by your log. The report uses those totals when the selection matches. [Command reference](../AGENTS.md) · [Web of Science workflow](USER_MANUAL.md#4-add-an-external-source)

## 4. Give an agent a bounded assignment

For an auditable screening decision, use the reference key printed by `records`. The following Bash example assumes you set `LIBRARIAN_ACTOR` to your name. Substitute the record, reason and study identifier from your evidence.

```bash
python3 "$LIB/project.py" records --outdir "$LIT"
python3 "$LIB/project.py" screen "$KEY" title include --outdir "$LIT" --reason "Meets the protocol at title screening"
python3 "$LIB/project.py" screen "$KEY" fulltext include --outdir "$LIT" --reason "Verified against eligibility criteria"
python3 "$LIB/project.py" link-study "$STUDY_ID" "$KEY" --outdir "$LIT" --reason "Matched the trial registration"
python3 "$LIB/project.py" history --outdir "$LIT" --json
```

For totals recorded in your screening log, use `project.py aggregate records_excluded N`. When aggregate and completed per-record evidence disagree for the same population, use `project.py reconcile records_excluded --use records` (or `aggregate` or `form`) with the reason. Provide the same `--members` selection to both commands if the observation applies to specific archives. A later correction can reopen the discrepancy. To recover the report you cited, find its receipt ID in `history` and run `report.py --outdir DIR --replay ID --out RESTORE_DIR`.

**Delegate screening**

Record the grant yourself with `python3 "$LIB/project.py" authorize "$AGENT_NAME" --outdir "$LIT" --reason "Screen against protocol v1"`. Use your own identity for this command and give the agent a distinct name. The local project records declared identities. The researcher controls who can write to the study folder.

> I have authorized you in Librarian as <agent name> for <research directory>. Read <protocol>. List the record keys in <approved set> and record decisions for <title / fulltext> using your own --who, --agent and a reason tied to the protocol. Leave uncertain records pending for me. Report the decision IDs and any conflicts. Stop before changing the search scope.

Paste one prompt at a time. Replace angle brackets with **absolute paths** and your actual choices. An agent launched separately may have a different working directory or environment. Configure its credentials privately through the same mechanism as the CLI.

**Prepare a search**

> Read <clone>/SKILL.md and <clone>/AGENTS.md. My study is <study>, its research directory is <lit>, and the query file is <query file>. Inspect the existing project and query. Show me the exact block IDs, terms, approved databases, retrieval cap and venue policy. Ask about anything missing. Stop for approval before writing files or contacting providers.

**Run an approved search**

> Run the approved search once in <lit>, using <query file>, blocks <IDs>, providers <names>, cap <N> and venue policy <keep all / use the venue filter>. The purpose is <formal / exploratory>. Pass --exploratory for a pilot. Unpaywall is <on/off>. Check access for those services. Preserve failures and partial results. If access fails, tell me which source needs attention and stop before retrying or expanding scope. Give me the archive path and each source's reported hits and retrieved rows, then the combined unique count. Leave screening decisions to me.

**Prepare an update offline**

> Using <lit>, generate a project update from <YYYY-MM-DD> through <YYYY-MM-DD> with --diff. Show references first seen in this project in the interval. Separate repeat retrievals, unknown database totals and missing screening decisions. Flag pilot runs, exclusions or conflicting evidence that could affect the figures. Give me the report path and stop.

The Sources table ends with **Recording zone**. Use archive IDs together with their run/import dates when tracing a February update. A legacy wall time can leave cross-zone order uncertain. A verified retry can order a same-instant parent and child. A separate search on the same day keeps its own acquisition identity.

In `project.py history`, a clarification appends a note and `verify-evidence` records a dated checksum observation. Preserve `audit/` when moving the project. Progress for PDF and DOI work may use full checkpoints and immutable changed-row recipes. Storage scales with retained changed-row bytes plus the initial and final states for a fixed number of observations per record. Repeatedly growing notices or attempts within one record can still be saved more than once. Original responses, OA and transfer evidence, and report snapshots retain their own stored versions.
