#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bounded downloads from archived OA links, with verified files and retry receipts."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import queue
import re
import socket
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote, quote_plus, unquote, unquote_plus, urlsplit, urlunsplit, urljoin
from urllib.request import Request, HTTPHandler, HTTPSHandler, HTTPRedirectHandler, ProxyHandler, build_opener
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


def _public_pdf_selector(name, value):
    # Preserve common presentation flags in a copied title only when both the
    # parameter name and its public value are recognized. A different parameter
    # carrying the same value can still identify it as sensitive.
    name, value = name.casefold(), value.casefold()
    return (name in {"type", "format"} and value in {"pdf", "application/pdf"}
            or name == "download" and value in {"0", "1", "true", "false"})


def _sanitized(value, known_urls=()):
    """URL hashes preserve exact identity; logs keep no capabilities or userinfo."""
    secrets = set()
    title_secrets = set()
    raw_title_values = set()
    # Apostrophes are legal inside a URI. Leave trailing prose quotes outside it.
    pattern = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s<>\"]*[^\s<>\"']")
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
                    for pair in p.query.split("&"):
                        name, _, raw = pair.partition("=")
                        if not raw:
                            continue
                        part = unquote_plus(raw)
                        secrets.add(part)
                        if not _public_pdf_selector(unquote_plus(name), part):
                            title_secrets.add(part)
                            # Re-encoding loses the original hex case and optional escapes.
                            raw_title_values.add(raw)
                    identity = {v for v in (p.username, p.password, p.fragment) if v}
                    secrets.update(identity)
                    title_secrets.update(identity)
                except ValueError:
                    pass
    inspect(value)
    for url in known_urls:
        inspect(url, "url")
    # Match longest first in one pass, even for short capabilities embedded
    # in words. The published record key still resolves the original title.
    title_values = {variant for v in title_secrets for variant in (v, quote(v, safe=""), quote_plus(v))}
    title_values.update(raw_title_values)
    # Project bibliography keys case-fold and collapse whitespace in bylines
    # and titles. Use precisely that normalization for matching identity copies.
    normalized = {" ".join(v.casefold().split()) for v in title_values}
    key_values = {v for v in title_values | normalized if v}
    key_values.update(json.dumps(v, ensure_ascii=False)[1:-1] for v in normalized if v)
    key_pattern = None
    if key_values:
        key_pattern = re.compile("|".join(re.escape(v) for v in sorted(key_values, key=len, reverse=True)))
    title_values.add("[redacted]")
    title_pattern = re.compile("|".join(re.escape(v) for v in sorted(title_values, key=len, reverse=True)))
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
            return lib._redact(urlunsplit((p.scheme, host, p.path, "[redacted]" if p.query else "", "")),
                               secrets, prose=True)
        except ValueError:
            return "[invalid-link]"
    def scrub(item, field=""):
        if isinstance(item, dict):
            safe = {k: scrub(v, k) for k, v in item.items() if k != "_private_aliases"}
            if item.get("_private_aliases"):
                for index, alias in enumerate(item["aliases"]):
                    ref = project.pdf_reference(alias)
                    if ref in item["_private_aliases"]:
                        safe["aliases"][index] = ref
            if item.get("key_encoding") == "sha256":
                safe["key"] = item["key"]
            elif "key" in item and safe["key"] != item["key"]:
                safe["key_encoding"] = "sha256"
            return safe
        if isinstance(item, list):
            return [scrub(child, field) for child in item]
        if isinstance(item, str):
            if field in {"key", "aliases"}:
                return project.pdf_reference(item) if key_pattern and key_pattern.search(item) else item
            if field in {"members", "id", "retry_of", "sha256", "url_sha256",
                         "path", "temporary", "receipt", "download_id", "manifest"}:
                return item
            if field in _URL_FIELDS:
                return safe_url(item)
            text = pattern.sub(lambda m: safe_url(m[0]), item)
            if field == "title":
                return title_pattern.sub("[redacted]", text)
            if field in {"error", "publication_error", "diagnostics", "reason", "who", "content_type"}:
                return lib._redact(text, secrets, prose=True)
            return text
        return item
    return scrub(value)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _record_digest(entry):
    """The filename identity is always SHA-256 of the original project key."""
    key = entry.get("key")
    if not isinstance(key, str):
        raise ValueError("missing PDF record key")
    if "key_encoding" not in entry:
        return _sha(key)
    prefix, _, digest = key.partition(":")
    if entry["key_encoding"] == "sha256" and prefix == "pdf-record" and _SHA.fullmatch(digest):
        return digest
    raise ValueError("invalid PDF record reference")


