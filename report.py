#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
report.py -- literature-search reports for one run or a whole research
directory, with a PRISMA 2020 flow.

    python report.py lit/runs/20260815T095908                 # one run: simple, markdown
    python report.py --latest --level full --format html pdf  # newest run
    python report.py --project                                # everything in lit/, merged
    python report.py --project --since 2026-06-01 --diff      # records first seen in the project since June 1
    python report.py --project --backends ads scopus --min-metric 3 --metric openalex_2yr
    python report.py --project --records colleague.ris --sources all --format pdf

librarian.py calls this automatically at the end of every run
(--report-level / --report-format / --no-report); run it by hand to re-render
any archived run, or the merged project, without re-querying.

Levels
------
simple        metadata, sources, search strategy (structural + exact per-backend
              query strings), results summary, timeline (project), PRISMA 2020
              flow + PRISMA-S checklist, top records per block, suggestions
intermediate  + every unique record, backend overlap, year / venue / author
              distributions, journal metrics, filtered venues, errors,
              open-access stats, count drift against previous runs
full          + every record with full abstract and author list and which
              sources found it, per-source raw lists before deduplication,
              filtered records, backend endpoint configuration, the complete
              run log (single run), environment

Formats: md (Markdown), html, tex (LaTeX), pdf, txt (plain text).
PDF is compiled from the LaTeX with xelatex / lualatex / pdflatex when one is
installed, else with pandoc, else with a built-in stdlib writer (plain text
layout) -- the option never fails, the quality just degrades.

Filters (both modes; member filters apply to --project only)
------------------------------------------------------------
  --since DATE --until DATE   inclusive range by run start date or manual import date
  --latest                    only the most recent member (project) / newest run
  --diff                      only records first seen inside the window
  --year-from Y --year-to Y   publication year
  --backends ... --blocks ... restrict databases / blocks
  --sources auto|manual|all   which member kinds (default all)
  --records FILE ...          extra RIS/BibTeX/CSV/JSON as a transient manual source
  --metric NAME --min-metric X   journal metric threshold (journals.py)
  --min-citations N  --oa-only  --top N  --sort cited|year|metric

PRISMA
------
Automatable stages are filled from the data: records identified per database
(and per manual source that is a database export), identified via other
methods (manual sources by --method), removed by automation (the venue
filter), duplicates removed, records to screen. The manual stages come from
prisma.json in the run directory, or screening.json in the research
directory for --project; a template is written on the first report.

Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import platform
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import date, datetime, timezone
from itertools import chain
from pathlib import Path

if __name__ == "__main__":
    # Resolve companions from this installation, never from the working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import i18n as _i18n
try:
    import review_decisions as _review
except ImportError:
    _review = None
try:
    import report_archive as _archive
except ImportError:
    _archive = None
try:
    import project as _project
    import journals as _journals
except ImportError:                     # report.py copied alone: single-run mode only
    _project = _journals = None
try:
    import librarian as _lib                # single source of the version number
except ImportError:
    try:
        import litscan as _lib              # type: ignore
    except ImportError:
        _lib = None
VERSION = getattr(_lib, "VERSION", "unknown")
LEVELS = ("simple", "intermediate", "full")
FORMATS = ("md", "html", "tex", "pdf", "txt")

# PRISMA-S (Rethlefsen et al. 2021, doi:10.1186/s13643-020-01542-z) items.
PRISMA_S_ITEMS = [
    ("1", "Database name", "auto"),
    ("2", "Multi-database searching", "auto"),
    ("3", "Study registries", "na"),
    ("4", "Online resources and browsing", "auto"),
    ("5", "Citation searching", "auto"),
    ("6", "Contacts", "auto"),
    ("7", "Other methods", "auto"),
    ("8", "Full search strategies", "auto"),
    ("9", "Limits and restrictions", "auto"),
    ("10", "Search filters", "auto"),
    ("11", "Prior work", "manual"),
    ("12", "Updates", "auto"),
    ("13", "Dates of searches", "auto"),
    ("14", "Peer review", "manual"),
    ("15", "Total records", "auto"),
    ("16", "Deduplication", "auto"),
]

PRISMA_TEMPLATE = {
    "_comment": "Manual screening stages of the PRISMA 2020 flow. Fill in the "
                "integers and re-run report.py; null = not yet done. "
                "excluded_reasons maps a reason to a count. The other_* keys are "
                "the right-hand column (records identified via other methods).",
    "records_screened": None,
    "records_excluded": None,
    "reports_sought": None,
    "reports_not_retrieved": None,
    "reports_assessed": None,
    "excluded_reasons": {},
    "other_title_excluded": None,
    "other_sought": None,
    "other_not_retrieved": None,
    "other_assessed": None,
    "other_excluded_reasons": {},
    "studies_included": None,
    "reports_included": None,
    "citation_searching": "",
    "other_methods": "",
    "prior_work": "",
    "peer_review": "",
    "search_filters": "",
}


# ---------------------------------------------------------------------------
# Loading: one run, or a research directory
# ---------------------------------------------------------------------------

def _json(path: Path, default, required=False):
    if _project:
        return _project.read_json(path, default, required=required, provider_records=isinstance(default, list))
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, type(default)):
            raise ValueError(f"expected {type(default).__name__}")
        if isinstance(default, list):   # Standalone reader for automatic run records.
            for row in value:
                cited = row.get("cited_by")
                if type(cited) is int and cited < 0:
                    row.update(reported_cited_by=cited, cited_by=None)
        return value
    except FileNotFoundError:
        if not required:
            return default
        raise ValueError(f"missing archive file: {path}") from None
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: {e}") from e


def _validate_meta(run, meta):
    path = run / "meta.json"
    for key in ("backends", "blocks"):
        if key in meta and (not isinstance(meta[key], list) or not all(isinstance(s, str) for s in meta[key])):
            raise ValueError(f"{path}: invalid {key}")
    for key in ("run_id", "started", "stamp"):
        if key in meta and not isinstance(meta[key], str):
            raise ValueError(f"{path}: invalid {key}")
    for key in ("counts_only", "keep_junk", "pdfs", "interrupted", "checked_repeated_pages", "exploratory"):
        if key in meta and not isinstance(meta[key], bool):
            raise ValueError(f"{path}: invalid {key}")
    if "limit" in meta and (type(meta["limit"]) is not int or meta["limit"] < 0):
        raise ValueError(f"{path}: invalid limit")
    config = meta.get("backend_config", {})
    if not isinstance(config, dict) or not all(isinstance(entry, dict) for entry in config.values()):
        raise ValueError(f"{path}: invalid backend_config")
    acquisition = meta.get("acquisition", {})
    if not isinstance(acquisition, dict) or any(
            not isinstance(calls, dict) or not all(isinstance(call, dict) for call in calls.values())
            for calls in acquisition.values()):
        raise ValueError(f"{path}: invalid acquisition settings")
    for calls in acquisition.values():
        for call in calls.values():
            for key in ("effective_limit", "requested_limit", "reported_hits"):
                if call.get(key) is not None and (type(call[key]) is not int or call[key] < 0):
                    raise ValueError(f"{path}: invalid acquisition {key}")


def _run_map(run, name, modern):
    path = run / (name + ".json")
    value = _json(path, {}, required=modern or name == "counts")
    for block, entries in value.items():
        if not isinstance(entries, dict):
            raise ValueError(f"{path}: expected an object for {block}")
        if name == "queries" and not all(isinstance(q, str) for q in entries.values()):
            raise ValueError(f"{path}: invalid query for {block}")
        if name == "blocks":
            groups = entries.get("groups", [])
            if (not isinstance(groups, list) or any(not isinstance(group, list)
                    or any(not isinstance(term, str) for term in group) for group in groups)):
                raise ValueError(f"{path}: invalid query groups for {block}")
        if name == "counts" and any(v not in ("ERR", None) and
                (type(v) is not int or v < 0) for v in entries.values()):
            raise ValueError(f"{path}: invalid provider count for {block}")
        if name == "errors" and not all(isinstance(e, dict) for e in entries.values()):
            raise ValueError(f"{path}: invalid provider error for {block}")
    return value


def _run_junk(run, meta):
    expected = meta.get("junk_count")
    path = run / "junk.json"
    rows = _json(path, [], required=bool(expected))
    if expected is not None and len(rows) != expected:
        raise ValueError(f"{path}: expected {expected} records, read {len(rows)}")
    if _project:
        _project.tag_occurrences(rows, run.name + "/junk")
    return rows


def _run_oa(run, meta):
    path = run / "oa.json"
    data = _json(path, {}, required=bool(meta.get("archive_version") and meta.get("pdfs")))
    if (path.exists() or data) and (any(type(data.get(key)) is not int or data[key] < 0 for key in ("dois", "resolved", "open"))
                 or not isinstance(data.get("unresolved"), dict)
                 or not all(isinstance(v, dict) for v in data["unresolved"].values())):
        raise ValueError(f"{path}: invalid open-access lookup summary")
    return data


def _screening(path, *, project=False):
    form = _json(path, {})
    members = form.get("members")
    if project and members is not None:
        if (not isinstance(members, list)
                or not all(isinstance(m, str) and re.fullmatch(r"(?:runs|manual)/[^./][^/]*", m) for m in members)
                or len(set(members)) != len(members)):
            raise ValueError(f"{path}: members must be a list of distinct runs/<id> or manual/<id> entries")
    for key, default in PRISMA_TEMPLATE.items():
        value = form.get(key)
        if value is None:
            continue
        if isinstance(default, dict):
            valid = isinstance(value, dict) and all(type(n) is int and n >= 0 for n in value.values())
        elif default is None:
            valid = type(value) is int and value >= 0
        else:
            valid = isinstance(value, str)
        if not valid:
            raise ValueError(f"{path}: invalid screening entry {key}")
    return form


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _screening_sources(d):
    name = Path(d["prisma_file"]).name
    history = (d.get("project") or {}).get("history", ())
    if any(e["action"] in ("screen-title", "screen-fulltext", "aggregate", "reconcile", "study")
           for e in history):
        return name + ", project.json"
    return name


def _screening_evidence(d, s=None):
    """Keep supplied figures intact on disk and flag contradictory stages in the draft."""
    observed = {} if d.get("screening_scoped") else d["prisma"]
    # Empty reason maps in blank forms are placeholders. A completed record
    # ledger or attributed aggregate can independently establish zero.
    usable = {k: v for k, v in observed.items() if not (k.endswith("excluded_reasons") and v == {})}
    conflicts = []
    if (d.get("project") or {}).get("_history_error"):
        return {}, []
    if _review and d.get("project"):
        if s is None:
            s = stats(d)
        usable, conflicts = _review.screening_evidence(d, s, observed)
    if not usable:
        return usable, conflicts
    if s is None:
        s = stats(d)

    def bound(field, label, maximum):
        supplied = usable.get(field)
        value = sum(supplied.values()) if isinstance(supplied, dict) else supplied
        if value is not None and maximum is not None and value > maximum:
            conflicts.append(f"{field}={value} > {label}={maximum}")
            usable.pop(field)

    def minimum(*values):
        return min((v for v in values if v is not None), default=None)

    db = s["db_to_screen"]
    bound("records_screened", "database_records_available", db)
    screened = minimum(db, usable.get("records_screened"))
    bound("records_excluded", "records_screened", screened)
    bound("other_title_excluded", "other_only", s["other_only"])
    include_limits = []
    for prefix, available, title_excluded, reasons, active in (
            ("reports_", screened, "records_excluded", "excluded_reasons", s["db_backends"] or db is None),
            ("other_", s["other_only"], "other_title_excluded", "other_excluded_reasons",
             s["other_by"] or s["n_other"] is None)):
        if available is not None:
            available -= usable.get(title_excluded) or 0
        sought, missing, assessed = (prefix + stage for stage in ("sought", "not_retrieved", "assessed"))
        # Check the submitted subtraction as well as each upstream bound.
        if all(usable.get(k) is not None for k in (sought, missing, assessed)):
            if usable[assessed] + usable[missing] > usable[sought]:
                conflicts.append(f"{assessed}={usable[assessed]} + {missing}={usable[missing]} > {sought}={usable[sought]}")
                usable.pop(assessed)
        bound(sought, "eligible", available)
        limit = minimum(available, usable.get(sought))
        bound(missing, sought, limit)
        if limit is not None:
            limit -= usable.get(missing) or 0
        bound(assessed, "available for assessment", limit)
        limit = minimum(limit, usable.get(assessed))
        bound(reasons, assessed, limit)
        if active:
            include_limits.append(None if limit is None else limit - sum((usable.get(reasons) or {}).values()))
    if all(v is not None for v in include_limits):
        bound("reports_included", "eligible after full-text exclusions", sum(include_limits))
    if usable.get("reports_included") == 0 or (all(v is not None for v in include_limits) and sum(include_limits) == 0):
        bound("studies_included", "zero included reports", 0)
    return usable, conflicts


def _history(outdir: Path, run=None) -> list | None:
    path = Path(outdir) / "counts_history.csv"
    try:
        if not path.exists():
            return None
        if hasattr(_lib, "read_history") and (run is None or hasattr(_lib, "dated_history")):
            rows = _lib.read_history(path)
            return _lib.dated_history(run, rows) if run is not None else rows
        with path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            fields = ["timestamp", "block", "backend", "count"]
            if reader.fieldnames not in (fields, fields + ["run_id"]):
                raise ValueError("unrecognized history header")
            rows = []
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"wrong number of fields on line {reader.line_num}")
                rows.append(dict(row, run_id=row.get("run_id") or row["timestamp"]))
            if run is not None:
                current, known, _, _ = _standalone_clock(run)
                sources = {}
                for row in rows:
                    ident = row["run_id"]
                    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}(?:-[0-9a-fA-F-]{36})?", ident):
                        raise ValueError("invalid count-history run ID")
                    if ident not in sources:
                        sources[ident] = _standalone_clock(run.parent / ident)
                    key, prior_known, pilot, retry = sources[ident]
                    earlier, uncertain = key < current, False
                    if known != prior_known:
                        distance = datetime.fromisoformat(current) - datetime.fromisoformat(key)
                        earlier, uncertain = distance.total_seconds() >= 86400, abs(distance.total_seconds()) < 86400
                    row.update(acquisition_order=key, known_instant=prior_known, earlier=earlier,
                               uncertain_order=uncertain, exploratory=pilot, retry_of=retry)
            return rows
    except (OSError, ValueError, csv.Error) as e:
        print(f"Historical comparisons unavailable for {path}: {e}", file=sys.stderr)
        return None


def _archived_references(rows, omitted, replay_ids=()):
    """Separate clearly blank normalized rows in older archives from sparse references."""
    kept = []
    for row in rows:
        if row.get("occurrence_id") in replay_ids:
            continue
        if (any(str(row.get(k) or "").strip() for k in ("title", "doi", "year", "journal", "url", "abstract", "issn"))
                or any(a.strip() for a in row.get("authors") or [])):
            kept.append(row)
        else:
            omitted[row.get("block", ""), row.get("backend", "")] += 1
    return kept


def _check_archived_records(counts, errors, records, omitted, replays, acquisition):
    """Flag contradictory and empty older rows before applying block aliases."""
    def add_issue(block, backend, kind, message):
        error = errors.setdefault(block, {}).setdefault(backend, {})
        error.setdefault("kind", kind)
        error["message"] = " ".join(filter(None, [error.get("message"), message]))

    received = Counter((r.get("block"), r.get("backend")) for r in records)
    received.update(omitted)
    for (block, backend), rows in received.items():
        if not block or not backend:
            continue
        calls = counts.setdefault(block, {})
        if backend not in calls:
            calls[backend] = None
            add_issue(block, backend, "missing_count", "Retrieved rows have no archived hit observation.")
        elif calls[backend] == 0 and errors.get(block, {}).get(backend, {}).get("kind") != "count_mismatch":
            add_issue(block, backend, "count_mismatch",
                      f"Provider reported 0 hits despite archived retrievals (n = {rows}).")
        known = calls.get(backend)
        estimated = acquisition.get(block, {}).get(backend, {}).get("hit_count_kind") == "estimate"
        if type(known) is int and known < rows and not estimated:
            if known:
                add_issue(block, backend, "count_mismatch", f"Provider reported {known} hits for {rows} acquired rows.")
            errors[block][backend]["coverage_mismatch"] = True
    for (block, backend), n in omitted.items():
        add_issue(block, backend, "malformed", f"Archived rows with no bibliographic fields omitted (n = {n}).")
    for (block, backend), message in replays.items():
        add_issue(block, backend, "repeated_page", message)


def _archived_replays(run, meta, records, junk):
    if hasattr(_lib, "archived_replays"):
        return _lib.archived_replays(run, meta, records, junk)
    return set(), {}


def _count_mismatch(error):
    return error.get("kind") == "count_mismatch" or bool(error.get("coverage_mismatch"))


def _completed_zero_probe(meta, block, backend, error, state):
    """Check a reported zero against the outcome of that counts-only call."""
    if error is not None:
        return False
    call = meta.get("acquisition", {}).get(block, {}).get(backend)
    if call is None:
        # Older archives can lack per-call outcomes and even a final state.
        status = state or meta.get("status")
        return status in (None, "complete") and not meta.get("interrupted")
    return (call.get("stop_reason") == "counts_only"
            and all(type(call.get(k)) is int and call[k] == 0 for k in ("reported_hits", "retrieved", "retained")))


def _run_probes(meta, counts, errors, state=None):
    if not meta.get("counts_only"):
        return set()
    return {(block, backend) for block, calls in counts.items() for backend, value in calls.items()
            if _int(value) != 0 or not _completed_zero_probe(
                meta, block, backend, errors.get(block, {}).get(backend), state)}


def load_run(run: Path, *, with_context=True) -> dict:
    """Everything the report needs, read from one archived run directory.
    Runs made before meta.json existed still load; missing pieces degrade."""
    run = Path(run)
    if _project and not _project.run_ready(run):
        raise ValueError(f"{run}: acquisition has not finalized")
    state = _json(run / "state.json", {})
    if state and state.get("status") not in ("complete", "partial"):
        raise ValueError(f"{run / 'state.json'}: acquisition has not finalized")
    modern = bool(state)
    meta = _json(run / "meta.json", {}, required=modern)
    _validate_meta(run, meta)
    counts = _run_map(run, "counts", modern)
    errors = _run_map(run, "errors", modern)
    queries = _run_map(run, "queries", modern)
    blocks = _run_map(run, "blocks", modern)
    uniq = _json(run / "all_records.json", [], required=modern)
    junk = _run_junk(run, meta)
    prisma = _screening(run / "prisma.json") if with_context else {}
    raw = {}
    if _project:
        member = {"path": run, "id": run.name, "kind": "run", "meta": meta,
                  "date": meta.get("started") or _project._stamp_to_date(run.name)}
        for r in _project.member_records(member):
            r["_member_kind"] = "run"
            raw.setdefault(f"{r['block']}_{r['backend']}", []).append(r)
        if uniq and not raw:
            raise ValueError(f"{run / 'records'}: missing raw records for the archived bibliography")
    else:
        for f in sorted((run / "records").glob("*.json")):
            raw[f.stem] = _json(f, [])
            for index, row in enumerate(raw[f.stem]):
                row["_member_kind"] = "run"
                if not row.get("member"):
                    row["member"] = run.name
                if not row.get("occurrence_id"):
                    row["occurrence_id"] = f"{run.name}/{f.stem}/{index}"
                row.setdefault("block", f.stem.rsplit("_", 1)[0])
                row.setdefault("backend", f.stem.rsplit("_", 1)[-1])
        _standalone_legacy_oa(raw, uniq, run.name)
        if raw and not (run / "all_records.json").exists():
            raise ValueError(f"{run}: missing all_records.json")
    omitted = Counter()
    replay_ids, replays = _archived_replays(run, meta, chain.from_iterable(raw.values()), junk)
    raw = {stem: _archived_references(rows, omitted, replay_ids) for stem, rows in raw.items()}
    junk = _archived_references(junk, omitted, replay_ids)
    uniq = (_project.merge(chain.from_iterable(raw.values())) if _project
            else _archived_references(uniq, Counter(), replay_ids))
    _check_archived_records(counts, errors, chain(chain.from_iterable(raw.values()), junk), omitted, replays,
                            meta.get("acquisition", {}))
    if replays:
        state["status"] = "partial"
    log = (run / "run.log").read_text(encoding="utf-8", errors="replace") \
        if with_context and (run / "run.log").exists() else ""
    outdir = run.parent.parent
    if "started" not in meta:
        m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})", run.name.partition("-")[0])
        meta["started"] = "{}-{}-{} {}:{}:{}".format(*m.groups()) if m else run.name
    block_names = meta.get("blocks") or list(counts)
    backends = meta.get("backends") or sorted({b for c in counts.values() for b in c})
    # A declared pair absent from an interrupted legacy archive has no measured total.
    for n in meta.get("blocks", []):
        for b in meta.get("backends", []):
            if counts.setdefault(n, {}).get(b) is None:
                counts[n][b] = "ERR"
    for r in uniq:
        r.setdefault("found_by", [r.get("backend", "?")])
    return {"run": run, "stamp": meta.get("run_id") or meta.get("stamp") or run.name, "meta": meta,
            "nonempty_or_unknown_probes": _run_probes(meta, counts, errors, state.get("status")),
            "counts": counts, "errors": errors, "state": state.get("status"), "oa": _run_oa(run, meta), "queries": queries, "blocks": blocks,
            "block_names": block_names, "backends": backends,
            "unique": uniq, "raw": raw, "junk": junk, "prisma": prisma,
            "log": log, "history": _history(outdir, run) if with_context else None, "project": None, "members": [],
            "journals": _journals.load_store(outdir) if with_context and _journals else {},
            "prisma_file": run / "prisma.json", "outdir": outdir, "filters": {}}


