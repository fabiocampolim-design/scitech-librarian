#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bounded downloads from archived OA links, with verified files and retry receipts."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
import math
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit, urlunsplit, urljoin, parse_qsl
from urllib.request import Request, HTTPRedirectHandler, build_opener
import uuid

import librarian as lib
import librarian_audit as audit
import project

MAX_BYTES = 100 * 1024 * 1024
MAX_REDIRECTS = 10
_SHA = re.compile(r"[0-9a-f]{64}")
_STATUSES = ("pending", "prepared", "downloaded", "cached", "failed")
_URL_FIELDS = {"url", "final_url", "from", "to"}
_HEADERS = {"User-Agent": f"scitech-librarian/{lib.VERSION}",
            "Accept": "application/pdf", "Accept-Encoding": "identity"}


def _sanitized(value):
    """URL hashes preserve exact identity; logs keep no capabilities or userinfo."""
    secrets = set()
    pattern = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s<>\"']+")
    def inspect(item, field=""):
        if isinstance(item, dict):
            for key, child in item.items():
                inspect(child, key)
        elif isinstance(item, list):
            for child in item:
                inspect(child, field)
        elif isinstance(item, str):
            for url in ([item] if field in _URL_FIELDS else pattern.findall(item)):
                try:
                    p = urlsplit(url)
                    secrets.update(v for _, v in parse_qsl(p.query) if v)
                    secrets.update(v for v in (p.username, p.password, p.fragment) if v)
                except ValueError:
                    pass
    inspect(value)
    def safe_url(url):
        try:
            p = urlsplit(url)
            if p.scheme not in ("http", "https"):
                return p.scheme + ":[unsupported-link]"
            host = p.hostname or "[invalid-host]"
            if ":" in host:
                host = "[" + host + "]"
            if p.port is not None:
                host += ":" + str(p.port)
            return urlunsplit((p.scheme, host, p.path, "[redacted]" if p.query else "", ""))
        except ValueError:
            return "[invalid-link]"
    def scrub(item, field=""):
        if isinstance(item, dict):
            return {k: scrub(v, k) for k, v in item.items()}
        if isinstance(item, list):
            return [scrub(child, field) for child in item]
        if isinstance(item, str):
            if field in {"key", "aliases", "members", "id", "retry_of", "sha256", "url_sha256",
                         "path", "temporary", "receipt", "download_id", "manifest"}:
                return item
            text = safe_url(item) if field in _URL_FIELDS else pattern.sub(lambda m: safe_url(m[0]), item)
            return lib._redact(text, secrets, prose=True)
        return item
    return scrub(value)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _path(outdir, relative):
    root = Path(outdir).resolve()
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or ".." in rel.parts:
        raise ValueError("invalid PDF archive path")
    path = root / rel
    for part in [path, *path.parents]:
        if part == root:
            break
        if part.is_symlink():
            raise ValueError("PDF archive path must not contain symlinks")
    return path


def _folder(outdir, ident):
    if not isinstance(ident, str) or not re.fullmatch(r"pdf-[A-Za-z0-9-]+", ident):
        raise ValueError("invalid PDF download ID")
    return _path(outdir, "pdfs/downloads/" + ident)


