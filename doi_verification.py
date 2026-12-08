#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Dated DOI metadata and publication-status observations; never edits records."""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import json
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import quote, urlencode
import uuid

import librarian as lib
import librarian_audit as audit
import project
import report

PROVIDERS = ("crossref", "openalex")
PAGE_SIZE = 100


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value):
    if isinstance(value, list):
        return " ".join(item for item in value if isinstance(item, str))
    return value if isinstance(value, str) else ""


def _normal(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def _doi(value):
    value = lib.doi_key(value) if isinstance(value, str) else ""
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) and "[redacted]" not in value else ""


def _metadata(work, provider):
    if not isinstance(work, dict):
        raise ValueError("expected a metadata object")
    doi = _doi(work.get("DOI" if provider == "crossref" else "doi"))
    if not doi:
        raise ValueError("provider metadata has no valid DOI")
    if provider == "openalex":
        return {"doi": doi, "title": _text(work.get("display_name")), "year": str(work.get("publication_year") or ""),
                "authors": [a.get("author", {}).get("display_name", "") for a in work.get("authorships", [])
                            if isinstance(a, dict) and isinstance(a.get("author"), dict)],
                "publication_type": work.get("type"), "provider_id": work.get("id")}
    issued = work.get("issued")
    parts = issued.get("date-parts") if isinstance(issued, dict) else None
    component = parts[0][0] if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0] else None
    year = str(component) if type(component) is int and 1 <= component <= 9999 else ""
    authors, names = [], []
    for person in work.get("author", []):
        if not isinstance(person, dict):
            raise ValueError("invalid provider author metadata")
        literal = _text(person.get("name"))
        names.append({"literal": literal} if literal else {k: _text(person.get(k)) for k in ("family", "given") if person.get(k)})
        authors.append(literal or " ".join(_text(person.get(k)) for k in ("given", "family") if person.get(k)))
    return {"doi": doi, "title": _text(work.get("title")), "subtitle": _text(work.get("subtitle")),
            "year": year, "authors": authors, "author_names": names, "publication_type": work.get("type"),
            "container_title": _text(work.get("container-title")), "volume": work.get("volume"),
            "issue": work.get("issue"), "pages": work.get("page"), "publisher": work.get("publisher"),
            "isbn": work.get("ISBN"), "editors": work.get("editor", []),
            "update_to": work.get("update-to", []), "relation": work.get("relation", {})}


def _load(outdir, member_ids, keys):
    # Download source guards also cover the exact archive readers used here.
    from pdf_downloads import guard_sources
    guard_sources(outdir)
    available = project.members(Path(outdir))
    formal = [m for m in available if not m.get("exploratory")]
    chosen = project.select_members(outdir, formal, member_ids)
    refs = [project.member_ref(m) for m in chosen]
    data = report.load_project(Path(outdir), member_refs=refs)
    selected = {(m["path"].relative_to(Path(outdir))).as_posix() for m in data["members"]}
    if selected != set(refs):
        raise ValueError("project member scope changed while selecting verification records; retry the selection")
    if any(m.get("damage") for m in data["members"]):
        raise ValueError("selected archive evidence is damaged; inspect the project report before verification")
    rows = {report._key(row): row for row in data["unique"]}
    if keys is not None:
        keys = {data["review_mapping"].get(key, key) for key in keys}
    if keys is not None and set(keys) - rows.keys():
        raise ValueError("unknown portable record keys in this selection")
    return [dict(row, key=key) for key, row in sorted(rows.items()) if keys is None or key in keys], refs


def _save(root, folder, value, secrets, budget=None):
    audit.progress_write(root, folder / "artifact.json", lib._safe_response(value, secrets, prose=True),
                         "doi_verification_checkpoint", value["who"], value["reason"], budget=budget)