def _import_batches(member, records):
    """Scope byte-identical exports to the same acquisition."""
    search_id = member.get("source", {}).get("search_id") or member["id"]
    inputs = member.get("verified_inputs", [])
    if inputs and sum(item["n_records"] for item in inputs) == len(records):
        batches, offset = [], 0
        for item in inputs:
            end = offset + item["n_records"]
            batches.append(((search_id, item["sha256"], item["kind"]), records[offset:end]))
            offset = end
        return batches
    # Legacy files without corroborating evidence remain independent.
    return [(None, records)]


def _add_manual_rows(member, seen, raw, backends=None, blocks=None):
    backend = _manual_backend(member)
    by_block = Counter()
    for export, rows in member["batches"]:
        for index, row in enumerate(rows):
            block = row.get("block") or "MANUAL"
            if (backends is not None and backend not in backends) or (blocks is not None and block not in blocks):
                continue
            if export is not None:
                key = (export, index)
                if key in seen:
                    continue
                seen.add(key)
            by_block[block] += 1
            raw.setdefault(f"{member['id']}/{block}_{backend}", []).append(row)
    return by_block


def _import_count_issues(members):
    """Compare observations and exported rows only within their linked search."""
    observations, exports = defaultdict(dict), defaultdict(dict)
    for member in members:
        if member["kind"] == "manual" and member.get("method") == "database":
            source = member["source"]
            hits = source.get("reported_hits")
            search = source.get("search_id") or member["id"]
            if hits is not None:
                observations[search][member["id"]] = hits
            rows = source.get("n_records", member.get("n_records"))
            if rows:
                exports[search][member["id"]] = rows
    issues = {}
    for search, counts in observations.items():
        conflict = len(set(counts.values())) > 1
        rows = exports.get(search) if 0 in counts.values() else None
        if conflict or rows:
            issues[search] = {"counts": counts, "conflict": conflict, "rows": rows}
    return issues


def _manual_selection(d, backends=None, blocks=None):
    """Re-credit repeated exports and operator counts within the selected view."""
    raw = d["raw"]
    counts = {n: dict(c) for n, c in d["automated_counts"].items()}
    seen, searches, issues = set(), {}, {}
    allocations = {}
    acquired_per_search = Counter()
    for m in d["members"]:
        if m["kind"] != "manual" or "manifest" in m.get("damage", {}):
            continue
        backend, src = _manual_backend(m), m["source"]
        by_block = _add_manual_rows(m, seen, raw, backends, blocks)
        m["n_records"] = sum(by_block.values())
        m["identified_by_block"] = by_block
        if m.get("method") != "database":
            continue

        # An export demonstrates how many rows were received. Only a recorded
        # database hit count establishes how many records the search identified.
        m["identified_by_block"] = {}
        block = src.get("block") or "MANUAL"
        block = d["resolved_block_aliases"].get(block, block)
        if backends is not None and backend not in backends:
            continue
        search = src.get("search_id") or m["id"]
        value = src.get("reported_hits")
        acquired_per_search[search] += m["n_records"]
        row_blocks = {r.get("block") or "MANUAL" for _, batch in m["batches"] for r in batch}
        if row_blocks - {block} and (blocks is None or block in blocks or by_block):
            allocations[m["id"]] = (block, sorted(row_blocks))
        issue = d["search_count_issues"].get(search)
        if blocks is not None and block not in blocks:
            # Records may carry their own block labels inside a larger export.
            m["identified_by_block"] = dict.fromkeys(by_block)
        elif issue and issue["conflict"]:
            m["identified_by_block"][block] = None
        elif search not in searches or (searches[search][2] is None and value is not None):
            searches[search] = (m, block, value)
        if issue and (blocks is None or block in blocks or by_block):
            issues[search] = issue

    for m, block, value in searches.values():
        m["identified_by_block"][block] = value
    manual_known = defaultdict(Counter)
    for m in d["members"]:
        if m["kind"] != "manual" or "manifest" in m.get("damage", {}):
            continue
        backend = _manual_backend(m)
        for block, value in m["identified_by_block"].items():
            totals = counts.setdefault(block, {})
            previous = totals.get(backend, 0)
            if m.get("method") == "database" and value is not None:
                manual_known[block][backend] += value
            totals[backend] = None if value is None or previous is None else previous + value
    d["manual_surpluses"] = {search: (hits, acquired_per_search[search])
                             for search, (_, _, hits) in searches.items()
                             if hits and acquired_per_search[search] > hits}
    d["unallocated_blocks"] = allocations
    d["manual_known_counts"] = manual_known
    d["visible_count_issues"] = issues
    d["counts"] = counts


def _manual_backend(member):
    return "manual:" + (member.get("source", {}).get("name") or member["id"])


def _extra_members(files, reserved=()):
    """Report-only inputs have their own occurrence and source identity."""
    date = time.strftime("%Y-%m-%d %H:%M:%S")
    used = set(reserved)
    for file in files or []:
        path = Path(file).resolve()
        ident = path.stem
        suffix = 1
        while ident in used:
            suffix += 1
            ident = f"{path.stem} ({suffix})"
        used.add(ident)
        content, kind, recs = _project._parse_input(path, "auto")
        _project.tag_occurrences(recs, ident + "/" + str(path))
        for r in recs:
            r.update(block=r.get("block") or "MANUAL", backend="manual:" + ident,
                     member=ident, member_date=date, _member_kind="manual")
        yield {"id": ident, "kind": "manual", "path": path, "date": date,
               "label": "given on the command line (not stored)", "method": "other",
               "source": {"origin": str(path), "method": "other"}, "_records": recs,
               "_input_bytes": content, "_input_kind": kind}


def _project_unique(records, provenance):
    """Merge the selected copies, then attach their archived discovery evidence."""
    unique = _project.merge(records, record_key=_key)
    for r in unique:
        evidence = provenance[_key(r)]
        r["found_by"] = list(evidence["found_by"])
        r["first_seen"] = evidence["first_seen"]
        r.pop("first_seen_at", None)
        if evidence.get("first_seen_at"):
            r["first_seen_at"] = evidence["first_seen_at"]
    return unique


def _check_retry_id(ident):
    if not isinstance(ident, str) or not re.fullmatch(
            r"[0-9]{8}T[0-9]{6}(?:-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})?", ident):
        raise ValueError("invalid retry archive ID")
    datetime.strptime(ident[:15], "%Y%m%dT%H%M%S")


def _retry_meta(run):
    if run.parent.is_symlink() or run.is_symlink() or (run / "meta.json").is_symlink():
        raise ValueError("linked retry archive")
    return _json(run / "meta.json", {}, required=True)


def _retry_signature(run, meta, statuses):
    _check_retry_id(run.name)
    files = ("meta.json", "state.json", "backends.json", "queries.json")
    if run.is_symlink() or run.parent.is_symlink() or any((run / name).is_symlink() for name in files):
        raise ValueError("linked archive evidence")
    if (meta.get("run_id") != run.name or meta.get("archive_version") != 2
            or type(meta.get("junk_count")) is not int or meta["junk_count"] < 0
            or _json(run / "state.json", {}, required=True).get("status") not in statuses):
        raise ValueError("missing finalized retry evidence")
    _validate_meta(run, meta)
    queries = _run_map(run, "queries", True)
    definitions = _json(run / "backends.json", {}, required=True)
    for field, expected in (("blocks", queries), ("backends", definitions)):
        selected = meta.get(field, [])
        if not expected or len(selected) != len(expected) or set(selected) != set(expected):
            raise ValueError("inconsistent block or provider selection")
    if any(set(calls) != set(definitions) for calls in queries.values()):
        raise ValueError("inconsistent provider selection in saved queries")
    if any(key not in meta for key in ("counts_only", "keep_junk", "limit")):
        raise ValueError("incomplete retry configuration")
    settings = {"counts_only": meta["counts_only"], "keep_junk": meta["keep_junk"],
                "limit": 0 if meta["counts_only"] else meta["limit"]}
    return queries, definitions, settings, meta.get("exploratory", False)


def _standalone_retry_lineage(run, meta, signature):
    """Verify partial ancestors from disk when ordering lacks an acquisition helper."""
    root = meta.get("search_id")
    seen = {run.name}
    while "retry_of" in meta:
        ident = meta["retry_of"]
        _check_retry_id(ident)
        if ident in seen:
            raise ValueError("cyclic retry ID")
        seen.add(ident)
        run = run.parent / ident
        meta = _retry_meta(run)
        if _retry_signature(run, meta, ("partial",)) != signature or meta.get("search_id", ident) != root:
            raise ValueError("inconsistent partial retry ancestor")
    if run.name != root:
        raise ValueError("inconsistent retry root")
    return root, len(seen) - 1


def _verified_retry(run, meta, *, ordering=False):
    if not meta.get("retry_of"):
        raise ValueError("invalid or unsupported retry metadata")
    signature = _retry_signature(run, meta, ("partial", "complete"))
    queries, definitions, settings, child_pilot = signature
    if hasattr(_lib, "_verified_retry_lineage"):
        root, pilot, depth = _lib._verified_retry_lineage(run.parent, meta["retry_of"], queries=queries,
                                                         definitions=definitions, settings=settings)
    elif ordering:
        return _standalone_retry_lineage(run, meta, signature)
    elif hasattr(_lib, "retry_lineage"):
        # Older companions can establish the aggregation root without returning depth.
        root, pilot = _lib.retry_lineage(run.parent, meta["retry_of"], queries=queries,
                                        definitions=definitions, settings=settings)
        depth = None
    else:
        raise ValueError("acquisition companion required to verify a retry family")
    if root != meta.get("search_id") or pilot != child_pilot:
        raise ValueError("inconsistent search ID or exploratory designation")
    return root, depth


def _tied_run_orders(clocks):
    """Use the complete verified lineage depth only as a secondary clock key."""
    frequency = Counter(clock for clock, _ in clocks.values())
    orders = {}
    for run, (clock, parent) in clocks.items():
        if not parent or frequency[clock] < 2:
            continue
        try:
            meta = _retry_meta(run)
            if meta.get("retry_of") != parent:
                raise ValueError("retry metadata disagrees with the observed parent")
            _, depth = _verified_retry(run, meta, ordering=True)
            orders[run] = depth
        except (OSError, ValueError) as error:
            print(f"Unverified equal-time dependency for {run}: {error}", file=sys.stderr)
    return orders


def _retry_families(archive):
    """Accept a link only when the child and each archived ancestor describe the same search."""
    roots = {}
    for m in archive:
        if m["kind"] != "run":
            continue
        meta = m["meta"]
        ident = m["id"]
        if "retry_of" not in meta and meta.get("search_id", ident) == ident:
            continue
        try:
            root, _ = _verified_retry(m["path"], meta)
            roots[ident] = roots[root] = root
            m["retry_root"] = root
        except (ValueError, OSError) as error:
            m["retry_error"] = str(error)
    return roots


def _link_attempt_rows(calls):
    """Give corroborated copies in different attempts a shared retrieval identity.

    The ordinal is within one identified provider record in one attempt. It keeps
    genuine duplicate rows without relying on result positions across attempts.
    """
    conflicts = {}
    for call, observations in calls.items():
        native_ids, dois = defaultdict(set), defaultdict(set)
        entries = []
        for row, member in observations:
            native = row.get("provider_record_id")
            if not isinstance(native, str) or "[redacted]" in native.casefold():
                native = ""
            native = native.strip()
            key = _project.rec_key(row)
            reliable = key and not key.startswith("occurrence:") and "[redacted]" not in key
            if native and reliable:
                native_ids[key].add(native)
                if row.get("doi"):
                    dois[native].add(key)
            entries.append((row, member, native, key, reliable))
        ranks, slots = Counter(), defaultdict(list)
        for row, member, native, key, reliable in entries:
            candidates = native_ids.get(key, ())
            if not native and reliable and len(candidates) == 1:
                native = next(iter(candidates))
            if native and len(dois[native]) > 1:
                conflicts[call, native] = sorted(dois[native])
                # A reused provider ID cannot resolve which distinct work a
                # DOI-less copy describes. Keep such occurrences independent.
                if not row.get("doi") or not reliable:
                    continue
                identity = ("native+doi", native, key)
            elif native:
                identity = ("native", native)
            elif reliable and not candidates:
                identity = ("reference", key)
            else:
                continue
            index = (member["id"], identity)
            slot = (call, identity, ranks[index])
            ranks[index] += 1
            slots[slot].append((row, key))
        for slot, copies in slots.items():
            if len(copies) < 2:
                continue
            # Prefer a DOI, then a corroborated byline, then the first occurrence.
            canonical = min((key for _, key in copies),
                            key=lambda k: (k.startswith("occurrence:"), k.startswith("bibliography:")))
            for row, _ in copies:
                row["_retry_slot"] = slot
                row["_retry_reference"] = canonical
    return conflicts


def _note_discovery(provenance, row, member, order, duplicate_map):
    key = _key(row)
    if key in duplicate_map:
        key = row["_review_reference"] = duplicate_map[key]
    if not key:
        return
    evidence = provenance.setdefault(key, {"found_by": {}})
    if "first_order" not in evidence or order < evidence["first_order"]:
        evidence.update(first_order=order, first_seen=member["date"], first_member=(member["kind"], member["id"]))
        if member.get("recorded_at"):
            evidence["first_seen_at"] = member["recorded_at"]
    tags = row.get("found_by") or [f"{row.get('backend', '?')}@{member['id']}"]
    for tag in tags:
        evidence["found_by"][tag] = min(order, evidence["found_by"].get(tag, order))


def _draft_read(member, section, read, fallback, *args, **kwargs):
    """Record the failed evidence independently of other files in this member."""
    try:
        return read(*args, **kwargs)
    except (OSError, ValueError) as error:
        member.setdefault("damage", {}).setdefault(section, []).append(str(error))
        return fallback


def _scope_names(values, expected, shape, *, complete):
    if not isinstance(values, shape) or not all(isinstance(v, str) for v in values):
        return False
    keys = set(values)
    return len(keys) == len(values) and (keys == expected if complete else keys <= expected)


def _scope_calls(calls, blocks, backends, *, complete):
    """A query matrix declares every pair. An attempted-call map can omit unstarted calls."""
    return (_scope_names(calls, blocks, dict, complete=complete)
            and all(_scope_names(row, backends, dict, complete=complete) for row in calls.values()))


def _matches_run_declarations(saved, blocks, backends, stems):
    for field, names, shape, complete in (
            ("blocks", blocks, list, True), ("backends", backends, list, True),
            ("effective_limits", backends, dict, True), ("backend_config", backends, dict, True),
            ("pdf_blocks", blocks, list, False), ("record_files", {s + ".json" for s in stems}, dict, False)):
        if field in saved and not _scope_names(saved[field], names, shape, complete=complete):
            return False
    last = saved.get("last_started")
    if last is not None and not (isinstance(last, list) and len(last) == 2 and all(isinstance(k, str) for k in last)
                                 and last[0] in blocks and last[1] in backends):
        return False
    inputs = saved.get("inputs", {})
    if not isinstance(inputs, dict):
        return False
    for field, names in (("blocks", blocks), ("backends", backends)):
        if field in inputs and not _scope_names(inputs[field], names, dict, complete=True):
            return False
    return (("queries" not in inputs or _scope_calls(inputs["queries"], blocks, backends, complete=True))
            and _scope_calls(saved.get("acquisition", {}), blocks, backends, complete=False))


def _stored_call_scope(run, stems, blocks, backends):
    """Compare saved call identifiers and normalized row labels with the planned pairs."""
    def matches(row, block_names, backend_names):
        return (isinstance(row, dict)
                and ("block" not in row or isinstance(row["block"], str) and row["block"] in block_names)
                and ("backend" not in row or isinstance(row["backend"], str) and row["backend"] in backend_names))

    member_suffix = "@" + run.name
    for name in ("junk", "all_records"):
        for row in _json(run / (name + ".json"), []):
            if (not matches(row, blocks, backends)
                    or "blocks" in row and not _scope_names(row["blocks"], blocks, list, complete=False)):
                return False
            # Tags carry no block. Either identifier may contain "@", so match the known member in full.
            for tag in row.get("found_by") or ():
                if tag.endswith(member_suffix) and tag.removesuffix(member_suffix) not in backends:
                    return False
    exports = run / "ris"
    if exports.exists() and any(file.is_symlink() or file.stem not in stems
                                for file in exports.iterdir() if file.suffix == ".ris"):
        return False
    records = run / "records"
    for file in records.iterdir() if records.exists() else ():
        if file.suffix != ".json":
            continue
        if file.is_symlink() or file.stem not in stems:
            return False
        block, backend = stems[file.stem]
        if not all(matches(row, {block}, {backend}) for row in _json(file, [], required=True)):
            return False
    pages = run / "pages"
    for folder in pages.iterdir() if pages.exists() else ():
        if folder.is_symlink() or not folder.is_dir() or folder.name not in stems:
            return False
        block, backend = stems[folder.name]
        for file in folder.iterdir():
            if file.suffix != ".json":
                continue
            if file.is_symlink():
                return False
            page = _json(file, {}, required=True)
            rows = page.get("rows", [])
            if (not matches(page, {block}, {backend}) or not isinstance(rows, list)
                    or not all(matches(row, {block}, {backend}) for row in rows)):
                return False
    return True


def _corroborated_run_scope(run):
    """Certify disjoint calls only if the plan and all surviving scope projections agree."""
    names = ("meta", "state", "blocks", "backends", "queries", "counts", "acquisition", "errors", "junk", "all_records", "oa")
    projections = ["records", "pages", "ris"] + [name + ".json" for name in names]
    if run.is_symlink() or any((run / name).is_symlink() for name in projections):
        return None
    # Manifest damage can coexist with independent plan files. Use every readable
    # declaration from the manifest, without supplying any missing settings.
    try:
        meta = _json(run / "meta.json", {})
    except (OSError, ValueError):
        meta = {}
    try:
        block_map = _run_map(run, "blocks", True)
        definitions = _json(run / "backends.json", {}, required=True)
        blocks, backends = set(block_map), set(definitions)
        queries = _run_map(run, "queries", True)
        counts = _run_map(run, "counts", True)
        if (not blocks or not backends or not all(isinstance(config, dict) for config in definitions.values())
                or not _scope_calls(queries, blocks, backends, complete=True)
                or not _scope_calls(counts, blocks, backends, complete=True)
                or not all(query.strip() for row in queries.values() for query in row.values())):
            return None
        stems = {f"{block}_{backend}": (block, backend) for block in block_map for backend in definitions}
        state = _json(run / "state.json", {})
        if len(stems) != len(blocks) * len(backends) or not all(
                _matches_run_declarations(saved, blocks, backends, stems) for saved in (state, meta)):
            return None
        for name in ("errors", "acquisition"):
            if not _scope_calls(_run_map(run, name, False), blocks, backends, complete=False):
                return None
        oa = _json(run / "oa.json", {})
        if ("blocks" in oa and not _scope_names(oa["blocks"], blocks, list, complete=False)
                or not _stored_call_scope(run, stems, blocks, backends)):
            return None
    except (OSError, ValueError, RecursionError):
        return None
    return [list(pair) for pair in stems.values()]


def _scope_overlaps(member, blocks, backends, aliases):
    if "archived_call_scope" not in member:
        return True
    if blocks == [] or backends == []:
        return False
    scope = member["archived_call_scope"]
    return scope is None or any((blocks is None or aliases.get(block, block) in blocks)
                                and (backends is None or backend in backends) for block, backend in scope)


def _missing_records(member, blocks=None, backends=None, aliases=None):
    damage = member.get("damage", {})
    if "manifest" in damage:
        return _scope_overlaps(member, blocks, backends, aliases or {})
    if "records" not in damage:
        return False
    if member["kind"] == "manual" and backends and _manual_backend(member) not in backends:
        return False
    pairs = member.get("damaged_pairs")
    return (pairs is None or any((not blocks or block in blocks) and (not backends or backend in backends)
                                 for block, backend in pairs))


def _member_population(m, aliases):
    unreadable_stems = []
    replays = {}
    if "_records" in m:
        recs = m["_records"]
    else:
        problems = []
        recs = _draft_read(m, "records", _project.member_records, [], m,
                           aliases if m["kind"] == "manual" else None, problems=problems)
        if problems:
            issues = m.setdefault("damage", {}).setdefault("records", [])
            whole_member = bool(issues)
            issues.extend(dict.fromkeys(msg for msg, _ in problems))
            if not whole_member:
                unreadable_stems = [stem for _, stem in problems]
    dropped = (_draft_read(m, "junk", _run_junk, [], m["path"], m["meta"])
               if m["kind"] == "run" else [])
    omitted = Counter()
    if m["kind"] == "run":
        replay_ids, replays = _archived_replays(m["path"], m["meta"], recs, dropped)
        recs = _archived_references(recs, omitted, replay_ids)
        dropped = _archived_references(dropped, omitted, replay_ids)
    for r in chain(recs, dropped):
        r["_member_kind"] = m["kind"]
        r.pop("_retry_slot", None)
        r.pop("_retry_reference", None)
        r.pop("_review_reference", None)
    return recs, dropped, omitted, replays, unreadable_stems