def _resolve_keys(rows, operands):
    """Match exact or digest references to real canonical/alias keys in this selection."""
    index = {}
    for key, row in rows.items():
        for alias in row["aliases"]:
            for reference in (alias, project.pdf_reference(alias)):
                index.setdefault(reference, set()).add(key)
    selected = []
    for operand in operands:
        matches = index.get(operand, set())
        if len(matches) != 1:
            issue = "ambiguous" if matches else "unknown"
            raise ValueError(f"{issue} record keys in selected members")
        selected.append(next(iter(matches)))
    logging.getLogger("project").debug("Verified PDF key selectors in supplied order: %s",
                                       " ".join(project.pdf_reference(key) for key in selected))
    return set(selected)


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


def _public_address(address):
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.is_site_local or ip.sixtofour or ip.teredo:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _check_url(url, allow_local_network=False):
    if (not isinstance(url, str) or any(ord(c) <= 32 or ord(c) == 127 for c in url)
            or "[redacted]" in unquote(url).casefold()):
        raise ValueError("invalid or masked saved PDF link")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("PDF links must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("embedded credentials are not accepted in PDF links")
    parsed.port  # validate an explicitly supplied port, too
    if not allow_local_network:
        host = parsed.hostname.rstrip(".")
        if host == "localhost" or host.endswith(".localhost"):
            raise ValueError("local PDF destinations require --allow-local-network")
        try:
            public = _public_address(host)
        except ValueError:
            return  # Hostnames and legacy numeric forms are checked at connection time.
        if not public:
            raise ValueError("non-public PDF destinations require --allow-local-network")


class _Redirects(HTTPRedirectHandler):
    def __init__(self, observations, allow_local_network=False):
        self.observations = observations
        self.allow_local_network = allow_local_network

    def http_error_302(self, req, fp, code, msg, headers):
        try:
            location = headers.get("Location") or headers.get("URI")
            if not location:
                raise ValueError("HTTP redirect has no destination")
            newurl = urljoin(req.full_url, location)
            self.observations.append({"from": req.full_url, "to": newurl, "code": code})
            if len(self.observations) > MAX_REDIRECTS:
                raise ValueError("HTTP redirect limit exceeded")
            _check_url(newurl, self.allow_local_network)
            request = Request(newurl, headers=_HEADERS)
        finally:
            # urllib's default handler drains the entire body and copies headers
            # from the previous proxy/host. Neither belongs in this transfer.
            fp.close()
        return self.parent.open(request, timeout=req.timeout)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class _PDFTransport(HTTPHandler, HTTPSHandler):
    """Direct connections to checked sockaddr values. TLS still uses the original hostname."""

    def __init__(self, resources, deadline, allow_local_network):
        super().__init__()
        self.resources = resources
        self.deadline = deadline
        self.allow_local_network = allow_local_network

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("PDF transfer deadline exceeded")
        return remaining

    def resolve(self, address):
        # System DNS has no portable timeout. This worker resolves only: once
        # the caller stops waiting it cannot connect, read or publish anything.
        results = queue.Queue(maxsize=1)
        def lookup():
            try:
                rows = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
                results.put(rows)
            except (OSError, ValueError, OverflowError) as error:
                results.put(error)
        threading.Thread(target=lookup, daemon=True).start()
        try:
            rows = results.get(timeout=min(self.remaining(), threading.TIMEOUT_MAX))
        except queue.Empty:
            raise TimeoutError("PDF transfer deadline exceeded during DNS lookup") from None
        if isinstance(rows, Exception):
            raise ValueError(f"PDF hostname lookup failed ({rows})") from rows
        if not self.allow_local_network and any(not _public_address(row[4][0]) for row in rows):
            raise ValueError("non-public PDF destinations require --allow-local-network")
        return rows

    def connect(self, address, timeout, source_address):
        last_error = OSError("no PDF server address resolved")
        for family, kind, protocol, _, sockaddr in self.resolve(address):
            remaining = self.remaining()
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(min(remaining, threading.TIMEOUT_MAX))
                sock.connect(sockaddr)
                self.remaining()
                # HTTP reads, including response headers and chunk framing, may
                # keep resetting inactivity timeouts. Shutdown at the absolute
                # deadline even after HTTPS or HTTPResponse takes socket ownership.
                guard = sock.dup()
                self.resources.callback(guard.close)
                def expire(guard=guard):
                    try:
                        guard.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                timer = threading.Timer(min(self.remaining(), threading.TIMEOUT_MAX), expire)
                timer.daemon = True
                timer.start()
                self.resources.callback(timer.cancel)
                return sock
            except OSError as error:
                sock.close()
                last_error = error
        raise last_error

    def connection(self, cls, host, **options):
        conn = cls(host, **options)
        conn._create_connection = self.connect
        return conn

    def http_open(self, req):
        return self.do_open(lambda host, **kw: self.connection(HTTPConnection, host, **kw), req)

    def https_open(self, req):
        return self.do_open(lambda host, **kw: self.connection(HTTPSConnection, host, **kw), req)


@contextmanager
def _open(url, *, timeout, redirects, allow_local_network=False):
    request = Request(url, headers=_HEADERS)
    with ExitStack() as resources:
        transport = _PDFTransport(resources, time.monotonic() + timeout, allow_local_network)
        opener = build_opener(ProxyHandler({}), _Redirects(redirects, allow_local_network), transport)
        try:
            with opener.open(request, timeout=timeout) as response:
                yield response
        except (OSError, HTTPException, ValueError) as error:
            if time.monotonic() >= transport.deadline:
                if isinstance(error, HTTPError):
                    error.close()
                raise TimeoutError("PDF transfer deadline exceeded") from error
            raise
        transport.remaining()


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


def _fetch(url, temporary, *, timeout, max_bytes, completed=None, allow_local_network=False):
    observation = {"url": url, "url_sha256": _sha(url), "at": _now(), "redirects": [],
                   "received": 0, "http_status": None, "content_length": None, "content_type": ""}
    digest = hashlib.sha256()
    try:
        _check_url(url, allow_local_network)
        time.sleep(1)
        with _open(url, timeout=timeout, redirects=observation["redirects"],
                   allow_local_network=allow_local_network) as response:
            status = getattr(response, "status", 200)
            observation.update(http_status=status, final_url=response.geturl(),
                               content_type=response.headers.get("Content-Type", ""))
            _check_url(observation["final_url"], allow_local_network)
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
    expected = f"pdfs/files/{_record_digest(entry)}-{file['sha256']}.pdf"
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


def _checked_json(outdir, relative, *, progress=False):
    path = _path(outdir, relative)
    data = path.read_bytes()
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    digest = hashlib.sha256(data).hexdigest()
    if progress:
        try:
            audit.progress_bytes(outdir, digest)
        except (OSError, ValueError) as error:
            raise ValueError(f"PDF download manifest checksum proof unavailable: {error}") from error
        return value
    proof = _path(outdir, "audit/blobs/" + digest)
    if not proof.is_file() or hashlib.sha256(proof.read_bytes()).hexdigest() != digest:
        raise ValueError("PDF download manifest checksum has no matching audit evidence")
    return value


def _read_state(outdir, folder):
    state = _checked_json(outdir, f"pdfs/downloads/{folder.name}/state.json", progress=True)
    if (not isinstance(state, dict) or state.get("id") != folder.name or not isinstance(state.get("records"), list)
            or not isinstance(state.get("members"), list) or not all(isinstance(m, str) for m in state["members"])
            or state.get("status") not in ("running", "partial", "complete")
            or not isinstance(state.get("summary"), dict)
            or any(type(state["summary"].get(key)) is not int for key in _STATUSES)
            or type(state.get("allow_local_network", False)) is not bool):
        raise ValueError("invalid PDF download manifest")
    _validate_options(state.get("limit"), state.get("timeout"), state.get("max_bytes"))
    if type(state.get("not_selected")) is not int or state["not_selected"] < 0:
        raise ValueError("invalid PDF selection count")
    original = state.get("original_selection")
    if original is not None:
        fields = ("limit", "selected", "not_selected")
        if not isinstance(original, dict) or not {"id", *fields}.issubset(original):
            raise ValueError("invalid original PDF selection")
        if any(v is not None and (type(v) is not int or v < 0) for v in (original[k] for k in fields)):
            raise ValueError("invalid original PDF selection counts")
    seen = set()
    for entry in state["records"]:
        if (not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"]
                or entry.get("status") not in _STATUSES
                or not isinstance(entry.get("urls"), list) or not isinstance(entry.get("attempts"), list)):
            raise ValueError("invalid PDF record evidence")
        if "aliases" in entry and (not isinstance(entry["aliases"], list)
                                   or not all(isinstance(a, str) for a in entry["aliases"])):
            raise ValueError("invalid PDF record aliases")
        identity = _record_digest(entry)
        if identity in seen:
            raise ValueError("duplicate PDF record identity")
        seen.add(identity)
        if any(not isinstance(a, dict) or not isinstance(a.get("temporary", ""), str) for a in entry["attempts"]):
            raise ValueError("invalid PDF attempt evidence")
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


def _original_selection(outdir, state, diagnostics):
    # A legacy retry recorded its immediate target cap. Follow linked, checked
    # manifests to recover the actual initial selection whenever possible.
    seen = set()
    while "original_selection" not in state and state.get("retry_of"):
        seen.add(state["id"])
        parent = state["retry_of"]
        try:
            if parent in seen:
                raise ValueError("cyclic PDF retry lineage")
            state = _read_state(outdir, _folder(outdir, parent))
        except (ValueError, OSError) as error:
            diagnostics.append(f"Original PDF selection unknown: unavailable retry ancestor {parent} ({error})")
            return {"id": None, "limit": None, "selected": None, "not_selected": None}
    return state.get("original_selection") or {
        "id": state["id"], "limit": state["limit"], "selected": len(state["records"]),
        "not_selected": state["not_selected"]}


def _pending_transfer(outdir, entry, attempt, temporary):
    receipt = temporary + ".json"
    if not _path(outdir, receipt).exists():
        partial = _path(outdir, temporary)
        if partial.exists():
            quarantine = _path(outdir, "pdfs/corrupt/partial-" + str(uuid.uuid4()) + ".part")
            quarantine.parent.mkdir(parents=True, exist_ok=True)
            partial.replace(quarantine)
        return None
    completed = _checked_json(outdir, receipt)
    file = completed.get("file")
    if (_record_digest(completed) != _record_digest(entry) or not isinstance(file, dict)
            or file.get("temporary") != temporary or file.get("url_sha256") != attempt["url_sha256"]):
        raise ValueError("transfer receipt disagrees with pending download")
    prepared = dict(entry, file=file, status="prepared")
    _file_path(outdir, prepared)
    return prepared


def _cache(outdir, selection, diagnostics):
    cache = {}
    allowed = {_record_digest(r): {_sha(url) for url in r["raw_urls"]} for r in selection if not r["skip"]}
    for folder in sorted(_path(outdir, "pdfs/downloads").glob("pdf-*")):
        try:
            folder = _folder(outdir, folder.name)
            if not _path(outdir, f"pdfs/downloads/{folder.name}/state.json").exists():
                continue
            state = _read_state(outdir, folder)
        except (ValueError, OSError) as error:
            diagnostics.append(f"PDF download {folder.name}: damaged manifest; skipped ({error})")
            continue
        for entry in state["records"]:
            identity = _record_digest(entry)
            if identity not in allowed:
                continue
            if entry["status"] in ("pending", "failed"):
                for attempt in entry["attempts"]:
                    temporary = attempt.get("temporary", "")
                    receipt = temporary + ".json"
                    prefix = f"pdfs/downloads/{folder.name}/.parts/"
                    if (not temporary.startswith(prefix)
                            or not re.fullmatch(r"[0-9a-f-]+\.part", temporary[len(prefix):])
                            or attempt.get("url_sha256") not in allowed[identity]):
                        continue
                    try:
                        prepared = _pending_transfer(outdir, entry, attempt, temporary)
                    except (ValueError, OSError) as error:
                        diagnostics.append(f"Skipped transfer receipt {receipt} for pdf-record:{identity} ({error})")
                        continue
                    if prepared is not None:
                        entry = prepared
                        break
            if entry["status"] not in ("downloaded", "cached", "prepared"):
                continue
            if entry["file"]["url_sha256"] not in allowed[identity]:
                continue
            if entry["status"] == "prepared" and not _verified(outdir, entry):
                try:
                    _publish(outdir, folder, entry)
                except (ValueError, OSError):
                    continue
            if _verified(outdir, entry):
                cache[identity, entry["file"]["url_sha256"]] = dict(entry, download_id=state["id"])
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
        members = project.select_members(outdir, available, member_ids)
    else:
        members = [m for m in available if not m.get("exploratory")]
    # Record keys cover the entire archive. A member filter only narrows the
    # papers eligible for download, including explicitly selected pilots.
    archive = project.members(outdir, dict(p, exclude=[]), draft=True) if p["exclude"] else available
    _, _, context = report._retry_review_context(archive, report._retry_families(archive), p)
    mapping, ambiguous = context["review_mapping"], context["ambiguous_retry_keys"]
    rows = [dict(row, _download_member=project.member_ref(member)) for member in members
            for row in project.member_records(member, p["block_aliases"])]
    sources, aliases, observed_keys, oa_links = {}, {}, {}, {}
    for row in rows:
        original = project.rec_key(row)
        base = context["retry_record_keys"].get(row["occurrence_id"], original)
        key = row["_download_key"] = mapping.get(base, base)
        sources.setdefault(key, set()).add(row["_download_member"])
        observed_keys.setdefault(key, set()).add(original)
        links = oa_links.setdefault(key, set())
        for evidence in [row, *row.get("oa_evidence", [])]:
            links.update(evidence[k] for k in ("oa_pdf", "oa_url") if evidence.get(k))
        aliases.setdefault(key, set()).update((base, key))
        if original not in ambiguous:
            aliases[key].add(original)
    for alias, canonical in mapping.items():
        if canonical in aliases:
            aliases[canonical].add(alias)
    merged = {r["_download_key"]: r for r in project.merge(rows, record_key=lambda r: r["_download_key"])}
    entries = {}
    for key, row in sorted(merged.items()):
        urls = list(dict.fromkeys(e.get("oa_pdf", "") for e in row.get("oa_evidence", []) if e.get("is_oa") is True))
        urls = [u for u in urls if u]
        reason = ("conflicting_oa" if row.get("oa_conflict") else "unknown_oa" if row.get("is_oa") is None
                  else "not_open" if row.get("is_oa") is False
                  else "no_pdf_link" if not urls else "")
        entries[key] = {"key": key, "title": row.get("title", ""), "members": sorted(sources[key]),
                        "aliases": sorted(aliases[key]), "raw_urls": urls if not reason else [], "skip": reason,
                        "oa_links": sorted(oa_links[key])}
        # Matching uses the global duplicate/retry group. Publish a text key
        # only when a record in this scope supplies its own display evidence.
        entries[key]["_private_aliases"] = {project.pdf_reference(a) for a in aliases[key] - observed_keys[key]}
    if keys is not None:
        wanted = _resolve_keys(entries, keys)
        entries = {key: row for key, row in entries.items() if key in wanted}
    return entries, [project.member_ref(m) for m in members]


def _counts(state):
    counts = {status: sum(r["status"] == status for r in state["records"])
              for status in ("downloaded", "cached", "failed", "pending", "prepared")}
    counts.update(selected=len(state["records"]), skipped=len(state["skipped"]), not_selected=state["not_selected"])
    if "original_selection" in state:
        counts.update(original_selection=state["original_selection"], retry_targets=state["retry_targets"])
        if "pending_parent_records" in state:
            counts["pending_parent_records"] = state["pending_parent_records"]
    return counts


def _save(outdir, folder, state, known_urls=(), budget=None):
    state["summary"] = _counts(state)
    public = _sanitized(state, known_urls)
    audit.progress_write(outdir, folder / "state.json", public,
                         "pdf_download_checkpoint", public["who"], public["reason"], budget=budget)
    return public


def _publication_key(row):
    key = row["key"]
    if "key_encoding" in row:
        return {"key": key, "key_encoding": row["key_encoding"]}
    if row.get("_private_aliases"):
        ref = project.pdf_reference(key)
        if ref in row["_private_aliases"]:
            return {"key": ref, "key_encoding": "sha256"}
    return {"key": key}


def _run(outdir, selection, members, *, limit, timeout, max_bytes, allow_local_network, who, reason,
         retry_of=None, original_selection=None, diagnostics=None):
    ident = "pdf-" + datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + str(uuid.uuid4())
    folder = _folder(outdir, ident)
    eligible = [r for r in selection.values() if not r["skip"]]
    selected = eligible[:limit]
    skipped = [r for r in selection.values() if r["skip"]]
    known_urls = {link for row in selected + skipped for link in row["oa_links"]}
    diagnostics = list(diagnostics or [])
    cache = _cache(outdir, selected, diagnostics)
    folder.mkdir(parents=True)
    state = {"id": ident, "started": _now(), "status": "running", "members": members, "pdf_reference_version": 1,
             "who": who or os.environ.get("LIBRARIAN_ACTOR"), "reason": reason or os.environ.get("LIBRARIAN_REASON"),
             "limit": limit, "timeout": timeout, "max_bytes": max_bytes, "retry_of": retry_of,
             "allow_local_network": allow_local_network, "diagnostics": diagnostics,
             "skipped": [{**_publication_key(r), "reason": r["skip"]} for r in skipped],
             "not_selected": len(eligible) - len(selected), "records": [], "source": lib._source_identity()}
    if original_selection is not None:
        state.update(original_selection=original_selection, retry_targets=len(selected),
                     pending_parent_records=sum(len(row["parent_records"]) for row in selected))
    for row in selected:
        identity = _publication_key(row)
        if retry_of:
            identity["parent_records"] = row["parent_records"]
        if row.get("_private_aliases"):
            identity["_private_aliases"] = row["_private_aliases"]
        state["records"].append({**identity, "title": row["title"], "members": row["members"],
                                  "aliases": row.get("aliases", [row["key"]]),
                                  "urls": [{"url": u, "sha256": _sha(u)} for u in row["raw_urls"]],
                                  "status": "pending", "attempts": []})
    budget = audit.ProgressBudget()
    _save(outdir, folder, state, known_urls, budget)
    for entry, selected_row in zip(state["records"], selected):
        if selected_row.get("unavailable"):
            entry.update(status="failed", attempts=[{"status": "failed", "error": selected_row["unavailable"], "at": _now()}])
            _save(outdir, folder, state, known_urls, budget)
            continue
        identity = _record_digest(entry)
        cached = next((cache[identity, _sha(url)] for url in selected_row["raw_urls"]
                       if (identity, _sha(url)) in cache), None)
        if cached:
            entry.update(status="cached", file={k: v for k, v in cached["file"].items() if k != "temporary"},
                         reused_from=cached["download_id"])
            _save(outdir, folder, state, known_urls, budget)
            continue
        for url in selected_row["raw_urls"]:
            temporary = _path(outdir, f"pdfs/downloads/{ident}/.parts/{uuid.uuid4()}.part")
            relative = temporary.relative_to(Path(outdir).resolve()).as_posix()
            attempt = {"url": url, "url_sha256": _sha(url), "at": _now(), "status": "pending", "temporary": relative}
            entry["attempts"].append(attempt)
            _save(outdir, folder, state, known_urls, budget)
            def complete(observation):
                sha = observation["sha256"]
                file = {"path": f"pdfs/files/{_record_digest(entry)}-{sha}.pdf", "sha256": sha,
                        "size": observation["received"], "url_sha256": _sha(url), "temporary": relative}
                receipt = {"key": entry["key"], "file": file, "observation": observation}
                if "key_encoding" in entry:
                    receipt["key_encoding"] = entry["key_encoding"]
                public = _sanitized({"receipt": receipt, "who": state["who"], "reason": state["reason"]}, known_urls)
                audit.versioned_write(outdir, _path(outdir, relative + ".json"), public["receipt"],
                                      "pdf_transfer", public["who"], public["reason"])
                attempt.update(observation)
                entry.update(status="prepared", file=file)
            try:
                _fetch(url, temporary, timeout=timeout, max_bytes=max_bytes, completed=complete,
                       allow_local_network=allow_local_network)
            except DownloadError as error:
                attempt.update(error.observation)
                _save(outdir, folder, state, known_urls, budget)
                continue
            _save(outdir, folder, state, known_urls, budget)
            try:
                _publish(outdir, folder, entry)
            except (ValueError, OSError) as error:
                # The transfer receipt and stage can still be recovered on retry.
                attempt["publication_error"] = str(error)
                _save(outdir, folder, state, known_urls, budget)
                break
            entry["status"] = "downloaded"
            _save(outdir, folder, state, known_urls, budget)
            break
        if entry["status"] == "pending":
            entry["status"] = "failed"
            _save(outdir, folder, state, known_urls, budget)
    finished = all(r["status"] in ("cached", "downloaded") for r in state["records"])
    state.update(status="complete" if finished else "partial", finished=_now())
    public = _save(outdir, folder, state, known_urls, budget)
    audit.operation(outdir, "pdf_download", f"pdfs/downloads/{ident}", None,
                    {"status": public["status"], **public["summary"]}, public["who"], public["reason"],
                    evidence={"manifest": f"pdfs/downloads/{ident}/state.json", "retry_of": retry_of})
    return public


def _validate_options(limit, timeout, max_bytes):
    if type(limit) is not int or limit < 1:
        raise ValueError("--limit must be a positive integer")
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("--max-bytes must be a positive integer")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("--timeout must be positive and finite")


def _lock(outdir):
    for relative in ("audit/blobs", "audit/progress", "audit/events", "audit/pending"):
        _path(outdir, relative)
    _path(outdir, "pdfs/publication.lock")
    return project.file_lock(_path(outdir, "pdfs/publication"))


def download(outdir, member_ids=None, keys=None, limit=25, *, timeout=45, max_bytes=MAX_BYTES,
             allow_local_network=False, who=None, reason=None):
    _validate_options(limit, timeout, max_bytes)
    if type(allow_local_network) is not bool:
        raise ValueError("allow_local_network must be a boolean")
    with _lock(outdir):
        selection, members = _collect(outdir, member_ids, keys)
        return _run(outdir, selection, members, limit=limit, timeout=timeout, max_bytes=max_bytes,
                    allow_local_network=allow_local_network, who=who, reason=reason)


def _retry_projection(row, previous, checked):
    """Preserve known private references if a previously observed URL disappears."""
    current_urls = {_sha(url) for url in row["oa_links"]}
    missing_private_url = any(u["sha256"] not in current_urls and _sha(u["url"]) != u["sha256"]
                              for u in previous["urls"])
    prior = {previous["key"], *previous.get("aliases", [])}
    private = set(row["_private_aliases"])
    for alias in row["aliases"]:
        ref = project.pdf_reference(alias)
        if ref in prior or (missing_private_url and not (checked and alias in prior)):
            private.add(ref)
    result = dict(row, _private_aliases=private)
    prior_title = previous.get("title") or ""
    if missing_private_url or "[redacted]" in prior_title or prior_title == "[see archived record]":
        display = _sanitized({"title": row["title"]}, row["oa_links"])["title"]
        if not checked or display != prior_title:
            result["title"] = "[see archived record]"
    return result


def retry(outdir, run_id, *, who=None, reason=None):
    folder = _folder(outdir, run_id)
    if not folder.is_dir():
        raise ValueError("PDF download archive does not exist")
    with _lock(outdir):
        try:
            previous = _read_state(outdir, folder)
        except (ValueError, OSError) as error:
            raise ValueError(f"Cannot retry {run_id}: original selection unavailable ({error}). "
                             "Inspect the manifest or start a new download with an explicit scope.") from error
        targets = [(index, r) for index, r in enumerate(previous["records"], 1)
                   if r["status"] not in ("cached", "downloaded") or not _verified(outdir, r)]
        guard_sources(outdir)
        available = project.members(outdir)
        index = project._archive_index(outdir, project.load_project(outdir))
        included = {project.member_ref(m) for m in available}
        member_ids = [project.resolve_member(index, ref) for ref in previous["members"] if ref in index]
        member_ids = [ref for ref in member_ids if ref in included]
        current, _ = _collect(outdir, member_ids)
        scope = {}
        for row in current.values():
            for alias in row["aliases"]:
                scope.setdefault(_sha(alias), set()).add(row["key"])
        selection = {}
        for index, entry in targets:
            matches = scope.get(_record_digest(entry), set())
            if len(matches) > 1:
                raise ValueError("ambiguous record reference in original PDF retry scope")
            row = current[next(iter(matches))] if matches else None
            if row is not None:
                # Several failed parents can now refer to a single reviewed duplicate.
                # Carry forward the union of all preceding privacy restrictions.
                row = selection.get(_record_digest(row), row)
            unavailable = "original record or positive OA evidence is no longer available in the selected members"
            if row is None:
                # An unavailable source cannot establish which title/key text
                # an older, already-scrubbed URL may contain. Do not copy it.
                masked = "key_encoding" in entry or any(_sha(u["url"]) != u["sha256"] for u in entry["urls"])
                row = {"key": entry["key"], "title": entry.get("title", ""), "members": entry.get("members", []),
                       "raw_urls": [], "skip": "", "unavailable": unavailable, "oa_links": []}
                if masked:
                    row.update(key="pdf-record:" + _record_digest(entry), key_encoding="sha256",
                               title="[source unavailable]", aliases=[])
            else:
                row = _retry_projection(row, entry, previous.get("pdf_reference_version") == 1)
                if row["skip"]:
                    row.update(skip="", raw_urls=[], unavailable=unavailable)
            parents = list(row.get("parent_records", []))
            parents.append({"number": index, "reference": "pdf-record:" + _record_digest(entry)})
            selection[_record_digest(row)] = dict(row, parent_records=parents)
        diagnostics = []
        original = _original_selection(outdir, previous, diagnostics)
        limit = original["limit"] if original["limit"] is not None else previous["limit"]
        if len(selection) > limit:
            raise ValueError("PDF retry selection exceeds its archived limit")
        return _run(outdir, selection, previous["members"], limit=limit,
                    timeout=previous["timeout"], max_bytes=previous["max_bytes"], who=who, reason=reason,
                    allow_local_network=previous.get("allow_local_network", False), retry_of=run_id,
                    original_selection=original, diagnostics=diagnostics)


def status_lines(outdir):
    lines = []
    for folder in sorted(_path(outdir, "pdfs/downloads").glob("pdf-*")):
        try:
            folder = _folder(outdir, folder.name)
            if not _path(outdir, f"pdfs/downloads/{folder.name}/state.json").exists():
                lines.append(f"PDF download {folder.name}: no checkpoint was published")
                continue
            state = _read_state(outdir, folder)
        except (ValueError, OSError) as error:
            lines.append(f"PDF download {folder.name}: damaged manifest ({error})")
            continue
        counts = state["summary"]
        lines.append(f"PDF download {state['id']}: {state['status']}; {counts['downloaded']} downloaded, "
                     f"{counts['cached']} cached, {counts['failed']} failed, "
                     f"{counts['pending'] + counts['prepared']} unfinished")
        if "original_selection" in counts:
            pending = counts.get("pending_parent_records", "unknown")
            original = counts["original_selection"]
            lines.append(f"  Originally selected: {original['selected']}. Retry: {pending} pending parent records, "
                         f"{counts['retry_targets']} distinct retry targets.")
    return lines