def _request(root, folder, provider, endpoint, params, artifact, secrets, timeout, phase, key):
    definition = lib.DEFAULT_BACKENDS[provider]
    query = {**params, **lib._auth_params(definition, endpoint)}
    contact = getattr(lib, "contact_for", lambda _: lib.CONTACT)(provider)
    if provider == "crossref" and contact:
        query["mailto"] = contact
    url = endpoint + ("?" + urlencode(query) if query else "")
    page = {"provider": provider, "phase": phase, "key": key, "at": _now(),
            "endpoint": endpoint, "params": params, "status": "pending"}
    try:
        time.sleep(0.35)
        body = lib._get(url, headers=lib._auth_headers(definition, endpoint), timeout=timeout)
        page["response_text"] = body.decode("utf-8", "replace")
        data = json.loads(body)
        page["response"] = data
        del page["response_text"]
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        page["status"] = "received"
        error = ""
    except (ValueError, OSError, RuntimeError) as failure:
        data = None
        error = lib._redact(str(failure), secrets)
        page.update(status="not_found" if getattr(failure, "code", None) == 404 else "failed",
                    error=error, http_status=getattr(failure, "code", None))
    number = len(list((folder / "pages").glob("*.json"))) + 1
    path = folder / "pages" / f"{number:06d}.json"
    audit.versioned_write(root, path, lib._safe_response(page, secrets), "doi_verification_response",
                          artifact["who"], artifact["reason"])
    return data, error


def _differences(original, metadata):
    def authors_match():
        left, right = original["authors"], metadata["authors"]
        if len(left) != len(right):
            return False
        components = metadata.get("author_names", [])
        for i, (saved, observed) in enumerate(zip(left, right)):
            forms = {_normal(observed)}
            name = components[i] if i < len(components) else {}
            if name.get("literal"):
                forms.add(_normal(name["literal"]))
            elif name.get("given") and name.get("family"):
                forms.update(_normal(" ".join(name[k] for k in order))
                             for order in (("given", "family"), ("family", "given")))
            if _normal(saved) not in forms:
                return False
        return True
    return {field: {"saved": original.get(field), "observed": metadata.get(field)}
            for field in ("title", "year", "authors")
            if original.get(field) and metadata.get(field)
            and (_normal(original[field]) != _normal(metadata[field]) if field != "authors"
                 else not authors_match())}


def _notices(root, folder, row, observation, artifact, secrets, timeout, limit, budget=None):
    cursor, received, fingerprints, cursors, totals = "*", 0, set(), set(), set()
    earlier_errors = len(observation["errors"])
    observation.update(notices=[], notices_status="pending", notices_reported=None, notices_received=0)
    while received < limit:
        remaining = limit - received
        size = min(PAGE_SIZE, remaining)
        data, error = _request(root, folder, "crossref", "https://api.crossref.org/works",
                               {"filter": "updates:" + row["doi"], "rows": size, "cursor": cursor},
                               artifact, secrets, timeout, "notices", row["key"])
        if data is None:
            observation["errors"].append(error)
            break
        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("items"), list):
            observation["errors"].append("notices response has no item list")
            break
        total = message.get("total-results")
        if type(total) is int and total >= 0:
            totals.add(total)
        elif total is not None:
            observation["errors"].append("invalid reported notice total")
        observation["notices_reported"] = next(iter(totals)) if len(totals) == 1 else None
        items = message["items"]
        fingerprint = json.dumps(sorted(_doi(i.get("DOI")) for i in items if isinstance(i, dict)))
        received += len(items)
        observation["notices_received"] = received
        if len(items) > size:
            observation["errors"].append("provider returned more notices than the requested page size")
        if items and fingerprint in fingerprints:
            observation["errors"].append("provider repeated a notice page; repeated rows were not counted")
            break
        fingerprints.add(fingerprint)
        if len(totals) > 1:
            observation["errors"].append("notice totals changed during pagination")
        if totals and received > min(totals):
            observation["errors"].append("notice rows exceed the reported total")
        for number, item in enumerate(items[:remaining], 1):
            try:
                metadata = _metadata(item, "crossref")
                updates = item.get("update-to", [])
                if not isinstance(updates, list):
                    raise ValueError("invalid update-to links")
                types = [u["type"] for u in updates if isinstance(u, dict)
                         and _doi(u.get("DOI")) == row["doi"] and isinstance(u.get("type"), str) and u["type"].strip()]
                if not types:
                    raise ValueError("notice has no typed update link to the requested DOI")
                observation["notices"].append({"doi": metadata["doi"], "title": metadata["title"], "types": types})
            except (ValueError, TypeError, AttributeError, KeyError) as failure:
                observation["errors"].append(f"notice row {number}: {failure}")
        _save(root, folder, artifact, secrets, budget)
        if not items or totals and received >= max(totals):
            if totals and received < max(totals):
                observation["errors"].append("notice paging ended before the reported total")
            observation["notices_status"] = "complete"
            break
        if received >= limit:
            observation["errors"].append("notice retrieval cap reached; coverage remains partial")
            break
        nxt = message.get("next-cursor")
        if not isinstance(nxt, str) or not nxt or nxt in cursors:
            observation["errors"].append("missing or repeated notice cursor")
            break
        cursors.add(nxt)
        cursor = nxt
    if observation["notices_status"] != "complete" or len(observation["errors"]) > earlier_errors:
        observation["notices_status"] = "partial"