def _retry_review_context(archive, retry_roots, project):
    """Resolve linked identities against the archive before applying a member filter."""
    attempt_rows = defaultdict(list)
    aliases = project["block_aliases"]
    populations = {}
    for m in archive:
        if m["kind"] == "run" and m["id"] in retry_roots:
            population = _member_population(m, aliases)
            populations[m["path"]] = population
            for row in chain(population[0], population[1]):
                call = (retry_roots[m["id"]], row.get("block"), row.get("backend"))
                attempt_rows[call].append((row, m))
    identity_conflicts = _link_attempt_rows(attempt_rows)
    review_rows = [row for rows in attempt_rows.values() for row, _ in rows]
    old_keys = {_project.rec_key(row) for row in review_rows
                if row.get("_retry_reference") and row["_retry_reference"] != _project.rec_key(row)}
    if old_keys:
        # A byline enriched in a retry may already describe a different native
        # record elsewhere in the project, even outside the report's member filter.
        for m in archive:
            if m["path"] in populations or m.get("damage", {}).get("manifest"):
                continue
            population = _member_population(m, aliases)
            populations[m["path"]] = population
            review_rows.extend(row for row in chain(population[0], population[1])
                               if row.get("provider_record_id") or _project.rec_key(row) in old_keys)
    duplicate_map, retry_aliases, ambiguous_keys = _review.retry_review_map(project, review_rows) if _review else ({}, {}, {})
    retry_record_keys = {row["occurrence_id"]: row["_retry_reference"] for row in review_rows
                         if row.get("_retry_reference") and row["_retry_reference"] != _project.rec_key(row)}
    context = {"review_mapping": duplicate_map, "retry_aliases": retry_aliases,
               "ambiguous_retry_keys": ambiguous_keys, "retry_record_keys": retry_record_keys}
    return populations, identity_conflicts, context


def _correction_ancestors(archive, selected):
    parents = {_project.member_ref(m): "manual/" + m["source"]["supersedes"] for m in archive
               if m["kind"] == "manual" and m.get("source", {}).get("supersedes")}
    result = {}
    for m in selected:
        child = _project.member_ref(m)
        seen = set()
        prior = parents.get(child)
        while prior and prior != child and prior not in seen:
            seen.add(prior)
            prior = parents.get(prior)
        if seen:
            result[child] = sorted(seen)
    return result


def _date_bounds(since, until):
    for flag, value in (("--since", since), ("--until", until)):
        if value:
            try:
                if date.fromisoformat(value).isoformat() == value:
                    continue
            except ValueError:
                pass
            raise ValueError(f"{flag} must be a valid YYYY-MM-DD date")
    if since and until and since > until:
        raise ValueError("--since must be on or before --until")


def _pending_wos(outdir, archive, aliases, since, until):
    if not (outdir / "manual_wos/counts.json").is_file():
        return []
    try:
        from wos_manual import _evidence, _from_wos_helper
    except ImportError as ex:
        raise ValueError("wos_manual.py is required to read manual_wos/counts.json") from ex
    archived = {(m["source"].get("block"), m["source"].get("acquisition_id")) for m in archive
                if m["kind"] == "manual" and _from_wos_helper(m.get("source", {}))}
    pending = []
    for block, sessions in _evidence(outdir / "manual_wos").items():
        for session in sessions:
            token = session["acquisition_id"]
            recorded = session.get("recorded_local") or session.get("recorded_at")
            stamp = _project.audit.parse_clock(recorded)
            day = stamp.date().isoformat() if stamp else ""
            zone = _project.audit.clock_zone(recorded) if day else ""
            if session.get("exploratory") or (token and (block, token) in archived):
                continue
            if day and (day < since or (until and day > until)):
                continue
            # Manual imports use this portable source name after publication.
            name = _project.manual_source_name("wos-" + block)
            pending.append({"block": aliases.get(block, block), "backend": "manual:" + name,
                            "search_id": token, "reported_hits": session["reported_hits"],
                            "search_date": session["search_date"], "recorded_day": day, "recording_zone": zone,
                            "uncertain_date_scope": bool((since or until) and not day)})
    return pending


def _selected_pending_wos(d):
    blocks, backends = d.get("record_selection", (None, None))
    return [p for p in d.get("pending_wos", ()) if (blocks is None or p["block"] in blocks)
            and (backends is None or p["backend"] in backends)]


def load_project(outdir: Path, since: str = "", until: str = "", latest: bool = False,
                 sources: str = "all", extra_records: list | None = None, *, member_refs=None) -> dict:
    """Merge every member of a research directory into the same shape
    load_run() returns, plus project/members provenance."""
    _date_bounds(since, until)
    if not _project:
        raise RuntimeError("project.py is needed for --project")
    outdir = Path(outdir)
    p = _project.load_project(outdir, allow_damaged_history=True)
    # An exclusion or narrower report view changes retrievals, but an archived
    # occurrence still establishes when the project first encountered a paper.
    archive = _project.members(outdir, dict(p, exclude=[]), draft=True)
    index = _project.member_index(_project.member_ref(m) for m in archive)
    excluded, _, project_notes = _project.member_settings(p, index)
    aliases = _project.resolved_aliases(p["block_aliases"], project_notes)
    pending_wos = []
    if sources != "auto" and not latest and member_refs is None:
        try:
            pending_wos = _pending_wos(outdir, archive, aliases, since, until)
        except (ValueError, OSError) as ex:
            project_notes.append(f"Pending Web of Science observations unavailable: {ex}")
    if until:
        # An earlier instant can have a later local date across time zones.
        # Keep it as discovery/lineage context without adding its acquisition.
        cutoff = max((_project.member_clock(m) for m in archive if m["date"][:10] <= until
                      and _project.audit.clock_zone(m.get("recorded_at")) != "timezone unknown"), default="")
        archive = [m for m in archive if m["date"][:10] <= until or
                   (_project.audit.clock_zone(m.get("recorded_at")) != "timezone unknown"
                    and _project.member_clock(m) <= cutoff)]
    retry_roots = _retry_families(archive)
    ms = [m for m in archive if _project.member_ref(m) not in excluded and (not until or m["date"][:10] <= until)]
    included = [m for m in ms if not m.get("exploratory")]
    if sources != "all":
        ms = [m for m in ms if m["kind"] == ("run" if sources == "auto" else "manual")]
    if since:
        ms = [m for m in ms if m["date"][:10] >= since or (not m["date"] and m.get("damage"))]
    exploratory = [m["path"].relative_to(outdir).as_posix() for m in ms if m.get("exploratory")]
    ms = [m for m in ms if not m.get("exploratory")]
    if latest and ms:
        ms = [m for m in ms[:-1] if not m["date"] and m.get("damage")] + ms[-1:]
    if member_refs is not None:
        wanted = set(member_refs)
        ms = [m for m in ms if m["path"].relative_to(outdir).as_posix() in wanted]
    for extra in _extra_members(extra_records, (m["id"] for m in archive)):
        date = extra["date"]
        if (since and date[:10] < since) or (until and date[:10] > until):
            continue
        ms.append(extra)
        archive.append(extra)
    correction_ancestors = _correction_ancestors(archive, ms)
    prior_members = {ref for refs in correction_ancestors.values() for ref in refs}
    historical_sources = defaultdict(list)
    raw, junk, counts, queries, blocks = {}, [], defaultdict(dict), {}, {}
    failed_calls, known_counts = [], defaultdict(Counter)
    observations = defaultdict(dict)
    earlier_hits = defaultdict(dict)
    comparison_paths = {m["path"] for m in included}
    # A selected retry can start on an earlier local calendar day than its
    # verified parent. Only that ancestor's count participates in comparison.
    earlier_attempts = {m["id"]: m for m in archive if m["kind"] == "run"}
    traced = set()
    for m in ms:
        while m.get("retry_root") and m["id"] not in traced:
            traced.add(m["id"])
            m = earlier_attempts.get(m["meta"]["retry_of"])
            if m is None:
                break
            if _project.member_ref(m) not in excluded and not m.get("exploratory"):
                comparison_paths.add(m["path"])
    retry_conflicts, retry_surpluses = {}, {}
    counts_only_searches, nonempty_or_unknown_probes = set(), set()
    uncertain_probes, resolved_probes = defaultdict(set), defaultdict(set)
    retry_acquired, credited_slots, estimated_calls = Counter(), set(), set()
    order = {m["path"]: index for index, m in enumerate(archive)}
    backends, cfg = [], {}
    limit, keep_junk, pdfs = 0, False, False
    selected_paths = {m["path"] for m in ms}
    provenance = {}
    populations, identity_conflicts, review_context = _retry_review_context(archive, retry_roots, p)
    duplicate_map = review_context["review_mapping"]
    for m in archive:
        if m.get("damage", {}).get("manifest"):
            # Its scope or finalization cannot be verified. The file diagnostic
            # and member identity still belong in a draft.
            m.update(counts={}, batches=[])
            continue
        if m["path"] in populations:
            recs, dropped, omitted, replays, unreadable_stems = populations.pop(m["path"])
        else:
            recs, dropped, omitted, replays, unreadable_stems = _member_population(m, aliases)
        ref = _project.member_ref(m)
        if ref in prior_members and ref in excluded and m.get("verified_inputs") and not m.get("damage"):
            for key in {_project.rec_key(row) for row in recs}:
                historical_sources[key].append(ref)
        for row in chain(recs, dropped):
            _note_discovery(provenance, row, m, order[m["path"]], duplicate_map)
        m["n_records"] = len(recs)
        if m["path"] not in selected_paths:
            if m["kind"] == "run" and m["id"] in retry_roots and m["path"] in comparison_paths:
                run_counts = _draft_read(m, "counts", _run_map, {}, m["path"], "counts",
                                         m["meta"].get("archive_version") == 2)
                for original, calls in run_counts.items():
                    for backend, hits in calls.items():
                        earlier_hits[retry_roots[m["id"]], original, backend][m["id"]] = _int(hits)
            continue
        if m["kind"] == "manual":
            backend = _manual_backend(m)
            if backend not in backends:
                backends.append(backend)
            for block in dict.fromkeys(r.get("block") or "MANUAL" for r in recs):
                blocks.setdefault(block, {"title": "records from manual sources", "note": "", "groups": []})
            m["batches"] = _import_batches(m, recs)
            if m["method"] == "database":
                name = m["source"].get("block") or "MANUAL"
                blocks.setdefault(aliases.get(name, name), {})
            continue
        meta = m.get("meta", {})
        try:
            _validate_meta(m["path"], meta)
        except ValueError as error:
            m.setdefault("damage", {})["configuration"] = [str(error)]
            meta = {}
            m["meta"] = meta
        limit = max(limit, meta.get("limit") or 0)
        if meta.get("counts_only"):
            counts_only_searches.add(retry_roots.get(m["id"], m["id"]))
        keep_junk = keep_junk or bool(meta.get("keep_junk"))
        pdfs = pdfs or bool(meta.get("pdfs"))
        cfg.update(meta.get("backend_config", {}))
        modern = meta.get("archive_version") == 2
        run_counts = _draft_read(m, "counts", _run_map, {}, m["path"], "counts", modern)
        if unreadable_stems:
            # Either ID can contain underscores. Resolve names against the actual
            # queried pairs; with incomplete evidence keep a conservative scope.
            declared_pairs = defaultdict(set)
            for block, calls in run_counts.items():
                for backend in calls:
                    declared_pairs[f"{block}_{backend}"].add((aliases.get(block, block), backend))
            affected = set()
            for stem in unreadable_stems:
                if stem in declared_pairs:
                    affected.update(declared_pairs[stem])
                elif stem and stem.count("_") == 1:
                    block, backend = stem.split("_")
                    affected.add((aliases.get(block, block), backend))
                else:
                    break
            else:
                m["damaged_pairs"] = affected
        run_errors = _draft_read(m, "errors", _run_map, {}, m["path"], "errors", modern)
        _check_archived_records(run_counts, run_errors, chain(recs, dropped), omitted, replays, meta.get("acquisition", {}))
        if m["id"] in retry_roots:
            # Compare reconciled acquisitions to the original call before aliases
            # pool different queries. Unmatched occurrences retain separate credit.
            for r in chain(recs, dropped):
                slot = r.get("_retry_slot")
                if slot is not None:
                    if slot in credited_slots:
                        continue
                    credited_slots.add(slot)
                retry_acquired[retry_roots[m["id"]], r.get("block"), r.get("backend")] += 1
        for r in recs:
            r["block"] = aliases.get(r["block"], r["block"])
            raw.setdefault(f"{m['id']}/{r['block']}_{r.get('backend', '')}", []).append(r)
        m["state"] = "partial" if replays else _json(m["path"] / "state.json", {}).get("status")
        m["oa"] = _draft_read(m, "oa", _run_oa, {}, m["path"], meta)
        declared = meta.get("backends") or sorted({b for c in run_counts.values() for b in c})
        for b in declared:                 # pre-3.1 runs have no meta.json: infer from counts
            if b not in backends:
                backends.append(b)
        m["counts"] = defaultdict(dict)
        for original in dict.fromkeys(list(meta.get("blocks") or []) + list(run_counts) + list(run_errors)):
            n = aliases.get(original, original)
            row = run_counts.get(original, {})
            for b in dict.fromkeys(list(meta.get("backends") or []) + list(row) + list(run_errors.get(original, {}))):
                v = row.get(b)
                e = run_errors.get(original, {}).get(b)
                if _int(v) is None or e is not None:
                    failed_calls.append((m["id"], n, b, e or {}))
                search = retry_roots.get(m["id"], m["id"])
                call = (search, original, b)
                observations[call][m["id"]] = _int(v)
                if meta.get("counts_only") and _int(v) == 0:
                    if "errors" in m.get("damage", {}) or not _completed_zero_probe(meta, original, b, e, m["state"]):
                        uncertain_probes[call].add(m["id"])
                    else:
                        # A completed zero settles uncertainty only along its verified ancestry.
                        attempt = m
                        while attempt.get("retry_root"):
                            parent = attempt["meta"]["retry_of"]
                            attempt = earlier_attempts.get(parent)
                            if attempt is None or parent in resolved_probes[call]:
                                break
                            resolved_probes[call].add(parent)
                if meta.get("acquisition", {}).get(original, {}).get(b, {}).get("hit_count_kind") == "estimate":
                    estimated_calls.add(call)
                totals = m["counts"].setdefault(n, {})
                previous = totals.get(b, 0)
                totals[b] = "ERR" if _int(v) is None or previous == "ERR" else previous + v
        m["queries"] = _draft_read(m, "queries", _run_map, {}, m["path"], "queries", modern)
        for n, q in m["queries"].items():
            queries[aliases.get(n, n)] = q          # latest run wins (members are sorted)
        for n, b in _draft_read(m, "blocks", _run_map, {}, m["path"], "blocks", modern).items():
            blocks[aliases.get(n, n)] = b
        for r in dropped:
            r["member"] = m["id"]
            r["block"] = aliases.get(r.get("block"), r.get("block"))
            junk.append(r)
    formal_members = {(m["kind"], m["id"]) for m in included}
    for evidence in provenance.values():
        evidence["first_formal"] = evidence["first_member"] in formal_members
        evidence["found_by"] = dict.fromkeys(sorted(evidence["found_by"], key=evidence["found_by"].get))
    for (search, original, b), values in observations.items():
        n = aliases.get(original, original)
        historical = {**earlier_hits.get((search, original, b), {}), **values}
        if len({v for v in historical.values() if v is not None}) > 1:
            retry_conflicts[search, original, b] = historical
            value = None
        else:
            value = next((v for v in values.values() if v is not None), None)
        call = (search, original, b)
        if search in counts_only_searches and (value != 0 or uncertain_probes[call] - resolved_probes[call]):
            nonempty_or_unknown_probes.add((n, b))
        if value is not None:
            known_counts[n][b] += value
            if retry_acquired[call] > value and call not in estimated_calls:
                retry_surpluses[call] = (value, retry_acquired[call])
        previous = counts[n].get(b, 0)
        counts[n][b] = "ERR" if value is None or previous == "ERR" else previous + value
    # An unread earlier record can invalidate a discovery date, even if the
    # member is excluded. A verified occurrence predating the damage stays known.
    identity_fields = {"records", "junk", "manifest"}
    damaged = [m for m in archive if m.get("damage")]
    gaps = [order[m["path"]] for m in damaged if identity_fields.intersection(m["damage"])]
    if gaps:
        first_gap = min(gaps)
        for evidence in provenance.values():
            if evidence["first_order"] >= first_gap:
                evidence["earliest_verified"] = evidence["first_seen"]
                evidence["first_seen"] = ""
                evidence.pop("first_seen_at", None)
                evidence["first_member"] = None
    for evidence in provenance.values():
        del evidence["first_order"]
    for records in raw.values():
        for r in records:
            # Surviving stored rows remain usable when a companion map is damaged.
            blocks.setdefault(r["block"], {})
            if r["backend"] not in backends:
                backends.append(r["backend"])
    block_names = list(blocks) + [n for n in counts if n not in blocks]
    dates = [m["date"][:10] for m in ms]
    modes = {(m["meta"].get("counts_only"), m["meta"].get("limit"))
             for m in ms if m["kind"] == "run" and m.get("meta") is not None}
    meta = {"version": VERSION, "stamp": "project", "blocks": block_names, "backends": backends,
            "date_range": [min(dates), max(dates)] if dates else [],
            "started": (f"{min(dates)} to {max(dates)}" if dates else "n/a"),
            "limit": limit, "counts_only": bool(modes) and all(co is True for co, _ in modes),
            "mixed_modes": len(modes) > 1, "manual_only": bool(ms) and all(m["kind"] == "manual" for m in ms),
            "unknown_mode": not ms or any({"manifest", "configuration"}.intersection(m.get("damage", {}))
                                for m in ms if m["kind"] == "run"),
            "keep_junk": keep_junk, "pdfs": pdfs,
            "interrupted": False, "backend_config": cfg, "query_file": "per run",
            "environment": {"python": platform.python_version(), "platform": sys.platform}}
    errors = defaultdict(dict)
    for member, block, backend, error in failed_calls:
        errors[block][backend] = dict(error, member=member)
    project_files = {"id": p["name"]}
    screening = _draft_read(project_files, "screening", _screening, {}, outdir / "screening.json", project=True)
    screening_members = None if any("_records" in m for m in ms) else sorted(
        m["path"].relative_to(outdir).as_posix() for m in ms)
    if "members" in screening:
        confirmed = screening["members"]
        screening_scoped = confirmed is None or sorted(confirmed) != screening_members
    else:
        # Older forms describe the unrestricted project and carry no evidence of a narrower selection.
        screening_scoped = bool(since or until or latest or sources != "all" or extra_records or excluded
                                or exploratory or (member_refs is not None and len(ms) != len(included)))
    journals = _draft_read(project_files, "metrics", _journals.load_store, {}, outdir) if _journals else {}
    if project_files.get("damage"):
        damaged.append(project_files)
    for member in ms:
        if member["kind"] == "run" and {"manifest", "configuration"}.intersection(member.get("damage", {})):
            member["archived_call_scope"] = _corroborated_run_scope(member["path"])
    data = {"run": outdir, "stamp": p["name"], "meta": meta, "automated_counts": dict(counts),
            "failed_calls": failed_calls, "known_counts": known_counts, "errors": dict(errors),
            "nonempty_or_unknown_probes": nonempty_or_unknown_probes,
            "retry_surpluses": retry_surpluses, "retry_conflicts": retry_conflicts,
            "retry_identity_conflicts": identity_conflicts,
            "queries": queries, "blocks": blocks, "block_names": block_names,
            "backends": backends, "raw": raw, "junk": junk,
            "prisma": screening, "log": "",
            "history": _history(outdir), "project": p, "members": ms,
            "exploratory_members": exploratory,
            **review_context,
            "provenance": provenance, "screening_scoped": screening_scoped, "screening_members": screening_members,
            "journals": journals, "metric_errors": project_files.get("damage", {}).get("metrics", []),
            "prisma_file": outdir / "screening.json", "outdir": outdir,
            "filters": {k: v for k, v in (("since", since), ("until", until),
                                          ("latest", latest), ("sources", sources)) if v}}
    data.update(retry_parents={m["id"]: m["meta"]["retry_of"] for m in archive if m.get("retry_root")},
                invalid_retry_links={m["id"]: m["retry_error"] for m in archive if m.get("retry_error")},
                resolved_block_aliases=aliases, project_notes=project_notes,
                correction_ancestors=correction_ancestors, historical_sources=dict(historical_sources))
    data["pending_wos"] = pending_wos
    data["damaged_members"] = damaged
    # A display filter cannot reconcile a discrepancy about the same search.
    data["search_count_issues"] = _import_count_issues(included)
    data["incomplete_records"] = any(_missing_records(m) or "junk" in m.get("damage", {}) for m in ms)
    data["incomplete_counts"] = any({"counts", "manifest"}.intersection(m.get("damage", {})) for m in ms)
    _manual_selection(data)
    data["unique"] = _project_unique(chain.from_iterable(raw.values()), provenance)
    if correction_ancestors and _review:
        data["orphan_notes"] = _review.correction_orphans(data)
    if since or until or latest or sources != "all" or extra_records or member_refs is not None:
        # Compute context against the formal project population, including records
        # outside this report's window, only when a screening tally could exist.
        data["project_exclusions"] = None
        if screening.get("records_excluded") is not None or p.get("history"):
            full = load_project(outdir)
            data["project_exclusions"] = _screening_evidence(full)[0].get("records_excluded")
    return data