def _check_url(url):
    if (not isinstance(url, str) or any(ord(c) <= 32 or ord(c) == 127 for c in url)
            or "[redacted]" in unquote(url).casefold()):
        raise ValueError("invalid or masked saved PDF link")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("PDF links must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("embedded credentials are not accepted in PDF links")
    parsed.port  # validate an explicitly supplied port, too


class _Redirects(HTTPRedirectHandler):
    def __init__(self, observations):
        self.observations = observations

    def http_error_302(self, req, fp, code, msg, headers):
        try:
            location = headers.get("Location") or headers.get("URI")
            if not location:
                raise ValueError("HTTP redirect has no destination")
            newurl = urljoin(req.full_url, location)
            self.observations.append({"from": req.full_url, "to": newurl, "code": code})
            if len(self.observations) > MAX_REDIRECTS:
                raise ValueError("HTTP redirect limit exceeded")
            _check_url(newurl)
            request = Request(newurl, headers=_HEADERS)
        finally:
            # urllib's default handler drains the entire body and copies headers
            # from the previous proxy/host. Neither belongs in this transfer.
            fp.close()
        return self.parent.open(request, timeout=req.timeout)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _open(url, *, timeout, redirects):
    request = Request(url, headers=_HEADERS)
    return build_opener(_Redirects(redirects)).open(request, timeout=timeout)


def validate_pdf(path):
    """Check download structure, not document conformance or scientific content."""
    with Path(path).open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(0)
        if not re.match(br"%PDF-(?:1\.[0-7]|2\.0)[\r\n\s]", stream.read(16)):
            raise ValueError("response has no PDF header (possibly an HTML/login page)")
        stream.seek(max(0, size - 65536))
        end = re.search(br"startxref\s+(\d+)\s+%%EOF\s*\Z", stream.read())
        if end is None:
            raise ValueError("PDF has no final startxref/EOF marker; it may be truncated")
        offset = int(end[1])
        if offset >= size:
            raise ValueError("PDF cross-reference offset is outside the file")
        stream.seek(offset)
        target = stream.read(65536)
        classic = re.match(br"xref\s+\d+\s+\d+", target)
        xref_stream = (re.match(br"\d+\s+\d+\s+obj\b", target)
                       and re.search(br"/Type\s*/XRef\b", target.split(b"stream", 1)[0]))
        if not classic and not xref_stream:
            raise ValueError("PDF startxref does not point to a cross-reference table or stream")


class DownloadError(Exception):
    def __init__(self, error, observation):
        super().__init__(error)
        self.observation = observation


def _fetch(url, temporary, *, timeout, max_bytes, completed=None):
    observation = {"url": url, "url_sha256": _sha(url), "at": _now(), "redirects": [],
                   "received": 0, "http_status": None, "content_length": None, "content_type": ""}
    digest = hashlib.sha256()
    try:
        _check_url(url)
        time.sleep(1)
        with _open(url, timeout=timeout, redirects=observation["redirects"]) as response:
            status = getattr(response, "status", 200)
            observation.update(http_status=status, final_url=response.geturl(),
                               content_type=response.headers.get("Content-Type", ""))
            _check_url(observation["final_url"])
            if type(status) is not int or status != 200:
                raise ValueError(f"HTTP status {status}")
            def values(name):
                if hasattr(response.headers, "get_all"):
                    return response.headers.get_all(name, [])
                value = response.headers.get(name)
                return [] if value is None else [value]
            if values("Content-Range"):
                raise ValueError("partial HTTP content ranges are not accepted")
            lengths = values("Content-Length")
            transfers = values("Transfer-Encoding")
            if len(lengths) > 1 or len(transfers) > 1 or lengths and transfers:
                raise ValueError("ambiguous HTTP response framing")
            if transfers and transfers[0].strip().casefold() != "chunked":
                raise ValueError("unsupported HTTP transfer encoding")
            encoding = response.headers.get("Content-Encoding", "identity").strip().casefold()
            if encoding not in ("", "identity"):
                raise ValueError("unsupported HTTP content encoding: " + encoding)
            length = response.headers.get("Content-Length", "").strip()
            if length:
                if not re.fullmatch(r"\d+", length):
                    raise ValueError("invalid HTTP Content-Length")
                observation["content_length"] = int(length)
                if int(length) > max_bytes:
                    raise ValueError("declared PDF size exceeds the byte limit")
            temporary.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                while True:
                    chunk = response.read(min(65536, max_bytes - observation["received"] + 1))
                    if not chunk:
                        break
                    observation["received"] += len(chunk)
                    digest.update(chunk)
                    if observation["received"] > max_bytes:
                        raise ValueError("received PDF size exceeds the byte limit")
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if observation["content_length"] is not None and observation["content_length"] != observation["received"]:
                raise ValueError("received bytes disagree with HTTP Content-Length")
        validate_pdf(temporary)
        observation.update(status="downloaded", sha256=digest.hexdigest())
        if completed is not None:
            completed(observation)
    except (ValueError, OSError, HTTPException) as error:
        if isinstance(error, HTTPError):
            observation["http_status"] = error.code
            error.close()
        observation.update(status="failed", error=str(error), sha256=digest.hexdigest())
        temporary.unlink(missing_ok=True)
        raise DownloadError(str(error), observation) from error
    return observation


def _file_path(outdir, entry):
    file = entry.get("file")
    if (not isinstance(file, dict) or not isinstance(file.get("sha256"), str)
            or not _SHA.fullmatch(file["sha256"]) or type(file.get("size")) is not int or file["size"] < 1
            or not isinstance(file.get("url_sha256"), str) or not _SHA.fullmatch(file["url_sha256"])):
        raise ValueError("invalid PDF file evidence")
    expected = f"pdfs/files/{_sha(entry['key'])}-{file['sha256']}.pdf"
    if file.get("path") != expected:
        raise ValueError("PDF file path disagrees with its record identity and checksum")
    return _path(outdir, expected)


def _verified(outdir, entry):
    file = _file_path(outdir, entry)
    try:
        if not file.is_file() or file.stat().st_size != entry["file"]["size"]:
            return False
        digest = hashlib.sha256()
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
        if digest.hexdigest() != entry["file"]["sha256"]:
            return False
        validate_pdf(file)
        return True
    except (ValueError, OSError):
        return False


def _publish(outdir, folder, entry):
    destination = _file_path(outdir, entry)
    relative = entry["file"].get("temporary", "")
    expected = f"pdfs/downloads/{folder.name}/.parts/"
    if not relative.startswith(expected) or not re.fullmatch(r"[0-9a-f-]+\.part", relative[len(expected):]):
        raise ValueError("invalid PDF temporary path")
    temporary = _path(outdir, relative)
    if _verified(outdir, entry):
        temporary.unlink(missing_ok=True)
        return
    staged = dict(entry, file=dict(entry["file"], path=entry["file"]["path"]))
    # Verify the stage independently; the destination may exist but be corrupt.
    if not temporary.is_file() or temporary.stat().st_size != staged["file"]["size"]:
        raise ValueError("prepared PDF is missing or has the wrong size")
    digest = hashlib.sha256()
    with temporary.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    if digest.hexdigest() != staged["file"]["sha256"]:
        raise ValueError("prepared PDF failed its checksum")
    validate_pdf(temporary)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        quarantine = _path(outdir, "pdfs/corrupt/" + destination.name + "-" + str(uuid.uuid4()))
        quarantine.parent.mkdir(parents=True, exist_ok=True)
        destination.rename(quarantine)
    temporary.replace(destination)


def _checked_json(outdir, relative):
    path = _path(outdir, relative)
    value = project.read_json(path, {}, required=True)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    proof = _path(outdir, "audit/blobs/" + digest)
    if not proof.is_file() or hashlib.sha256(proof.read_bytes()).hexdigest() != digest:
        raise ValueError("PDF download manifest checksum has no matching audit evidence")
    return value


def _read_state(outdir, folder):
    state = _checked_json(outdir, f"pdfs/downloads/{folder.name}/state.json")
    if (state.get("id") != folder.name or not isinstance(state.get("records"), list)
            or not isinstance(state.get("members"), list) or not all(isinstance(m, str) for m in state["members"])
            or not isinstance(state.get("summary"), dict)):
        raise ValueError("invalid PDF download manifest")
    seen = set()
    for entry in state["records"]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"]
                or entry["key"] in seen or entry.get("status") not in _STATUSES
                or not isinstance(entry.get("urls"), list) or not isinstance(entry.get("attempts"), list)):
            raise ValueError("invalid PDF record evidence")
        seen.add(entry["key"])
        for url in entry["urls"]:
            if (not isinstance(url, dict) or not isinstance(url.get("url"), str)
                    or not isinstance(url.get("sha256"), str) or not _SHA.fullmatch(url["sha256"])):
                raise ValueError("invalid saved PDF link evidence")
        if entry["status"] in ("prepared", "downloaded", "cached") and "file" not in entry:
            raise ValueError("missing PDF file evidence")
        if "file" in entry:
            _file_path(outdir, entry)
            if entry["file"]["url_sha256"] not in {url["sha256"] for url in entry["urls"]}:
                raise ValueError("PDF file evidence disagrees with saved link identity")
    return state