def _publication(row):
    observations = row["observations"]
    crossref = observations.get("crossref", {})
    openalex = observations.get("openalex", {})
    types = [kind.casefold() for notice in crossref.get("notices", []) for kind in notice["types"]]
    if openalex.get("is_retracted") is True or any("retract" in kind and "reinstat" not in kind for kind in types):
        return "retraction_reported"
    if types:
        return "status_updates_reported"
    if (crossref.get("metadata_status") == "resolved" and crossref.get("notices_status") == "complete"
            and all(observation.get("metadata_status") == "resolved" and not observation.get("errors")
                    for observation in observations.values())):
        return "no_notice_observed"
    if set(observations) == {"openalex"} and openalex.get("is_retracted") is False:
        return "not_marked_retracted_by_openalex"
    return "unknown"


def verify(outdir, backends, *, member_ids=None, keys=None, limit=25, find_candidates=False,
           candidate_limit=3, notice_limit=100, timeout=45, who=None, reason=None):
    backends = list(dict.fromkeys(backends))
    if not backends or any(provider not in PROVIDERS for provider in backends):
        raise ValueError("explicit --backends crossref and/or openalex required")
    if find_candidates and "crossref" not in backends:
        raise ValueError("candidate lookup requires explicitly selected crossref")
    if any(type(n) is not int or n < 1 for n in (limit, candidate_limit, notice_limit)) or candidate_limit > 20:
        raise ValueError("limits must be positive integers; candidate limit is at most 20")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    rows, members = _load(outdir, member_ids, keys)
    outdir = Path(outdir).resolve()
    from pdf_downloads import _path
    for relative in ("verification", "audit/blobs", "audit/progress", "audit/events", "audit/pending"):
        _path(outdir, relative)
    ident = "verify-" + datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + str(uuid.uuid4())
    folder = outdir / "verification" / ident
    folder.mkdir(parents=True)
    secrets = tuple({s for p in backends for s in lib._provider_secrets(lib.DEFAULT_BACKENDS[p])})
    artifact = {"id": ident, "started": _now(), "status": "running", "members": members, "backends": backends,
                "who": who or os.environ.get("LIBRARIAN_ACTOR"), "reason": reason or os.environ.get("LIBRARIAN_REASON"),
                "limit": limit, "notice_limit": notice_limit, "candidate_limit": candidate_limit,
                "find_candidates": bool(find_candidates), "not_selected": max(0, len(rows) - limit),
                "records": [{"key": r["key"], "doi": _doi(r.get("doi")), "title": r.get("title", ""),
                             "saved": {k: r.get(k) for k in ("title", "year", "authors")},
                             "status": "pending", "publication_status": "unknown", "observations": {}, "candidates": []}
                            for r in rows[:limit]], "source": lib._source_identity()}
    budget = audit.ProgressBudget()
    _save(outdir, folder, artifact, secrets, budget)
    for row in artifact["records"]:
        if not row["doi"]:
            row["status"] = "missing_doi"
            if find_candidates and row["title"]:
                data, error = _request(outdir, folder, "crossref", "https://api.crossref.org/works",
                                       {"query.bibliographic": row["title"], "rows": candidate_limit}, artifact,
                                       secrets, timeout, "candidates", row["key"])
                row["candidate_errors"] = [error] if error else []
                message = data.get("message") if isinstance(data, dict) else None
                items = message.get("items") if isinstance(message, dict) else None
                if not isinstance(items, list):
                    row["candidate_errors"].append("candidate response has no item list")
                else:
                    for item in items[:candidate_limit]:
                        try:
                            candidate = _metadata(item, "crossref")
                            candidate["title_similarity"] = difflib.SequenceMatcher(None, _normal(row["title"]), _normal(candidate["title"])).ratio()
                            candidate["requires_review"] = True
                            row["candidates"].append(candidate)
                        except (ValueError, TypeError, AttributeError, KeyError) as failure:
                            row["candidate_errors"].append(str(failure))
                    if row["candidates"]:
                        row["status"] = "requires_review"
            _save(outdir, folder, artifact, secrets, budget)
            continue
        for provider in backends:
            obs = row["observations"][provider] = {"errors": []}
            endpoint = ("https://api.crossref.org/works/" + quote(row["doi"], safe="") if provider == "crossref"
                        else "https://api.openalex.org/works/" + quote("doi:" + row["doi"], safe=""))
            data, error = _request(outdir, folder, provider, endpoint, {}, artifact, secrets, timeout, "metadata", row["key"])
            obs["metadata_status"] = "unknown"
            if provider == "openalex":
                obs["is_retracted"] = None
            if data is not None:
                try:
                    work = data.get("message") if provider == "crossref" else data
                    metadata = _metadata(work, provider)
                    if metadata["doi"] != row["doi"]:
                        raise ValueError("provider returned a different DOI; metadata identity is unresolved")
                    obs.update(metadata_status="resolved", metadata=metadata, differences=_differences(row["saved"], metadata))
                    if provider == "openalex":
                        flag = work.get("is_retracted")
                        if type(flag) is bool:
                            obs["is_retracted"] = flag
                        else:
                            obs["errors"].append("provider did not supply a known retraction flag")
                except (ValueError, TypeError, AttributeError, KeyError, IndexError) as failure:
                    obs["errors"].append(str(failure))
            else:
                obs["errors"].append(error)
            _save(outdir, folder, artifact, secrets, budget)
            if provider == "crossref":
                _notices(outdir, folder, row, obs, artifact, secrets, timeout, notice_limit, budget)
            _save(outdir, folder, artifact, secrets, budget)
        row["publication_status"] = _publication(row)
        row["status"] = "observed" if all(not obs["errors"] for obs in row["observations"].values()) else "partial"
        _save(outdir, folder, artifact, secrets, budget)
    artifact.update(finished=_now(), status="complete" if all(r["status"] == "observed" for r in artifact["records"]) else "partial")
    _save(outdir, folder, artifact, secrets, budget)
    lines = ["# DOI verification observations", "", "| Record | DOI | Status | Publication-status observation |", "|---|---|---|---|"]
    from render import _md_text
    public = lib._safe_response(artifact, secrets, prose=True)
    for row in public["records"]:
        cells = (_md_text(row[field]) for field in ("key", "doi", "status", "publication_status"))
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "These are dated provider observations. No notice observed does not establish that no correction or retraction exists."]
    (folder / "report.md").write_text(lib._redact("\n".join(lines) + "\n", secrets), encoding="utf-8")
    audit.operation(outdir, "doi_verification", "verification/" + ident, None,
                    {"status": artifact["status"], "records": len(artifact["records"])}, artifact["who"], artifact["reason"],
                    evidence={"artifact": f"verification/{ident}/artifact.json"})
    return public
