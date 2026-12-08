# SciTech Librarian maintenance baseline

Working record opened 2026-11-30 against v3.6.1 (`cd01f59`). This page distinguishes the maintainer’s decisions from observations about the release and questions for the next discussion. The [technical review](CODE_REVIEW_v3.6.1.md) records the evidence behind those questions.

## Purpose and actors

**Confirmed by Fabio on 2026-11-30.** SciTech Librarian assists researchers and students with short- and long-term literature searches and reviews that follow PRISMA reporting guidance. The first maintenance priority is a reproducible search maintained over time. Users download the tool from upstream and can run its Python scripts directly or have their own agent read the Librarian machine instructions and operate it. A project folder can keep successive searches together.

**Confirmed screening scope and authority.** Support reviewer-supplied totals and optional decisions and reasons for individual records. A human reviewer or an agent explicitly authorized by the researcher may finalize a decision that counts in the PRISMA report. Version 3.6.1 reads aggregate screening fields. Per-record screening is a requested capability. How the tool records authorization, the decision maker and later corrections remains open.

| Actor | Role in the workflow |
| --- | --- |
| Researcher or student | Defines the research question, uses a search and its evidence, and can return to the project later. May operate the scripts directly. |
| User’s agent | Operates the downloaded tool using its machine instructions. May finalize a screening decision with explicit authorization from the researcher. |
| Collaborator or reviewer | A reviewer can finalize screening decisions. The release also accepts a colleague’s export, an attributed manual source and screening totals. How multiple reviewers resolve disagreement remains open. |
| Package maintainer | Maintains the upstream software and its human and machine instructions. |
| Data provider or institution | Supplies bibliographic records, open-access metadata, metrics or licensed access. The project records how the researcher obtained the evidence. |

The release is distributed as Apache-2.0 source with a clone-and-run workflow. No funding, pricing, hosted-service or institutional purchasing model has been specified. [Distribution and citation](../CITATION.cff)

## Use cases and evidence of success

These are candidate acceptance criteria for discussion. U1 and U2 have the highest priority under the confirmed maintenance goal.

| Use case | What a researcher should be able to demonstrate | v3.6.1 evidence |
| --- | --- | --- |
| U1. Start a search and repeat it months later | Identify each execution, its date, query and databases, the counts returned, any failure or cap, and the records actually saved. | Run archives exist. Same-second launches and mid-fetch failures can lose evidence. |
| U2. Explain what the update added | Confirmed rule. A reference is new in an update only if its first recorded occurrence anywhere in the research project falls within the update period. The project history includes automated searches and manual imports. | The public differential-report command can count a previously seen reference as new. |
| U3. Incorporate outside work | Add a colleague’s references or a manual database export and recover the original file, query or origin, date and contributor. | Manual sources and an inbox exist. Repeated names can replace prior evidence. |
| U4. Screen and report | Record reviewer-supplied totals or, optionally, decisions per record. A reader can distinguish papers awaiting review from completed screening and trace each published count. | Aggregate forms, PRISMA 2020 diagrams and a PRISMA-S checklist exist. The diagram fills an unanswered stage. |
| U5. Inspect a paper and exchange results | Trace a paper to the searches or imports that found it. Export it, inspect recorded open-access and venue information, and reproduce the selected view. | Exports and enrichment exist. Source, metric and open-access filters can disagree with the displayed evidence. |

The repository also describes narrowing a novelty query and reading its hits. That remains an existing use case. The confirmed priority determines which defects to review first.

## Business rules and software requirements

**Confirmed by Fabio on 2026-11-30.** Keep the history of every user action and decision in a research project, including work performed on the researcher’s behalf by an authorized agent. The purpose is to let a reviewer reconstruct what happened, who acted, when it happened, and which evidence and decisions supported a report at the time. Corrections are themselves part of that history.

For example, a researcher imports `export.ris` in January and a corrected file with the same name in February. Both dated imports and their original contents must remain available. The researcher can mark the February import as superseding January’s. A reviewer must be able to trace the January report to its original input and the February correction to the person or authorized agent who recorded it. The same principle applies when a reviewer revises a screening decision.

