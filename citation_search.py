#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Explicit, one-generation citation searches with portable response evidence.

An acquisition is unpublished until its saved pages are ingested atomically.
``publish`` recovers those pages offline; it never retries network requests.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid
from urllib.parse import urlencode, quote

import librarian as lib
import project

PAGE_SIZE = 100
PROVIDERS = ("openalex", "semanticscholar")
FIELDS = "paperId,title,year,authors,abstract,venue,externalIds,citationCount,url"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write(path, value):
    lib.atomic_json(path, value)


def _read(path):
    return project.read_json(path, {}, required=True)


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _folder(outdir, ident):
    if not isinstance(ident, str) or not re.fullmatch(r"citation-[A-Za-z0-9-]+", ident):
        raise ValueError("invalid citation search ID")
    folder = Path(outdir) / "citation_searches" / ident
    if folder.is_symlink():
        raise ValueError("citation search archive must not be a symlink")
    return folder


def _pages(folder):
    return [_read(path) for path in sorted((folder / "pages").glob("*.json"))]


def _checkpoint(folder, page):
    page["recorded_at"] = _now()
    number = len(list((folder / "pages").glob("*.json"))) + 1
    secrets = lib._provider_secrets(lib.DEFAULT_BACKENDS[page["provider"]])
    _write(folder / "pages" / f"{number:06d}.json", lib._safe_response(page, secrets, prose=True))


def _request(folder, provider, operation, params, headers, secrets, *, call=None, timeout=45):
    """Save failures and undecodable bodies as evidence, too."""
    base, query = operation, {**params, **lib._auth_params(lib.DEFAULT_BACKENDS[provider], operation)}
    url = base + ("?" + urlencode(query) if query else "")
    page = {"provider": provider, "call": call, "request": {"url": base, "params": params},
            "records": [], "received": 0, "errors": []}
    try:
        if provider != "semanticscholar":
            time.sleep(0.35)
        body = lib._get(url, headers=headers, timeout=timeout)
        page["response_text"] = lib._redact(body.decode("utf-8", "replace"), secrets)
        value = json.loads(body)
        page["response"] = lib._safe_response(value, secrets)
        del page["response_text"]
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        return page, value
    except (RuntimeError, ValueError, OSError) as error:
        page.update(done=True, stop="error")
        page["errors"].append(lib._redact(str(error), secrets))
        _checkpoint(folder, page)
        return None, page["errors"][0]


def _lookup(folder, seed, provider, headers, secrets, timeout):
    if provider == "openalex":
        endpoint = "https://api.openalex.org/works/" + quote("https://doi.org/" + seed, safe="")
        params = {}
    else:
        endpoint = "https://api.semanticscholar.org/graph/v1/paper/" + quote("DOI:" + seed, safe="")
        params = {"fields": "paperId,title,referenceCount,citationCount"}
    page, value = _request(folder, provider, endpoint, params, headers, secrets, timeout=timeout)
    if page is None:
        return None, value
    ident = value.get("id" if provider == "openalex" else "paperId")
    if provider == "openalex" and isinstance(ident, str):
        ident = ident.rsplit("/", 1)[-1]
    valid = isinstance(ident, str) and (re.fullmatch(r"W[0-9]+", ident) if provider == "openalex"
                                        else re.fullmatch(r"[A-Za-z0-9_-]+", ident))
    page["seed"] = seed
    if not valid:
        page["errors"].append("seed lookup returned no valid provider paper ID")
    _checkpoint(folder, page)
    return (dict(value, resolved_id=ident), "") if valid else (None, page["errors"][0])