# ---------------------------------------------------------------------------
# Filters on records (both modes)
# ---------------------------------------------------------------------------

def _report_defaults(d: dict) -> dict:
    proj = d.get("project")
    if proj is None and _project and d.get("outdir"):
        if "project_settings" not in d:
            d["project_settings"] = _project.load_project(Path(d["outdir"]), allow_damaged_history=True)
        proj = d["project_settings"]
    return (proj or {}).get("defaults") or {}


def _report_metric(d: dict, metric: str | None) -> str:
    metric = metric or d["filters"].get("metric") or _report_defaults(d).get("metric") or "openalex_2yr"
    if _journals:
        _journals.check_metric(d.get("journals") or {}, metric)
    return metric


def _journal_index(d):
    if "_jidx" not in d:
        d["_jidx"] = _journals.report_index(d.get("journals") or {}, d["unique"])
    return d["_jidx"]


def _metric_of(d: dict, r: dict, metric: str):
    if not d.get("journals") or not _journals:
        return None, None
    return _journals.metric_value(_journals.lookup(d["journals"], r, _journal_index(d)), metric)


def _venue_groups(d):
    """Count unique papers by venue and keep each count with its metric entry."""
    counts = Counter()
    details = {}
    store = d.get("journals") or {}
    idx = _journal_index(d) if _journals else None
    for record in d.get("acquired_unique", d["unique"]):
        name = (record.get("journal") or "").strip()
        if _journals:
            ids = _journals._record_ids(record)
            issn = ids[0] if ids else ""
        else:
            issn = (record.get("issn") or "").strip()
        if not (name or issn):
            continue
        entry = _journals.lookup(store, record, idx) if _journals else None
        if entry:
            key = id(entry)
            name = entry.get("name") or name
            if entry.get("issn"):
                issn = entry["issn"][0]
        else:
            key = ("issn", issn) if issn else ("name", name.casefold())
        counts[key] += 1
        if key not in details or (issn and not details[key][1]):
            details[key] = (name or issn, issn, entry)

    normalize = _journals.norm_name if _journals else str.casefold
    names = Counter(normalize(name) for name, _, _ in details.values())
    rows = []
    for key, count in counts.most_common():
        name, issn, entry = details[key]
        if issn and names[normalize(name)] > 1:
            name = f"{name} (ISSN {issn})"
        rows.append((name, count, entry))
    return rows


def _restrict_names(previous, requested):
    if not requested:
        return previous
    return [name for name in requested if previous is None or name in previous]


def _bound_value(first, second, choose):
    return choose((v for v in (first, second) if v is not None), default=None)


def apply_filters(d: dict, backends=None, blocks=None, year_from=None, year_to=None,
                  min_citations=None, oa_only=False, metric=None, min_metric=None,
                  diff=False, since="", until="") -> dict:
    """Scope acquisitions first, then select a bibliography from their unique records."""
    _date_bounds(since, until)
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("--year-from must be on or before --year-to")
    for flag, value in (("--min-metric", min_metric), ("--min-citations", min_citations)):
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError(f"{flag} must be a finite nonnegative number")
    if (since or until) and not d.get("project") and not diff:
        raise ValueError("--since and --until require --project or --diff")
    if metric:
        _report_metric(d, metric)
    f = d["filters"]
    project = bool(d.get("project"))
    scope_changed = bool(backends or blocks)
    old_blocks, old_backends = d.get("record_selection", (None, None))
    blocks = _restrict_names(old_blocks, blocks)
    backends = _restrict_names(old_backends, backends)
    year_from = _bound_value(f.get("year_from"), year_from, max)
    year_to = _bound_value(f.get("year_to"), year_to, min)
    min_citations = _bound_value(f.get("min_citations"), min_citations, max)
    oa_only = oa_only or f.get("oa_only", False)
    diff = diff or f.get("diff", False)
    if diff:
        since = max(since, f.get("since", ""))
        until = _bound_value(until or None, f.get("until") or None, min) or ""
    if _journals:
        # A filter must not make a previously ambiguous title look unambiguous.
        _journal_index(d)
    if min_citations is not None:
        # A threshold can hide every affected record. Keep the source warning visible.
        _negative_citations(d)
    if min_metric is not None:
        if d.get("metric_errors"):
            raise ValueError("; ".join(d["metric_errors"]))
        metric = _report_metric(d, metric)
        thresholds = d.setdefault("metric_thresholds", {})
        thresholds[metric] = _bound_value(thresholds.get(metric), min_metric, max)
        f.update(metric=metric, min_metric=thresholds[metric])
        if len(thresholds) > 1:
            f["metric_thresholds"] = dict(thresholds)

    def selected_occurrence(r):
        return ((backends is None or r.get("backend") in backends)
                and (blocks is None or r.get("block") in blocks))

    if "acquired_unique" in d:
        d["unique"] = d["acquired_unique"]
    if scope_changed:
        if project and "project_exclusions" not in d:
            d["project_exclusions"] = _screening_evidence(d)[0].get("records_excluded")
        d.pop("_findings", None)
        d["screening_scoped"] = True
        d["record_selection"] = (blocks, backends)
        if project:
            d["screening_members"] = None
            aliases = d["resolved_block_aliases"]
            possible = [m for m in d["members"] if _scope_overlaps(m, blocks, backends, aliases)]
            d["incomplete_records"] = any(_missing_records(m, blocks, backends, aliases) or "junk" in m.get("damage", {})
                                          for m in possible)
            d["incomplete_counts"] = any({"counts", "manifest"}.intersection(m.get("damage", {})) for m in possible)
            # Credit a linked export to its first matching import in this view.
            d["raw"] = {k: [r for r in rows if _occurrence_member(r)[0] != "manual"]
                        for k, rows in d["raw"].items()}
            _manual_selection(d, backends, blocks)
        d["raw"] = {k: [r for r in rs if selected_occurrence(r)] for k, rs in d["raw"].items()}
        rows = chain.from_iterable(d["raw"].values())
        if project:
            d["unique"] = _project_unique(rows, d["provenance"])
        elif _project:
            d["unique"] = _project.merge(rows)
        else:
            d["unique"] = _standalone_unique(rows)
    if oa_only:
        d["oa_conflicts_excluded"] = [r.get("doi") or r.get("title") for r in d["unique"] if r.get("oa_conflict")]
    d["junk"] = [r for r in d["junk"] if selected_occurrence(r)]
    d["acquired_unique"] = d["unique"]
    missing = Counter()
    thresholds = d.get("metric_thresholds", {})
    shown = []
    for r in d["acquired_unique"]:
        keep = True
        if year_from is not None or year_to is not None:
            year = _int(r.get("year"))
            if year is None:
                missing["year"] += 1
            keep = (year is not None and (year_from is None or year >= year_from)
                    and (year_to is None or year <= year_to))
        if min_citations is not None:
            citations = r.get("cited_by")
            if citations is None:
                missing["citations"] += 1
            keep = keep and citations is not None and citations >= min_citations
        if oa_only:
            if r.get("is_oa") is None:
                missing["oa"] += 1
            keep = keep and bool(r.get("is_oa"))
        for name, threshold in thresholds.items():
            value, _ = _metric_of(d, r, name)
            if value is None:
                missing["metric" if len(thresholds) == 1 else name] += 1
            keep = keep and value is not None and value >= threshold
        if keep:
            shown.append(r)
    d["display_missing"] = dict(missing)
    if diff:
        shown = _discoveries(d, shown, since, until)
    d["unique"] = shown
    d["raw"] = {k: v for k, v in d["raw"].items() if v}
    if backends is not None:
        d["backends"] = [b for b in d["backends"] if b in backends]
        f["backends"] = " ".join(backends)
    if blocks is not None:
        d["block_names"] = [b for b in d["block_names"] if b in blocks]
        f["blocks"] = " ".join(blocks)
    for k, v in (("year_from", year_from), ("year_to", year_to), ("min_citations", min_citations),
                 ("oa_only", oa_only), ("diff", diff)):
        if v or (k in ("year_from", "year_to", "min_citations") and v is not None):
            f[k] = v
    if diff:
        f.update({k: v for k, v in (("since", since), ("until", until)) if v})
    return d


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

def _key(r: dict):
    if _project:
        return r.get("_review_reference") or r.get("_retry_reference") or _project.rec_key(r)
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (r.get("doi") or "").strip(), flags=re.I)
    if doi:
        return doi.casefold()
    title = " ".join((r.get("title") or "").casefold().split())
    year = str(r.get("year") or "").strip()
    authors = r.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    byline = [" ".join(a.casefold().split()) for a in authors if a and a.strip()]
    if title and re.fullmatch(r"\d{4}", year) and byline and not any("[redacted]" in v for v in [title, *byline]):
        return "bibliography:" + json.dumps([title, year, byline], ensure_ascii=False)
    return "occurrence:" + r["occurrence_id"] if r.get("occurrence_id") else ""


_OA_FIELDS = ("is_oa", "oa_pdf", "oa_url", "oa_version")


def _standalone_oa_observations(row, source):
    if row.get("oa_evidence"):
        return row["oa_evidence"]
    if type(row.get("is_oa")) is not bool:
        return []
    return [dict({key: row[key] for key in _OA_FIELDS if key in row}, source=source, block=row.get("block", ""))]


def _standalone_legacy_oa(raw, combined, member):
    # Older writers sometimes saved DOI-level observations only in the combined
    # file. As in project.member_records, a raw observation takes precedence
    # across the entire archive, before selecting providers.
    observed = {_key(r) for rows in raw.values() for r in rows if "is_oa" in r or r.get("oa_evidence")}
    legacy = defaultdict(list)
    for r in combined:
        if r.get("doi") and _key(r) not in observed:
            legacy[_key(r)].extend(_standalone_oa_observations(r, "all_records.json@" + member))
    for rows in raw.values():
        for r in rows:
            if legacy.get(_key(r)):
                r["oa_evidence"] = legacy[_key(r)]


def _standalone_unique(rows):
    """Apply the lone acquisition writer's richest-citation ordering to selected occurrences."""
    unique, observations = {}, defaultdict(list)
    for row in sorted(rows, key=lambda r: r["cited_by"] if r.get("cited_by") is not None else -1, reverse=True):
        key = _key(row)
        if key not in unique:
            unique[key] = dict(row, found_by=[], blocks=[])
        selected = unique[key]
        source, block = f"{row['backend']}@{row['member']}", row["block"]
        if source not in selected["found_by"]:
            selected["found_by"].append(source)
        if block not in selected["blocks"]:
            selected["blocks"].append(block)
        for observation in _standalone_oa_observations(row, source):
            if observation not in observations[key]:
                observations[key].append(observation)
        if row.get("oa_conflict"):
            selected["oa_conflict"] = True
    for key, evidence in observations.items():
        selected = unique[key]
        selected["oa_evidence"] = evidence
        if len({obs["is_oa"] for obs in evidence}) > 1:
            selected["oa_conflict"] = True
        if selected.get("oa_conflict"):
            for field in _OA_FIELDS:
                selected.pop(field, None)
        else:
            selected["is_oa"] = evidence[0]["is_oa"]
            for obs in evidence:
                for field in _OA_FIELDS[1:]:
                    if obs.get(field) and not selected.get(field):
                        selected[field] = obs[field]
    return list(unique.values())


def _occurrence_member(r):
    return r.get("_member_kind", "run"), r.get("member")


def _first_in_selection(d):
    """Selected records that can be credited to the project member that first found them."""
    first = {}
    for r in chain.from_iterable(d["raw"].values()):
        key = _key(r)
        member = _occurrence_member(r)
        if key and d["provenance"][key]["first_member"] == member:
            first[key] = member
    return first


def _discoveries(d, records, since, until):
    """Use archived first discovery for both project and one-run bibliography views."""
    if d.get("project"):
        context = d
        selected = {(m["kind"], m["id"]) for m in d["members"]}
        credited = _first_in_selection(d)
    else:
        run = Path(d["run"])
        selected = {("run", run.name)} | {(m["kind"], m["id"]) for m in d.get("members", [])}
        context = load_project(d["outdir"], member_refs=[]) if _project and run.parent.name == "runs" else {}
        credited = None
        d["provenance"] = {}
    discoveries, uncertain = [], []
    for row in records:
        key = _key(row)
        key = context.get("retry_record_keys", {}).get(row.get("occurrence_id"), key)
        key = context.get("review_mapping", {}).get(key, key)
        evidence = context.get("provenance", {}).get(key)
        if evidence is None:
            # Detached archives and transient inputs have only local discovery evidence.
            first = (row.get("first_seen") or row.get("member_date") or d["meta"].get("started", ""))[:10]
            member = _occurrence_member(row)
        else:
            first = evidence["first_seen"][:10]
            member = evidence["first_member"]
            if not d.get("project"):
                d["provenance"][_key(row)] = evidence
                row.update(first_seen=evidence["first_seen"], found_by=list(evidence["found_by"]))
                row.pop("first_seen_at", None)
                if evidence.get("first_seen_at"):
                    row["first_seen_at"] = evidence["first_seen_at"]
            if evidence.get("earliest_verified") and (not since or evidence["earliest_verified"][:10] >= since):
                uncertain.append(row)
            if member not in selected and not evidence["first_formal"]:
                continue
        if since or until:
            if first and (not since or since <= first) and (not until or first <= until):
                discoveries.append(row)
        elif (credited is not None and key in credited) or (credited is None and (member in selected or not context)):
            discoveries.append(row)
    d["uncertain_discoveries"] = uncertain
    return discoveries


def _hit_sum(values):
    values = list(values)
    return None if any(_int(v) is None for v in values) else sum(int(v) for v in values)


def _failed_calls(d):
    if d.get("project"):
        calls = d["failed_calls"]
    else:
        calls = []
        for n in d["block_names"]:
            for b in d["backends"]:
                details = d.get("errors", {}).get(n, {}).get(b)
                if details is not None or d["counts"].get(n, {}).get(b) == "ERR":
                    calls.append((d["stamp"], n, b, details or {}))
    return [(member, n, b, e) for member, n, b, e in calls
            if n in d["block_names"] and b in d["backends"]]


def _selected_run_calls(d):
    """Yield the run and its archived count for each selected block/provider pair."""
    runs = d["members"] if d.get("project") else [
        {"kind": "run", "id": d["stamp"], "meta": d["meta"], "counts": d["counts"]}]
    for member in runs:
        if member["kind"] == "run":
            for block, calls in member.get("counts", {}).items():
                if block not in d["block_names"]:
                    continue
                for backend, hits in calls.items():
                    if backend in d["backends"]:
                        yield member, block, backend, hits


def _selected_retry_surpluses(d):
    aliases = d.get("resolved_block_aliases", {})
    for (search, block, backend), counts in d.get("retry_surpluses", {}).items():
        if aliases.get(block, block) in d["block_names"] and backend in d["backends"]:
            yield f"{search} / {block} / {backend}", counts


def _acquisitions(d):
    """Read per-call settings from the selected archives, including zero-retained calls."""
    runs = d["members"] if d.get("project") else [{"kind": "run", "id": d.get("stamp", ""), "meta": d["meta"]}]
    aliases = d.get("resolved_block_aliases", {})
    for member in runs:
        if member["kind"] != "run":
            continue
        for block, calls in (member.get("meta") or {}).get("acquisition", {}).items():
            block = aliases.get(block, block)
            if block in d["block_names"]:
                for backend, call in calls.items():
                    if backend in d["backends"]:
                        yield member["id"], block, backend, call


def _page_coverage(d):
    """Read physical entry counts separately from normalized rows when a page saved both."""
    runs = d["members"] if d.get("project") else [dict(kind="run", id=d["stamp"], path=d["run"], meta=d["meta"])]
    aliases = d.get("resolved_block_aliases", {})
    for member in runs:
        if member["kind"] != "run":
            continue
        pages = Path(member["path"]) / "pages"
        if not pages.is_dir() or pages.is_symlink():
            continue
        pairs = {f"{block}_{backend}": (block, backend)
                 for block, calls in (member.get("meta") or {}).get("acquisition", {}).items()
                 for backend in calls if backend in d["backends"] and aliases.get(block, block) in d["block_names"]}
        for folder in pages.iterdir():
            if folder.name not in pairs or folder.is_symlink() or not folder.is_dir():
                continue
            original, backend = pairs[folder.name]
            for path in sorted(folder.glob("*.json")):
                if path.is_symlink():
                    continue
                try:
                    page = _json(path, {}, required=True)
                    if "received" not in page:
                        continue
                    received, rows = page["received"], page.get("rows")
                    if ((page.get("block"), page.get("backend")) != (original, backend)
                            or type(received) is not int or not isinstance(rows, list) or received < len(rows)):
                        raise ValueError(f"{path}: inconsistent page coverage")
                    checksum = page.pop("sha256", None)
                    if checksum and hasattr(_lib, "_page_digest") and checksum != _lib._page_digest(page).hex():
                        raise ValueError(f"{path}: page checksum mismatch")
                    if received != len(rows):
                        yield member["id"], original, backend, path.stem, received, len(rows), None
                except (ValueError, OSError) as error:
                    yield member["id"], original, backend, path.stem, None, None, str(error)


def _retrieval_rows(d):
    """Credit each matched row once among the selected attempts, preferring a retained copy."""
    seen = set()
    for rows, retained in ((chain.from_iterable(d["raw"].values()), True), (d["junk"], False)):
        for record in rows:
            slot = record.get("_retry_slot") if d.get("project") else None
            if slot is not None:
                if slot in seen:
                    continue
                seen.add(slot)
            yield record, retained