def _cache(outdir, selection):
    cache = {}
    allowed = {r["key"]: {_sha(url) for url in r["raw_urls"]} for r in selection if not r["skip"]}
    for folder in sorted(_path(outdir, "pdfs/downloads").glob("pdf-*")):
        _folder(outdir, folder.name)
        if not (folder / "state.json").exists():
            continue
        state = _read_state(outdir, folder)
        for entry in state["records"]:
            if entry["key"] not in allowed:
                continue
            if entry["status"] in ("pending", "failed"):
                for attempt in entry["attempts"]:
                    temporary = attempt.get("temporary", "")
                    receipt = temporary + ".json"
                    prefix = f"pdfs/downloads/{folder.name}/.parts/"
                    if (not temporary.startswith(prefix)
                            or not re.fullmatch(r"[0-9a-f-]+\.part", temporary[len(prefix):])
                            or attempt.get("url_sha256") not in allowed[entry["key"]]):
                        continue
                    if not _path(outdir, receipt).exists():
                        partial = _path(outdir, temporary)
                        if partial.exists():
                            quarantine = _path(outdir, "pdfs/corrupt/partial-" + str(uuid.uuid4()) + ".part")
                            quarantine.parent.mkdir(parents=True, exist_ok=True)
                            partial.replace(quarantine)
                        continue
                    completed = _checked_json(outdir, receipt)
                    if (completed.get("key") != entry["key"] or not isinstance(completed.get("file"), dict)
                            or completed["file"].get("temporary") != temporary
                            or completed["file"].get("url_sha256") != attempt["url_sha256"]):
                        raise ValueError("transfer receipt disagrees with pending download")
                    entry = dict(entry, file=completed["file"], status="prepared")
                    break
            if entry["status"] not in ("downloaded", "cached", "prepared"):
                continue
            if entry["file"]["url_sha256"] not in allowed[entry["key"]]:
                continue
            if entry["status"] == "prepared" and not _verified(outdir, entry):
                try:
                    _publish(outdir, folder, entry)
                except (ValueError, OSError):
                    continue
            if _verified(outdir, entry):
                cache[entry["key"], entry["file"]["url_sha256"]] = dict(entry, download_id=state["id"])
    return cache