def _traverse(folder, call, seed_row, limit, headers, secrets, timeout):
    provider, direction = call["provider"], call["direction"]
    ident = seed_row["resolved_id"]
    cursor, offset, retained, received = "*", 0, 0, 0
    fingerprints, continuations = set(), set()
    seed_total = (_count(seed_row.get("referenceCount" if direction == "backward" else "citationCount"))
                  if provider == "semanticscholar" else None)
    totals = [] if seed_total is None else [seed_total]
    while received < limit:
        remaining = limit - received
        size = min(PAGE_SIZE, remaining)
        if provider == "openalex":
            endpoint = "https://api.openalex.org/works"
            relation = "cited_by" if direction == "backward" else "referenced_works"
            params = {"filter": relation + ":" + ident, "per_page": size, "cursor": cursor}
        else:
            route = "references" if direction == "backward" else "citations"
            endpoint = f"https://api.semanticscholar.org/graph/v1/paper/{quote(ident, safe='')}/{route}"
            params = {"fields": FIELDS, "limit": size, "offset": offset}
        page, data = _request(folder, provider, endpoint, params, headers, secrets,
                              call=call["key"], timeout=timeout)
        if page is None:
            return
        items = data.get("results" if provider == "openalex" else "data")
        meta = data.get("meta", {}) if provider == "openalex" else data
        total = _count(meta.get("count" if provider == "openalex" else "total")) if isinstance(meta, dict) else None
        if provider == "semanticscholar" and total is None:
            total = seed_total
        page["reported_hits"] = total
        if seed_total is not None:
            page["seed_reported_hits"] = seed_total
            if total is not None and total != seed_total:
                page["errors"].append(f"seed lookup reported {seed_total} hits but this page reported {total}")
        if total is not None:
            totals.append(total)
        if not isinstance(items, list):
            page.update(done=True, stop="error")
            page["errors"].append("response has no result list")
            _checkpoint(folder, page)
            return
        page["received"] = len(items)
        received += len(items)
        if len(items) > size:
            page["errors"].append(f"provider returned {len(items)} rows for requested page size {size}")
        identifiers = []
        for item in items:
            paper = (item.get("citedPaper" if direction == "backward" else "citingPaper")
                     if provider == "semanticscholar" and isinstance(item, dict) else item)
            identifiers.append(paper.get("id" if provider == "openalex" else "paperId")
                               if isinstance(paper, dict) else None)
        identity = sorted(identifiers) if identifiers and all(isinstance(i, str) and i for i in identifiers) else items
        fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if items and fingerprint in fingerprints:
            page.update(done=True, stop="repeated_page")
            page["errors"].append("provider repeated an entire result page; repeated rows were not counted")
            _checkpoint(folder, page)
            return
        fingerprints.add(fingerprint)
        fields = lib.DEFAULT_BACKENDS[provider]["parse"]["fields"]
        for number, item in enumerate(items[:remaining], 1):
            if provider == "semanticscholar" and isinstance(item, dict):
                item = item.get("citedPaper" if direction == "backward" else "citingPaper")
            try:
                row = lib._provider_citations(lib._json_record(item, fields,
                                              "id" if provider == "openalex" else "paperId"))
                if "reported_cited_by" in row:
                    page["errors"].append(f"row {number}: negative citation count")
                row["citation_links"] = [{"seed": call["seed"], "direction": direction,
                                          "provider": provider,
                                          "provider_record_id": row.get("provider_record_id", "")}]
                page["records"].append(project.norm_rec(row))
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                page["errors"].append(f"row {number}: {lib._redact(str(error), secrets)}")
        retained += len(page["records"])
        if len(set(totals)) > 1:
            page["errors"].append("reported hit count changed during pagination")
        if totals and received > min(totals):
            page["errors"].append("provider returned more rows than its reported hit count")
        nxt = meta.get("next_cursor") if provider == "openalex" and isinstance(meta, dict) else data.get("next")
        page.update(done=False, stop="")
        if received >= limit:
            page.update(done=True, stop="limit" if nxt is not None or (totals and max(totals) > received) else "exhausted")
        elif nxt is None:
            page.update(done=True, stop="exhausted")
            if totals and received < max(totals):
                page["errors"].append("pagination ended before the reported hit count")
        elif not items:
            page.update(done=True, stop="empty_page")
            page["errors"].append("empty result page before pagination ended")
        elif (provider == "openalex" and (not isinstance(nxt, str) or not nxt)
              or provider == "semanticscholar" and (type(nxt) is not int or nxt <= offset)):
            page.update(done=True, stop="invalid_continuation")
            page["errors"].append("invalid pagination continuation")
        elif str(nxt) in continuations:
            page.update(done=True, stop="repeated_cursor")
            page["errors"].append("provider repeated a pagination continuation")
        elif provider == "openalex" and not os.environ.get("OPENALEX_API_KEY"):
            page.update(done=True, stop="error")
            page["errors"].append("OPENALEX_API_KEY is required for subsequent cursor pages")
        _checkpoint(folder, page)
        if page["done"]:
            return
        continuations.add(str(nxt))
        cursor, offset = nxt, nxt


def _summary(settings, pages):
    calls = []
    for call in settings["calls"]:
        observed = [p for p in pages if p.get("call") == call["key"]]
        errors = [e for p in observed for e in p.get("errors", [])]
        finished = bool(observed and observed[-1].get("done"))
        if not finished:
            errors.append("interrupted before this call finalized; publish retained saved pages only")
        totals = {p[key] for p in observed for key in ("reported_hits", "seed_reported_hits")
                  if p.get(key) is not None}
        if call["provider"] == "semanticscholar":
            field = "referenceCount" if call["direction"] == "backward" else "citationCount"
            for page in pages:
                if page.get("seed") == call["seed"] and page.get("provider") == call["provider"]:
                    count = _count(page.get("response", {}).get(field))
                    if count is not None:
                        totals.add(count)
        calls.append(dict(call, reported_hits=next(iter(totals)) if len(totals) == 1 else None,
                          observed_totals=sorted(totals),
                          received=sum(p.get("received", 0) for p in observed),
                          retrieved=sum(len(p.get("records", [])) for p in observed),
                          status="partial" if errors else "complete", errors=errors,
                          stop=observed[-1].get("stop", "") if finished else "interrupted"))
    return {"acquisition_id": settings["id"], "started": settings["started"],
            "status": "partial" if any(c["status"] == "partial" for c in calls) else "complete",
            "limit": settings["limit"], "calls": calls}