def stats(d: dict) -> dict:
    """Numbers every section and the PRISMA flow draw from."""
    counts, backends, blocks = d["counts"], d["backends"], d["block_names"]
    identified = {b: _hit_sum(counts[n][b] for n in blocks if b in counts.get(n, {}))
                  for b in backends}
    errors = [(n, b) for _, n, b, _ in _failed_calls(d)]
    retrieved = {b: 0 for b in backends}
    retrieved_block = defaultdict(int)
    junk_by, junk_pair, junk_venues = Counter(), Counter(), Counter()
    other_members = {("manual", m["id"]) for m in d.get("members", [])
                     if m["kind"] == "manual" and m.get("method") != "database"}
    db_keys, other_keys = set(), set()
    db_count = other_count = 0
    other_block = Counter()
    other_pair = Counter()
    for r, retained in _retrieval_rows(d):
        b, n = r.get("backend", "?"), r.get("block", "?")
        retrieved_block[n] += 1
        if retained:
            retrieved[b] = retrieved.get(b, 0) + 1
            if _occurrence_member(r) in other_members:
                other_keys.add(_key(r))
                other_count += 1
                other_block[n] += 1
                other_pair[n, b] += 1
            else:
                db_keys.add(_key(r))
                db_count += 1
        else:
            junk_by[b] += 1
            junk_pair[n, b] += 1
            junk_venues[(r.get("journal") or "?").split("(")[0].strip()] += 1
    n_junk = sum(junk_by.values())
    n_fetched = sum(retrieved.values())
    uniq = d.get("acquired_unique", d["unique"])
    n_unique = len(uniq)
    found_by = defaultdict(set)
    for recs in d["raw"].values():
        for r in recs:
            found_by[_key(r)].add(r.get("backend", "?"))
    exclusive = Counter()
    for k, bs in found_by.items():
        if len(bs) == 1:
            exclusive[next(iter(bs))] += 1
    years = Counter(r.get("year") for r in uniq if r.get("year"))
    venues = _venue_groups(d)
    authors = Counter(a for r in uniq for a in (r.get("authors") or []))
    oa = [r for r in uniq if "is_oa" in r]
    n_oa = sum(1 for r in oa if r.get("is_oa"))
    limit = d["meta"].get("limit")
    acquisitions = list(_acquisitions(d))
    capped = [(block, backend, call["reported_hits"]) for _, block, backend, call in acquisitions
              if call.get("stop_reason") == "requested_limit" and isinstance(call.get("reported_hits"), int)]
    if not acquisitions and limit and not d.get("project"):
        for stem, recs in d["raw"].items():
            n, b = stem.rsplit("_", 1)
            tot = _int(counts.get(n, {}).get(b))
            if tot and tot > limit and len(recs) + junk_pair.get((n, b), 0) >= limit:
                capped.append((n, b, tot))
    # identification via other methods: manual members whose method is not "database"
    other_by = Counter()
    db_identified = identified.copy()
    manual_db = set()
    manual_other = set()
    for m in d.get("members") or []:
        if m["kind"] != "manual" or "manifest" in m.get("damage", {}):
            continue
        b = _manual_backend(m)
        if b not in identified:
            continue
        if m.get("method") == "database":
            manual_db.add(b)
        else:
            n = sum(v for k, v in m["identified_by_block"].items() if k in blocks)
            other_by[m.get("method", "other")] += n
            if db_identified[b] is not None:
                db_identified[b] -= n
            manual_other.add(b)
    db_backends = [b for b in backends if b not in manual_other or b in manual_db]
    db_identified = {b: db_identified[b] for b in db_backends}
    db_counts = {n: {b: (v - other_pair[n, b] if type(v) is int else v)
                     for b, v in counts.get(n, {}).items() if b in db_backends} for n in blocks}
    result = {"db_acquired": db_count + n_junk, "other_block": other_block, "db_counts": db_counts,
            "n_retrieved": n_fetched + n_junk, "identified": db_identified, "db_identified": db_identified,
            "db_duplicates": db_count - len(db_keys), "db_unique": len(db_keys),
            "other_duplicates": other_count - len(other_keys), "cross_route": len(other_keys & db_keys),
            "other_only": len(other_keys - db_keys),
            "n_identified": _hit_sum(db_identified[b] for b in db_backends),
            "db_backends": db_backends, "other_by": other_by, "n_other": sum(other_by.values()),
            "retrieved": retrieved, "retrieved_block": dict(retrieved_block),
            "n_fetched": n_fetched, "junk_by": junk_by, "junk_venues": junk_venues, "n_junk": n_junk,
            "n_unique": n_unique, "n_dupes": max(n_fetched - n_unique, 0),
            "errors": errors, "found_by": found_by, "exclusive": exclusive,
            "years": years, "journals": Counter({name: count for name, count, _ in venues}),
            "venues": venues, "authors": authors,
            "oa_checked": len(oa), "n_oa": n_oa, "capped": capped, "acquisitions": acquisitions}
    # The record and per-source lists describe verified evidence. A complete
    # population total requires evidence from every selected member of that route.
    selected = d.get("record_selection", (None, None))
    aliases = d.get("resolved_block_aliases", {})
    for m in d.get("members", []):
        if not _scope_overlaps(m, *selected, aliases):
            continue
        damage = m.get("damage", {})
        manifest = "manifest" in damage
        if "counts" in damage or manifest:
            result["n_identified"] = None
        if "junk" in damage or (manifest and m["kind"] == "run"):
            result["n_junk"] = result["n_retrieved"] = result["db_acquired"] = None
        if not _missing_records(m, *selected, aliases):
            continue
        for field in ("n_retrieved", "n_unique", "n_dupes", "cross_route", "other_only"):
            result[field] = None
        if m["method"] == "database" or manifest:
            result["db_duplicates"] = result["db_unique"] = result["db_acquired"] = None
        if m["method"] != "database" or (manifest and m["kind"] == "manual"):
            result["other_duplicates"] = result["n_other"] = None
            if m["method"] in other_by:
                other_by[m["method"]] = None
    if (d.get("project") or {}).get("_history_error"):
        for field in ("n_unique", "n_dupes", "db_duplicates", "db_unique", "other_duplicates",
                      "cross_route", "other_only"):
            result[field] = None
    hits, acquired = result["n_identified"], result["db_acquired"]
    estimated = any(call.get("hit_count_kind") == "estimate" for _, _, _, call in acquisitions)
    selected_blocks = set(d["block_names"])
    allocation_unknown = any(not set(rows).issubset(selected_blocks)
                             for _, rows in d.get("unallocated_blocks", {}).values())
    mismatch = any(_count_mismatch(e) for _, _, _, e in _failed_calls(d))
    result["db_unacquired"] = (hits - acquired if hits is not None and acquired is not None and hits >= acquired
                               and not (estimated or allocation_unknown or mismatch or d.get("visible_count_issues")
                                        or d.get("manual_surpluses") or any(_selected_retry_surpluses(d))) else None)
    probes = d.get("nonempty_or_unknown_probes")
    if probes is None:
        probes = _run_probes(d["meta"], counts, d.get("errors", {}), d.get("state"))
    unresolved_probe = any(block in selected_blocks and backend in backends for block, backend in probes)
    result["db_to_screen"] = None if unresolved_probe else result["db_unique"]
    result["n_displayed"] = len(d["unique"])
    result["n_display_removed"] = n_unique - result["n_displayed"] if result["n_unique"] is not None else None
    result["display_missing"] = d.get("display_missing", {})
    return result


def prisma_numbers(d: dict, s: dict) -> dict:
    p, _ = _screening_evidence(d, s)
    g = lambda k: _int(p.get(k))  # noqa: E731
    return {
        "identified_by": {b: s["db_identified"][b] for b in s["db_backends"]},
        "identified": s["n_identified"],
        "other_by": dict(s["other_by"]), "other": s["n_other"],
        "retrieved": s["n_retrieved"], "db_acquired": s["db_acquired"], "db_unacquired": s["db_unacquired"],
        "automation_removed": s["n_junk"], "duplicates_removed": s["n_dupes"],
        "db_unique": s["db_unique"], "db_duplicates_removed": s["db_duplicates"],
        "to_screen": s["db_to_screen"],
        "other_duplicates": s["other_duplicates"], "cross_route": s["cross_route"],
        "other_only": s["other_only"], "all_unique": s["n_unique"],
        "screened": g("records_screened"),
        "screened_manual": g("records_screened") is not None,
        "excluded": g("records_excluded"), "sought": g("reports_sought"),
        "not_retrieved": g("reports_not_retrieved"), "assessed": g("reports_assessed"),
        "excluded_reasons": {k: _int(v) for k, v in (p.get("excluded_reasons") or {}).items()},
        "fulltext_excluded": sum(p["excluded_reasons"].values()) if p.get("excluded_reasons") is not None else None,
        "other_fulltext_excluded": (sum(p["other_excluded_reasons"].values())
                                    if p.get("other_excluded_reasons") is not None else None),
        "other_title_excluded": g("other_title_excluded"),
        "other_sought": g("other_sought"), "other_not_retrieved": g("other_not_retrieved"),
        "other_assessed": g("other_assessed"),
        "other_excluded_reasons": {k: _int(v) for k, v in (p.get("other_excluded_reasons") or {}).items()},
        "studies_included": g("studies_included"), "reports_included": g("reports_included"),
    }


# ---------------------------------------------------------------------------
# Suggestions
# ---------------------------------------------------------------------------

def suggest(d: dict, s: dict, lang: str = "en") -> list[str]:
    _ = _i18n.translator(lang)
    out = []
    counts, blocks, backends, meta = d["counts"], d["block_names"], d["backends"], d["meta"]
    approval = _("Obtain researcher approval for the revised scope and run it as an independent search.")
    failures = defaultdict(set)
    for member, _block, backend, _error in _failed_calls(d):
        failures[member].add(backend)
    for member, providers in failures.items():
        out.append(_("Calls failed ({providers}). For a finalized partial run, repeat the original acquisition command with "
                     "`--retry-of {member}` to retry this search.", providers=", ".join(sorted(providers)), member=member))
    for n in blocks:
        vals = {b: _int(v) for b, v in counts.get(n, {}).items()
                if b in backends and _int(v) is not None and not b.startswith("manual:")}
        if not vals:
            continue
        tot = sum(vals.values())
        big = [b for b, v in vals.items() if v > 2000]
        if big:
            out.append(_("Block {n}: {big} hits -- a generic term is probably driving this; "
                         "tighten a group or add a more specific one before reading.",
                         n=n, big=", ".join(f"{b} {_.num(vals[b])}" for b in big)) + " " + approval)
        if any(n == block for block, _backend in s["errors"]):
            continue
        if tot == 0:
            out.append(_("Block {n}: zero hits on every backend. Either the intersection is "
                         "genuinely empty (a finding -- check the synonyms first) or one group "
                         "is too narrow; try dropping one group and rerunning.", n=n) + " " + approval)
        elif tot <= 10 and n not in _vocab_blocks(d):
            # NOT for a block Diagnostics flagged as a vocabulary problem: there
            # the small total is an artefact of a synonym group nothing matches,
            # and calling it "novelty-check territory" invites exactly the wrong
            # conclusion (the 2026-09-06 report that read a broken query as a gap).
            out.append(_("Block {n}: {tot} reported hits. Read each record before claiming novelty.",
                         n=n, tot=_.num(tot)))
        nz = [v for v in vals.values() if v > 0]
        if len(nz) >= 2 and max(nz) / max(min(nz), 1) > 20:
            out.append(_("Block {n}: counts differ >20x across backends ({lo} to {hi}); grammar "
                         "and coverage diverge, so do not compare these numbers -- discover "
                         "here, quote one source.", n=n, lo=_.num(min(nz)), hi=_.num(max(nz))))
    if meta.get("counts_only"):
        out.append(_("This was a counts-only run: no records were fetched, so the record "
                     "sections and the deduplicated set are empty. Rerun without "
                     "`--counts-only` for records, RIS and PRISMA numbers.") + " " + approval)
    if s["capped"]:
        worst = max(t for _x, _y, t in s["capped"])
        out.append(_("{n} block/backend pair(s) hit the `--limit` cap ({limit}); raise it "
                     "(largest total {worst}) if you need more records.", n=len(s["capped"]), limit=meta.get("limit"),
                     worst=_.num(worst)) + " " + approval)
    for b, k in s["junk_by"].items():
        r = s["retrieved"].get(b, 0)
        if r + k and k / (r + k) > 0.10:
            out.append(_("{b}: {k} of {tot} records ({pct}%) came from non-curated venues and "
                         "were filtered; its raw count overstates the curated literature by "
                         "about that much.", b=b, k=k, tot=r + k, pct=f"{100 * k / (r + k):.0f}"))
    citation_grade = {"scopus", "wos", "ads"}
    if not citation_grade & set(backends) and not any(b.startswith("manual:wos") for b in backends):
        out.append(_("Obtain researcher approval before adding databases or expanding the search.")
                   + " " + _("Run the revised search independently."))
    if d.get("acquired_unique", d["unique"]) and not s["oa_checked"] and not meta.get("pdfs"):
        out.append(_("Use `project.py oa` for saved project records. A retry of the same acquisition can also request "
                     "Unpaywall links with `--pdfs` (optionally `--pdf-blocks`)."))
    if (d["unique"] and not d.get("screening_scoped")
            and _screening_evidence(d, s)[0].get("records_screened") is None):
        out.append(_("The PRISMA flow's manual stages are empty: fill in {file} (screened / "
                     "excluded / assessed / included) and rerun report.py to complete the "
                     "diagram.", file=Path(d["prisma_file"]).name))
    if d["unique"] and not d.get("journals"):
        out.append(_("No journal metrics on file; run `python journals.py fetch` (OpenAlex, no "
                     "key) to add impact-factor-like figures and enable `--min-metric`."))
    runs = [m for m in d.get("members") or [] if m["kind"] == "run" and m.get("queries")]
    dup = []
    for i, a in enumerate(runs):
        for b in runs[i + 1:]:
            if a.get("retry_root", a["id"]) == b.get("retry_root", b["id"]):
                continue
            same = [n for n in a["queries"] if n in b["queries"] and a["queries"][n] == b["queries"][n]]
            if same and len(same) == len(a["queries"]):
                dup.append((a["id"], b["id"]))
    for a, b in dup[:3]:
        out.append(_("Runs {a} and {b} sent identical query strings; PRISMA 'identified' sums "
                     "both. If one was a reconnaissance of the same search, hide it with "
                     "`python project.py exclude {a}` so hits are not counted twice.", a=a, b=b))
    if d.get("project") and not any(m["kind"] == "manual" for m in d["members"]):
        out.append(_("For manual exports, record the source and acquisition method with `project.py ingest`."))
    for n, prev, now, when in _drift(d):
        out.append(_("Block {n}: the same queries returned {prev} total hits in {when} and {now} in this run.",
                     n=n, prev=_.num(prev), when=when, now=_.num(now)))
    if not out:
        out.append(_("Nothing flagged: counts are in a sensible range on every backend and "
                     "every call succeeded. Next step is reading the small blocks by hand."))
    return out


DIAG_CAUSE_MSG = {
    "auth": "{b}: {scope} refused as unauthorised (HTTP {code}). Check the API key and entitlement. "
            "If your institution requires campus access, check its VPN connection.",
    "rate": "{b}: {scope} rate-limited (HTTP {code}). The database works; the calls came too "
            "fast or without a key.",
    "query": "{b}: {scope} rejected as a malformed query (HTTP {code}). This engine parsed the "
             "generated string and refused it -- check the block's synonyms for characters it "
             "treats as operators, or drop the backend with `--skip`.",
    "server": "{b}: {scope} failed on the database's side (HTTP {code}). That is the database, "
              "not your query.",
    "network": "{b}: {scope} unreachable (network error or timeout). That is the connection, "
               "not your query.",
    "config": "{b}: not configured, so it was never asked.",
    "other": "{b}: {scope} failed.",
}


def _findings(d: dict) -> list[dict]:
    """librarian.diagnose over this report's data; [] when report.py runs
    without librarian.py next to it. Cached on d -- suggest() and the
    Diagnostics section both need it."""
    if "_findings" not in d:
        d["_findings"] = []
        if not d.get("project") and _lib is not None and hasattr(_lib, "diagnose"):
            try:
                definitions = _json(Path(d["run"]) / "backends.json", _lib.DEFAULT_BACKENDS)
                if not all(isinstance(v, dict) and isinstance(v.get("auth", {}), dict)
                           for v in definitions.values()):
                    raise ValueError("invalid provider definition")
            except ValueError:
                definitions = {}  # the optional credential hints are unavailable
            d["_findings"] = _lib.diagnose(d["counts"], d.get("errors") or {}, d["backends"],
                                           d["block_names"], definitions, _comparison_history(d), d["stamp"])
    return d["_findings"]


def _vocab_blocks(d: dict) -> set:
    return {f["block"] for f in _findings(d) if f["kind"] == "vocabulary"}


def _negative_citations(d):
    if "negative_citations" not in d:
        rows = chain(chain.from_iterable(d.get("raw", {}).values()), d.get("junk", []))
        d["negative_citations"] = Counter((r.get("member") or d["stamp"], r.get("block"), r.get("backend"))
                                          for r in rows if "reported_cited_by" in r)
    return d["negative_citations"]


def _citation_calls(member):
    # A draft can retain a damaged member's manifest for inspection. Its summary
    # is usable only after both parsed rows and the protected original verify.
    if any(key in member.get("damage", {}) for key in ("manifest", "records")):
        return []
    return member.get("source", {}).get("citation_search", {}).get("calls", [])


def diagnostics(d: dict, lang: str = "en", *, s=None) -> list[str]:
    """Show search, archive and matching diagnostics in the report language."""
    _ = _i18n.translator(lang)
    findings = _findings(d)
    approval = _("Obtain researcher approval for the revised scope and run it as an independent search.")
    out = list(d.get("project_notes", ()))
    if _journals:
        out.extend(_journals.year_warnings(d.get("journals", {})))
    for pending in _selected_pending_wos(d):
        hits = pending["reported_hits"]
        token = pending["search_id"]
        day = pending["search_date"] or _("unknown")
        recorded = (_("recorded {day} {zone}", day=pending["recorded_day"], zone=_(pending["recording_zone"]))
                    if pending["recorded_day"] else _("recording date unknown"))
        if pending["uncertain_date_scope"]:
            recorded = _("{recorded}, applicability to the selected dates unknown", recorded=recorded)
        label = _("Web of Science {block} (search date {day}, {recorded})",
                  block=pending["block"], day=day, recorded=recorded)
        if token:
            out.append(_("{label}, {token}: {hits} reported hits, RIS pending; "
                         "0 retrieved records, 0 unique records archived for this session.",
                         label=label, token=token, hits=_.num(hits)))
        else:
            out.append(_("{label}: {hits} reported hits in a legacy observation without a search ID; "
                         "its relationship to archived exports is unknown.", label=label, hits=_.num(hits)))

    if d.get("project"):
        out.extend(_project.correction_notes(d["members"]))
        form = d["prisma"]
        if (d.get("screening_scoped") and "members" in form and d["screening_members"] is not None
                and set(form["members"] or ()) != set(d["screening_members"])):
            recorded = set(form["members"] or ())
            selected = set(d["screening_members"] or ())
            out.append("screening.json totals withheld because the member scope differs. "
                       f"Only in form: {', '.join(sorted(recorded - selected)) or 'none'}. "
                       f"Only in selection: {', '.join(sorted(selected - recorded)) or 'none'}.")
        if _review:
            out.extend(_review.review_notes(d))
    if (d.get("project") or {}).get("_history_error"):
        out.append(d["project"]["_history_error"])
    for m in d.get("members", []):
        if m.get("retry_error"):
            out.append(_("Invalid retry link for {member}. Its attempt is counted separately. {reason}",
                         member=m["id"], reason=m["retry_error"]))
        for call in _citation_calls(m):
            for error in call["errors"]:
                out.append(f"{m['id']} / {call['provider']} / {call['seed']} / {call['direction']}: {error}")
    for (search, block, backend), values in d.get("retry_conflicts", {}).items():
        if d["resolved_block_aliases"].get(block, block) in d["block_names"] and backend in d["backends"]:
            observed = ", ".join(f"{m}={_.num(v)}" for m, v in values.items())
            out.append(_("Retry attempts disagree on reported hits for {search} / {block} / {backend} "
                         "({observations}). The search hit count is unknown.",
                         search=search, block=block, backend=backend, observations=observed))
    selected_searches = {m.get("retry_root", m["id"]) for m in d.get("members", ()) if m["kind"] == "run"}
    if d.get("ambiguous_retry_keys"):
        selected = {_project.rec_key(row) for rows in d["raw"].values() for row in rows}
        for key, matches in sorted(d["ambiguous_retry_keys"].items()):
            if key in selected or selected.intersection(matches):
                out.append(_("Retry evidence links {key} to multiple possible references ({matches}). "
                             "Review decisions for this key require verification.", key=key, matches=", ".join(matches)))
    for ((search, block, backend), native), dois in d.get("retry_identity_conflicts", {}).items():
        if (search in selected_searches and backend in d["backends"]
                and d["resolved_block_aliases"].get(block, block) in d["block_names"]):
            out.append(_("Search {search} / {block} / {backend} returned provider ID {native} with "
                         "different DOIs ({dois}). Distinct works are retained.",
                         search=search, block=block, backend=backend, native=native, dois=", ".join(dois)))
    for search, issue in d.get("visible_count_issues", {}).items():
        counts = issue["counts"]
        if issue["conflict"]:
            observations = ", ".join(f"{member}={_.num(hits)}" for member, hits in counts.items())
            out.append(_("Imports disagree on the hit count for search {search} ({observations}). "
                         "This draft leaves the affected totals unknown.", search=search, observations=observations))
        if issue["rows"]:
            zeros = ", ".join(member for member, hits in counts.items() if hits == 0)
            rows = ", ".join(f"{member}={_.num(n)}" for member, n in issue["rows"].items())
            out.append(_("Search {search} has 0 hits recorded in {zeros}. Exported rows by import ({rows}). "
                         "Check the database count and export.", search=search, zeros=zeros, rows=rows))
    for m in d.get("members", []):
        src = m.get("source", {})
        recorded = (src.get("ingested") or "")[:10]
        if recorded and (src.get("search_date") or "") > recorded and _manual_backend(m) in d["backends"]:
            out.append(_("Import {member} recorded a future search date ({date}).",
                         member=m["id"], date=src["search_date"]))
    for search, (hits, acquired) in chain(d.get("manual_surpluses", {}).items(), _selected_retry_surpluses(d)):
        out.append(_("{search}: {hits} reported hits, {acquired} acquired rows. Acquisition gap unknown.",
                     search=search, hits=_.num(hits), acquired=_.num(acquired)))
    for member, (block, row_blocks) in d.get("unallocated_blocks", {}).items():
        out.append(_("Import {member}: hit count belongs to {block}. Its allocation to row blocks ({rows}) is unknown.",
                     member=member, block=block, rows=", ".join(row_blocks)))
    for member, block, backend, call in _acquisitions(d):
        if call.get("hit_count_kind") == "estimate":
            out.append(_("{member} / {block} / {backend}: reported hits are an estimate. Acquisition gap unknown.",
                         member=member, block=block, backend=backend))
    for member, block, backend, page, received, acquired, error in _page_coverage(d):
        if error:
            out.append(error)
        else:
            out.append(_("{member} / {block} / {backend} / {page}: {received} entries received, "
                         "{acquired} rows acquired before venue filtering.",
                         member=member, block=block, backend=backend, page=page,
                         received=_.num(received), acquired=_.num(acquired)))
    for conflict in _screening_evidence(d, s)[1]:
        out.append(_("Provisional screening figure in {file}: {conflict}.",
                     file=_screening_sources(d), conflict=conflict))
    for f in findings:
        if f["kind"] == "backend_failed":
            scope = (_("every call was") if f["all_failed"]
                     else _("{k} of {n} calls were", k=f["n_failed"], n=f["n_total"]))
            line = _(DIAG_CAUSE_MSG.get(f["cause"], DIAG_CAUSE_MSG["other"]),
                     b=f["backend"], scope=scope, code=f.get("code") or "?")
            if f["cause"] == "query":
                line += " " + approval
            if f.get("hint"):
                line += _(" Hint: {hint}.", hint=f["hint"])
            if not f["all_failed"]:
                line += " " + _("Blocks") + ": " + " ".join(f["blocks"])
            out.append(line)
        elif f["kind"] == "call_stage":
            out.append(_("{block} / {b}: {n} retrieved. {reason}", block=f["block"], b=f["backend"],
                         n=_.num(f["retrieved"]), reason=f["message"] or f["cause"]))
        elif f["kind"] == "regression":
            out.append(_("{block} / {b}: the same query returned {prev} hits in {when} and 0 in this run.",
                         block=f["block"], b=f["backend"], prev=_.num(f["prev"]), when=f["when"]))
        elif f["kind"] == "silent_zero":
            out.append(_("{b} returned 0 hits on every block while other databases found up to "
                         "{max}. Either it does not index this subject at all, or it ignored the "
                         "query silently -- check one block by hand in its web interface before "
                         "reporting its zero as evidence.",
                         b=f["backend"], max=_.num(f["best_other"])))
        elif f["kind"] == "vocabulary":
            out.append(_("Block {n}: exactly 0 hits on {bs} -- databases that answered other "
                         "blocks of this run (up to {max} hits). Independent indexes returning "
                         "zero point at the vocabulary, not at an empty field: one synonym group "
                         "probably holds no term these databases use. Drop one group at a time "
                         "and rerun the block before reading this as a gap.",
                         n=f["block"], bs=", ".join(f["zero_on"]), max=_.num(f["healthy_max"]))
                       + " " + approval)
    for member, n, b, error in _failed_calls(d):
        if d.get("project") or error:
            reason = error.get("message") or error.get("kind") or _("Incomplete")
            out.append(f"{member} / {n} / {b}: {reason}")
    for (member, block, backend), n in _negative_citations(d).items():
        if block in d["block_names"] and backend in d["backends"]:
            out.append(f"{member} / {block} / {backend}: " +
                       _("{n} records had negative citation counts. These observations are shown as unknown.", n=n))
    unverified = [m["id"] for m in d.get("members", []) if m.get("unverified_import")]
    if unverified:
        out.append(_("Older imports with no verifiable copy of the parsed records: {ids}.",
                     ids=", ".join(unverified)))
    for m in d.get("damaged_members", []):
        for messages in m["damage"].values():
            out.extend(f"{m['id']} / {message}" for message in messages)
    if any("earliest_verified" in item for item in d.get("provenance", {}).values()):
        out.append(_("Earlier evidence is unreadable. Affected first-discovery dates and new-record counts are unknown."))
    if d.get("incomplete_records") or d.get("incomplete_counts"):
        out.append(_("This draft lists verified evidence. Project totals affected by damaged files are unknown."))
    for m in d.get("members", []) or [dict(id=d["stamp"], oa=d.get("oa", {}))]:
        oa = m.get("oa", {})
        unresolved = oa.get("unresolved", {})
        if oa.get("not_found"):
            out.append(_("{member}: Unpaywall returned HTTP 404 for {n} DOIs. Open-access status is unknown.",
                         member=m["id"], n=_.num(len(oa["not_found"]))))
        if unresolved:
            reasons = Counter(" ".join(str(value) for value in (details.get("kind"), details.get("code"))
                                       if value) for details in unresolved.values())
            summary = ", ".join(f"{k} ({count})" for k, count in sorted(reasons.items()))
            out.append(_("{member}: Unpaywall, {n} unresolved of {total} DOIs ({reasons}); see oa.json.",
                         member=m["id"], n=len(unresolved), total=oa["dois"], reasons=summary))
        if m.get("state") == "partial" or m.get("meta", {}).get("interrupted"):
            out.append(m["id"] + ": " + _("Partial"))
    conflicts = d.get("oa_conflicts_excluded") or [
        r.get("doi") or r.get("title") for r in d.get("unique", ()) if r.get("oa_conflict")]
    if conflicts:
        out.append(_("Conflicting open-access observations for {records}. Status is unknown.",
                     records=", ".join(filter(None, conflicts))))
    needs_review = [r for r in d.get("unique", ()) if r.get("match_review")]
    if needs_review:
        titles = list(dict.fromkeys(r.get("title") or r.get("occurrence_id", "") for r in needs_review))
        out.append(_("{n} records retained for duplicate review. {titles}", n=len(needs_review),
                     titles="; ".join(titles)))
    if d.get("state") == "partial":
        out.append(d["stamp"] + ": " + _("Partial"))
    return out