| Topic | Existing commitment or confirmed requirement | Decision still needed |
| --- | --- | --- |
| Evidence over time | Preserve all project actions and decisions. A revised import may explicitly supersede an earlier one. Both remain auditable. | The researcher explicitly links the import to the same search. Separate searches can return identical files. |
| Repeat imports | Importing the exact same 20-record export twice from one database search yields two dated import actions and 20 retrieved records for that search. The second import adds zero new project references. | The implementation compares archived file hashes and parser format within the linked search. |
| Run and import identity | Every search run and every import action has its own permanent ID. Two runs started in the same second have distinct IDs. Two imports named `export.ris` also have distinct IDs, even when they carry identical contents. Each ID continues to identify the same action after the project folder is copied. | How should new IDs coexist with existing timestamp-named run directories? |
| First discovery | If ADS finds a DOI in January and Scopus retrieves it in February, February contributes one Scopus retrieval and zero new project references. Both occurrences remain visible. Selecting only Scopus in the report preserves the January first-seen date. | How should the project establish that two references match when a DOI is missing? |
| Partial retrieval | Preserve the records already received and the hit count the provider reported. If a later page fails, mark retrieval incomplete and record the failure in the run history. A provider reporting 350 hits and delivering 200 records before failure contributes 350 reported hits and 200 retrieved records. | How should the user request a retry? |
| Explicit retry of an interrupted search | Give the retry its own permanent ID linked to the original attempt. Retain both attempts and their outcomes. Count a provider record returned again by the retry once in that search’s retrieval total. If the first attempt retrieved 200 and the retry returns the same 200 plus another 150, report 350 retrieved across two attempts. | How should the provider record be recognized across attempts when identifiers are missing? |
| Project-wide exclusions in a filtered report | A filtered report may show the project-wide exclusion total as context, labeled with its scope. Report the subset’s exclusion count only when the evidence establishes it. Otherwise show it as unknown. | The layout of the subset and project-wide figures remains open. |
| Conflicting screening totals | When a supplied total and the completed per-record decisions cover the same records and screening stage, preserve both figures. If they disagree, show both in the draft and keep the affected count provisional until a reviewer reconciles it. Retain the original figures and the reconciliation decision in the audit history. | How the reviewer records a reconciliation is a design decision. |
| Ambiguous duplicates | Keep the references separate and flag them as possible duplicates until a reviewer confirms the match. Count a duplicate removal only after confirmation. Preserve both source records and the reviewer’s decision in the audit history. | Which bibliographic evidence should raise a possible-duplicate flag? |
| Publications from one study | Keep each publication independently citable. When a reviewer confirms that an included initial trial report and its included five-year follow-up describe the same study, count two included reports, one included study and zero duplicate removals for that pair. Preserve the link and its confirmation in the project history. | How should the interface capture and display the confirmed study link? |
| Access and privacy | Repository policy calls for documented APIs, authorized manual exports, rate limits, local research data, and OA link lookup. Source entitlements vary. | Capture any deployment-specific access and data-sharing needs before changing these workflows. |
| Explicit database selection | An agent asked to search Scopus searches Scopus alone. It may suggest another database and explain what it would add. It must obtain the researcher’s approval before querying any additional database. Record an approved change of scope in the project history. | How should a researcher designate a one-run selection as the new project default? |
| Agent search with no database named | Reuse the database list already approved for this project. If none exists, propose a list suited to the research question and obtain the researcher’s approval before searching. Record that approval and reuse the list on subsequent unspecified searches without asking again. | Where should the project store its approved list and approval history? |
| Unattended search | Use the databases passed via `--backends`. If omitted, use the project's approved list. If neither exists, exit before issuing any search and explain how to select databases. This approved requirement changes the v3.6.1 fallback to eligible configured providers. | How should existing projects record their first approved list? |
| Operating requirements | Direct script use and user-owned agents are confirmed. The release advertises Python 3.9+, standard-library runtime, human-readable files, five report languages and offline tests. | Which release compatibility promises and agent defaults should govern future changes? |
| Project portability | A researcher can copy the project folder to another machine running the same Librarian release, regenerate its reports offline, and trace each count to archived searches, imports and decisions. Provider credentials stay outside the project folder. | Which release and platform combinations should the portability checks cover? |
| Older research projects | Open existing research directories without rewriting them on load. For a fact the older release never captured, display “not recorded.” Save any later clarification as a new entry dated when it was supplied, identify the contributor, and retain the original evidence. | How should existing archives be referenced as the data model evolves? |
| Damaged evidence | Preserve the damaged file and identify it in the draft. Mark counts that depend on it as unknown. Unaffected results remain available for inspection. An affected count may be finalized once its supporting evidence is recovered or independently verified. Record that recovery or verification in the project history. | How should a report trace each count to its supporting files? |