def _publish_locked(outdir, folder):
    settings = _read(folder / "settings.json")
    state = _read(folder / "state.json")
    # Search all originals, including excluded imports. A crash can occur between
    # ingest's atomic rename and the state update immediately below it.
    for path in sorted((Path(outdir) / "manual").glob("*/source.json")):
        src = project._source(path.parent)
        if src.get("acquisition_id") == settings["id"] and src.get("citation_search"):
            project._read_manual_records({"path": path.parent, "source": src, "id": path.parent.name})
            _write(folder / "state.json", dict(state, import_id=src["import_id"], status="published"))
            return src
    pages = _pages(folder)
    summary = _summary(settings, pages)
    envelope = {"citation_search": summary, "settings": settings, "pages": pages,
                "records": [r for p in pages for r in p.get("records", [])]}
    export = folder / "export.json"
    _write(export, envelope)
    src = project.ingest(Path(outdir), [export], name=settings["id"], block="CITATION", kind="json",
                         method="citation", who=settings["who"], reason=settings["reason"],
                         origin="Citation searching: " + ", ".join(settings["backends"]),
                         exploratory=settings["exploratory"], acquisition_id=settings["id"],
                         citation_search=summary)
    _write(folder / "state.json", dict(state, import_id=src["import_id"], status="published", finished=_now()))
    return src


def publish(outdir, search_id):
    """Publish saved pages without contacting a provider. Safe to repeat."""
    folder = _folder(outdir, search_id)
    if not folder.is_dir():
        raise ValueError("citation search archive does not exist")
    with project.file_lock(folder / "publication"):
        return _publish_locked(outdir, folder)


def search(outdir, seeds, backends, direction, limit, *, who="", reason="", exploratory=False, timeout=45):
    """Retrieve one generation, bounded per seed, provider and direction."""
    seeds = list(dict.fromkeys(lib.doi_key(s) for s in seeds))
    backends = list(dict.fromkeys(backends))
    if not seeds or any(not re.fullmatch(r"10\.\d{4,9}/\S+", s) for s in seeds):
        raise ValueError("--seeds requires valid DOI identifiers")
    if not backends or any(p not in PROVIDERS for p in backends):
        raise ValueError("--backends must explicitly select openalex and/or semanticscholar")
    if direction not in ("backward", "forward", "both"):
        raise ValueError("--direction must be backward, forward or both")
    if type(limit) is not int or limit < 1:
        raise ValueError("--limit must be a positive integer per seed/provider/direction")
    if not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("--timeout must be positive and finite")
    if type(exploratory) is not bool:
        raise ValueError("exploratory must be a boolean")
    ident = "citation-" + datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + str(uuid.uuid4())
    folder = _folder(outdir, ident)
    (folder / "pages").mkdir(parents=True)
    directions = ("backward", "forward") if direction == "both" else (direction,)
    calls = [{"key": f"{i}-{j}-{d}", "seed": seed, "provider": provider, "direction": d}
             for i, seed in enumerate(seeds) for j, provider in enumerate(backends) for d in directions]
    settings = {"id": ident, "started": _now(), "seeds": seeds, "backends": backends,
                "direction": direction, "limit": limit, "timeout": timeout, "calls": calls,
                "who": who or os.environ.get("LIBRARIAN_ACTOR", ""),
                "reason": reason or os.environ.get("LIBRARIAN_REASON", ""), "exploratory": exploratory,
                "providers": {p: lib._archived_backend(lib.DEFAULT_BACKENDS[p]) for p in backends},
                "source": lib._source_identity()}
    # The lock covers both retrieval and publication. A second publisher waits
    # for the live worker; an abruptly terminated worker releases the OS lock.
    with project.file_lock(folder / "publication"):
        _write(folder / "settings.json", settings)
        _write(folder / "state.json", {"status": "running", "started": settings["started"]})
        for seed in seeds:
            for provider in backends:
                definition = lib.DEFAULT_BACKENDS[provider]
                headers = lib._auth_headers(definition)
                secrets = lib._provider_secrets(definition)
                row, error = _lookup(folder, seed, provider, headers, secrets, timeout)
                for call in [c for c in calls if c["seed"] == seed and c["provider"] == provider]:
                    if row is None:
                        _checkpoint(folder, {"call": call["key"], "provider": provider, "received": 0,
                                             "records": [], "errors": [error], "done": True, "stop": "seed_error"})
                    else:
                        _traverse(folder, call, row, limit, headers, secrets, timeout)
        return _publish_locked(outdir, folder)