def guard_sources(outdir):
    """Check the archive paths used by membership, integrity and retry readers."""
    _path(outdir, "project.json")
    _path(outdir, "unpaywall_cache.json")
    for category in ("runs", "manual"):
        parent = _path(outdir, category)
        for folder in sorted(parent.glob("*")):
            if folder.name.startswith("."):
                continue
            prefix = f"{category}/{folder.name}"
            _path(outdir, prefix)
            for file in folder.glob("*.json"):
                _path(outdir, prefix + "/" + file.name)
            records = _path(outdir, prefix + "/records")
            for file in records.glob("*.json"):
                _path(outdir, prefix + "/records/" + file.name)
            if category == "manual":
                _path(outdir, prefix + "/originals")
                source = project.read_json(folder / "source.json", {}, required=True)
                for item in source.get("inputs", []):
                    if isinstance(item, dict) and isinstance(item.get("path"), str):
                        _path(outdir, prefix + "/" + item["path"])


def _collect(outdir, member_ids=None, keys=None):
    import report
    guard_sources(outdir)
    p = project.load_project(outdir)
    available = project.members(outdir, p)
    if member_ids is not None:
        unknown = set(member_ids) - {m["id"] for m in available}
        if unknown:
            raise ValueError("unknown or excluded member IDs: " + ", ".join(sorted(unknown)))
        members = [m for m in available if m["id"] in member_ids]
    else:
        members = [m for m in available if not m.get("exploratory")]
    # Record keys cover the entire archive. A member filter only narrows the
    # papers eligible for download, including explicitly selected pilots.
    archive = project.members(outdir, dict(p, exclude=[]), draft=True) if p["exclude"] else available
    _, _, context = report._retry_review_context(archive, report._retry_families(archive), p)
    mapping, ambiguous = context["review_mapping"], context["ambiguous_retry_keys"]
    rows = [row for member in members for row in project.member_records(member, p["block_aliases"])]
    sources, aliases = {}, {}
    for row in rows:
        original = project.rec_key(row)
        base = context["retry_record_keys"].get(row["occurrence_id"], original)
        key = row["_download_key"] = mapping.get(base, base)
        sources.setdefault(key, set()).add(row["member"])
        aliases.setdefault(key, set()).update((base, key))
        if original not in ambiguous:
            aliases[key].add(original)
    for alias, canonical in mapping.items():
        if canonical in aliases:
            aliases[canonical].add(alias)
    merged = {r["_download_key"]: r for r in project.merge(rows, record_key=lambda r: r["_download_key"])}
    known = {alias for values in aliases.values() for alias in values}
    if keys is not None and set(keys) - known:
        raise ValueError("unknown record keys in selected members: " + ", ".join(sorted(set(keys) - known)))
    entries = {}
    for key, row in sorted(merged.items()):
        if keys is not None and not set(keys) & aliases[key]:
            continue
        urls = list(dict.fromkeys(e.get("oa_pdf", "") for e in row.get("oa_evidence", []) if e.get("is_oa") is True))
        urls = [u for u in urls if u]
        reason = ("conflicting_oa" if row.get("oa_conflict") else "not_open" if row.get("is_oa") is not True
                  else "no_pdf_link" if not urls else "")
        entries[key] = {"key": key, "title": row.get("title", ""), "members": sorted(sources[key]),
                        "aliases": sorted(aliases[key]), "raw_urls": urls if not reason else [], "skip": reason}
    return entries, [m["id"] for m in members]