def _complete_total(provider_counts):
    """A total needs one known count for each participating provider."""
    seen = set()
    total = 0
    for backend, value in provider_counts:
        count = _int(value)
        if count is None or backend in seen:
            return None
        seen.add(backend)
        total += count
    return total if seen else None


def _comparison_history(d):
    if "_comparison_history" not in d:
        d["_comparison_history"] = []
        if _lib and d.get("run") and not d.get("project"):
            if all(callable(getattr(_lib, name, None)) for name in ("comparable_history", "_history_before", "_history_order")):
                d["_comparison_history"] = _lib.comparable_history(Path(d["run"]), d["history"], d.get("queries", {}),
                                                                   (d.get("meta") or {}).get("exploratory"))
            elif d.get("history"):
                print("Historical drift comparison unavailable with this acquisition companion.", file=sys.stderr)
    return d["_comparison_history"]


def _drift(d: dict) -> list[tuple]:
    out = []
    hist = _comparison_history(d)
    if not hist or d.get("project"):
        return out
    for n in d["block_names"]:
        rows = [r for r in hist if r["block"] == n and _lib._history_before(r, d["stamp"])]
        if not rows:
            continue
        candidates = {r["run_id"] for r in rows if r["comparable"]} - {
            r["run_id"] for r in rows if not r["comparable"]}
        if not candidates:
            continue
        last = max((r for r in rows if r["run_id"] in candidates), key=_lib._history_order)["run_id"]
        prior = [(r["backend"], r["count"]) for r in rows if r["run_id"] == last]
        current = d["counts"].get(n, {})
        if {b for b, _ in prior} != set(current) or set(current) != set(d["backends"]):
            continue
        prev = _complete_total(prior)
        now = _complete_total(current.items())
        if prev and now and (max(prev, now) / max(min(prev, now), 1)) > 1.5:
            out.append((n, prev, now, last))
    return out


# ---------------------------------------------------------------------------
# Document model: a list of nodes
#   ("h", level, text)   ("p", text)   ("ul", [items])   ("code", text)
#   ("table", headers, rows)   ("prisma", numbers)   ("hr",)
# Table cells are strings or ("link", text, url).
# ---------------------------------------------------------------------------

def _link(text, url):
    return ("link", str(text), url) if url else str(text)


def _doi_cell(r, link_label="(link)"):
    doi = r.get("doi") or ""
    return _link(doi, f"https://doi.org/{doi}") if doi else _link(link_label, r.get("url")) \
        if r.get("url") else ""


def _groups_text(groups) -> str:
    return " AND ".join("(" + " OR ".join(g) + ")" for g in groups)


REC_HDR = ["Title", "Authors", "Year", "Venue", "Cited", "DOI"]


def _rec_rows(d, recs, full=False, metric=None, lang="en"):
    _ = _i18n.translator(lang)
    rows = []
    for r in recs:
        au = r.get("authors") or []
        au_s = "; ".join(au) if full else "; ".join(au[:3]) + (" et al." if len(au) > 3 else "")
        row = [r.get("title", ""), au_s, r.get("year", ""), r.get("journal", ""),
               _.num(r.get("cited_by")), _doi_cell(r, _("(link)"))]
        if metric:
            v, y = _metric_of(d, r, metric)
            row.append(f"{v:g} ({y})" if v is not None else "")
        rows.append(row)
    return rows


def _sorted(recs, sort, d, metric):
    if sort == "year":
        return sorted(recs, key=lambda r: -(_int(r.get("year")) or 0))
    if sort == "metric":
        return sorted(recs, key=lambda r: -(_metric_of(d, r, metric)[0] or 0))
    return recs   # already by citations