PRISMA 2020 covers reporting of a systematic review. PRISMA-S describes how to report the search. One concrete distinction matters here: keeping a reference for screening establishes that it is available to review. Reporting it as screened requires evidence that screening occurred. [PRISMA 2020](https://www.prisma-statement.org/prisma-2020) · [PRISMA-S](https://www.prisma-statement.org/prisma-search)

## Architecture and external dependencies in v3.6.1

| Component | Responsibility and boundary |
| --- | --- |
| `librarian.py` | Reads environment/configuration and query blocks, renders provider requests, retrieves and normalizes records, applies the venue filter, writes run files and exports, and invokes reporting. Eight built-in providers use the JSON request/field-mapping engine. arXiv has an Atom/XML driver. |
| `project.py`, `wos_manual.py` | Discover run and import directories, retain manual source information, normalize and merge records. The WoS companion prepares clipboard queries and registers RIS exports after the user operates the provider interface. |
| `journals.py` | Collects journal identities from the project, fetches or imports metrics, and persists a shared year-indexed store. |
| `report.py`, `render.py`, `i18n.py` | Load a run or project, calculate statistics, build a common list of report elements, and render in Markdown, HTML, LaTeX, PDF or text. The catalogue localizes report wording in English, Brazilian Portuguese, Spanish, German and French. |

| External boundary | What the release uses |
| --- | --- |
| Search | OpenAlex, arXiv, INSPIRE-HEP, Semantic Scholar, Crossref, CORE, NASA ADS, Scopus and Web of Science Starter. The choice depends on configuration and credentials. Crossref is excluded by default. Scopus can require institutional entitlement. WoS also has the manual route. |
| Enrichment | Unpaywall looks up open-access metadata by DOI. OpenAlex Sources and Scopus Serial Title supply venue metrics. SCImago and JCR use local exports. JCR import assumes the user obtained the data under their licence. |
| Local tools and interchange | Python standard library. Optional TeX engines and Pandoc for documents, platform clipboard utilities for WoS. RIS, BibTeX, CSV and JSON imports; RIS, BibTeX, CSV, JSON and CSL-JSON exports. |
| Development and distribution | Git/GitHub upstream, GitHub Actions, pyflakes, repository tests, vendored publication checker, and optional private file for checker parity. There is no service to deploy for the current CLI. |

The repository already documents the original design trade-offs, provider terms and research-directory specification. These are historical evidence for deciding what to keep. [Design account](DESIGN.md) · [Research-directory specification](DESIGN_RESEARCH_DIRECTORY.md) · [Third-party inventory](THIRD_PARTY.md)

## Data model and design boundaries

| Entity | Stored identity and relationships in v3.6.1 |
| --- | --- |
| Research project | A directory. Optional `project.json` stores labels, exclusions, block aliases and defaults. Membership is discovered from subdirectories. |
| Query block and execution | A block has an ID, title, notes and synonym groups joined by AND. Terms within a group are joined by OR. Each provider receives a rendered query. A run is a timestamped directory. Per-run files hold blocks, queries, counts, errors, environment/version metadata and records by block and provider. |
| Manual acquisition | `manual/<name>/source.json`, normalized `records.json` and input files. Source metadata includes origin, method, contributor, ingestion time and filenames. The name is also used as the directory identity. |
| Record occurrence and merged reference | Occurrences carry title, authors, year, DOI, venue, ISSN, abstract, URL, citations, block and backend. Merge uses DOI or a lower-case title prefix. It adds `found_by`, `blocks` and `first_seen`. Keeping block and source as independent lists can lose which source found which block. |
| Journal observation | ISSN or normalized name identifies the stored venue. Metrics map metric name and year to a number. Quartiles share one slot per year across providers. |
| Screening and report | `prisma.json` stores run-level aggregate inputs, `screening.json` project-wide inputs. The release reads separate totals for included studies and reports of included studies. The confirmed requirements also call for optional individual screening decisions and reviewer-confirmed links between publications and studies. |

The main design question is how to keep the observations made at search time distinguishable from later changes to identification, enrichment and screening. The review gives examples where v3.6.1 mixes these. The current directory layout, existing archives and script entry points are the starting point for evaluating any proposed change.

## Review sequence

The maintainer approved the [run archive design](superpowers/specs/2026-11-30-run-archive-identity-design.md)
and its [implementation plan](superpowers/plans/2026-11-30-run-archive-identity.md).
The development version gives each search and import a permanent ID, preserves original exports and publishes recoverable count history. Researchers can link an import to the same search or record a correction. Update reports use project-wide first appearance. [Current design](DESIGN.md)

## Implemented requirements in the local checkout

**Decision confirmed by Fabio on 2026-12-05.** New project decisions and corrective imports require both a named actor and a reason. Scripts may set `LIBRARIAN_ACTOR` for the operator and pass the reason for each decision with `--reason`. Missing attribution on older actions stays unknown. A clarification records its own contributor, date and reason and preserves the original entry. [Command reference](../AGENTS.md)

| Capability | Acceptance example |
| --- | --- |
| Complete decision history | A researcher can reconstruct who changed a project exclusion, label, approved database or screening total, when it changed and why. Preserve corrections, support optional per-paper decisions by a reviewer or an explicitly authorized agent, reconcile conflicting totals, and record confirmed links between publications from one study. |
| Linked retries after an interruption | A first attempt saves 200 records. A linked retry returns those same 200 plus 150 more. Both attempts and their source evidence remain inspectable, and the report counts 350 retrieved across the linked attempts. |

The regression suite exercises the automated CLI through an interruption, a linked retry and an independent repeat. The resulting project has 700 retrievals and 350 unique references. The decision tests cover researcher and agent corrections, legacy attribution, scoped screening and conflicts, confirmed duplicate and study links, and restoring a published report after moving the project. [Retry workflow](../tests/test_project_retry_workflow.py) · [Decision history](../tests/test_project_decision_history.py) · [Screening decisions](../tests/test_project_review_decisions.py) · [Report receipts](../tests/test_project_report_receipts.py)

**NTFS recovery review, approved by Fabio on 2026-12-05.** Repair companion-module loading under Python's safe-path and isolated modes, including failure status when an automatic report cannot load. Recover IEEE Xplore metadata support as an optional backend; adding the implementation does not change an existing study's approved databases. Other recovery candidates require individual decisions. [IEEE setup and verification limits](FUTURE_BACKENDS.md#ieee-xplore-built-in)

**Citation searching, approved by Fabio on 2026-12-05 with proper testing.** Recover forward and backward citation acquisition from the archived research helpers. The local implementation requires explicit seed DOIs, providers, direction and limits, follows one generation, preserves all returned authors and citation links, and publishes through the existing citation-method import route. Checkpointed evidence supports offline publication after interruption and portable report receipts. [Workflow and verification limits](CITATION_SEARCH.md) · [Offline regression tests](../tests/test_project_citations.py)

**OA PDF downloads, approved by Fabio on 2026-12-05 with proper testing.** Download already identified positive OA PDF links with stable record/content filenames, structural transfer validation, attributed per-file outcomes and scoped retries. Preserve earlier attempts and damaged cache evidence. Downloads do not decide screening or change PRISMA totals. [Workflow and validation scope](PDF_DOWNLOADS.md) · [Offline regression tests](../tests/test_project_pdfs.py)

**Remaining recovery approved by Fabio on 2026-12-05.** “Yes for all” authorizes items 5–10: DOI metadata/status observations, optional screening suggestions and review samples, richer type-aware bibliography fields, provider contact separation, the example archive and private study-archive recovery. Proper testing remains required. Suggestions do not change research decisions, DOI candidates require review, and recovered study roots remain separate and private. [Approved implementation scope](superpowers/specs/2026-12-05-remaining-recovery-design.md)

Other proposed providers outside the recovery inventory remain roadmap candidates.