def _counts(state):
    counts = {status: sum(r["status"] == status for r in state["records"])
              for status in ("downloaded", "cached", "failed", "pending", "prepared")}
    return dict(counts, selected=len(state["records"]), skipped=len(state["skipped"]),
                not_selected=state["not_selected"])


def _save(outdir, folder, state):
    state["summary"] = _counts(state)
    audit.versioned_write(outdir, folder / "state.json", _sanitized(state),
                          "pdf_download_checkpoint", state["who"], state["reason"])


def _run(outdir, selection, members, cache, *, limit, timeout, max_bytes, who, reason, retry_of=None):
    ident = "pdf-" + datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + str(uuid.uuid4())
    folder = _folder(outdir, ident)
    folder.mkdir(parents=True)
    eligible = [r for r in selection.values() if not r["skip"]]
    selected = eligible[:limit]
    state = {"id": ident, "started": _now(), "status": "running", "members": members,
             "who": who or os.environ.get("LIBRARIAN_ACTOR"), "reason": reason or os.environ.get("LIBRARIAN_REASON"),
             "limit": limit, "timeout": timeout, "max_bytes": max_bytes, "retry_of": retry_of,
             "skipped": [{"key": r["key"], "reason": r["skip"]} for r in selection.values() if r["skip"]],
             "not_selected": len(eligible) - len(selected), "records": [], "source": lib._source_identity()}
    for row in selected:
        state["records"].append({"key": row["key"], "title": row["title"], "members": row["members"],
                                  "aliases": row.get("aliases", [row["key"]]),
                                  "urls": [{"url": u, "sha256": _sha(u)} for u in row["raw_urls"]],
                                  "status": "pending", "attempts": []})
    _save(outdir, folder, state)
    for entry, selected_row in zip(state["records"], selected):
        if selected_row.get("unavailable"):
            entry.update(status="failed", attempts=[{"status": "failed", "error": selected_row["unavailable"], "at": _now()}])
            _save(outdir, folder, state)
            continue
        cached = next((cache[entry["key"], _sha(url)] for url in selected_row["raw_urls"]
                       if (entry["key"], _sha(url)) in cache), None)
        if cached:
            entry.update(status="cached", file={k: v for k, v in cached["file"].items() if k != "temporary"},
                         reused_from=cached["download_id"])
            _save(outdir, folder, state)
            continue
        for url in selected_row["raw_urls"]:
            temporary = _path(outdir, f"pdfs/downloads/{ident}/.parts/{uuid.uuid4()}.part")
            relative = temporary.relative_to(Path(outdir).resolve()).as_posix()
            attempt = {"url": url, "url_sha256": _sha(url), "at": _now(), "status": "pending", "temporary": relative}
            entry["attempts"].append(attempt)
            _save(outdir, folder, state)
            def complete(observation):
                attempt.update(observation)
                sha = observation["sha256"]
                entry.update(status="prepared", file={"path": f"pdfs/files/{_sha(entry['key'])}-{sha}.pdf",
                             "sha256": sha, "size": observation["received"], "url_sha256": _sha(url),
                             "temporary": relative})
                receipt = {"key": entry["key"], "file": entry["file"], "observation": observation}
                audit.versioned_write(outdir, _path(outdir, relative + ".json"), _sanitized(receipt),
                                      "pdf_transfer", state["who"], state["reason"])
            try:
                _fetch(url, temporary, timeout=timeout, max_bytes=max_bytes, completed=complete)
            except DownloadError as error:
                attempt.update(error.observation)
                _save(outdir, folder, state)
                continue
            _save(outdir, folder, state)
            _publish(outdir, folder, entry)
            entry["status"] = "downloaded"
            _save(outdir, folder, state)
            break
        if entry["status"] == "pending":
            entry["status"] = "failed"
            _save(outdir, folder, state)
    state.update(status="partial" if any(r["status"] == "failed" for r in state["records"]) else "complete", finished=_now())
    _save(outdir, folder, state)
    audit.operation(outdir, "pdf_download", f"pdfs/downloads/{ident}", None,
                    {"status": state["status"], **state["summary"]}, state["who"], state["reason"],
                    evidence={"manifest": f"pdfs/downloads/{ident}/state.json", "retry_of": retry_of})
    return _sanitized(state)