def build(d: dict, level: str = "simple", top: int | None = None, sort: str = "cited",
          metric: str | None = None, lang: str = "en") -> tuple[str, list]:
    """-> (title, nodes). `lang` translates the scaffolding only (i18n.py):
    data, query strings, backend names, flags, file names and the run log
    are reproduced as they are."""
    if top is not None and top < 0:
        raise ValueError("--top must be nonnegative (0 means unlimited)")
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}")
    lvl = LEVELS.index(level)
    _ = _i18n.translator(lang)
    lang = _.lang
    s = stats(d)
    meta, blocks, backends = d["meta"], d["block_names"], d["backends"]
    proj = d.get("project")
    history_damaged = bool(proj and proj.get("_history_error"))
    metric = _report_metric(d, metric)
    have_metrics = bool(d.get("journals"))
    oa_status = _("status saved in references") if s["oa_checked"] else _("not run")
    rec_hdr = [_(h) for h in REC_HDR] + ([_journals.METRICS.get(metric, metric)]
                                         if have_metrics and _journals else [])
    title = (_("Literature search report -- {name}", name=proj["name"]) if proj
             else _("Literature search report -- run {stamp}", stamp=d["stamp"]))
    N = []

    # --- 1. metadata --------------------------------------------------------
    N.append(("h", 1, title))
    N.append(("p", _("Generated by scitech-librarian {version} (report level: {level}). Every "
                     "number below is reproducible from the archived {what} `{dir}`.",
                     version=VERSION, level=level,
                     what=_("research directory") if proj else _("run directory"),
                     dir=Path(d["run"]).name)))
    if meta.get("exploratory"):
        N.append(("p", _("Exploratory search. Project PRISMA totals omit this run.")))
    if d.get("exploratory_members"):
        N.append(("p", _("Exploratory searches omitted from project PRISMA totals: {members}.",
                         members=", ".join(d["exploratory_members"]))))
    mode = _("counts only (no records fetched)") if meta.get("counts_only") \
        else _("full fetch, up to {limit} records per block and backend",
               limit=meta.get("limit") or _("n/a"))
    if meta.get("manual_only"):
        mode = _("Manual imports")
    elif meta.get("unknown_mode"):
        mode = _("not recorded")
    elif meta.get("mixed_modes") and not meta.get("counts_only"):
        mode = _("Mixed acquisition settings (see individual runs)")
    started = meta.get("started", d["stamp"])
    if not proj:
        started = meta.get("recorded_local") or started
        if _aware_clock(started) is None:
            started = f"{started} ({_('timezone unknown')})"
    if meta.get("date_range"):
        start, end = meta["date_range"]
        started = _("{start} to {end}", start=start, end=end)
    rows = [[_("Acquisition dates") if proj else _("Run started"), started]]
    if proj:
        rows += [[_("Calendar dates"), _("Original local run start or import day. Legacy wall times with unknown offsets have uncertain cross-zone order.")],
                 [_("Project"), proj["name"]], [_("Description"), proj.get("description") or "-"],
                 [_("Sources"), _("{runs} automated run(s), {manual} manual source(s)",
                                  runs=sum(1 for m in d["members"] if m["kind"] == "run"),
                                  manual=sum(1 for m in d["members"] if m["kind"] == "manual"))]]
    else:
        rows += [[_("Acquisition version"), meta.get("version") or _("not recorded")],
                 [_("Duration"), f"{meta.get('duration_s', 0):.0f} s" if meta.get("duration_s") else _("n/a")],
                 [_("Query file"), meta.get("query_file", "queries.json")]]
    rows += [[_("Blocks"), ", ".join(blocks)],
             [_("Backends / sources"), ", ".join(backends)],
             [_("Mode"), mode],
             [_("Non-curated venue filter"), _("off (--keep-junk)") if meta.get("keep_junk") else _("on")],
             [_("Open-access lookup"), "Unpaywall" if meta.get("pdfs") else oa_status],
             [_("Journal metrics"), _("on file for {n} journals", n=len(d["journals"])) if have_metrics
              else _("none (journals.py fetch)")],
             [_("Filters"), ", ".join(f"{k}={v}" for k, v in d["filters"].items()) or _("none")]]
    if not proj:
        rows.append([_("Interrupted"), _("yes") if meta.get("interrupted") else _("no")])
        if d.get("state"):
            rows.append([_("Run status"), _("Partial") if d["state"] == "partial" else _("Complete")])
    N.append(("table", [_("Item"), _("Value")], rows))
    citation_rows = []
    for member in d.get("members", []):
        for call in _citation_calls(member):
            citation_rows.append([member["id"], call["seed"], call["provider"], call["direction"],
                                  _.num(call["reported_hits"]), _.num(call["received"]),
                                  _.num(call["retrieved"]), call["stop"],
                                  _("Partial") if call["status"] == "partial" else _("Complete")])
    if citation_rows:
        N.append(("h", 2, _("Citation searching")))
        N.append(("p", _("Citation searches follow indexed links from explicit seed DOIs for one generation. "
                         "Received rows include unusable and repeated responses; retrieved records retain "
                         "repeat finds across seeds, directions and providers. Unknown reported totals are --. "
                         "These records belong to the citation-searching route, outside database hit totals.")))
        N.append(("table", [_("Source"), _("Seed DOI"), _("Backend"), _("Direction"), _("Reported hits"),
                            _("Received rows"), _("Retrieved"), _("Stop reason"), _("Run status")], citation_rows))
    if s["acquisitions"] and (lvl > 0 or s["capped"] or meta.get("mixed_modes")):
        N.append(("table", [_("Source"), _("Block"), _("Backend"), _("Effective limit"),
                            _("Ordering"), _("Stop reason")],
                  [[member, block, backend, _.num(call.get("effective_limit")),
                    str(call.get("ordering", "--")), str(call.get("stop_reason", "--"))]
                   for member, block, backend, call in s["acquisitions"]]))

    # --- 1b. diagnostics ------------------------------------------------------
    # Before anything a reader might scroll past: a zero produced by an expired
    # key or a wrong synonym must never be read as a result (3.6.0).
    diag = diagnostics(d, lang, s=s)
    if diag:
        N.append(("h", 2, _("Diagnostics")))
        N.append(("p", _("Review these archive diagnostics before interpreting the results.")))
        N.append(("ul", diag, "literal"))

    # --- 2. sources (project) -------------------------------------------------
    if proj:
        N.append(("h", 2, _("Sources")))
        if d.get("record_selection"):
            N.append(("p", _("Archive inventory before block and provider selection. Record counts reflect the selected calls.")))
        else:
            N.append(("p", _("Every search that feeds this report, oldest first. 'New here' counts "
                             "unique records that no earlier source had found -- what each search added.")))
        if any(m.get("retry_root") for m in d["members"]):
            N.append(("p", _("Each attempt shows the records it retrieved. Project totals count matching "
                             "retrievals and agreeing hit counts once per search, block and provider.")))
        first = Counter(_first_in_selection(d).values())
        uncertified = {_occurrence_member(r) for rows in d["raw"].values() for r in rows
                       if d["provenance"][_key(r)].get("earliest_verified") == r.get("member_date")}
        retrieved_by_member = Counter(_occurrence_member(r) for r in chain(
            chain.from_iterable(d["raw"].values()), d["junk"]))
        rows = []
        for m in d["members"]:
            desc = (m.get("meta", {}).get("query_file", "") if m["kind"] == "run"
                    else m.get("source", {}).get("origin", ""))
            label = m.get("label") or desc
            if m.get("retry_root"):
                retry = _("Retry of {parent} (search {search})", parent=m["meta"]["retry_of"], search=m["retry_root"])
                label = f"{label} — {retry}" if label else retry
            source_name = m.get("source", {}).get("name")
            if source_name and source_name != m["id"] and source_name != label:
                label = f"{source_name} ({label})" if label else source_name
            search_date = m.get("source", {}).get("search_date")
            if search_date:
                label += " (" + _("searched on {date}", date=search_date) + ")"
            member = (m["kind"], m["id"])
            missing = (_missing_records(m, *d.get("record_selection", (None, None)), d.get("resolved_block_aliases"))
                       or "junk" in m.get("damage", {}))
            retained = (_("Incomplete ({n} known)", n=_.num(retrieved_by_member[member]))
                        if missing else str(retrieved_by_member[member]))
            new_here = "--" if missing or history_damaged or member in uncertified else str(first[member])
            local = (m.get("source") or m.get("meta") or {}).get("recorded_local") or m["date"]
            zone = _(_project.audit.clock_zone(local))
            rows.append([m["id"], m["kind"], m["date"][:16], m.get("method", ""), retained, new_here, label, zone])
        N.append(("table", [_("Source"), _("Kind"), _("Date"), _("Method"), _("Records"),
                            _("New here"), _("Label / origin"), _("Recording zone")], rows))

    # --- 3. search strategy ---------------------------------------------------
    N.append(("h", 2, _("Search strategy")))
    if "crossref" in backends:
        N.append(("p", _("The built-in Crossref search uses the first term in each group. "
                         "Its reported hits describe the archived query sent to Crossref.")))
    if not proj:
        N.append(("p", _("Each block is one structural query -- a conjunction of synonym groups, "
                         "(a OR b) AND (c OR d) -- rendered into every backend's native grammar. "
                         "The strings below are exactly what was sent (PRISMA-S item 8){tail}", tail=".")))
    else:
        N.append(("p", _("Strategies are listed by source and search date. Missing archived queries are unknown.")))
    for n in blocks:
        b = d["blocks"].get(n, {})
        N.append(("h", 3, _("Block {n}: {title}", n=n, title=b.get("title", n))))
        if b.get("note"):
            N.append(("p", _("Purpose: {note}", note=b["note"])))
        if b.get("groups"):
            N.append(("code", _groups_text(b["groups"])))
            if b.get("arxiv_groups"):
                N.append(("p", _("arXiv receives groups {groups} only (nested-boolean limitation).",
                                 groups=b["arxiv_groups"])))
        if proj:
            qrows = []
            for member in d["members"]:
                if member["kind"] == "run":
                    for original, queries in member.get("queries", {}).items():
                        if d["resolved_block_aliases"].get(original, original) == n:
                            qrows.extend([member["id"], member["date"][:10], bk, q]
                                         for bk, q in queries.items() if bk in backends)
                else:
                    src = member.get("source", {})
                    block = src.get("block") or "MANUAL"
                    if (_manual_backend(member) in backends and member.get("method") == "database"
                            and d["resolved_block_aliases"].get(block, block) == n):
                        qrows.append([member["id"], src.get("search_date") or _("not recorded"),
                                      _manual_backend(member), src.get("search_query") or _("not recorded")])
            headers = [_("Source"), _("Search dates"), _("Backend"), _("Query string sent")]
        else:
            qrows = [[bk, d["queries"].get(n, {}).get(bk) or _("not recorded")] for bk in backends
                     if not bk.startswith("manual:")]
            headers = [_("Backend"), _("Query string sent")]
        if qrows:
            N.append(("table", headers, qrows))

    # --- 4. results summary ---------------------------------------------------
    N.append(("h", 2, _("Results summary")))
    mixed = bool(s["other_by"]) or s["n_other"] is None
    db_columns = s["db_backends"]
    hdr = [_("Block")] + db_columns + [_("Database hits")]
    if mixed:
        hdr.append(_("Other-method records"))
    hdr.extend([_("Retrieved"), _("Unique")])
    rows = []
    def by_block(records):
        return Counter(b for r in records for b in (r.get("blocks") or [r.get("block")]))

    update = bool(d["filters"].get("diff"))
    uniq_block = by_block(d.get("acquired_unique", d["unique"]))
    if update:
        hdr.append(_("New to project"))
        new_block = by_block(d["unique"])
        uncertain = by_block(d.get("uncertain_discoveries", []))
    for n in blocks:
        c = s["db_counts"][n]
        ident = _hit_sum(c.values())
        if any(n in rows and n != block for block, rows in d.get("unallocated_blocks", {}).values()):
            ident = None
        cells = []
        for bk in db_columns:
            v = c.get(bk)
            if bk in c and (v == "ERR" or v is None):
                known = (d.get("known_counts", {}) if v == "ERR" else d.get("manual_known_counts", {})).get(n, {}).get(bk)
                cells.append(_("Incomplete") if known is None else _("Incomplete ({n} known)", n=_.num(known)))
            else:
                cells.append(_.num(v) if v is not None else "-")
        retrieved, unique = _.num(s["retrieved_block"].get(n, 0)), _.num(uniq_block.get(n, 0))
        block_incomplete = d.get("incomplete_records") and any(
            _missing_records(m, [n], backends, d.get("resolved_block_aliases")) or "junk" in m.get("damage", {}) for m in d["members"])
        if block_incomplete:
            retrieved = _("Incomplete ({n} known)", n=retrieved)
            unique = _("Incomplete ({n} known)", n=unique)
        if history_damaged:
            unique = "--"
        if d.get("incomplete_counts"):
            cells = [_("Incomplete ({n} known)", n=cell) if type(c.get(bk)) is int else cell
                     for bk, cell in zip(db_columns, cells)]
            ident = None
        other = [_.num(None if block_incomplete else s["other_block"][n])] if mixed else []
        rows.append([n] + cells + [_.num(ident)] + other + [retrieved, unique])
        if update:
            rows[-1].append("--" if history_damaged or block_incomplete or uncertain[n] else str(new_block[n]))
    totals = [_.num(s["identified"][bk]) for bk in db_columns]
    total_hits = s["n_identified"]
    if d.get("incomplete_counts"):
        totals, total_hits = ["--"] * len(db_columns), None
    rows.append([_("Total")] + totals + [_.num(total_hits)] + ([_.num(s["n_other"])] if mixed else [])
                + [_.num(s["n_retrieved"]), _.num(s["n_unique"])])
    if update:
        rows[-1].append("--" if history_damaged or d.get("incomplete_records") or uncertain else str(len(d["unique"])))
    if _selected_pending_wos(d):
        rows[-1][0] = _("Archived total")
        N.append(("p", _("The acquisition and PRISMA totals below cover published archives. "
                         "Additional Web of Science observations are listed in Diagnostics.")))
    N.append(("table", hdr, rows))
    N.append(("p", _("Identified counts depend on database coverage and query syntax{proj}. Retrieved counts "
                     "downloaded or ingested records before the venue filter. Unique counts the retained "
                     "references after deduplication.",
                     proj=_(". Manual database totals remain unknown until a search count is recorded") if proj else "")))
    if any(key in d["filters"] for key in ("year_from", "year_to", "min_metric", "min_citations", "oa_only", "diff")):
        N.append(("p", _("Acquisition and screening totals cover the selected sources. Before the per-block display "
                         "limit, {shown} unique references match the bibliography filters; {removed} are omitted.",
                         shown=_.num(s["n_displayed"]), removed=_.num(s["n_display_removed"]))))
        if s["display_missing"]:
            labels = {"year": _("Year"), "citations": _("Cited"), "oa": _("Open access"), "metric": _("Journal metrics")}
            N.append(("p", _("Missing filter evidence (counts may overlap): {values}.",
                             values=", ".join(f"{labels.get(k, k)}={_.num(v)}" for k, v in s["display_missing"].items()))))
    if update:
        N.append(("p", _("Discovery dates use the full project history. The dated view includes earlier formal "
                         "discoveries inside the window. Without a date window, only first discoveries by selected "
                         "sources are shown. Omitted pilots and excluded sources retain their original credit.")))
    failed = [(n, b) for _, n, b, e in _failed_calls(d) if e.get("kind") != "repeated_page"]
    if failed:
        N.append(("p", _("Failed calls: {calls}.",
                         calls=", ".join(f"{n}/{b}" for n, b in failed))))

    # --- 5. timeline (project) ------------------------------------------------
    if proj:
        runs = [m for m in d["members"] if m["kind"] == "run"]
        if len(runs) >= 1:
            N.append(("h", 2, _("Timeline")))
            N.append(("p", _("Per-block hit totals in each automated run (sum over backends), "
                             "oldest first; drift shows how the indexes -- or the queries -- changed.")))
            hdr = [_("Block")] + [m["id"] for m in runs]
            calls = {(member, n) for member, n, b, e in _failed_calls(d)}
            rows = []
            for n in blocks:
                row = [n]
                for m in runs:
                    values = [v for b, v in m["counts"].get(n, {}).items() if b in backends]
                    total = _hit_sum(values)
                    if not values:
                        cell = "-"
                    elif total is None:
                        cell = _("Incomplete")
                    elif (m["id"], n) in calls:
                        cell = _("{n} (partial retrieval)", n=_.num(total))
                    else:
                        cell = _.num(total)
                    row.append(cell)
                rows.append(row)
            N.append(("table", hdr, rows))
        fs = Counter((r.get("first_seen") or "")[:7] for r in d.get("acquired_unique", d["unique"]) if r.get("first_seen"))
        if fs:
            N.append(("h", 3, _("When records entered the project")))
            N.append(("table", [_("Month"), _("Records first seen")],
                      [[k, str(v)] for k, v in sorted(fs.items())]))

    # --- 6. PRISMA -----------------------------------------------------------
    N.append(("h", 2, _("PRISMA 2020 flow")))
    pn = prisma_numbers(d, s)
    pn["lang"] = lang                     # render.py draws the flow in the same language
    N.append(("prisma", pn))
    man = _.num                           # None -> '--'
    frows = [[_("Records identified from databases"), man(pn["identified"])]]
    frows += [[f"  {bk}", man(v)] for bk, v in pn["identified_by"].items()]
    if pn["other_by"]:
        frows.append([_("Records identified via other methods"), man(pn["other"])])
        frows += [[f"  {k}", man(v)] for k, v in pn["other_by"].items()]
    frows += [[_("Records retrieved (downloaded / ingested)"), man(pn["retrieved"])],
              [_("Database records acquired"), man(pn["db_acquired"])],
              [_("Database hits not acquired"), man(pn["db_unacquired"])],
              [_("Removed before screening: automation (non-curated venues)"),
               man(pn["automation_removed"])],
              [_("Duplicates within databases") if mixed else _("Removed before screening: duplicates"),
               man(pn["db_duplicates_removed"])],
              [_("Database records available for screening") if pn["other_by"] else _("Records to screen (unique)"),
               man(pn["to_screen"])],
              [_("Records screened"), man(pn["screened"])],
              [_("Records excluded at screening"), man(pn["excluded"])],
              [_("Reports sought for retrieval"), man(pn["sought"])],
              [_("Reports not retrieved"), man(pn["not_retrieved"])],
              [_("Reports assessed for eligibility"), man(pn["assessed"])]]
    frows.append([_("Reports excluded:"), man(pn["fulltext_excluded"])])
    for reason, k in pn["excluded_reasons"].items():
        frows.append([_("  excluded: {reason}", reason=reason), man(k)])
    if pn["other_by"]:
        frows.extend([[_(label), man(pn[key])] for label, key in (
            ("Duplicates across all routes", "duplicates_removed"),
            ("Duplicates within other methods", "other_duplicates"),
            ("Other-method records also found in databases", "cross_route"),
            ("Unique records found only by other methods", "other_only"),
            ("Unique records across all routes", "all_unique"))])
        frows += [[_("Excluded at title screening"), man(pn["other_title_excluded"])],
                  [_("Other methods: reports sought"), man(pn["other_sought"])],
                  [_("Other methods: reports not retrieved"), man(pn["other_not_retrieved"])],
                  [_("Other methods: reports assessed"), man(pn["other_assessed"])]]
        frows.append([_("Other methods: reports excluded"), man(pn["other_fulltext_excluded"])])
        for reason, k in pn["other_excluded_reasons"].items():
            frows.append([_("  other methods, excluded: {reason}", reason=reason), man(k)])
    frows += [[_("Studies included"), man(pn["studies_included"])],
              [_("Reports of included studies"), man(pn["reports_included"])]]
    N.append(("table", [_("Stage"), "n"], frows))
    if pn["reports_included"] and pn["studies_included"] is None:
        N.append(("p", _("The study count requires complete study links or a supported study total.")))
    if d.get("project_exclusions") is not None:
        N.append(("table", [_("Project context"), "n"],
                  [[_("Project-wide records excluded"), man(d["project_exclusions"])]]))
    if d.get("screening_scoped") and pn["screened"] is None and pn["excluded"] is None:
        N.append(("p", _("Screening totals for this selection have not been recorded.")))
    N.append(("p", _("Manual figures come from {file}. '--' marks an unknown or provisional count. "
                     "Identified counts are database-reported hits. Retrieved counts include records "
                     "downloaded up to `--limit` and records imported manually.", file=_screening_sources(d))))

    N.append(("h", 3, _("PRISMA-S search-reporting checklist")))
    N.append(("table", [_("Item"), _("Requirement"), _("This search")], _prisma_s_rows(d, s, lang)))

    if d.get("screening_scoped"):
        context = [[_(label), d["prisma"][field]] for field, label in (
            ("search_filters", "Search filters"), ("citation_searching", "Citation searching"),
            ("other_methods", "Other methods"), ("prior_work", "Prior work"), ("peer_review", "Peer review"))
            if d["prisma"].get(field)]
        if context:
            N.append(("p", _("Archived form context. Applicability to the selected searches is unconfirmed.")))
            N.append(("table", [_("Requirement"), _("Source")], context))
    broader = [m for m in d.get("members", ()) if m["kind"] == "manual" and m.get("n_records")
               and not _manual_search_selected(d, m)]
    if broader:
        N.append(("p", _("These export searches cover a different block. Their applicability to the selected rows is unconfirmed.")))
        N.append(("table", [_("Source"), _("Platform"), _("Search dates"), _("Query string sent")],
                  [[m["id"]] + [m["source"].get(field) or _("not recorded")
                                for field in ("platform", "search_date", "search_query")] for m in broader]))

    # --- 7. records ----------------------------------------------------------
    if d["unique"]:
        top_n = top if top is not None else (10 if lvl == 0 else None)
        heading = _("New project references") if update else _("Records")
        N.append(("h", 2, _("Top {n} records per block", n=top_n) if top_n else heading))
        N.append(("p", _("Deduplicated across sources, sorted by {sort}.{tail}", sort=_({"cited": "Cited", "year": "Year", "metric": "Journal metrics"}[sort]),
                         tail="" if not top_n or update else
                         (_(" The complete set is in all_records.csv / .ris of each run.") if proj
                          else _(" The complete set is in all_records.csv / .ris.")))))
        for n in blocks:
            recs = [r for r in d["unique"] if n in (r.get("blocks") or [r.get("block")])]
            if not recs:
                continue
            recs = _sorted(recs, sort, d, metric)
            N.append(("h", 3, _("Block {n} ({k} unique)", n=n, k=len(recs))))
            sel = recs[:top_n] if top_n else recs
            if lvl == 2:
                for r in sel:
                    N.append(("h", 4, r.get("title", "")))
                    au = "; ".join(r.get("authors") or []) or _("(no authors)")
                    cited = r.get("cited_by")
                    line = f"{au}. {r.get('journal', '')} ({r.get('year', '')}). " + (
                        _("Cited by {k}.", k=_.num(cited)) if cited is not None else _("Citation count unknown."))
                    found = r.get("found_by") or sorted(s["found_by"].get(_key(r), {r.get('backend', '?')}))
                    line += _(" Found by (project-wide): {who}." if proj or update and d.get("provenance") else " Found by: {who}.", who=", ".join(found))
                    if (proj or update) and r.get("first_seen"):
                        line += _(" First seen in project on {date}.", date=r["first_seen"][:10])
                    if have_metrics:
                        v, y = _metric_of(d, r, metric)
                        if v is not None:
                            line += f" {metric}: {v:g} ({y})."
                    if r.get("doi"):
                        line += f" DOI: {r['doi']}"
                    elif r.get("url"):
                        line += f" URL: {r['url']}"
                    if "is_oa" in r:
                        line += _(" OA: {yn}", yn=_("yes") if r.get("is_oa") else _("no")) \
                                + (f" ({r['oa_pdf']})" if r.get("oa_pdf") else "")
                    N.append(("p", line, "literal"))
                    if r.get("abstract"):
                        N.append(("p", _("Abstract: ") + r["abstract"], "literal"))
            else:
                N.append(("table", rec_hdr, _rec_rows(d, sel, lang=lang, metric=metric if have_metrics else None)))

    # --- 8. intermediate analyses ---------------------------------------------
    if lvl >= 1 and d.get("acquired_unique", d["unique"]):
        N.append(("h", 2, _("Source overlap")))
        rows = [[bk, str(s["retrieved"].get(bk, 0) + s["junk_by"].get(bk, 0)), str(s["exclusive"].get(bk, 0)),
                 str(s["junk_by"].get(bk, 0))] for bk in backends]
        N.append(("table", [_("Source"), _("Retrieved"), _("Found only here"), _("Filtered venues")], rows))
        N.append(("p", _("'Found only here' counts unique records no other source returned "
                         "-- a measure of each database's marginal contribution.")))

        N.append(("h", 2, _("Distributions")))
        ys = sorted(s["years"].items())
        if ys:
            N.append(("h", 3, _("Publication year")))
            N.append(("table", [_("Year"), _("Records")], [[y, str(k)] for y, k in ys]))
        if s["venues"]:
            N.append(("h", 3, _("Top venues")))
            rows = []
            for j, k, entry in s["venues"][:15]:
                row = [j, str(k)]
                if have_metrics:
                    v, y = _journals.metric_value(entry, metric)
                    row.append(f"{v:g} ({y})" if v is not None else "")
                rows.append(row)
            N.append(("table", [_("Venue"), _("Records")] + ([_journals.METRICS.get(metric, metric)]
                                                             if have_metrics else []), rows))
        if s["authors"]:
            N.append(("h", 3, _("Most frequent authors")))
            N.append(("table", [_("Author"), _("Records")],
                      [[a, str(k)] for a, k in s["authors"].most_common(15)]))
        if s["oa_checked"]:
            N.append(("h", 3, _("Open access")))
            N.append(("p", _("Of {n} references with a recorded status, {oa} have an open-access copy ({pct}%).", oa=s["n_oa"], n=s["oa_checked"],
                             pct=f"{100 * s['n_oa'] / s['oa_checked']:.0f}")))
        if have_metrics:
            N.extend(_metrics_section(d, s, metric, lang))
        if s["junk_venues"]:
            N.append(("h", 2, _("Filtered non-curated venues")))
            N.append(("table", [_("Venue"), _("Records removed")],
                      [[v, str(k)] for v, k in s["junk_venues"].most_common(20)]))
    if lvl >= 1 and d["history"] and not proj:
        N.append(("h", 2, _("Count history")))
        N.append(("p", _("Per-block totals across archived runs (counts_history.csv); "
                         "drift shows how the indexes -- or your queries -- changed.")))
        groups = defaultdict(list)
        for entry in d["history"]:
            groups[entry["run_id"], entry["block"]].append((entry["backend"], entry["count"]))
        totals = {}
        for key, pairs in groups.items():
            total = _complete_total(pairs)
            totals[key] = _("Incomplete") if total is None else _.num(total)
        dates = {r["run_id"]: r.get("acquisition_order") or r["timestamp"] for r in d["history"]}
        rows = [[ident] + [totals.get((ident, n), "-") for n in blocks]
                for ident in sorted(dates, key=lambda ident: (dates[ident], ident))[-6:]]
        N.append(("table", [_("Source")] + blocks, rows))
    if lvl >= 1:
        errs = [ln for ln in d["log"].splitlines() if "ERROR" in ln]
        if errs:
            N.append(("h", 2, _("Errors")))
            N.append(("code", "\n".join(errs)))

    # --- 9. full dumps --------------------------------------------------------
    if lvl == 2:
        raw_hdr = [_(h) for h in REC_HDR]
        if d["raw"]:
            N.append(("h", 2, _("Per-source raw results (before deduplication)")))
            for stem, recs in d["raw"].items():
                if not recs:
                    continue
                N.append(("h", 3, _("{stem} ({n} records)", stem=stem, n=len(recs))))
                rows = _rec_rows(d, recs, full=True, lang=lang)
                if update:
                    for row, r in zip(rows, recs):
                        evidence = d.get("provenance", {}).get(_key(r), {})
                        row.extend([evidence.get("first_seen", "")[:10] or "--",
                                    ", ".join(evidence.get("found_by", []))])
                    N.append(("table", raw_hdr + [_("First seen in project"), _("Project sources")], rows))
                else:
                    N.append(("table", raw_hdr, rows))
        if d["junk"]:
            N.append(("h", 2, _("Filtered records")))
            N.append(("table", raw_hdr + [_("Source")],
                      [row + [r.get("backend", "")] for row, r in
                       zip(_rec_rows(d, d["junk"], full=True, lang=lang), d["junk"])]))
        if meta.get("backend_config"):
            N.append(("h", 2, _("Backend configuration")))
            rows = [[b, c.get("url", "(driver)"), c.get("auth", "none"),
                     c.get("paging", "-")] for b, c in meta["backend_config"].items()]
            N.append(("table", [_("Backend"), _("Endpoint"), _("Auth"), _("Paging")], rows))
        if proj:
            N.append(("h", 2, "project.json"))
            N.append(("code", json.dumps(proj, indent=2)))
            for m in d["members"]:
                if m["kind"] == "manual" and m.get("source"):
                    N.append(("h", 3, f"manual/{m['id']}/source.json"))
                    N.append(("code", json.dumps(m["source"], indent=2)))
        if d["prisma"]:
            N.append(("h", 2, Path(d["prisma_file"]).name))
            N.append(("code", json.dumps(d["prisma"], indent=2)))
        if d["log"]:
            N.append(("h", 2, _("Run log")))
            N.append(("code", d["log"]))
        N.append(("h", 2, _("Environment")))
        env = meta.get("environment", {})
        rows = [[_("Python"), env.get("python") or _("not recorded")],
                [_("Platform"), env.get("platform") or _("not recorded")],
                [_("Report renderer"), VERSION],
                [_("Report generated"), time.strftime("%Y-%m-%d %H:%M")]]
        N.append(("table", [_("Item"), _("Value")], rows))

    # --- 10. suggestions ------------------------------------------------------
    N.append(("h", 2, _("Suggestions")))
    N.append(("ul", suggest(d, s, lang)))
    return title, N


def _metrics_section(d, s, metric, lang: str = "en") -> list:
    """Top venues by the chosen metric among venues in the record set, and the
    evolution table for venues with two or more years on file."""
    _ = _i18n.translator(lang)
    N = [("h", 2, _("Journal metrics"))]
    label = _journals.METRICS.get(metric, metric)
    N.append(("p", _("Metric: {label} ({metric}), from {dir}/journals/metrics.json (journals.py). "
                     "Values are kept per year; OpenAlex figures are snapshots taken in the fetch "
                     "year (the API serves only current values); the evolution table shows every "
                     "year on file for venues that appear in this record set.",
                     label=label, metric=metric, dir=Path(d["outdir"]).name)))
    rows, evo = [], []
    for name, count, e in s["venues"]:
        if not e:
            continue
        v, y = _journals.metric_value(e, metric)
        if v is not None:
            rows.append((v, [name, str(count), f"{v:g}", y, *_journals.quartile_values(e, metric, y)]))
        series = e.get("metrics", {}).get(metric) or {}
        years = _journals.metric_years(series)
        if len(years) >= 2:
            evo.append([name] + [f"{series[yy]:g}" for yy in years] + [", ".join(years)])
    rows.sort(key=lambda x: -x[0])
    if rows:
        N.append(("h", 3, _("Venues in this set by {label}", label=label)))
        headers = [_("Venue"), _("Records"), label, _("Year"), _("Q")]
        displayed = [row for _, row in rows[:25]]
        if any(row[-1] for row in displayed):
            headers.append(_("Legacy Q (provider unknown)"))
        else:
            displayed = [row[:-1] for row in displayed]
        N.append(("table", headers, displayed))
    if evo:
        N.append(("h", 3, _("{label}: evolution", label=label)))
        width = max(len(r) for r in evo)
        N.append(("table", [_("Venue")] + [f"y{i}" for i in range(1, width - 1)] + [_("Years")],
                  [r[:-1] + [""] * (width - len(r)) + [r[-1]] for r in evo]))
    return N


def _manual_search_selected(d, member):
    block = member.get("source", {}).get("block") or "MANUAL"
    selected_blocks, _ = d.get("record_selection", (None, None))
    return (_manual_backend(member) in d["backends"]
            and (selected_blocks is None or d.get("resolved_block_aliases", {}).get(block, block) in selected_blocks))


def _uncertain_run_settings(d):
    blocks, backends = d.get("record_selection", (None, None))
    aliases = d.get("resolved_block_aliases", {})
    for member in d.get("members", ()):
        if "archived_call_scope" in member and _scope_overlaps(member, blocks, backends, aliases):
            yield member["id"]


def _run_restriction(mode, _):
    counts_only, limit = mode
    if counts_only:
        return _("counts only, no records")
    if limit is None:
        return _("not recorded")
    return _("record download capped at {limit} per block and backend, in provider order", limit=limit or _("n/a"))