def _validate_options(limit, timeout, max_bytes):
    if type(limit) is not int or limit < 1:
        raise ValueError("--limit must be a positive integer")
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("--max-bytes must be a positive integer")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("--timeout must be positive and finite")


def _lock(outdir):
    for relative in ("audit/blobs", "audit/events", "audit/pending"):
        _path(outdir, relative)
    _path(outdir, "pdfs/publication.lock")
    return project.file_lock(_path(outdir, "pdfs/publication"))


def download(outdir, member_ids=None, keys=None, limit=25, *, timeout=45, max_bytes=MAX_BYTES, who=None, reason=None):
    _validate_options(limit, timeout, max_bytes)
    with _lock(outdir):
        selection, members = _collect(outdir, member_ids, keys)
        selected = [r for r in selection.values() if not r["skip"]][:limit]
        return _run(outdir, selection, members, _cache(outdir, selected), limit=limit, timeout=timeout,
                    max_bytes=max_bytes, who=who, reason=reason)


def retry(outdir, run_id, *, who=None, reason=None):
    folder = _folder(outdir, run_id)
    if not folder.is_dir():
        raise ValueError("PDF download archive does not exist")
    with _lock(outdir):
        previous = _read_state(outdir, folder)
        _validate_options(previous["limit"], previous["timeout"], previous["max_bytes"])
        targets = [r for r in previous["records"] if r["status"] not in ("cached", "downloaded") or not _verified(outdir, r)]
        guard_sources(outdir)
        available = {m["id"] for m in project.members(outdir)}
        member_ids = [ident for ident in previous["members"] if ident in available]
        current, _ = _collect(outdir, member_ids)
        selection = {}
        for entry in targets:
            row = current.get(entry["key"]) or next((r for r in current.values() if entry["key"] in r["aliases"]), None)
            if not row or row["skip"]:
                row = {"key": entry["key"], "title": entry.get("title", ""), "members": entry.get("members", []),
                       "raw_urls": [], "skip": "", "unavailable": "original record or positive OA evidence is no longer available in the selected members"}
            selection[row["key"]] = row
        cache = _cache(outdir, list(selection.values()))
        return _run(outdir, selection, previous["members"], cache, limit=max(1, len(selection)),
                    timeout=previous["timeout"], max_bytes=previous["max_bytes"], who=who, reason=reason, retry_of=run_id)


def status_lines(outdir):
    lines = []
    for folder in sorted(_path(outdir, "pdfs/downloads").glob("pdf-*")):
        if not (folder / "state.json").exists():
            lines.append(f"PDF download {folder.name}: no checkpoint was published")
            continue
        state = _read_state(outdir, folder)
        counts = state["summary"]
        lines.append(f"PDF download {state['id']}: {state['status']}; {counts['downloaded']} downloaded, "
                     f"{counts['cached']} cached, {counts['failed']} failed, "
                     f"{counts['pending'] + counts['prepared']} unfinished")
    return lines