def _prisma_s_rows(d, s, lang: str = "en") -> list:
    _ = _i18n.translator(lang)
    meta, backends = d["meta"], d["backends"]
    started = meta.get("started", d["stamp"])
    p = {} if d.get("screening_scoped") else d["prisma"]
    missing = _("not recorded")
    manual = [m for m in d.get("members", ()) if m["kind"] == "manual" and _manual_search_selected(d, m)]
    selected_runs = {}
    selected_backends = set()
    for member, _block, backend, _hits in _selected_run_calls(d):
        selected_runs[member["id"]] = member
        selected_backends.add(backend)
    by_method = defaultdict(list)
    for m in manual:
        by_method[m.get("method", "other")].append(m["id"])
    database_searches = defaultdict(list)
    for m in manual:
        if m["method"] == "database":
            database_searches[m["source"].get("search_id") or m["id"]].append(m)
    database_sources = []
    for search, batches in database_searches.items():
        names = dict.fromkeys(m["source"].get("display_name") or _manual_backend(m) for m in batches)
        ids = ", ".join(m["id"] for m in batches)
        platforms = dict.fromkeys(m["source"].get("platform") or missing for m in batches)
        database_sources.append(f"{' / '.join(names)} ({_('Platform')}: {' / '.join(platforms)}; {search}; {ids})")
    dbs = [b for b in backends if b in selected_backends]
    uncertain_runs = set(_uncertain_run_settings(d))
    n_runs = len(selected_runs.keys() | uncertain_runs)
    if uncertain_runs:
        updates = _("{n} selected run archive(s). Settings unverified for {members}.",
                    n=n_runs, members=", ".join(sorted(uncertain_runs)))
    elif d.get("project"):
        updates = _("{n} run(s) combined; see Timeline", n=n_runs)
    elif d["history"] is None:
        updates = _("Count history unavailable")
    else:
        cutoff = d["stamp"].partition("-")[0]
        previous = {r["run_id"] for r in d["history"]
                    if r.get("earlier", r["timestamp"] < cutoff)}
        updates = (_("{n} earlier run(s) archived; counts tracked in counts_history.csv", n=len(previous))
                   if previous else _("No strictly earlier start is recorded in the count history"))
        pilots = {r["run_id"] for r in d["history"] if r["run_id"] in previous and r.get("exploratory")}
        retries = {r["run_id"] for r in d["history"] if r["run_id"] in previous and r.get("retry_of")}
        if pilots:
            updates += _(". Includes {n} exploratory run(s).", n=len(pilots))
        if retries:
            updates += _(" Includes {n} archived retry link(s).", n=len(retries))
        if any(r.get("uncertain_order") for r in d["history"]):
            updates += _(" Missing offsets leave the order of some starts uncertain.")
        elif any(r["run_id"] in previous and not r.get("known_instant") for r in d["history"]):
            updates += _(" Legacy comparisons use recorded wall times with unknown offsets.")
    modes = {ident: (m["meta"].get("counts_only"), m["meta"].get("limit")) for ident, m in selected_runs.items()
             if ident not in uncertain_runs}
    if uncertain_runs:
        lines = [f"{ident}: {_run_restriction(mode, _)}" for ident, mode in modes.items()]
        lines.extend(f"{ident}: {missing}" for ident in sorted(uncertain_runs))
        restrictions = "; ".join(lines)
    elif modes and all(counts_only for counts_only, _limit in modes.values()):
        restrictions = _("counts only, no records")
    elif len(set(modes.values())) > 1:
        restrictions = _("Mixed acquisition settings (see individual runs)")
    else:
        restrictions = _run_restriction(next(iter(modes.values()), (None, None)), _)
    auto = {
        "1": "; ".join(part for part in (
             _("{dbs} (documented public APIs)", dbs=", ".join(dbs)) if dbs else "",
             _("Manual database exports: {names}", names="; ".join(database_sources))
             if by_method["database"] else "") if part) or missing,
        "2": (_("1 database, one structural query per block rendered into each native grammar; "
                "see Search strategy") if len(dbs) == 1 else
              _("{n} databases, one structural query per block rendered into each native "
                "grammar; see Search strategy", n=len(dbs))),
        "3": missing,
        "4": ", ".join(by_method["website"]) if by_method["website"] else _("none recorded"),
        "5": ", ".join(by_method["citation"]) or (p.get("citation_searching") or "").strip() or missing,
        "6": ", ".join(by_method["expert"]) if by_method["expert"] else _("none recorded"),
        "7": ", ".join(by_method["organisation"] + by_method["other"]) or (p.get("other_methods") or "").strip() or missing,
        "8": _("reported verbatim per backend under Search strategy; archived in queries.json{tail}",
               tail=_(" of each run") if d.get("project") else "") if dbs else "",
        "9": restrictions,
        "10": p.get("search_filters") or missing,
        "11": (p.get("prior_work") or "").strip() or missing,
        "12": updates,
        "13": _("searched on {date}", date=started) if dbs else missing,
        "14": (p.get("peer_review") or "").strip() or missing,
        "15": _("{n} identified from databases", n=_.num(s["n_identified"]))
              + (_(", {n} via other methods", n=_.num(s["n_other"])) if s["other_by"] or s["n_other"] is None else "")
              + _("; {r} retrieved; {u} unique", r=_.num(s["n_retrieved"]), u=_.num(s["n_unique"])),
        "16": _("DOI match or corroborated full title, year and authors; {n} duplicates removed",
                n=_.num(s["n_dupes"])),
    }
    if not dbs:
        auto["2"] = missing
    strategies = [auto["8"]] if auto["8"] else []
    strategies.extend(f"{m['id']}: {m['source'].get('search_query') or missing}"
                      for m in manual if m["method"] == "database")
    auto["8"] = "; ".join(strategies) or missing
    if d.get("project"):
        dates = [m["date"] for m in selected_runs.values()]
        dates.extend(f"{m['id']}: {m['source'].get('search_date') or missing}" for m in manual)
        auto["13"] = "; ".join(dates) or missing
    rows = []
    for num, name, kind in PRISMA_S_ITEMS:
        val = auto.get(num, _("not applicable") if kind == "na" else _("to be completed"))
        rows.append([num, _(name), val])
    return rows


# ---------------------------------------------------------------------------
# Rendering lives in render.py; the names are re-exported so importers and
# the test suite keep working (report.render_md, report._tex, ...).
# ---------------------------------------------------------------------------

from render import (_ascii_flow, _cell_text, _flow_boxes, _pdf_builtin, _run,  # noqa: E402
                    _svg_flow, _tex, _tex_inline, _tex_table, _tikz_flow, _txt_table,
                    make_pdf, render_html, render_md, render_tex, render_txt)

_REEXPORTED = (_ascii_flow, _cell_text, _flow_boxes, _pdf_builtin, _run, _svg_flow, _tex,
               _tex_inline, _tex_table, _tikz_flow, _txt_table)


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

def default_lang(d: dict) -> str:
    """The research directory's `defaults.lang` (project.json), else 'en'.
    project.json is data, not a flag: an unknown value warns and degrades to
    English rather than losing the report."""
    want = _report_defaults(d).get("lang")
    try:
        return _i18n.normalize(want)
    except ValueError as e:
        print(f"warning: project.json defaults.lang ignored -- {e}; writing English", file=sys.stderr)
        return "en"


def write_reports(run: Path | None = None, level: str = "simple", formats=("md",),
                  basename: str = "report", quiet: bool = False, d: dict | None = None,
                  out_dir: Path | None = None, lang: str | None = None,
                  who=None, reason=None, arguments=None, **build_kw) -> dict:
    """Render one run (or a prepared data dict) at one level into every
    requested format. -> {format: path}. Writes the PRISMA template if absent.
    `lang` (en, pt-BR, es, de, fr) translates the report scaffolding; None
    means the research directory's default, else English. Console output and
    logs stay English regardless."""
    formats = list(dict.fromkeys(formats))
    for f in formats:
        if f not in FORMATS:
            raise ValueError(f"unknown format {f!r}; choose from {FORMATS}")
    if d is None:
        d = load_run(Path(run))
    if _archive:
        _archive.valid_basename(basename)
    lang = _i18n.normalize(lang) if lang else default_lang(d)
    pj = Path(d["prisma_file"])
    if not pj.exists():
        pj.parent.mkdir(parents=True, exist_ok=True)
        try:
            with pj.open("x", encoding="utf-8") as form:
                template = PRISMA_TEMPLATE
                if d.get("project"):
                    template = {"members": d.get("screening_members"), **template}
                    template["_comment"] += " Check members against your screening log before entering totals."
                json.dump(template, form, indent=2)
        except FileExistsError:
            pass
    out_dir = Path(out_dir) if out_dir else Path(d["run"])
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer = {"version": VERSION, **(_lib._source_identity() if hasattr(_lib, "_source_identity") else {})}
    title, nodes = build(d, level, lang=lang, **build_kw)
    # Rendering in a private directory gives concurrent named reports their own
    # PDF intermediates and preserves exactly the bytes this invocation published.
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".rendering-") as tmp, ExitStack() as cleanup:
        def publish_companion(text):
            # Reserve an ASCII filename that the builtin PDF font can print, even
            # when the report's basename uses another script. Keep prior outputs.
            with tempfile.NamedTemporaryFile(dir=out_dir, prefix="report-unicode-", suffix=".txt",
                                             delete=False) as output:
                path = Path(output.name)
                cleanup.callback(path.unlink, missing_ok=True)
                output.write(text.encode("utf-8"))
            return path

        staged = _render_outputs(Path(tmp), title, nodes, basename, formats, quiet, lang, publish_companion)
        if _archive and d.get("outdir"):
            who, reason = _archive.audit.identity(argparse.Namespace(who=who, reason=reason))
            options = dict(build_kw, level=level, lang=lang, basename=basename, formats=formats)
            flow = next(node[1] for node in nodes if node[0] == "prisma")
            s = stats(d)
            population = {k: s[k] for k in ("db_acquired", "db_unacquired", "db_identified", "n_other",
                                             "db_duplicates", "other_duplicates", "cross_route",
                                             "n_displayed", "n_display_removed", "display_missing", "n_identified", "n_retrieved", "n_unique", "n_dupes", "n_junk",
                                             "identified", "retrieved", "retrieved_block", "other_by", "errors")}
            if _selected_pending_wos(d):
                population["pending_wos"] = _selected_pending_wos(d)
            receipt = _archive.publish(d, {"title": title, "nodes": nodes}, population, flow, options,
                                       staged, who, reason, arguments, renderer=renderer)
        else:
            receipt = None
        written = {fmt: path.replace(out_dir / path.name) if path.parent == Path(tmp) else path
                   for fmt, path in staged.items()}
        cleanup.pop_all()
    if not quiet:
        for f, p in written.items():
            print(f"    report ({level}): {p}")
        if receipt:
            print(f"    report receipt: {receipt}")
    return written


def _render_outputs(out_dir, title, nodes, basename, formats, quiet, lang, publish_companion):
    written = {}
    need = set(formats)
    if "pdf" in need:
        need |= {"tex", "md", "txt"}
    rendered = {}
    if "md" in need:
        rendered["md"] = render_md(title, nodes)
    if "html" in need:
        rendered["html"] = render_html(title, nodes, lang)
    if "tex" in need:
        rendered["tex"] = render_tex(title, nodes, VERSION, lang)
    if "txt" in need:
        rendered["txt"] = render_txt(title, nodes)
    for f, text in rendered.items():
        if f in formats:
            p = out_dir / f"{basename}.{f}"
            p.write_text(text, encoding="utf-8")
            written[f] = p
    if "pdf" in formats:
        # The LaTeX and Markdown a PDF is built from are intermediates. They
        # get their OWN name unless the caller asked for those formats: under
        # the report's name they overwrote, and then deleted, the report.md
        # that librarian.py writes at the end of every run (3.6.0).
        def _src(fmt):
            if fmt in formats:
                return out_dir / f"{basename}.{fmt}", False
            p = out_dir / f"{basename}_pdfsrc.{fmt}"
            p.write_text(rendered[fmt], encoding="utf-8")
            return p, True

        tex_p, tex_tmp = _src("tex")
        md_p, md_tmp = _src("md")
        pdf_p = out_dir / f"{basename}.pdf"

        def companion(text):
            if "txt" not in written:
                written["txt"] = publish_companion(text)
            return written["txt"]

        how = make_pdf(tex_p, md_p, rendered["txt"], pdf_p, save_unicode=companion)
        for p, tmp in ((tex_p, tex_tmp), (md_p, md_tmp)):
            if tmp:
                try:
                    p.unlink()
                except OSError:
                    pass
        written["pdf"] = pdf_p
        if not quiet:
            print(f"    pdf via {how}" + ("  (install TeX Live or pandoc for a typeset PDF)"
                                          if how == "builtin" else ""))
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", help="run directory (lit/runs/<run-id>)")
    ap.add_argument("--version", action="version", version=f"scitech-librarian {VERSION}")
    ap.add_argument("--project", action="store_true",
                    help="merge every run and manual source in the research directory")
    ap.add_argument("--replay", metavar="RECEIPT_ID", help="restore the exact archived report outputs offline")
    ap.add_argument("--latest", action="store_true",
                    help="newest run (single mode) / most recent member only (--project)")
    ap.add_argument("--level", choices=LEVELS, default=None,
                    help="simple | intermediate | full (default: project.json default, else simple)")
    ap.add_argument("--format", nargs="+", choices=FORMATS, default=None,
                    help="md html tex pdf txt (default: project.json default, else md)")
    ap.add_argument("--lang", default=None, metavar="LANG",
                    help="report language: en, pt-BR, es, de, fr (default: project.json "
                         "defaults.lang, else en). Only the report's own wording is translated; "
                         "records, query strings, file names and logs are never touched")
    ap.add_argument("--basename", default="report", help="output file stem (default: report)")
    ap.add_argument("--out", default=None,
                    help="output directory (default: the run dir, or <outdir>/reports/<stamp>-<level>)")
    g = ap.add_argument_group("filters")
    g.add_argument("--since", default="", metavar="YYYY-MM-DD",
                   help="use the original local run start or import day, on or after this date (--project)")
    g.add_argument("--until", default="", metavar="YYYY-MM-DD",
                   help="use the original local run start or import day, on or before this date (--project)")
    g.add_argument("--diff", action="store_true",
                   help="only records first seen inside the --since/--until window")
    g.add_argument("--year-from", type=int, default=None, help="publication year >=")
    g.add_argument("--year-to", type=int, default=None, help="publication year <=")
    g.add_argument("--backends", nargs="+", default=None, help="databases / sources to include")
    g.add_argument("--blocks", nargs="+", default=None, help="blocks to include")
    g.add_argument("--sources", choices=("auto", "manual", "all"), default="all",
                   help="member kinds (project): automated runs, manual sources, or both")
    g.add_argument("--records", nargs="+", default=None, metavar="FILE",
                   help="extra RIS/BibTeX/CSV/JSON files included as a transient manual source")
    g.add_argument("--metric", default=None,
                   help="journal metric name for tables, sorting and --min-metric "
                        "(defaults.metric in project.json, otherwise openalex_2yr)")
    g.add_argument("--min-metric", type=float, default=None, help="keep records whose venue metric >=")
    g.add_argument("--min-citations", type=int, default=None)
    g.add_argument("--oa-only", action="store_true", help="only records with a legal OA copy (needs --pdfs data)")
    g.add_argument("--top", type=int, default=None, help="records per block in tables (0 means unlimited; default 10 / all)")
    g.add_argument("--sort", choices=("cited", "year", "metric"), default="cited")
    if _project:
        _project.add_common_args(ap)
    else:
        ap.add_argument("--who")
        ap.add_argument("--reason")
        ap.add_argument("--outdir", default=None)
        ap.add_argument("--quiet", "-q", action="store_true")
        ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()
    outdir = _project.resolve_outdir(args.outdir) if _project else Path(args.outdir or "lit")
    if args.run and not (args.latest or args.project or args.replay):
        run = Path(args.run).resolve()
        if not (run / "counts.json").is_file():
            print(f"{run} is not a run directory (no counts.json)", file=sys.stderr)
            return 2
        if not args.outdir:
            outdir = run.parent.parent if run.parent.name == "runs" else run
    needs_workspace = args.latest or args.replay or (args.project and not args.records)
    if _project and needs_workspace and not _project.has_project_evidence(outdir):
        print(f"No research project evidence in {outdir}", file=sys.stderr)
        return 2
    log = _project.setup_logging("report", args, outdir) if _project else None
    try:
        return _dispatch(args, outdir, log, ap)
    except (OSError, ValueError) as e:
        print(f"Report unavailable: {e}", file=sys.stderr)
        return 2
    finally:
        if log:
            _project.close_logging(log)


def _aware_clock(stamp):
    if isinstance(stamp, str):
        try:
            value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if value.tzinfo is not None:
                return value.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    return None


def _standalone_clock(run):
    # report.py can be installed with only its rendering companions.
    if hasattr(_lib, "_history_source") and hasattr(_lib, "_wall_key"):
        key, pilot, retry = _lib._history_source(run)
        return key or _lib._wall_key(run.name), bool(key), pilot, retry
    key, pilot, retry = "", None, None
    legacy_wall = ""
    if not run.is_symlink() and not run.parent.is_symlink():
        for name, clocks in (("meta.json", ("recorded_at", "recorded_local", "started")), ("state.json", ("started",))):
            path = run / name
            if path.is_symlink():
                continue
            try:
                src = _json(path, {})
            except (OSError, ValueError) as error:
                print(f"Acquisition clock evidence unavailable for {path}: {error}", file=sys.stderr)
                continue
            if name == "meta.json" and isinstance(src.get("started"), str):
                legacy_wall = src["started"]
            if type(src.get("exploratory")) is bool:
                pilot = src["exploratory"]
            if isinstance(src.get("retry_of"), str):
                retry = src["retry_of"]
            for field in clocks:
                instant = _aware_clock(src.get(field))
                if instant is not None and not key:
                    key = instant.replace(tzinfo=None).isoformat()
    if key:
        return key, True, pilot, retry
    try:
        wall = datetime.strptime(run.name[:15], "%Y%m%dT%H%M%S").isoformat()
    except ValueError:
        wall = legacy_wall
    return wall, False, pilot, retry


def _dispatch(args, outdir, log, ap):
    if args.records and _project is None:
        raise ValueError("--records requires project.py and its import companions")
    if args.top is not None and args.top < 0:
        raise ValueError("--top must be nonnegative (0 means unlimited)")
    if args.replay:
        if not _archive:
            raise ValueError("report_archive.py is required to replay a receipt")
        if args.project or args.run or args.latest:
            raise ValueError("--replay selects a saved report")
        dest = Path(args.out) if args.out else outdir / "reports" / ("replay-" + args.replay)
        _archive.replay(outdir, args.replay, dest)
        if not args.quiet:
            print(f"Restored report {args.replay} to {dest}")
        return 0
    if args.project:
        d = load_project(outdir, args.since, args.until, args.latest, args.sources, args.records)
        stamp = time.strftime("%Y%m%dT%H%M%S")
        level = args.level or d["project"]["defaults"].get("level", "simple")
        formats = args.format or d["project"]["defaults"].get("format", ["md"])
        out_dir = Path(args.out) if args.out else None
    else:
        if args.latest:
            if _project:
                runs = [m["path"] for m in _project.run_members(outdir)]
            else:
                clocks = {}
                for file in (outdir / "runs").glob("*/counts.json"):
                    state_path = file.parent / "state.json"
                    try:
                        if state_path.exists():
                            state = _json(state_path, {}, required=True)
                            if state.get("status") == "running":
                                continue
                            if state.get("status") not in ("complete", "partial"):
                                raise ValueError(f"{state_path}: invalid finalization status")
                    except (ValueError, OSError) as error:
                        print(f"Cannot establish finalization: {error}", file=sys.stderr)
                        continue
                    key, _, _, parent = _standalone_clock(file.parent)
                    clocks[file.parent] = (key, parent)
                orders = _tied_run_orders(clocks)
                runs = sorted(clocks, key=lambda p: (clocks[p][0], orders.get(p, 0), p.name))
            if not runs:
                print("no runs found", file=sys.stderr)
                return 2
            run = runs[-1]
        elif args.run:
            run = Path(args.run)
        else:
            ap.print_help()
            return 2
        if not (run / "counts.json").exists():
            print(f"{run} is not a run directory (no counts.json)", file=sys.stderr)
            return 2
        d = load_run(run)
        if args.records and _project:
            d["screening_scoped"] = True
            for r in d["unique"]:
                r.setdefault("member", d["stamp"])
                r.setdefault("member_date", d["meta"].get("started", ""))
            combined = list(d["unique"])
            for m in _extra_members(args.records, [d["stamp"]]):
                backend = _manual_backend(m)
                m["batches"] = _import_batches(m, m["_records"])
                m["identified_by_block"] = _add_manual_rows(m, set(), d["raw"])
                d["members"].append(m)
                d["backends"].append(backend)
                for block, n in m["identified_by_block"].items():
                    if block not in d["block_names"]:
                        d["block_names"].append(block)
                    d["counts"].setdefault(block, {})[backend] = n
                combined.extend(m["_records"])
            d["unique"] = _project.merge(combined)
        level = args.level or "simple"
        formats = args.format or ["md"]
        out_dir = Path(args.out) if args.out else run
    apply_filters(d, args.backends, args.blocks, args.year_from, args.year_to, args.min_citations,
                  args.oa_only, args.metric, args.min_metric, args.diff, args.since, args.until)
    try:
        lang = _i18n.normalize(args.lang) if args.lang else None
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if out_dir is None:
        reports = outdir / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        out_dir = Path(tempfile.mkdtemp(prefix=f"{stamp}-{level}-", dir=reports))
    written = write_reports(None, level, formats, args.basename, quiet=args.quiet, d=d,
                            out_dir=out_dir, lang=lang, top=args.top, sort=args.sort,
                            metric=args.metric, who=args.who, reason=args.reason, arguments=vars(args))
    if log:
        for f, p in written.items():
            log.debug("wrote %s", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
