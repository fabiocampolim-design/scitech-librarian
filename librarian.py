#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
librarian.py -- automated multi-database literature scan.

    python librarian.py --backends openalex      # all blocks in one database
    python librarian.py --backends arxiv --counts-only # hit counts, no record fetch
    python librarian.py --backends arxiv --blocks A CD
    python librarian.py --backends openalex arxiv inspire
    python librarian.py --list                   # show blocks and configured backends

WINDOWS NOTE: cmd.exe does NOT treat '#' as a comment. Do not paste a trailing
'# explanation' after a command -- argparse will reject it. Either drop the
comment or use PowerShell.

Each automated search saves its evidence under lit/runs/<run-id>/. After each
provider page, the run checkpoints its response, records and reported count. Completed
archives include the queries, counts and run log. Retrieved records have
their own files. Use --publish-history RUN_DIR to replay the saved counts.

Use --list to see configured backends and --selftest to check live access.
Credentials come from the environment or the project's optional .env file.
See .env.example for variable names. Searches use documented APIs.
"""

from __future__ import annotations

import argparse
import base64
import copy
import csv
import errno
import hashlib
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

VERSION = "3.7.1"


def _report_lang(value: str) -> str:
    """argparse type for --report-lang: validated before any backend call,
    aliases accepted (pt, PT-br, fr_FR ...). Nothing in this script is ever
    translated; i18n is imported here only, on use."""
    try:
        import i18n
    except ImportError as e:             # librarian.py copied without i18n.py
        raise argparse.ArgumentTypeError(f"i18n.py is needed next to librarian.py ({e})")
    try:
        return i18n.normalize(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    # Trust this installation's companions, including under Python's safe-path/isolated mode.
    sys.path.insert(0, str(HERE))
# A tools/ drop-in keeps its configuration at the enclosing project root.
ROOT = HERE.parent if HERE.name == "tools" else HERE


def default_outdir() -> Path:
    cwd = Path.cwd()
    if HERE.name == "tools" and (cwd == ROOT or ROOT in cwd.parents):
        return ROOT / "lit"
    return cwd / "lit"


OUTDIR = default_outdir()


# ---------------------------------------------------------------------------
# environment / .env loading
# ---------------------------------------------------------------------------

def load_env(path: Path = None) -> None:
    """Fill in from `.env` what the environment does not already define.

    setdefault, never overwrite: a key exported in the shell, injected by a
    launcher or supplied as a CI secret takes precedence over the file, and
    the file is entirely optional."""
    path = Path(path) if path else ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        # KEY="value" / KEY='value' as every dotenv dialect allows: the quotes
        # are not part of the value (a quoted key reached the API with its
        # quotes and failed auth with no hint, 3.5.0). An unbalanced quote is
        # kept as typed.
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        os.environ.setdefault(k.strip(), v)


load_env()
CONTACT = os.environ.get("CONTACT_EMAIL", "").strip()
NO_CONTACT_MSG = ("UNPAYWALL_EMAIL (or fallback CONTACT_EMAIL) not set in the environment or .env -- Unpaywall answers "
                  "only callers who identify themselves, so the open-access pass cannot run")

try:
    import provider_contacts as _contacts
except ImportError:
    _contacts = None  # librarian.py remains usable as a lone script.


def contact_for(provider):
    if _contacts is not None:
        return _contacts.contact_for(provider, CONTACT)
    variable = "UNPAYWALL_EMAIL" if provider == "unpaywall" else re.sub(r"\W", "_", provider.upper()) + "_CONTACT_EMAIL"
    return os.environ.get(variable, CONTACT).strip()


def _contact_provider(url):
    if _contacts is not None:
        return _contacts.provider_for_url(url)
    host = urllib.parse.urlsplit(url).hostname
    special = {"api.unpaywall.org": "unpaywall", "export.arxiv.org": "arxiv", "arxiv.org": "arxiv"}
    return special.get(host) or next((name for name, entry in DEFAULT_BACKENDS.items()
                                      if urllib.parse.urlsplit(entry.get("request", {}).get("url", "")).hostname == host), None)


# ---------------------------------------------------------------------------
# Query blocks, defined STRUCTURALLY.
# ---------------------------------------------------------------------------
# `groups` is a conjunction of disjunctions: [[a, b], [c]] means (a OR b) AND c.
# Each backend's native syntax is generated from this, so the queries stay in
# sync across nine databases instead of being maintained nine times.
#
# Where proximity operators matter (WoS NEAR/n, Scopus W/n) the hand-written
# proximity strings you keep by hand for the WoS/Scopus UI stay authoritative; the
# generated forms below drop proximity, which is why counts are NOT comparable
# across backends. Use these for discovery; quote WoS/Scopus in the paper.

def load_blocks(path: str | Path | None = None) -> dict[str, dict]:
    """Load the query definitions from JSON.

    Search order: --queries argument, ./queries.json, ./queries.example.json.

    Each block is:
      "NAME": {
        "title":  short description,
        "note":   why you are running it / what a good result looks like,
        "groups": [[synonym, synonym], [synonym]],   # AND of ORs
        "arxiv_groups": [0, 2]      # OPTIONAL: which groups to send to arXiv,
                                    # which chokes on deeply nested booleans
      }

    "groups" is a conjunction of disjunctions: [[a,b],[c]] means (a OR b) AND c.
    Every backend's native syntax is generated from this one definition, so you
    write a query once instead of once per database.
    """
    global QUERY_FILE
    roots = list(dict.fromkeys((Path.cwd(), HERE, ROOT)))
    cands = ([Path(path)] if path else
             [root / "queries.json" for root in roots] +
             [root / "queries.example.json" for root in roots])
    for p in cands:
        if p and p.exists():
            QUERY_FILE = str(p)          # provenance: the file READ, not the one assumed
            blocks = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(blocks, dict) or not blocks:
                raise ValueError(f"{p}: expected an object of named query blocks")
            for name, b in blocks.items():
                groups = b.get("groups") if isinstance(b, dict) else None
                if not isinstance(groups, list) or not groups or any(
                        not isinstance(group, list) or not group or
                        any(not isinstance(term, str) or not term.strip() for term in group)
                        for group in groups):
                    raise ValueError(f"{p}: block {name!r} needs 'groups' as nonempty lists of terms")
                if "arxiv_groups" in b:
                    indices = b["arxiv_groups"]
                    if not isinstance(indices, list) or not indices or any(
                            type(i) is not int or not 0 <= i < len(groups) for i in indices):
                        raise ValueError(f"{p}: block {name!r} has invalid arxiv_groups indices")
                b.setdefault("title", name)
                b.setdefault("note", "")
            return blocks
    raise SystemExit(
        "No query file found. Copy queries.example.json to queries.json and edit it.")


BLOCKS: dict[str, dict] = {}     # populated in main() from the JSON file
# The query file load_blocks actually read. meta.json and --list used to name
# "queries.json" whatever had been read, so a fresh clone -- which falls back
# to queries.example.json -- archived a provenance record pointing at a file
# that does not exist (3.6.0).
QUERY_FILE: str = ""


def query_file_label() -> str:
    """QUERY_FILE relative to the project root when it lives there, so the
    report shows `queries.example.json` and not a machine-specific path."""
    if not QUERY_FILE:
        return "queries.json"
    p = Path(QUERY_FILE)
    try:
        return str(p.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(p)


# ---------------------------------------------------------------------------
# Query generation, driven by each backend's `syntax` config
# ---------------------------------------------------------------------------
# A syntax spec is a small dict:
#   term:       "auto" (quote unless bare alphanumeric) | "always" (always
#               quote) | a template containing {t} (e.g. 'all:"{t}"')
#   term_join:  string between synonyms inside a group  (default " OR ")
#   group:      template wrapping one group              (default "({g})")
#   group_join: string between groups                    (default " AND ")
#   outer:      template wrapping the whole query        (default "{q}")
#   mode:       "boolean" (default) | "first_terms" (keep only the first
#               synonym of each group -- for engines with no boolean support)
#   group_limit: send at most N groups. WHICH groups can be stated per block
#               via `arxiv_groups` (kept under that name for compatibility);
#               default: the first N. arXiv needs this -- its search backend
#               degrades badly on deeply nested booleans (the 2026-08-14 hang),
#               and an automatic "most selective" heuristic picks wrong.

def _q(term: str) -> str:
    """Quote anything that is not a bare alphanumeric word. Periods matter:
    unquoted `k.p` is parsed as a field/operator by some engines."""
    return term if term.isalnum() and term.casefold() not in {"and", "or", "not", "near", "same"} else f'"{term}"'


def build_query(groups, syntax: dict, blk: dict | None = None) -> str:
    limit = syntax.get("group_limit")
    if limit:
        idx = (blk or {}).get("arxiv_groups")
        groups = [groups[i] for i in idx] if idx else groups[:limit]
    if syntax.get("mode") == "first_terms":
        return syntax.get("group_join", " ").join(grp[0] for grp in groups)
    for group in groups:
        for value in group:
            if '"' in value:
                raise ValueError(f"embedded quotation mark in literal term {value!r}")
            if syntax.get("search_filter") and re.search(r",\s*[\w.\-]+:", value):
                raise ValueError(f"filter separator in literal term {value!r}")
    term = syntax.get("term", "auto")
    if term == "auto":
        fmt = _q
    elif term == "always":
        fmt = lambda t: f'"{t}"'          # noqa: E731
    else:
        fmt = lambda t: term.format(t=t)  # noqa: E731
    parts = [syntax.get("group", "({g})").format(
                 g=syntax.get("term_join", " OR ").join(fmt(t) for t in grp))
             for grp in groups]
    return syntax.get("outer", "{q}").format(q=syntax.get("group_join", " AND ").join(parts))


def _syntax(backend: str) -> dict:
    _ensure_backends()
    return _entry_syntax(BACKENDS_CFG[backend])


# Named wrappers, kept because wos_manual.py and the tests import them.
def q_openalex(g, blk=None): return build_query(g, _syntax("openalex"), blk)
def q_arxiv(g, blk=None):    return build_query(g, _syntax("arxiv"), blk)
def q_inspire(g, blk=None):  return build_query(g, _syntax("inspire"), blk)
def q_s2(g, blk=None):       return build_query(g, _syntax("semanticscholar"), blk)
def q_ads(g, blk=None):      return build_query(g, _syntax("ads"), blk)
def q_crossref(g, blk=None): return build_query(g, _syntax("crossref"), blk)
def q_scopus(g, blk=None):   return build_query(g, _syntax("scopus"), blk)


def q_wos(g, blk=None):
    """Single field tag wrapping a nested boolean:  TS=((a OR b) AND (c OR d)).

    Preferred over the repeated-tag form TS=(...) AND TS=(...): although the
    repeated form is documented, it is fragile in the query-builder UI and
    complex multi-tag queries on All Fields can error or time out. One tag,
    nested parentheses, is unambiguous.
    """
    return build_query(g, _syntax("wos"), blk)


def q_wos_bare(g, blk=None):
    """Boolean with NO field tag. This is what you paste when the WoS UI already
    has a field chosen from a dropdown ("Topic", "All Fields"). Including a tag
    there is what produced 'Search Error: Invalid query'."""
    s = dict(_syntax("wos"))
    s.pop("outer", None)
    return build_query(g, s, blk)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

TIMEOUT = 45          # per-request socket timeout, seconds (overridable via --timeout)


class BackendError(RuntimeError):
    """A backend call that failed, carrying WHY so the run can diagnose itself.

    `kind` is one of auth, rate, query, server, network, config, other. The
    distinction is the whole point: "you are off the VPN", "you are asking too
    fast", "this engine rejected the query string" and "the database is down"
    need four different actions from the user, and a bare traceback line in
    the counts table (`ERR`) told them apart from nothing (3.6.0)."""

    def __init__(self, message: str, kind: str = "other", code: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.code = code


class OpenAlexBudgetError(BackendError):
    """OpenAlex reported exhaustion of its daily request budget."""


# HTTP status -> failure kind. 400/422 mean the engine parsed the query and
# refused it; 404 on a search endpoint means the endpoint moved, not that the
# query found nothing.
_HTTP_KIND = {400: "query", 401: "auth", 403: "auth", 422: "query", 429: "rate",
              500: "server", 502: "server", 503: "server", 504: "server"}


def _http_kind(code: int) -> str:
    return _HTTP_KIND.get(code, "server" if code >= 500 else "other")


_RETRYABLE_HTTP = {429, 500, 502, 503, 504}
_MAX_RETRY_WAIT = 60.0
_S2_REQUEST_INTERVAL = 1.1  # Stay below the key's cumulative one-request/second ceiling.


def _retry_after(headers) -> float:
    """A server's minimum wait, in seconds; malformed values supply no delay."""
    value = next((v for k, v in (headers or {}).items() if k.casefold() == "retry-after"), "")
    try:
        delay = float(value)
    except (TypeError, ValueError, OverflowError):
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            delay = date.timestamp() - time.time()
        except (TypeError, ValueError, OverflowError, AttributeError):
            return 0.0
    return max(0.0, delay) if math.isfinite(delay) else 0.0


def _retry_delay(attempt: int, *, network=False) -> float:
    return min(_MAX_RETRY_WAIT, (2.0 if network else 5.0) * 2 ** min(attempt, 6))


def _shared_monotonic() -> float:
    # In Python 3.9 on macOS, time.monotonic() has a process-local origin.
    # Explicit CLOCK_MONOTONIC keeps the origin shared across Python versions.
    if hasattr(time, "clock_gettime") and hasattr(time, "CLOCK_MONOTONIC"):
        return time.clock_gettime(time.CLOCK_MONOTONIC)
    if sys.platform == "darwin" and sys.version_info < (3, 10):
        raise BackendError("A shared monotonic clock is required for Semantic Scholar pacing", kind="config")
    return time.monotonic()


def _write_request_clock(path: Path, delay: float, *, pending=False) -> None:
    now = _shared_monotonic()
    state = {"version": 2, "pending": pending, "last_monotonic": now, "next_monotonic": now + delay,
             "next_wall": time.time() + delay}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".request-", delete=False) as handle:
            temporary = Path(handle.name)
            os.chmod(temporary, 0o600)
            json.dump(state, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


@contextmanager
def _request_slot(provider):
    """One local-user S2 queue across endpoints, threads, processes and installs."""
    slot = {"delay": _S2_REQUEST_INTERVAL}
    if provider != "semanticscholar":
        yield slot
        return
    try:
        base = os.environ.get("XDG_CACHE_HOME") or os.environ.get("LOCALAPPDATA")
        if base and not Path(base).is_absolute():
            raise ValueError("the cache directory must be absolute to share the request queue")
        folder = (Path(base) if base else Path.home() / ".cache") / "scitech-librarian" / "http"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(folder, 0o700)
        path = folder / "semanticscholar.json"
        descriptor = os.open(folder / "semanticscholar.lock", os.O_RDWR | os.O_CREAT, 0o600)
        handle = os.fdopen(descriptor, "r+b")
    except (OSError, ValueError) as error:
        raise BackendError(f"Semantic Scholar pacing state unavailable: {error}", kind="config") from None
    with handle:
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(handle.fileno()).st_size == 0:
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as error:
                        if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                            raise
                        time.sleep(0.1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            if path.exists():
                state = json.loads(path.read_text(encoding="utf-8"))
                fields = ("last_monotonic", "next_monotonic", "next_wall")
                if (not isinstance(state, dict) or state.get("version") != 2
                        or type(state.get("pending")) is not bool
                        or any(type(state.get(k)) not in (int, float) or not math.isfinite(state[k])
                               for k in fields)
                        or state["next_monotonic"] < state["last_monotonic"]):
                    raise ValueError("invalid Semantic Scholar timing state")
                if state["pending"]:
                    raise BackendError("An earlier Semantic Scholar request did not finalize. "
                                       "Stop other workers and review its outcome and provider cooldown "
                                       f"before resetting {path}", kind="config")
                now = _shared_monotonic()
                # Monotonic clocks are shared across local processes. After a
                # reboot resets that clock, retain any wall-clock cooldown.
                remaining = (state["next_monotonic"] - now if now >= state["last_monotonic"]
                             else state["next_wall"] - time.time())
                # Older completed state may have reserved only one second.
                remaining += max(0.0, _S2_REQUEST_INTERVAL
                                 - (state["next_monotonic"] - state["last_monotonic"]))
                if remaining > _MAX_RETRY_WAIT:
                    raise BackendError(f"Semantic Scholar cooldown: retry after {math.ceil(remaining)} seconds",
                                       kind="rate", code=429)
                if remaining > 0:
                    time.sleep(remaining)
            # A reservation must be writable before issuing any HTTP request.
            _write_request_clock(path, _S2_REQUEST_INTERVAL, pending=True)
        except (OSError, ValueError) as error:
            raise BackendError(f"Semantic Scholar pacing state unavailable: {error}", kind="config") from None
        try:
            yield slot
        finally:
            try:
                # Keep the lock through the operation: queued requests cannot
                # bunch together after a delayed worker or a slow response.
                _write_request_clock(path, max(_S2_REQUEST_INTERVAL, slot["delay"]))
            except OSError as error:
                raise BackendError(f"Semantic Scholar pacing state unavailable: {error}", kind="config") from None


def _api_origin(url):
    """The scheme, host and effective port used by the HTTP client."""
    try:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or any(ord(c) <= 32 or ord(c) == 127 for c in url)
                or not re.fullmatch(r"(?:[a-zA-Z0-9._-]+|\[[a-fA-F0-9:._]+\])(?::[0-9]+)?", parts.netloc)
                or parts.port == 0):
            raise ValueError
        return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
    except (TypeError, ValueError):
        raise BackendError("API transport requires an HTTP(S) URL with an unambiguous host and port", kind="config") from None


def _credential_grant(value):
    name, separator, url = value.partition("=")
    try:
        origin = _api_origin(url)
        parts = urllib.parse.urlsplit(url)
        if (not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
                or parts.path not in ("", "/") or "?" in url or "#" in url):
            raise ValueError
        return name, origin
    except (ValueError, BackendError):
        raise argparse.ArgumentTypeError("expected ENV=ORIGIN with an exact HTTP(S) origin") from None


class _ProviderRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        if "semanticscholar" in (_contact_provider(request.full_url), _contact_provider(newurl)):
            # Automatic redirect requests happen inside urllib and would skip
            # admission. Keep the failure visible; use the intended API URL explicitly.
            fp.close()
            raise BackendError("API redirect involving Semantic Scholar was not followed; "
                               "configure the documented endpoint explicitly", kind="query", code=code)
        try:
            origin = _api_origin(newurl)
            scope = getattr(request, "credential_origin", None)
            if scope is not None and origin != scope:
                raise BackendError("Cross-origin redirect for a credentialed API request refused", kind="auth", code=code)
            contacts = getattr(request, "disclosed_contacts", ())
            if contacts and origin != _api_origin(request.full_url):
                target = urllib.parse.urlsplit(newurl)
                parts = [urllib.parse.unquote(p) for p in target.path.split("/")]
                parts.extend(item for pair in urllib.parse.parse_qsl(target.query, keep_blank_values=True) for item in pair)
                if any(v == part or ("@" in v and v in part) for v in contacts for part in parts):
                    raise BackendError("Cross-origin API redirect repeats the source contact", kind="query", code=code)
        except BackendError:
            fp.close()
            raise
        redirected = super().redirect_request(request, fp, code, message, headers, newurl)
        if redirected is not None:
            redirected.credential_origin = scope
            redirected.disclosed_contacts = contacts
        return redirected


def _open_http(request, *, timeout):
    return urllib.request.build_opener(_ProviderRedirectHandler()).open(request, timeout=timeout)


def _get(url: str, headers: dict | None = None, tries: int = 3,
         timeout: float | None = None) -> bytes:
    origin = _api_origin(url)
    scope = getattr(headers, "credential_origin", None)
    if scope is not None and origin != scope:
        raise BackendError("Credentialed API request is outside its granted origin", kind="auth")
    provider = _contact_provider(url)
    contact = contact_for(provider) if provider else ""
    agent = f"scitech-librarian/{VERSION}" + (f" (mailto:{contact})" if contact else "")
    hdr = {"User-Agent": agent, **(headers or {})}
    credentials = [v.removeprefix("Bearer ") for k, v in hdr.items()
                   if re.search("authorization|token|key", k, re.I) and v]
    contacts = set()
    for name, value in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query):
        kind = _private_param_kind(name)
        if kind == "credential":
            credentials.append(value)
        elif kind == "contact":
            contacts.add(value)
    if scope is None and credentials:
        scope = origin
    if scope is not None and any(key.casefold() in ("host", "proxy-authorization") for key in hdr):
        raise BackendError("Credentialed API requests must leave Host and proxy authentication to the HTTP client",
                           kind="config")
    if contact and contact in hdr.get("User-Agent", ""):
        contacts.add(contact)
    secrets = [*credentials, *contacts, *getattr(headers, "credential_values", ())]
    secrets.extend(v for v in (CONTACT, contact) if v)
    tmo = timeout or TIMEOUT
    last, last_kind, last_code = None, "network", None
    for attempt in range(tries):
        if attempt:
            print(f" retry {attempt+1}/{tries}...", end="", flush=True)
        try:
            request = urllib.request.Request(url)
            request.credential_origin = scope
            request.disclosed_contacts = contacts
            for key, value in hdr.items():
                if (key.casefold() in ("accept", "accept-language", "accept-encoding", "content-type")
                        and key.casefold() not in getattr(headers, "bound_headers", ())):
                    request.add_header(key, value)
                else:
                    # Provider identity and credentials apply to this endpoint,
                    # not a different host selected by an HTTP redirect.
                    request.add_unredirected_header(key, value)
            with _request_slot(provider) as slot:
                try:
                    with _open_http(request, timeout=tmo) as r:
                        return r.read()
                except urllib.error.HTTPError as error:
                    if error.code in _RETRYABLE_HTTP:
                        slot["delay"] = max(_retry_delay(attempt), _retry_after(error.headers))
                    try:
                        body = _redact(error.read().decode("utf-8", "replace"), secrets)[:400]
                    finally:
                        error.close()
                    raise
                except BackendError:
                    raise
                except Exception:
                    slot["delay"] = _retry_delay(attempt, network=True)
                    raise
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {body}"
            last_kind, last_code = _http_kind(e.code), e.code
            if e.code in (401, 403):
                raise BackendError(
                    f"{last}\n      -> Check the API key, provider entitlement and any institutional network requirements.",
                    kind="auth", code=e.code) from None
            if provider == "openalex" and e.code == 429 and "budget" in body.lower():
                raise OpenAlexBudgetError(
                    f"{last}\n      -> OpenAlex daily free budget exhausted (resets at midnight UTC). "
                    f"Set OPENALEX_API_KEY in the environment or .env (free key, prepaid "
                    f"credits raise the "
                    f"budget: https://openalex.org/pricing) or rerun tomorrow.",
                    kind="rate", code=e.code) from None
            if e.code not in _RETRYABLE_HTTP:
                raise BackendError(last, kind=last_kind, code=e.code) from None
            delay = max(_retry_delay(attempt), _retry_after(e.headers))
            if delay > _MAX_RETRY_WAIT:
                raise BackendError(f"{last}\n      -> Retry deferred for {math.ceil(delay)} seconds (Retry-After).",
                                   kind=last_kind, code=e.code) from None
        except BackendError:
            raise
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {_redact(str(e), secrets)}"
            last_kind, last_code = "network", None
            delay = max(3 if url.startswith("https://export.arxiv.org/") else 0,
                        _retry_delay(attempt, network=True))
        if attempt + 1 < tries:
            time.sleep(delay)
    raise BackendError(f"failed after {tries} tries: {last}", kind=last_kind, code=last_code)


def _json(url: str, headers: dict | None = None) -> dict:
    response = _get(url, headers)
    try:
        return json.loads(response.decode("utf-8", "replace"))
    except ValueError as exc:
        raise _malformed_response("JSON", response, exc) from exc


def _malformed_response(kind, body, exc):
    error = BackendError(f"Malformed {kind} response: {exc}", kind="response")
    error.response_format = kind
    error.response_body = body
    return error


# Repositories that OpenAlex indexes without editorial curation. On the
# 2026-08-15 run these were 15.3% of OpenAlex records (223/1455) and 0% of ADS,
# Scopus, Semantic Scholar and INSPIRE -- and they were the entire difference
# between OpenAlex's 16 hits and Scopus's 3 on the decisive CD cross-query.
# Word-anchored: an unanchored `ssrn` would also match inside a longer name.
JUNK_VENUE = re.compile(r"\b(zenodo|figshare|ssrn|preprints\.org|researchgate)\b", re.I)
# Case matters for exactly one venue. OpenAlex carries BOTH a repository
# "Open MIND" and the MIT Press peer-reviewed journal "Open Mind"
# (ISSN 2470-2986); the old case-insensitive `open mind` removed the journal
# before screening, silently, in any cognitive-science search (3.6.0).
JUNK_VENUE_CASED = re.compile(r"\bOpen MIND\b")


def is_junk(rec: dict) -> bool:
    j = rec.get("journal") or ""
    return bool(JUNK_VENUE.search(j) or JUNK_VENUE_CASED.search(j))


def _provider_citations(row):
    """Keep a provider's negative observation alongside an unknown usable count."""
    value = row.get("cited_by")
    if value is None or (type(value) is int and value >= 0):
        return row
    if value == "":
        return dict(row, cited_by=None)
    count = int(value)
    if count < 0 or (isinstance(value, float) and value < 0):
        return dict(row, cited_by=None, reported_cited_by=value)
    return dict(row, cited_by=count)


_MONTHS = "January February March April May June July August September October November December".split()
_MONTH_NAMES = {label.casefold(): i for i, name in enumerate(_MONTHS, 1) for label in (name, name[:3])}


def _publication_year(value):
    if value is None or value == "":
        return ""
    value = str(value).strip()
    # RIS permits missing month/day components in YYYY/MM/DD/ form.
    if re.fullmatch(r"[0-9]{4}(?:/[0-9]{1,2}){0,2}/{1,3}", value) and value.count("/") <= 3:
        value = value.rstrip("/")
    if re.fullmatch(r"[0-9]{4}", value):
        return value if int(value) else ""
    first = re.fullmatch(r"([0-9]{4})([-/])([0-9]{1,2})(?:\2([0-9]{1,2}))?", value)
    last = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})", value)
    month_name = re.fullmatch(r"([A-Za-z]+)\.?\s+([0-9]{4})", value)
    if first:
        year, month, day = first[1], int(first[3]), int(first[4] or 1)
    elif last:
        year, month, day = last[3], int(last[1]), int(last[2])
        if month > 12:
            month, day = day, month
    elif month_name and month_name[1].casefold() in _MONTH_NAMES:
        year, month, day = month_name[2], _MONTH_NAMES[month_name[1].casefold()], 1
    else:
        return ""
    try:
        date(int(year), month, day)
    except ValueError:
        return ""
    return year


def _issn_values(value):
    """Ordered source labels from one field; never infer identifiers from surrounding text."""
    items = value if isinstance(value, (tuple, list)) else [value]
    labels = []
    for item in items:
        if item is None:
            continue
        if not isinstance(item, str):
            raise ValueError("expected ISSNs as text")
        labels.extend(label.strip() for label in re.split(r"[,;]", item) if label.strip())
    return list(dict.fromkeys(labels))


def _issn_problem(label):
    """Diagnose a supplied label without removing it from the record."""
    if not re.fullmatch(r"[0-9]{4}-?[0-9]{3}[0-9Xx]", label):
        return "unexpected ISSN format"
    compact = label.upper().replace("-", "")
    digits = [10 if digit == "X" else int(digit) for digit in compact]
    if sum(digit * weight for digit, weight in zip(digits, range(8, 0, -1))) % 11:
        return "ISSN check digit mismatch"
    return ""


def _issn_fields(value, additional=None):
    labels = list(dict.fromkeys(_issn_values(value) + _issn_values(additional)))
    fields = {"issn": labels[0] if labels else ""}
    if len(labels) > 1:
        fields["issns"] = labels
    return fields


def _byline(value):
    return [part.strip() for part in re.split(";" if ";" in value else r"\band\b", value) if part.strip()]


def _rec(title, year, doi, journal, authors, url, abstract="", cited=None, issn="") -> dict:
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (doi or "").strip(), flags=re.I)
    row = {"title": (title or "").strip(), "year": str(year or ""), "doi": doi,
           "journal": (journal or "").strip(), "authors": [a for a in (authors or []) if a],
           "url": url or "", "abstract": (abstract or "").strip(), "cited_by": cited,
           **_issn_fields(issn)}
    return _provider_citations(row)


BIBLIOGRAPHY_TEXT_FIELDS = ("publication_type", "container_title", "volume", "issue", "pages", "publisher",
               "isbn", "institution", "genre", "number", "publication_type_raw", "year_raw")
BIBLIOGRAPHY_NAME_FIELDS = ("author_names", "editor_names")
BIBLIOGRAPHY_FIELDS = (*BIBLIOGRAPHY_TEXT_FIELDS, "editors", "issns", "invalid_ris_dates", *BIBLIOGRAPHY_NAME_FIELDS)
_CSL_NAME_TEXT_FIELDS = ("literal", "family", "given", "non-dropping-particle", "dropping-particle", "suffix")
_CSL_NAME_BOOL_FIELDS = ("comma-suffix", "static-ordering", "parse-names")
_BIBLIOGRAPHY_DISPLAY_TYPES = {"Article": "article-journal", "Review": "article-journal",
                               "Conference Paper": "paper-conference"}
_BIBLIOGRAPHY_ALIASES = {"journal-article": "article-journal", "journal article": "article-journal",
            "book-chapter": "chapter", "book-section": "chapter", "incollection": "chapter",
            "inbook": "chapter", "proceedings-article": "paper-conference",
            "conference-paper": "paper-conference", "inproceedings": "paper-conference",
            "edited-book": "book", "monograph": "book", "dissertation": "thesis",
            "technical-report": "report"}
_BIBLIOGRAPHY_BIB_TYPES = {"article-journal": "article", "article": "misc", "book": "book",
             "chapter": "incollection", "paper-conference": "inproceedings", "proceedings": "proceedings",
             "report": "techreport", "thesis": "misc", "document": "misc"}
_BIBLIOGRAPHY_CSL_TYPES = {"article-journal": "article-journal", "article": "article", "book": "book",
             "chapter": "chapter", "paper-conference": "paper-conference", "proceedings": "book",
             "report": "report", "thesis": "thesis", "document": "document"}
_BIBLIOGRAPHY_RIS_TYPES = {"article-journal": "JOUR", "article": "GEN", "book": "BOOK", "chapter": "CHAP",
             "paper-conference": "CPAPER", "proceedings": "CONF", "report": "RPRT", "thesis": "THES",
             "document": "GEN"}


def _bibliography_metadata(record, *, legacy=False):
    """Return supplied fields only; an absent field never acquires a default."""
    result = {}
    for field in BIBLIOGRAPHY_TEXT_FIELDS:
        if legacy and field in ("publication_type_raw", "year_raw"):
            continue
        value = record.get(field)
        if value is None:
            continue
        if type(value) is int and field in ("volume", "issue", "pages", "number"):
            value = str(value)
        if not isinstance(value, str):
            raise ValueError(f"expected {field} as text")
        if value.strip():
            result[field] = value.strip()
    if "publication_type" in result:
        value = result["publication_type"]
        # The canonical CSL "article" can denote a preprint. Preserve its meaning
        # alongside the distinct provider display labels.
        canonical = _BIBLIOGRAPHY_ALIASES.get(value.casefold(), value)
        result["publication_type"] = canonical if legacy else _BIBLIOGRAPHY_DISPLAY_TYPES.get(value, canonical)
        if not legacy and value != result["publication_type"]:
            result.setdefault("publication_type_raw", value)
    if not legacy and "invalid_ris_dates" in record:
        _validate_ris_dates(record["invalid_ris_dates"])
        if record["invalid_ris_dates"]:
            result["invalid_ris_dates"] = record["invalid_ris_dates"]
    editors = record.get("editors")
    if editors is not None:
        if isinstance(editors, str):
            editors = re.split(r";|\band\b", editors) if legacy else _byline(editors)
        if not isinstance(editors, (list, tuple)) or any(not isinstance(name, str) for name in editors):
            raise ValueError("expected editor names as text")
        names = [name.strip() for name in editors if name.strip()]
        if names:
            result["editors"] = names
    for field in BIBLIOGRAPHY_NAME_FIELDS:
        if field in record:
            _validate_name_details(record[field])
            if record[field]:
                result[field] = record[field]
    for field in ("bibliography_conflicts", "bibliography_evidence"):
        if field in record:
            _validate_bibliography_conflicts(record[field])
            result[field] = record[field]
    return result


def _validate_ris_dates(items):
    if not isinstance(items, list) or any(
            not isinstance(item, dict) or set(item) != {"tag", "value"}
            or item["tag"] not in ("PY", "Y1", "DA")
            or not isinstance(item["value"], str) or not item["value"].strip() for item in items):
        raise ValueError("invalid RIS date evidence")


def _validate_bibliography_conflicts(conflicts):
    if not isinstance(conflicts, dict):
        raise ValueError("invalid bibliography_conflicts")
    for field, observations in conflicts.items():
        if field not in BIBLIOGRAPHY_FIELDS or not isinstance(observations, list):
            raise ValueError("invalid bibliography_conflicts")
        for observation in observations:
            if not isinstance(observation, dict) or not isinstance(observation.get("source"), str):
                raise ValueError("invalid bibliography_conflicts observation")
            value = observation.get("value")
            if field in ("editors", "issns"):
                valid = isinstance(value, list) and all(isinstance(name, str) for name in value)
            elif field == "invalid_ris_dates":
                _validate_ris_dates(value)
                valid = True
            elif field in BIBLIOGRAPHY_NAME_FIELDS:
                _validate_name_details(value)
                valid = True
            else:
                valid = isinstance(value, str)
            if not valid:
                raise ValueError("invalid bibliography_conflicts value")


def _validate_name_details(details):
    if not isinstance(details, list):
        raise ValueError("expected structured names as an array")
    for person in details:
        if (not isinstance(person, dict) or not isinstance(person.get("display"), str)
                or not person["display"].strip()
                or not any(person.get(field) for field in ("literal", "family", "given"))
                or any(field not in (*_CSL_NAME_TEXT_FIELDS, *_CSL_NAME_BOOL_FIELDS, "display") for field in person)
                or any(not isinstance(person[field], str) for field in (*_CSL_NAME_TEXT_FIELDS, "display") if field in person)
                or any(type(person[field]) is not bool for field in _CSL_NAME_BOOL_FIELDS if field in person)):
            raise ValueError("invalid structured name")


def _csl_name(person):
    """Render only explicitly supplied name parts, including both particle kinds."""
    family = " ".join(filter(None, (person.get("non-dropping-particle"), person.get("family"))))
    given = " ".join(filter(None, (person.get("given"), person.get("dropping-particle"))))
    return person.get("literal") or ", ".join(filter(None, (family, given, person.get("suffix"))))


def _bibliography_name_metadata(record):
    result = {}
    for field, byline in zip(BIBLIOGRAPHY_NAME_FIELDS, ("authors", "editors")):
        if field in record:
            _validate_name_details(record[field])
            if record[field] and [person["display"] for person in record[field]] == (record.get(byline) or []):
                result[field] = record[field]
    return result


def _crossref_name_details(items):
    result = []
    for person in items or []:
        if not isinstance(person, dict):
            continue
        display = person.get("literal") or person.get("name") or f"{person.get('given') or ''} {person.get('family') or ''}".strip()
        if display:
            if person.get("literal") or person.get("name"):
                details = {"literal": person.get("literal") or person["name"]}
            else:
                details = {field: person[field] for field in (*_CSL_NAME_TEXT_FIELDS, *_CSL_NAME_BOOL_FIELDS) if person.get(field) is not None}
            result.append(dict(details, display=display))
    return result


def _csl_people(names, details=None):
    """Use source name identity when available; retain legacy string handling."""
    if details is not None:
        _validate_name_details(details)
        if [person["display"] for person in details] == list(names):
            return [{field: value for field, value in person.items() if field != "display"} for person in details]
        # Corrected/reordered display names cannot reuse stale structured identity.
        return [{"literal": name.strip()} for name in names if name.strip()]
    result = []
    for name in names:
        name = name.strip()
        family, _, given = name.partition(", ")
        if family and given and name.count(",") == 1:
            result.append({"family": family, "given": given})
        elif name:
            result.append({"literal": name})
    return result


def _require_reference(row):
    """Require at least one bibliographic field supplied by the provider."""
    if not isinstance(row, dict):
        raise ValueError("expected a record object")
    for key in ("title", "year", "doi", "journal", "authors", "url", "abstract", "issn", "issns"):
        value = row.get(key)
        if key == "year" and type(value) is int and value > 0:
            return row
        if key == "doi" and isinstance(value, str):
            value = doi_key(value)
        values = value if isinstance(value, (list, tuple)) else (value,)
        if any(isinstance(v, str) and v.strip() for v in values):
            return row
    raise ValueError("no bibliographic fields")


# ---------------------------------------------------------------------------
# Backends -> (total, [records])
# ---------------------------------------------------------------------------

_ATOM, _OS, _ARX = ("{http://www.w3.org/2005/Atom}",
                    "{http://a9.com/-/spec/opensearch/1.1/}",
                    "{http://arxiv.org/schemas/atom}")


def _reported_total(value):
    """Only a nonnegative integer from the provider establishes a hit count."""
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value)
    return None


class ProviderPage(NamedTuple):
    total: int | None
    rows: list
    response: object
    error: str = ""
    returned: int | None = None  # Response entries before a cap or counts-only mode omits them.
    entry_digest: bytes | None = None  # Ordered source entries, before normalization or a retrieval cap.
    repeat_of: int | None = None
    received: int | None = None  # All source entries, including provider-specific placeholders.
    repeat_token_of: int | None = None

    def failure(self) -> BackendError | None:
        returned = len(self.rows) if self.returned is None else self.returned
        hits = _reported_total(self.total)
        if hits == 0 and returned:
            message = f"Provider reported 0 hits despite returning records on this page (n = {returned})."
            if self.error:
                message += " " + self.error
            return BackendError(message, kind="count_mismatch")
        if self.error or hits is None:
            kind = "repeated_page" if self.repeat_of is not None else "other"
            if self.repeat_token_of is not None and self.repeat_of is None:
                kind = "repeated_token"
            return BackendError(self.error or "Provider response has no valid hit total", kind=kind)
        return None


def _page_digest(entries, *, archived=False):
    payload = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if archived and b"[redacted]" in payload:
        return None
    return hashlib.sha256(payload).digest()


def _atom_entry_text(entries):
    return [ET.tostring(entry, encoding="unicode").rstrip() for entry in entries]


def _paged_backend(pages):
    """Keep the historical (total, records) API and expose pages to archive writers."""
    def fetch(query, want):
        total, records = None, []
        for page in fetch.pages(query, want):
            total = page.total
            records.extend(page.rows)
            error = page.failure()
            if error:
                raise error
        return total, records
    fetch._provider_pages = pages
    fetch.pages = lambda query, want: _search_pages(fetch, query, want)
    return fetch


_arxiv_last_request = None


def _arxiv_record(entry):
    row = _rec((entry.findtext(f"{_ATOM}title") or "").replace("\n", " "),
               (entry.findtext(f"{_ATOM}published") or "")[:4],
               entry.findtext(f"{_ARX}doi"), entry.findtext(f"{_ARX}journal_ref"),
               [a.findtext(f"{_ATOM}name") for a in entry.findall(f"{_ATOM}author")],
               entry.findtext(f"{_ATOM}id"), (entry.findtext(f"{_ATOM}summary") or "").replace("\n", " "))
    _require_reference(row)
    row["journal"] = row["journal"] or "arXiv preprint"
    identifier = re.fullmatch(r"https?://(?:www\.)?arxiv\.org/abs/"
                              r"([0-9]{4}\.[0-9]{4,5}|[a-z.-]+/[0-9]{7})(?:v[1-9][0-9]*)?",
                              row["url"], flags=re.I)
    if identifier:
        row["provider_record_id"] = identifier[1]
    return row


@_paged_backend
def bk_arxiv(q, want):
    global _arxiv_last_request
    start = 0
    while True:
        n = min(100, want - start, 30000 - start) if want else 1
        p = urllib.parse.urlencode({"search_query": q, "start": start, "max_results": n})
        if _arxiv_last_request is not None:
            remaining = 3.0 - (time.monotonic() - _arxiv_last_request)
            if remaining > 0:
                time.sleep(remaining)
        _arxiv_last_request = time.monotonic()
        # HTTPS, not HTTP: the plain-HTTP endpoint redirects and can stall behind
        # a VPN. Short timeout and 2 tries -- arXiv is the one backend that hangs
        # rather than erroring, so we fail it fast instead of waiting it out.
        response = _get(f"https://export.arxiv.org/api/query?{p}", tries=2, timeout=min(TIMEOUT, 25))
        try:
            root = ET.fromstring(response)
        except ET.ParseError as exc:
            raise _malformed_response("XML", response, exc) from exc
        total = _reported_total(root.findtext(f"{_OS}totalResults"))
        entries = root.findall(f"{_ATOM}entry")
        if entries and "/api/errors" in (entries[0].findtext(f"{_ATOM}id") or ""):
            raise BackendError(entries[0].findtext(f"{_ATOM}summary") or "arXiv returned an error", kind="query")
        recs, error = _parse_page(enumerate(entries[:n if want else 0], 1), _arxiv_record)
        digest = _page_digest(_atom_entry_text(entries)) if recs else None
        yield ProviderPage(total, recs, response.decode("utf-8", "replace"), error, len(entries), digest)
        start += len(recs)
        if not recs or total is None or start >= min(want, total):
            return
        if start >= 30000:
            raise BackendError("arXiv search paging reached its 30,000-record limit")


def doi_key(value):
    """Use one cache entry for equivalent DOI strings from different indexes."""
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "",
                  (value or "").strip(), flags=re.I).casefold()


_OA_FIELDS = ("is_oa", "oa_pdf", "oa_url", "oa_version")


def read_oa_cache(path):
    if not path.exists():
        return {}
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict) or any(not isinstance(r, dict)
            or not isinstance(r.get("is_oa"), bool) for r in values.values()):
        raise ValueError(f"{path}: invalid Unpaywall cache")
    return {doi_key(doi): result for doi, result in values.items()}


def unpaywall_cached(dois, cfile: Path, progress=None, sleep: float = 0.1, *, errors=None) -> dict:
    """Cache successful OA lookups. Failed or interrupted DOIs remain retryable."""
    contact = contact_for("unpaywall")
    if not contact:
        raise RuntimeError(NO_CONTACT_MSG)
    errors = {} if errors is None else errors
    cache = read_oa_cache(cfile)
    pending = {}
    requested = dict.fromkeys(doi_key(d) for d in dois if d)
    todo = [d for d in requested if d and d not in cache]

    def checkpoint():
        with _history_lock(cfile):
            latest = read_oa_cache(cfile)
            latest.update(pending)
            atomic_json(cfile, latest)
            cache.update(latest)
        pending.clear()

    try:
        for i, doi in enumerate(todo, 1):
            try:
                pending[doi] = unpaywall(doi)
            except Exception as exc:
                code = getattr(exc, "code", None)
                errors[doi] = {"kind": getattr(exc, "kind", "lookup"), "code": code}
                if code == 404:
                    errors[doi].update(kind="not_found", observed_at=datetime.now(timezone.utc).isoformat())
            if i % 25 == 0:
                checkpoint()
            if progress and (i % 25 == 0 or i == len(todo)):
                progress(i, len(todo))
            time.sleep(sleep)
    except KeyboardInterrupt:
        for doi in todo:
            if doi not in cache and doi not in pending:
                errors.setdefault(doi, {"kind": "interrupted", "code": None})
    if pending or not cfile.exists():
        checkpoint()
    # A legacy cached link can still echo the contact. Scrub the copy used by new records.
    return {doi: _safe_response(row, tuple(v for v in (CONTACT, contact) if v), prose=True) for doi, row in cache.items()}


def unpaywall(doi: str) -> dict:
    """Return a confirmed open/closed answer and the best legal link, if present."""
    if not doi:
        return {}
    contact = contact_for("unpaywall")
    if not contact:
        raise RuntimeError(NO_CONTACT_MSG)
    query = urllib.parse.urlencode({"email": contact})
    d = _json(f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}?{query}")
    if not isinstance(d, dict) or not isinstance(d.get("is_oa"), bool):
        raise BackendError("Unpaywall response lacked a boolean is_oa", kind="response")
    loc = d.get("best_oa_location") or {}
    return _safe_response({"is_oa": d["is_oa"], "oa_pdf": loc.get("url_for_pdf") or "",
                           "oa_url": loc.get("url") or "", "oa_version": loc.get("version") or ""},
                          tuple(v for v in (CONTACT, contact) if v), prose=True)


# ---------------------------------------------------------------------------
# Declarative backends: every JSON-REST database is DATA, not code.
# ---------------------------------------------------------------------------
# See docs/FUTURE_BACKENDS.md for an example. Each backend entry describes:
#   syntax   how to render the structural query in this engine's grammar
#   request  url, param templates ({q} query, {n} page size, {page}/{start}/
#            {cursor} pagination, {contact} CONTACT_EMAIL), paging style
#            offset_base adjusts zero-based offsets for APIs such as IEEE
#   auth     env var + header template; "optional": true = use if present
#   parse    dotted paths for total / items / record fields
# Field path DSL: dots descend, [0] indexes, [] maps over a list, "a|b" tries
# alternatives. A field spec may also be a dict with path plus modifiers:
#   join (list -> string), first4 (year from a date string), limit (list cap),
#   aslist (wrap scalar), int, default, transform (named python transform),
#   template+vars (build a string from other extracted paths; used as a
#   fallback when "path" is also given and yields nothing).
# Engines that need real code (arXiv's XML) declare "driver" instead.
#
# The embedded defaults below ship with the tool; a backends.json next to the
# script (or at the project root) REPLACES entries by name and may add new
# ones or set "disabled": true. --init-backends writes the defaults out to
# backends.json so you can edit them.

DEFAULT_BACKENDS: dict[str, dict] = {
    "openalex": {
        "syntax": {},
        "auth": {"env": "OPENALEX_API_KEY", "param": "api_key", "optional": True,
                 "hint": "free key at https://openalex.org/settings/api for cursor paging past page one"},
        "request": {"url": "https://api.openalex.org/works",
                    "params": {"filter": "title_and_abstract.search:{q}", "per_page": "{n}",
                               "cursor": "{cursor}", "mailto": "{contact}"},
                    "paging": {"style": "cursor", "next": "meta.next_cursor",
                               "start": "*", "size": 100, "sleep": 0.15,
                               "next_page_key": "OPENALEX_API_KEY", "distinct_cursor": True}},
        "parse": {"total": "meta.count", "items": "results",
                  "fields": {"title": "display_name", "year": "publication_year",
                             "doi": "doi",
                             "publication_type": "type", "volume": "biblio.volume", "issue": "biblio.issue",
                             "first_page": "biblio.first_page", "last_page": "biblio.last_page",
                             "container_title": "primary_location.source.display_name",
                             "journal": "primary_location.source.display_name",
                             "issn": "primary_location.source.issn_l", "issns": "primary_location.source.issn",
                             "authors": "authorships[].author.display_name",
                             "url": "id",
                             "abstract": {"path": "abstract_inverted_index",
                                          "transform": "inverted_abstract"},
                             "cited": "cited_by_count"}},
    },
    "arxiv": {
        "driver": "arxiv",
        "syntax": {"term": 'all:"{t}"', "group_limit": 2},
    },
    "inspire": {
        "syntax": {"term": "always", "term_join": " or ", "group_join": " and "},
        "request": {"url": "https://inspirehep.net/api/literature",
                    "params": {"q": "{q}", "size": "{n}", "page": "{page}",
                               "fields": "titles,dois,publication_info,earliest_date,authors"},
                    "paging": {"style": "page", "size": 100, "sleep": 0.4}},
        "parse": {"total": "hits.total", "items": "hits.hits",
                  "fields": {"title": "metadata.titles[0].title",
                             "year": {"path": "metadata.earliest_date", "first4": True},
                             "doi": "metadata.dois[0].value",
                             "journal": {"path": "metadata.publication_info[0].journal_title",
                                         "default": "INSPIRE record"},
                             "authors": "metadata.authors[].full_name",
                             "url": {"path": "links.json",
                                     "template": "https://inspirehep.net/literature/{id}",
                                     "vars": {"id": "id"}}}},
    },
    "semanticscholar": {
        "syntax": {"term": "always", "term_join": " | ", "group_join": " + "},
        "auth": {"env": "S2_API_KEY", "header": "x-api-key", "optional": True},
        "hit_count_kind": "estimate",
        "request": {"url": "https://api.semanticscholar.org/graph/v1/paper/search/bulk",
                    "params": {"query": "{q}",
                               "fields": "title,year,abstract,externalIds,venue,authors,citationCount"},
                    "paging": {"style": "token", "next": "token", "size": 1000, "max_records": 10000000}},
        "parse": {"total": "total", "items": "data",
                  "fields": {"title": "title", "year": "year", "doi": "externalIds.DOI",
                             "journal": "venue", "authors": "authors[].name",
                             "url": {"template": "https://www.semanticscholar.org/paper/{pid}",
                                     "vars": {"pid": "paperId"}},
                             "abstract": "abstract", "cited": "citationCount"}},
    },
    "crossref": {
        # Crossref has no boolean support -- `query.bibliographic` is a
        # relevance search (the self-test probe returned 1.26 MILLION hits),
        # so its counts are meaningless for a novelty check: excluded from the
        # default run, kept for explicit DOI-metadata cross-checks.
        "default_exclude": True,
        "syntax": {"mode": "first_terms", "group_join": " "},
        "request": {"url": "https://api.crossref.org/works",
                    "params": {"query.bibliographic": "{q}", "rows": "{n}",
                               "mailto": "{contact}", "cursor": "{cursor}"},
                    "paging": {"style": "cursor", "start": "*", "next": "message.next-cursor",
                               "size": 100, "count_size": 0}},
        "parse": {"total": "message.total-results", "items": "message.items",
                  "fields": {"title": {"path": "title", "join": " "},
                             "year": "issued.date-parts[0][0]", "doi": "DOI",
                             "journal": {"path": "container-title", "join": " "},
                             "publication_type": "type", "volume": "volume", "issue": "issue", "pages": "page",
                             "publisher": "publisher", "isbn": "ISBN[0]",
                             "container_title": {"path": "container-title", "join": " "},
                             "editors": {"path": "editor[]", "transform": "given_family_literal"},
                             "author_names": {"path": "author[]", "transform": "crossref_name_details"},
                             "editor_names": {"path": "editor[]", "transform": "crossref_name_details"},
                             "issn": "ISSN",
                             "authors": {"path": "author[]", "transform": "given_family"},
                             "url": "URL", "abstract": "abstract",
                             "cited": "is-referenced-by-count"}},
    },
    "core": {
        # 300 M+ open-access outputs harvested from ~10 000 repositories:
        # theses, technical reports, institutional deposits -- the grey
        # literature the journal indexes never see. Boolean is honoured
        # (survey, docs/FUTURE_BACKENDS.md). The key is OPTIONAL: CORE answers
        # anonymous callers but rate-limits them, so a key raises the ceiling
        # rather than unlocking the backend. Repository records routinely have
        # no DOI and an empty `journals` list; the field paths tolerate both.
        "syntax": {},
        "auth": {"env": "CORE_API_KEY", "header": "Authorization",
                 "value": "Bearer {key}", "optional": True,
                 "hint": "free key at https://core.ac.uk/services/api; "
                         "anonymous callers work but are rate-limited"},
        # The canonical trailing slash avoids redirecting endpoint-only headers.
        "request": {"url": "https://api.core.ac.uk/v3/search/works/",
                    "params": {"q": "{q}", "limit": "{n}", "offset": "{start}"},
                    "paging": {"style": "offset", "size": 100, "sleep": 0.3}},
        "parse": {"total": "totalHits", "items": "results",
                  "fields": {"title": "title", "year": "yearPublished",
                             "doi": "doi", "journal": "journals[0].title",
                             "authors": "authors[].name",
                             "url": {"template": "https://core.ac.uk/works/{id}",
                                     "vars": {"id": "id"}},
                             "abstract": "abstract", "cited": "citationCount"}},
    },
    "ads": {
        "syntax": {"term": 'abs:"{t}"'},
        "auth": {"env": "ADS_TOKEN", "header": "Authorization", "value": "Bearer {key}",
                 "hint": "free at https://ui.adsabs.harvard.edu/user/settings/token"},
        "request": {"url": "https://api.adsabs.harvard.edu/v1/search/query",
                    "params": {"q": "{q}", "rows": "{n}", "start": "{start}",
                               "fl": "title,year,doi,bibcode,author,abstract,citation_count,pub,issn"},
                    "paging": {"style": "offset", "size": 200}},
        "parse": {"total": "response.numFound", "items": "response.docs",
                  "fields": {"title": {"path": "title", "join": " "}, "year": "year",
                             "doi": "doi[0]", "authors": "author",
                             "journal": {"path": "pub", "join": " "}, "issn": "issn",
                             "url": {"template": "https://ui.adsabs.harvard.edu/abs/{b}",
                                     "vars": {"b": "bibcode"}},
                             "abstract": "abstract", "cited": "citation_count"}},
    },
    "scopus": {
        "syntax": {"group": "TITLE-ABS-KEY({g})"},
        "auth": {"env": "SCOPUS_API_KEY", "header": "X-ELS-APIKey",
                 "hint": "free at https://dev.elsevier.com/apikey/manage; entitlement comes from your institution (be on its network or use an InstToken)",
                 "extra": [{"env": "SCOPUS_INSTTOKEN", "header": "X-ELS-Insttoken",
                            "optional": True}],
                 "static": {"Accept": "application/json"}},
        "request": {"url": "https://api.elsevier.com/content/search/scopus",
                    "params": {"query": "{q}", "count": "{n}", "start": "{start}"},
                    "paging": {"style": "offset", "size": 25, "sleep": 0.35}},
        "parse": {"total": {"path": "search-results.opensearch:totalResults", "int": True},
                  "items": "search-results.entry", "drop_error_items": True,
                  "fields": {"title": "dc:title",
                             "publication_date": "prism:coverDate", "publication_type": "subtypeDescription",
                             "doi": "prism:doi", "journal": "prism:publicationName",
                             "issn": "prism:issn", "issns": "prism:eIssn",
                             "authors": {"path": "dc:creator", "aslist": True},
                             "url": "prism:url", "abstract": "dc:description",
                             "cited": "citedby-count"}},
    },
    "ieee": {
        "syntax": {},
        "auth": {"env": "IEEE_API_KEY", "param": "apikey",
                 "hint": "approved metadata key at https://developer.ieee.org/getting_started; "
                         "a 403 Developer Inactive response requires account activation or provider approval"},
        "request": {"url": "https://ieeexploreapi.ieee.org/api/v1/search/articles",
                    "params": {"querytext": "{q}", "format": "json", "max_records": "{n}",
                               "start_record": "{start}", "sort_field": "article_number", "sort_order": "asc"},
                    "paging": {"style": "offset", "offset_base": 1, "size": 200, "sleep": 0.35}},
        "parse": {"total": "total_records", "items": "articles", "record_id": "article_number",
                  "fields": {"title": "title", "year": {"path": "publication_year", "first4": True},
                             "doi": "doi", "journal": "publication_title", "issn": "issn",
                             "authors": "authors.authors[].full_name",
                             "url": "html_url|abstract_url", "abstract": "abstract",
                             "cited": "citing_paper_count"}},
    },
    "wos": {
        "syntax": {"outer": "TS=({q})"},
        "auth": {"env": "WOS_STARTER_KEY", "header": "X-ApiKey",
                 "hint": "Starter key at https://developer.clarivate.com/apis/wos-starter -- restricted grammar, wos_manual.py is usually better"},
        "request": {"url": "https://api.clarivate.com/apis/wos-starter/v1/documents",
                    "params": {"q": "{q}", "db": "WOS", "limit": "{n}", "page": "{page}"},
                    "paging": {"style": "page", "size": 50, "sleep": 0.35}},
        "parse": {"total": "metadata.total", "items": "hits",
                  "fields": {"title": "title", "year": "source.publishYear",
                             "doi": "identifiers.doi", "journal": "source.sourceTitle",
                             "issn": "identifiers.issn", "issns": "identifiers.eissn",
                             "authors": "names.authors[].displayName",
                             "url": "links.record",
                             "cited": "citations[0].count"}},
    },
}


_PATH_SEG = re.compile(r"([^.\[\]|]+)|\[(\d*)\]")


def _extract(obj, path: str, *, keep_empty_list=False):
    """Dotted-path extractor: dots descend, [0] indexes, [] maps, a|b tries
    alternatives left to right and returns the first non-empty result.
    Item paths can retain an actual empty list if every alternative is empty."""
    empty = None
    for alt in path.split("|"):
        cur, mapped = obj, False
        for m in _PATH_SEG.finditer(alt.strip()):
            key, idx = m.group(1), m.group(2)
            def step(o):
                if o is None:
                    return None
                if key is not None:
                    return o.get(key) if isinstance(o, dict) else None
                if idx == "":                     # [] -> map over the list
                    return o if isinstance(o, list) else ([] if o is None else [o])
                try:
                    return o[int(idx)] if isinstance(o, list) else None
                except IndexError:
                    return None
            if mapped:
                cur = [step(o) for o in cur] if cur is not None else None
            elif key is None and idx == "":
                cur, mapped = step(cur), True
            else:
                cur = step(cur)
        if cur not in (None, "", [], {}):
            return cur
        if keep_empty_list and isinstance(cur, list):
            empty = cur
    return empty


TRANSFORMS = {
    # every position of every word, not just the first -- otherwise repeated
    # words ("the", "of") vanish and the abstract reads like a telegram
    "inverted_abstract": lambda inv: " ".join(
        w for w, _ in sorted(((w, p) for w, ps in inv.items() for p in ps),
                             key=lambda x: x[1]))
                                     if isinstance(inv, dict) and inv else "",
    "given_family": lambda items: [a.get("literal") or a.get("name") or f"{a.get('given') or ''} {a.get('family') or ''}".strip()
                                   for a in (items or []) if isinstance(a, dict)],
    "given_family_literal": lambda items: [a.get("literal") or a.get("name") or
        f"{a.get('given') or ''} {a.get('family') or ''}".strip()
        for a in (items or []) if isinstance(a, dict)],
    "crossref_name_details": _crossref_name_details,
}


def _field(item: dict, spec, *, defaults=True):
    if isinstance(spec, str):
        return _extract(item, spec)
    val = _extract(item, spec["path"]) if "path" in spec else None
    if "transform" in spec:
        val = TRANSFORMS[spec["transform"]](val)
    if not val and "template" in spec:
        vars_ = {k: _extract(item, p) for k, p in spec.get("vars", {}).items()}
        if all(type(v) in (str, int) and str(v).strip() for v in vars_.values()):
            rendered = spec["template"].format(**vars_)
            if defaults or (vars_ and rendered != spec["template"]):
                val = rendered
    if val and spec.get("first4"):
        val = str(val)[:4]
    if isinstance(val, list) and "join" in spec:
        val = spec["join"].join(str(v) for v in val if v)
    if spec.get("aslist") and not isinstance(val, list):
        val = [val] if val else []
    if isinstance(val, list) and "limit" in spec:
        val = val[:spec["limit"]]
    if spec.get("int"):
        val = int(val or 0)
    if defaults and val in (None, "", []):
        val = spec.get("default", val)
    return val


def _auth_specs(entry):
    auth = entry.get("auth")
    return (auth, *auth.get("extra", ())) if auth else ()


# Freeze the trusted shipped origins before reading overlays. Invocation grants
# live outside provider files and are cleared when the command returns.
_BUILTIN_GRANTS = frozenset((spec["env"], _api_origin(entry["request"]["url"]))
                            for entry in DEFAULT_BACKENDS.values() for spec in _auth_specs(entry))
_invocation_grants = ContextVar("credential_grants", default=frozenset())


class _AuthHeaders(dict):
    """Carry the scope of both header and query credentials to the redirect boundary."""
    def __init__(self, static):
        super().__init__(static)
        self.credential_origin = None
        self.bound_headers = set()
        self.credential_values = set()


def _auth_values(entry, endpoint):
    for spec in _auth_specs(entry):
        name = spec["env"]
        value = os.environ.get(name, "")
        if not value:
            if spec.get("optional"):
                continue
            raise BackendError(f"{name} not set in the environment or .env"
                               f" -- {spec.get('hint', 'see .env.example')}", kind="config")
        origin = _api_origin(endpoint or entry["request"]["url"])
        if (name, origin) not in _BUILTIN_GRANTS and (name, origin) not in _invocation_grants.get():
            raise BackendError(f"{name} has no grant for this API origin. Use --credential-host ENV=ORIGIN "
                               "to authorize this destination.", kind="config")
        yield spec, value, origin


def _auth_headers(entry: dict, endpoint=None) -> dict:
    hdr = _AuthHeaders((entry.get("auth") or {}).get("static", {}))
    for spec, value, origin in _auth_values(entry, endpoint):
        hdr.credential_origin = origin
        hdr.credential_values.add(value)
        if not spec.get("param"):
            name = spec["header"]
            hdr[name] = spec.get("value", "{key}").format(key=value)
            hdr.bound_headers.add(name.casefold())
    return hdr


def _auth_params(entry: dict, endpoint=None) -> dict:
    return {spec["param"]: value for spec, value, _ in _auth_values(entry, endpoint) if spec.get("param")}


# Public work identifiers from the built-in endpoints. Prior archives can replay
# their original provider definitions with the same request and parse settings.
_WORK_ID_PATHS = {DEFAULT_BACKENDS[name]["request"]["url"]: path for name, path in (
    ("openalex", "id"), ("inspire", "id"), ("semanticscholar", "paperId"), ("core", "id"),
    ("ads", "bibcode"), ("scopus", "eid|dc:identifier"), ("wos", "uid"), ("crossref", "DOI"))}
# Older CORE archives retain the pre-canonical URL in their provider definitions.
_WORK_ID_PATHS["https://api.core.ac.uk/v3/search/works"] = "id"


def _json_record(item, fields, record_id_path=None, legacy_bibliography=False):
    if not isinstance(item, dict):
        raise ValueError("expected a record object")
    f = {k: _field(item, spec, defaults=False) for k, spec in fields.items()}
    if legacy_bibliography:
        f.pop("issns", None)
    elif f.get("publication_date") not in (None, ""):
        f["year"] = _publication_year(f["publication_date"])
        if not f["year"]:
            f["year_raw"] = str(f["publication_date"])
    _require_reference(f)
    # Display defaults may enrich a real record, but cannot establish that one exists.
    for k, spec in fields.items():
        if f.get(k) in (None, "", []) and isinstance(spec, dict) and ("default" in spec or "template" in spec):
            f[k] = _field(item, spec)
    issn = f.get("issn")
    if legacy_bibliography:
        if isinstance(issn, list):
            issn = next((item for item in issn if isinstance(item, str) and item.strip()), "")
        issn = (issn or "").strip()
    row = _rec(f.get("title"), f.get("year"), f.get("doi"), f.get("journal"),
               f.get("authors"), f.get("url"), f.get("abstract"), f.get("cited"), issn)
    if legacy_bibliography:
        # Pre-protocol responses have no stored rows. Rebuild exactly the original
        # scalar projection, including a source cell containing a comma.
        row["issn"] = issn
        row.pop("issns", None)
    elif f.get("issns"):
        row.update(_issn_fields(issn, f["issns"]))
    if not f.get("pages") and f.get("first_page") not in (None, ""):
        first, last = f["first_page"], f.get("last_page")
        if type(first) not in (str, int) or last is not None and type(last) not in (str, int):
            raise ValueError("expected page labels as text")
        f["pages"] = str(first)
        if last not in (None, "") and str(last) != str(first):
            f["pages"] += "-" + str(last)
    row.update(_bibliography_metadata(f, legacy=legacy_bibliography))
    if record_id_path:
        identifier = _extract(item, record_id_path)
        if type(identifier) in (str, int) and str(identifier).strip():
            row["provider_record_id"] = str(identifier).strip()
    return row


def _parse_page(numbered_items, parse_record, *args):
    records, problems = [], []
    for i, item in numbered_items:
        try:
            records.append(_provider_citations(parse_record(item, *args)))
        except (TypeError, ValueError, AttributeError, KeyError) as e:
            problems.append(f"row {i}: {e}")
    error = "Malformed provider records: " + ", ".join(problems) if problems else ""
    return records, error


def _numbered_entries(items, parse):
    if not isinstance(items, list):
        return None
    return [(i, row) for i, row in enumerate(items, 1)
            if not (parse.get("drop_error_items") and isinstance(row, dict) and "error" in row)]


def _archived_replay_spans(directory, block, backend, definition, call):
    """Locate repeated entry batches in a formerly successful call, in original occurrence order."""
    seen, spans, offset = {}, [], 0
    limit = call["requested_limit"]
    for number, path in enumerate(sorted(directory.glob("*.json")), 1):
        page = json.loads(path.read_text(encoding="utf-8"))
        if (path.name != f"{number:06d}.json" or page["page"] != number
                or page["block"] != block or page["backend"] != backend or offset >= limit):
            return []
        body = page["response"]
        if definition.get("driver") == "arxiv":
            entries = _atom_entry_text(ET.fromstring(body).findall(f"{_ATOM}entry"))
        else:
            parse = definition["parse"]
            numbered = _numbered_entries(_extract(body, parse["items"]), parse)
            if numbered is None:
                return []
            entries = [item for _, item in numbered]
        size = min(len(entries), limit - offset)
        digest = _page_digest(entries, archived=True) if entries else None
        if digest is not None:
            if digest in seen:
                first, start = seen[digest]
                spans.append((number, first, offset, start, size))
            else:
                seen[digest] = number, offset
        offset += size
    return spans if offset == call["retrieved"] else []


def archived_replays(run, meta, kept, dropped):
    """Reconcile old checkpoints only when their positions agree with the archived records."""
    omit, issues = set(), {}
    if meta.get("checked_repeated_pages") or not isinstance(meta.get("acquisition"), dict):
        return omit, issues
    directories = {p.parent.name: p.parent for p in (run / "pages").glob("*/000002.json")}
    if not directories:
        return omit, issues
    try:
        definitions = json.loads((run / "backends.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return omit, issues
    by_call = defaultdict(dict)
    fields = ("title", "doi", "year", "authors", "journal", "issn", "abstract", "url", "cited_by")
    for rows, retained in ((kept, True), (dropped, False)):
        for r in rows:
            by_call[r.get("block"), r.get("backend")][r.get("occurrence_id")] = (
                tuple(r.get(k) for k in fields), retained)
    for block, calls in meta["acquisition"].items():
        if not isinstance(calls, dict):
            continue
        for backend, call in calls.items():
            stem = f"{block}_{backend}"
            if (stem not in directories or not isinstance(call, dict)
                    or call.get("stop_reason") not in ("requested_limit", "reported_total_reached")):
                continue
            try:
                spans = _archived_replay_spans(directories[stem], block, backend, definitions[backend], call)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, ET.ParseError):
                # Missing, corrupt or unsupported evidence cannot justify omitting records.
                continue
            if not spans:
                continue
            key = (block, backend)
            issues[key] = " ".join(f"Archived page {n} repeats page {first}." for n, first, *_ in spans)
            prefix = f"{meta.get('run_id') or run.name}/{stem}/"
            pairs = [(prefix + str(offset + i), prefix + str(start + i))
                     for _, _, offset, start, size in spans for i in range(size)]
            observations = by_call[key]
            if (len(observations) != call["retrieved"]
                    or any(a not in observations or observations[a] != observations.get(b) for a, b in pairs)):
                issues[key] += " The stored records disagree with the checkpoints. Verify the retrieval totals."
                continue
            omit.update(a for a, _ in pairs)
            call["retrieved"] -= len(pairs)
            call["retained"] = sum(retained for _, retained in observations.values()) - sum(
                observations[a][1] for a, _ in pairs)
            # Preserve the historical reason the driver stopped, even if it fetched later pages.
            call["archived_stop_reason"] = call["stop_reason"]
            call["stop_reason"] = "archived_repeated_page"
    return omit, issues


def _make_fetch(entry: dict, provider_name: str | None = None):
    """Compile one declarative backend entry into a (query, want) -> (total,
    records) function -- the same contract the hand-written backends had."""
    req, parse = entry["request"], entry["parse"]
    record_id_path = parse.get("record_id", _WORK_ID_PATHS.get(req["url"]))
    paging = req.get("paging", {"style": "none"})
    style = paging.get("style", "none")
    size = paging.get("size", 100)

    @_paged_backend
    def fetch(q, want):
        _api_origin(req["url"])
        hdr = _auth_headers(entry)
        acquired = 0
        cursor = paging.get("start", "")
        page, start = 1, 0
        seen_tokens = {}
        cap = min(want, paging.get("max_records", want)) if style == "token" else want
        n = (min(want, size) if want else paging.get("count_size", 1))
        while True:
            if want and style == "offset":
                n = min(size, want - acquired)
            provider = _contact_provider(req["url"]) or provider_name
            contact = contact_for(provider) if provider else CONTACT
            subst = {"q": q, "n": n, "contact": contact,
                     "cursor": cursor, "page": page, "start": start + paging.get("offset_base", 0)}
            params = {k: str(v).format(**subst) for k, v in req["params"].items()
                      if contact or str(v) != "{contact}"}
            params.update(_auth_params(entry))
            if style == "token" and cursor:
                params["token"] = cursor
            d = _json(req["url"] + "?" + urllib.parse.urlencode(params), hdr)
            total_path = parse["total"]
            if isinstance(total_path, dict):
                total_path = total_path["path"]
            total = _reported_total(_extract(d, total_path))
            items = _extract(d, parse["items"], keep_empty_list=True)
            if style != "token" and items is None:
                items = []
            numbered = _numbered_entries(items, parse)
            if style == "token" and numbered is None:
                recs, error = [], "Malformed bulk response: expected a list of records"
            elif not want:
                recs, error = [], ""
            elif numbered is not None:
                recs, error = _parse_page(numbered[:cap - acquired], _json_record, parse["fields"], record_id_path)
            else:
                recs, error = [], "Malformed provider response: expected a list of records"
            digest = _page_digest([item for _, item in numbered]) if recs else None
            if style == "page" and want and total is not None and numbered and len(items) < n and (
                    acquired + len(recs) < min(want, total)):
                error = " ".join(filter(None, (error, "Short fixed-number page leaves a gap in rank coverage.")))
            token = _extract(d, paging["next"]) if style == "token" and want else None
            repeat_token = None
            if token is not None and acquired + len(recs) < cap:
                if not isinstance(token, str):
                    error = " ".join(filter(None, (error, "Invalid bulk continuation token.")))
                elif token in seen_tokens:
                    repeat_token = seen_tokens[token]
                    error = " ".join(filter(None, (error, f"Repeated bulk continuation token from page {repeat_token}.")))
            yield ProviderPage(total, recs, d, error, len(numbered) if numbered is not None else None, digest,
                               received=len(items) if isinstance(items, list) else None, repeat_token_of=repeat_token)
            acquired += len(recs)
            if style == "token" and total is not None and want:
                cursor = token
                if acquired >= want or not cursor:
                    break
                if acquired >= cap:
                    raise BackendError(f"Bulk paging reached the provider limit of {cap} records", kind="provider_limit")
                if not numbered:
                    raise BackendError("Empty bulk page with a continuation token")
                seen_tokens[cursor] = page
                page += 1
            elif not want or total is None or not numbered or acquired >= min(want, total):
                break
            elif style == "cursor":
                next_cursor = _extract(d, paging["next"])
                if not next_cursor:
                    break
                if next_cursor == cursor and paging.get("distinct_cursor"):
                    raise BackendError("Provider repeated its previous page cursor")
                key = paging.get("next_page_key")
                if key and not os.environ.get(key):
                    raise BackendError(f"Set {key} to retrieve cursor pages after the first", kind="config")
                cursor = next_cursor
            elif style == "page":
                page += 1
            elif style == "offset":
                start += len(items)
                if start >= min(want, total):
                    break
            else:
                break
            time.sleep(paging.get("sleep", 0.2))

    return fetch


DRIVERS = {"arxiv": lambda entry: bk_arxiv}


def load_backends(path: str | Path | None = None) -> dict[str, dict]:
    """Embedded defaults, overlaid by backends.json (script dir, then project
    root) or an explicit --backends-file. File entries replace same-named
    defaults wholesale; new names are added; "disabled": true removes one."""
    cfg = {k: dict(v) for k, v in DEFAULT_BACKENDS.items()}
    overlay = Path(path) if path is not None else next(
        (p for p in (HERE / "backends.json", ROOT / "backends.json") if p.exists()), None)
    if overlay is not None:
        try:
            data = overlay.read_text(encoding="utf-8")
            definitions = json.loads(data)
        except OSError as error:
            raise ValueError(f"{overlay}: {error.strerror}") from error
        except ValueError as error:
            raise ValueError(f"{overlay}: {error}") from error
        if not isinstance(definitions, dict) or not all(isinstance(v, dict) for v in definitions.values()):
            raise ValueError(f"{overlay}: expected an object of provider definitions")
        if "[redacted]" in data:
            raise ValueError(f"{overlay}: restore the redacted settings in a private copy "
                             "or configure authentication through environment variables before use")
        cfg.update(definitions)
    return {k: v for k, v in cfg.items() if not v.get("disabled")}


def _entry_syntax(entry):
    syntax = entry.get("syntax", {})
    req = entry.get("request", {})
    if ((urllib.parse.urlsplit(req.get("url", "")).hostname or "").lower() == "api.openalex.org"
            and ".search:{q}" in req.get("params", {}).get("filter", "")):
        return dict(syntax, search_filter=True)
    return syntax


def compile_backends(cfg: dict[str, dict]) -> dict:
    """-> {name: (fetch_fn, query_fn, required_env_or_None)}"""
    out = {}
    for name, entry in cfg.items():
        fetch = DRIVERS[entry["driver"]](entry) if "driver" in entry else _make_fetch(entry, name)
        qfn = (lambda syn: lambda g, blk=None: build_query(g, syn, blk))(_entry_syntax(entry))
        auth = entry.get("auth") or {}
        env = auth.get("env") if not auth.get("optional") else None
        out[name] = (fetch, qfn, env)
    return out


# Importing record and archive helpers must work independently of the current
# live configuration. Keep the public library registries available on demand.
if TYPE_CHECKING:
    BACKENDS_CFG = dict()
    BACKENDS = dict()
    NOKEY = list()
    DEFAULT_EXCLUDE = set()


def _configure_backends(path=None):
    global BACKENDS_CFG, BACKENDS, NOKEY, DEFAULT_EXCLUDE
    settings = load_backends(path)
    backends = compile_backends(settings)
    BACKENDS_CFG, BACKENDS = settings, backends
    NOKEY = [b for b, (_, _, key) in backends.items() if key is None]
    DEFAULT_EXCLUDE = {b for b, entry in settings.items() if entry.get("default_exclude")}


def _ensure_backends():
    if "BACKENDS" not in globals():
        _configure_backends()


def __getattr__(name):
    if name in ("BACKENDS_CFG", "BACKENDS", "NOKEY", "DEFAULT_EXCLUDE"):
        _ensure_backends()
        return globals()[name]
    raise AttributeError(name)


# Aliases kept for importers of the old function names.
def _alias(name):
    def fetch(query, want):
        _ensure_backends()
        return BACKENDS[name][0](query, want)
    return fetch

bk_openalex = _alias("openalex")
bk_inspire = _alias("inspire")
bk_semanticscholar = _alias("semanticscholar")
bk_crossref = _alias("crossref")
bk_core = _alias("core")
bk_ads = _alias("ads")
bk_scopus = _alias("scopus")
bk_wos = _alias("wos")


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def atomic_json(path: Path, value, indent=2):
    """Publish whole JSON files, including when this script is used standalone."""
    try:
        from project import write_json
    except ImportError:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}-{uuid.uuid4()}.tmp")
        try:
            with tmp.open("x", encoding="utf-8") as f:
                json.dump(value, f, indent=indent, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        write_json(path, value, indent=indent)


def _private_param_kind(name):
    name = re.sub(r"[^a-z0-9]", "", name.casefold())
    if name in {"contact", "email", "mailto"} or name.endswith("contactemail"):
        return "contact"
    if (name in {"key", "auth", "sig", "pwd", "session"}
            or name.endswith(("apikey", "accesskey", "subscriptionkey", "secret", "token", "password",
                              "passwd", "signature", "credential", "sessionid", "authorization", "cookie"))):
        return "credential"
    return None


def _private_param(name):
    return _private_param_kind(name) is not None


def _redact(text, secrets=(), *, templates=False, prose=False):
    for secret in secrets:
        for value in {secret, urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret)}:
            bounded = len(value) < 8 and (templates or prose)
            escaped = value != secret and "%" in value and "%" in text
            if not bounded and not escaped:
                text = text.replace(value, "[redacted]")
                continue
            pattern = re.escape(value)
            if escaped:
                # Percent escapes allow either hex case. The credential itself is case-sensitive.
                pattern = re.sub(r"%[0-9A-F]{2}", lambda m: f"(?i:{m[0]})", pattern)
            if bounded:
                word = r"[\w{}]" if templates else r"\w"
                pattern = rf"(?<!{word}){pattern}(?!{word})"
            text = re.sub(pattern, "[redacted]", text)
    def param(m):
        if templates and m[3] == "{contact}":
            return m[0]
        return (m[1] + m[2] + "=[redacted]"
                if _private_param(urllib.parse.unquote_plus(m[2])) else m[0])
    text = re.sub(r"""([?&])([^?&=\s"'#]+)=([^&#\s"']+)""", param, text)
    text = re.sub(r"(?i)(https?://)[^/@?#\s]+@", r"\1[redacted]@", text)
    # In a title or an abstract, "bearer" can also be an ordinary word.
    prefix = r"\bAuthorization\s*:\s*Bearer +" if prose else r"\bBearer +"
    bearer = rf"(?i)({prefix})([^\s\"',;]+)"
    return re.sub(bearer, lambda m: m[0] if templates and m[2] == "{key}" else m[1] + "[redacted]", text)


def _private_settings(entry):
    """Locations of literal credentials, distinct from supported runtime templates."""
    auth = entry.get("auth") or {}
    specs = [auth, *auth.get("extra", [])]
    for spec in specs:
        if "value" in spec and not re.fullmatch(r"(?:[\w-]+ )?\{key\}", spec["value"]):
            yield spec, "value"
    request = entry.get("request", {})
    for headers in [s.get("static", {}) for s in specs] + [request.get("headers", {})]:
        for name in headers:
            # Proprietary headers can carry a key under an arbitrary name.
            if name.lower() not in ("accept", "accept-language", "accept-encoding", "content-type", "prefer"):
                yield headers, name
    params = request.get("params", {})
    auth_names = {s.get("param") for s in specs}
    for name, value in params.items():
        if (_private_param(name) or name in auth_names) and value != "{contact}":
            yield params, name


def _provider_secrets(entry, provider_name=None):
    auth = entry.get("auth") or {}
    specs = [auth, *auth.get("extra", [])]
    provider = _contact_provider(entry.get("request", {}).get("url", "")) or entry.get("driver") or provider_name
    values = [CONTACT, contact_for(provider) if provider else "", *(os.environ.get(a.get("env", "")) for a in specs)]
    for mapping, key in _private_settings(entry):
        literal = str(mapping[key])
        values.extend((literal, literal.removeprefix("Bearer ").removeprefix("Basic ")))
    url = urllib.parse.urlsplit(entry.get("request", {}).get("url", ""))
    values.extend(urllib.parse.unquote(s) for s in (url.username, url.password) if s)
    auth_names = {s.get("param") for s in specs}
    values.extend(v for k, v in urllib.parse.parse_qsl(url.query)
                  if (_private_param(k) or k in auth_names) and v != "{contact}")
    return tuple(sorted({v for v in values if v}, key=len, reverse=True))


def _archived_backend(entry, provider_name=None):
    definition = copy.deepcopy(entry)
    for mapping, key in _private_settings(definition):
        mapping[key] = "[redacted]"
    # A URL, hint or filter may repeat a credential declared elsewhere.
    secrets = _provider_secrets(entry, provider_name)
    def scrub(value, name=None):
        if isinstance(value, dict):
            return {k: scrub(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if isinstance(value, str) and name not in ("env", "next_page_key", "header", "param"):
            return _redact(value, secrets, templates=True)
        return value
    return scrub(definition)


def _safe_response(value, secrets, *, prose=False):
    if isinstance(value, str):
        return _redact(value, secrets, prose=prose and not value.lower().startswith(("http://", "https://")))
    if isinstance(value, (list, tuple)):
        return [_safe_response(v, secrets, prose=prose) for v in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            # Raw responses can use content as keys, e.g. the words of an OpenAlex abstract.
            # Parsed record keys, in contrast, belong to Librarian's schema.
            name = key if prose or not isinstance(key, str) else _redact(key, secrets, prose=True)
            if name != key:
                base, n = name, 1
                while name in value or name in result:
                    n += 1
                    name = f"{base} ({n})"
            result[name] = _safe_response(item, secrets, prose=prose)
        return result
    return value


def _search_pages(fetch, query, want):
    read_pages = getattr(fetch, "_provider_pages", None) or getattr(fetch, "pages", None)
    if read_pages:
        pages = read_pages(query, want)
    else:
        # External Python drivers using the original single-response interface.
        total, rows = fetch(query, want)
        pages = (ProviderPage(total, rows, None),)
    seen = {}
    for number, page in enumerate(pages, 1):
        if want and read_pages and page.rows:
            # Python drivers can expose an opaque response or just the supplied rows.
            digest = page.entry_digest
            if digest is None:
                digest = _page_digest([page.response, page.rows])
            if page.response is None:
                page = page._replace(response=page.rows)
            if digest in seen:
                first = seen[digest]
                message = f"Page {number} repeats page {first}. Retrieval stopped before counting it again."
                yield page._replace(rows=[], repeat_of=first, error=" ".join(filter(None, (page.error, message))),
                                    returned=len(page.rows) if page.returned is None else page.returned)
                return
            seen[digest] = number
        valid, error = _parse_page(enumerate(page.rows, 1), _require_reference)
        if error or (page.response is None and any("reported_cited_by" in r for r in valid)):
            page = page._replace(error=" ".join(filter(None, [page.error, error])),
                                 returned=len(page.rows) if page.returned is None else page.returned,
                                 response=page.rows if page.response is None else page.response)
        yield page._replace(rows=valid)


def _effective_limit(entry, want):
    request = entry.get("request", {})
    paging = request.get("paging", {})
    key = paging.get("next_page_key")
    effective_limit = want
    if key and not os.environ.get(key):
        effective_limit = min(want, paging["size"])
    elif entry.get("driver") == "arxiv":
        effective_limit = min(want, 30000)
    elif paging.get("style") == "token" and "max_records" in paging:
        effective_limit = min(want, paging["max_records"])
    elif paging.get("style") == "none" and request.get("url") == DEFAULT_BACKENDS["semanticscholar"]["request"]["url"]:
        effective_limit = min(want, 1000)
    elif paging.get("style") == "none" and "size" in paging:
        effective_limit = min(want, paging["size"])
    return effective_limit


def _outcome(entry, want, hits, retrieved, retained, error):
    if error:
        reasons = {"interrupted", "not_attempted", "unknown_stage", "repeated_page", "repeated_token", "provider_limit"}
        reason = error["kind"] if error["kind"] in reasons else "incomplete"
    elif not want:
        reason = "counts_only"
    elif entry.get("hit_count_kind") == "estimate" and retrieved < want:
        reason = "continuation_exhausted"
    elif hits > want or (entry.get("hit_count_kind") == "estimate" and retrieved == want):
        reason = "requested_limit"
    else:
        reason = "reported_total_reached"
    params = entry.get("request", {}).get("params", {})
    ordering = next((params[k] for k in ("sort", "sortField", "sortBy", "sort_field") if k in params),
                    "provider default")
    if "sort_field" in params and params.get("sort_order"):
        ordering = f"{ordering} {params['sort_order']}"
    return {"reported_hits": hits if isinstance(hits, int) else None, "retrieved": retrieved,
            "retained": retained, "requested_limit": want, "effective_limit": _effective_limit(entry, want),
            "ordering": ordering, "stop_reason": reason,
            **({"hit_count_kind": "estimate"} if entry.get("hit_count_kind") == "estimate" else {})}


def _save_page(run, stem, page, checkpoint):
    checkpoint["sha256"] = _page_digest(checkpoint).hex()
    atomic_json(run / "pages" / stem / f"{page:06d}.json", checkpoint, indent=None)


def _diagnostic_excerpt(body, secrets, body_format=None):
    text = _redact(body, secrets)
    if body_format == "XML":
        # Parsing failed, so there is no reliable boundary for attributes or element values.
        root = re.match(r"\s*<([a-zA-Z_][\w.-]*(?::[a-zA-Z_][\w.-]*)?)", text)
        return {"diagnostic_excerpt": "Malformed XML" + (f" (root {root[1][:120]})" if root else ""),
                "truncated": True}
    # An unparseable body cannot reliably delimit credential fields. Withhold
    # the excerpt entirely if it resembles a field assignment or auth header.
    fields = re.findall(r"""(?im)(?<![\w.-])["']?([\w.-]+)["']?\s*[:=]""", text)
    withheld = any(_private_param(field) or field.casefold() == "set-cookie" for field in fields)
    return {"diagnostic_excerpt": "[redacted credential fields]" if withheld else text[:2048],
            "truncated": len(text) > 2048}


def _acquire(run, started, block, backend, query, want, keep_junk, counts, junk):
    """Commit one page before asking for the next. Disk errors leave the run open."""
    fetch = BACKENDS[backend][0]
    pages = _search_pages(fetch, query, want)
    secrets = _provider_secrets(BACKENDS_CFG.get(backend, {}), backend)
    stem = f"{block}_{backend}"
    kept, total, retrieved, page = [], None, 0, 1
    error = None
    while True:
        try:
            result = next(pages)
        except StopIteration:
            if total is None:
                error = BackendError("Provider response has no valid hit total")
            elif retrieved < min(want, total) and BACKENDS_CFG[backend].get("hit_count_kind") != "estimate":
                error = BackendError(f"Provider paging ended after {retrieved} of {min(want, total)} requested records")
                page = max(1, page - 1)
            break
        except KeyboardInterrupt:
            error = BackendError("Interrupted while retrieving this page", kind="interrupted")
            break
        except Exception as exc:
            error = exc
            if hasattr(exc, "response_body"):
                excerpt = _diagnostic_excerpt(exc.response_body.decode("utf-8", "replace"), secrets, exc.response_format)
                _save_page(run, stem, page, {"block": block, "backend": backend, "page": page, "reported_hits": None,
                                            **excerpt,
                                            "error": {"kind": exc.kind, "message": str(exc)}, "rows": []})
            break

        hits = _reported_total(result.total)
        if total is None:  # preserve the first reported count for this search
            total = hits
        error = result.failure()
        checkpoint = {"block": block, "backend": backend, "page": page, "reported_hits": hits}
        received = result.received if result.received is not None else result.returned
        if received is not None:
            checkpoint["received"] = received
        if result.repeat_token_of is not None:
            checkpoint["repeat_token_of"] = result.repeat_token_of
        if result.repeat_of is not None:
            checkpoint["repeat_of"] = result.repeat_of
        if result.response is not None and (want or (error and error.kind == "count_mismatch")):
            checkpoint["response"] = _safe_response(result.response, secrets)
        elif result.response is not None and error:
            body = json.dumps(_safe_response(result.response, secrets), ensure_ascii=False)
            checkpoint.update(_diagnostic_excerpt(body, secrets))
        normalized = []
        for row in result.rows:
            r = _safe_response(row, secrets, prose=True)
            if r.get("doi") != row.get("doi"):
                r["doi"] = ""  # A masked DOI cannot identify a paper or support an OA lookup.
            if "provider_record_id" in r:
                identifier = r["provider_record_id"]
                if (not isinstance(identifier, str) or not identifier.strip() or "[redacted]" in identifier
                        or identifier != row["provider_record_id"]):
                    del r["provider_record_id"]
            r.update(block=block, backend=backend, member=run.name, member_date=started,
                     occurrence_id=f"{run.name}/{stem}/{retrieved}")
            normalized.append(r)
            retrieved += 1
            if keep_junk or not is_junk(r):
                kept.append(r)
            else:
                junk.append(r)
        checkpoint["rows"] = normalized
        if error:
            checkpoint["error"] = {"kind": error.kind, "code": error.code, "message": _redact(str(error), secrets)}
        _save_page(run, stem, page, checkpoint)
        if kept:
            atomic_json(run / "records" / (stem + ".json"), kept, indent=1)
        if junk:
            atomic_json(run / "junk.json", junk, indent=1)
        counts[block][backend] = total if total is not None else "ERR"
        atomic_json(run / "counts.json", counts)
        if error:
            break
        page += 1

    if kept:
        write_ris(kept, run / "ris" / (stem + ".ris"))
    diagnostic = None
    if error is not None:
        diagnostic = {"kind": getattr(error, "kind", "other"), "code": getattr(error, "code", None),
                      "message": _redact(str(error), secrets), "page": page, "retrieved": retrieved}
    counts[block][backend] = total if total is not None else "ERR"
    return kept, retrieved, diagnostic


def write_ris(recs, path: Path):
    with path.open("w", encoding="utf-8") as f:
        def write_field(tag, value):
            # Match the reader's splitlines convention, including Unicode separators.
            # A continuation can then contain literal text resembling a RIS tag.
            f.write(f"{tag}  - " + "\n      ".join(str(value).splitlines()) + "\n")

        for r in recs:
            # UNPB (unpublished work) for a preprint, as BibTeX (@misc) and
            # CSL (article) already distinguish; JOUR for everything else.
            publication_type = r.get("publication_type")
            kind = _BIBLIOGRAPHY_RIS_TYPES.get(publication_type, "GEN") if publication_type else ("UNPB" if _is_preprint(r) else "JOUR")
            write_field("TY", kind)
            for a in r["authors"]:
                write_field("AU", a)
            for editor in r.get("editors") or []:
                write_field("A2", editor)
            write_field("TI", r["title"])
            if r["year"]:
                write_field("PY", r["year"])
            if r.get("journal"):
                write_field("JO", r["journal"])
            if r.get("container_title"):
                write_field("T2", r["container_title"])
            elif r.get("journal") and publication_type in ("chapter", "paper-conference"):
                write_field("T2", r["journal"])
            issn = (r.get("issn") or "").strip()
            labels = r.get("issns") or ([issn] if issn else [])
            for label in labels:
                write_field("SN", label)
            if r.get("isbn"):
                write_field("SN", r["isbn"])
            for field, tag in (("volume", "VL"), ("issue", "IS"), ("pages", "SP"),
                               ("publisher", "PB"), ("genre", "M3")):
                if r.get(field):
                    write_field(tag, r[field])
            extension = {field: r[field] for field in ("institution", "number", "publication_type_raw",
                                                       "year_raw", "invalid_ris_dates") if r.get(field)}
            extension.update(_bibliography_name_metadata(r))
            if publication_type and (publication_type not in _BIBLIOGRAPHY_RIS_TYPES or publication_type == "article"):
                extension["publication_type"] = publication_type
            # SN cannot distinguish simultaneous ISBN and ISSN, nor a conference
            # paper's book identifier. The extension retains explicit evidence.
            if ((r.get("isbn") and (issn or publication_type not in ("book", "chapter", "proceedings")))
                    or (issn and publication_type in ("book", "chapter", "proceedings"))
                    or any(len(label.splitlines()) > 1 for label in [*labels, r.get("isbn") or ""])):
                extension.update(isbn=r.get("isbn", ""), issn=issn)
                if r.get("issns"):
                    extension["issns"] = r["issns"]
            if extension:
                write_field("N1", "librarian:" + json.dumps(extension, ensure_ascii=True))
            if r.get("block"):
                write_field("KW", "block:" + r["block"])
            if r["doi"]:
                write_field("DO", r["doi"])
            if r["url"]:
                write_field("UR", r["url"])
            if r["abstract"]:
                write_field("AB", r["abstract"])
            f.write("ER  - \n\n")


def _bib_key(r: dict, seen: set) -> str:
    """<lastname><year>, then a, b, ... z, then -27, -28 ... on collisions."""
    words = (r["authors"][0].split(",")[0].split() if r.get("authors") else [])
    first = re.sub(r"[^A-Za-z0-9]", "", words[-1]).lower() if words else ""
    base = (first or "anon") + (r.get("year") or "nd")
    key, n = base, 1
    while key in seen:
        n += 1
        key = f"{base}{chr(ord('a') + n - 2)}" if n <= 27 else f"{base}-{n}"
    seen.add(key)
    return key


_BIB_ESC = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
            "_": r"\_", "~": r"\textasciitilde{}", "^": r"\^{}"}
# Balanced TeX commands also work for an unmatched brace in abstract text.
_BIB_ABSTRACT_ESC = str.maketrans({**_BIB_ESC, "{": r"\textbraceleft{}", "}": r"\textbraceright{}",
                                   "^": r"\textasciicircum{}"})


_BIB_IDENTIFIER_ESC = str.maketrans({char: _BIB_ABSTRACT_ESC[ord(char)] for char in "{}\\"})


def _bib_esc(s) -> str:
    """Escape literal text without losing braces or decoding an escape twice."""
    return str(s).translate(_BIB_ABSTRACT_ESC)


def _is_preprint(r: dict) -> bool:
    return (r.get("journal") or "").lower().startswith("arxiv")


def write_bibtex(recs, path: Path):
    """BibTeX (@article; @misc when no venue). Keys: <lastname><year>[a,b,…]."""
    esc = _bib_esc
    seen = set()
    with path.open("w", encoding="utf-8") as f:
        for r in recs:
            publication_type = r.get("publication_type")
            kind = _BIBLIOGRAPHY_BIB_TYPES.get(publication_type, "misc") if publication_type else (
                "article" if r["journal"] and not _is_preprint(r) else "misc")
            if publication_type == "thesis":
                kind = {"PhD thesis": "phdthesis", "Master's thesis": "mastersthesis"}.get(r.get("genre"), "misc")
            f.write(f"@{kind}{{{_bib_key(r, seen)},\n  title = {{{esc(r['title'])}}},\n")
            name_metadata = _bibliography_name_metadata(r)
            for role, names in (("author", r["authors"]), ("editor", r.get("editors") or [])):
                if names:
                    details = name_metadata.get(role + "_names") or []
                    aligned = [person["display"] for person in details] == names
                    people = ["{" + esc(name) + "}" if re.search(r"\s+and\s+", name) or
                              aligned and details[index].get("literal") else esc(name)
                              for index, name in enumerate(names)]
                    f.write(f"  {role} = {{" + " and ".join(people) + "},\n")
            for field in BIBLIOGRAPHY_NAME_FIELDS:
                if name_metadata.get(field):
                    f.write(f"  librarian_{field} = {{{esc(json.dumps(name_metadata[field], ensure_ascii=False))}}},\n")
            journal = r.get("journal") or r.get("container_title")
            if journal and publication_type not in ("chapter", "paper-conference"):
                f.write(f"  journal = {{{esc(journal)}}},\n")
            if publication_type in ("chapter", "paper-conference") and (r.get("container_title") or r.get("journal")):
                f.write(f"  booktitle = {{{esc(r.get('container_title') or r['journal'])}}},\n")
            for field, bib_field in (("volume", "volume"), ("pages", "pages"),
                                     ("publisher", "publisher"), ("isbn", "isbn"),
                                     ("institution", "school" if publication_type == "thesis" else "institution"),
                                     ("genre", "type"), ("container_title", "librarian_container_title")):
                if r.get(field):
                    f.write(f"  {bib_field} = {{{esc(r[field])}}},\n")
            if r.get("issn"):
                labels = r.get("issns") or [r["issn"]]
                f.write(f"  issn = {{{esc(', '.join(labels))}}},\n")
            for field in ("publication_type_raw", "year_raw"):
                if r.get(field):
                    f.write(f"  librarian_{field} = {{{esc(r[field])}}},\n")
            if r.get("invalid_ris_dates"):
                value = esc(json.dumps(r["invalid_ris_dates"], ensure_ascii=False))
                f.write(f"  librarian_invalid_ris_dates = {{{value}}},\n")
            number_field = "number" if publication_type in ("report", "thesis") else "issue"
            if r.get(number_field):
                f.write(f"  number = {{{esc(r[number_field])}}},\n")
            other_field = "issue" if number_field == "number" else "number"
            if r.get(other_field):
                f.write(f"  librarian_{other_field} = {{{esc(r[other_field])}}},\n")
            if publication_type and (publication_type not in _BIBLIOGRAPHY_BIB_TYPES or kind == "misc"):
                f.write(f"  librarian_type = {{{esc(publication_type)}}},\n")
            if r["year"]:
                f.write(f"  year = {{{esc(r['year'])}}},\n")
            for field in ("doi", "url"):
                if r.get(field):
                    # BibLaTeX reads identifiers verbatim. Keep normal URI punctuation
                    # literal and protect only characters which break field boundaries.
                    value = r[field].translate(_BIB_IDENTIFIER_ESC)
                    f.write(f"  {field} = {{{value}}},\n")
            abstract = (r.get("abstract") or "").strip()
            if abstract:
                f.write(f"  abstract = {{{abstract.translate(_BIB_ABSTRACT_ESC)}}},\n")
            if r.get("block"):
                f.write(f"  keywords = {{block:{esc(r['block'])}}},\n")
            f.write("}\n\n")


def write_csl(recs, path: Path):
    """CSL-JSON (what Zotero, pandoc and citeproc consume)."""
    items = []
    for i, r in enumerate(recs, 1):
        publication_type = r.get("publication_type")
        kind = _BIBLIOGRAPHY_CSL_TYPES.get(publication_type, "document") if publication_type else (
            "article" if _is_preprint(r) else "article-journal")
        it = {"id": r["doi"] or f"rec{i}", "type": kind,
              "title": r["title"]}
        au = _csl_people(r["authors"], r.get("author_names"))
        if au:
            it["author"] = au
        if r.get("editors"):
            it["editor"] = _csl_people(r["editors"], r.get("editor_names"))
        container = r.get("container_title") or r.get("journal")
        if container:
            it["container-title"] = container
        for field, csl_field in (("volume", "volume"), ("issue", "issue"), ("pages", "page"),
                                 ("publisher", "publisher"), ("isbn", "ISBN"), ("issn", "ISSN"),
                                 ("genre", "genre"), ("number", "number")):
            if r.get(field):
                it[csl_field] = r[field]
        if r.get("issns"):
            it["ISSN"] = ", ".join(r["issns"])
        extension = _bibliography_name_metadata(r)
        extension.update({field: r[field] for field in ("publication_type_raw", "year_raw", "invalid_ris_dates") if r.get(field)})
        if publication_type and kind != publication_type:
            extension["publication_type"] = publication_type
        if r.get("institution"):
            if publication_type in ("thesis", "report") and not r.get("publisher"):
                it["publisher"] = r["institution"]
            else:
                extension["institution"] = r["institution"]
        if publication_type in ("thesis", "report") and r.get("publisher"):
            extension["publisher"] = r["publisher"]
            extension["institution"] = r.get("institution", "")
        if extension:
            it["custom"] = {"librarian": extension}
        if r["year"] and r["year"].isdigit():
            it["issued"] = {"date-parts": [[int(r["year"])]]}
        if r["doi"]:
            it["DOI"] = r["doi"]
        if r["url"]:
            it["URL"] = r["url"]
        if r.get("abstract"):
            it["abstract"] = r["abstract"]
        if r.get("block"):
            it["keyword"] = f"block:{r['block']}"
        items.append(it)
    path.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")


def write_csv(recs, path: Path):
    columns = ("block", "backend", "year", "cited_by", "title", "journal", "doi", "url")
    recs = list(recs)
    # Keep the legacy header for legacy records; rich exports add optional cells.
    rich = any(any(record.get(field) for field in BIBLIOGRAPHY_FIELDS) for record in recs)
    extra = (*BIBLIOGRAPHY_TEXT_FIELDS, "editors_json", *(field + "_json" for field in BIBLIOGRAPHY_NAME_FIELDS)) if rich else ()
    optional = [field for field in ("abstract", "issn") if any(r.get(field) for r in recs)]
    if any(r.get("invalid_ris_dates") for r in recs):
        optional.append("invalid_ris_dates_json")
    formula_warning = False
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow((*columns, "authors_json", *extra, *optional))
        for r in recs:
            row = [r.get(column) for column in columns]
            row.append(json.dumps(r.get("authors") or [], ensure_ascii=False))
            if rich:
                row.extend(r.get(field, "") for field in BIBLIOGRAPHY_TEXT_FIELDS)
                row.append(json.dumps(r.get("editors") or [], ensure_ascii=False))
                name_metadata = _bibliography_name_metadata(r)
                row.extend(json.dumps(name_metadata.get(field) or [], ensure_ascii=False) for field in BIBLIOGRAPHY_NAME_FIELDS)
            for field in optional:
                if field == "invalid_ris_dates_json":
                    row.append(json.dumps(r.get("invalid_ris_dates") or [], ensure_ascii=False))
                else:
                    row.append(", ".join(r["issns"]) if field == "issn" and r.get("issns") else r.get(field))
            if not formula_warning and any(isinstance(cell, str) and
                    cell.lstrip().startswith(("=", "+", "-", "@")) for cell in row):
                logging.getLogger("librarian").warning(
                    "CSV contains formula-like text. Import cells as text when opening in a spreadsheet.")
                formula_warning = True
            w.writerow(row)


HISTORY_FIELDS = ["timestamp", "block", "backend", "count", "run_id"]
RUN_ID = re.compile(r"(\d{8}T\d{6})-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


@lru_cache(maxsize=256)
def _valid_stamp(stamp: str) -> bool:
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}", stamp):
        return False
    try:
        datetime.strptime(stamp, "%Y%m%dT%H%M%S")
    except ValueError:
        return False
    return True


def read_history(path: Path) -> list:
    try:
        f = path.open(encoding="utf-8", newline="")
    except FileNotFoundError:
        return []
    with f:
        reader = csv.reader(f, strict=True)
        try:
            header = next(reader, None)
            if header not in (HISTORY_FIELDS[:4], HISTORY_FIELDS):
                raise ValueError(f"{path}: unrecognized history header")
            rows = []
            keys = set()
            for values in reader:
                if len(values) != len(header):
                    raise ValueError(f"{path}:{reader.line_num}: wrong number of fields")
                row = dict(zip(header, values))
                stamp = row["timestamp"]
                ident = row.setdefault("run_id", stamp)
                if not _valid_stamp(stamp):
                    raise ValueError(f"{path}:{reader.line_num}: invalid timestamp {stamp!r}")
                if (not row["block"] or not row["backend"]
                        or not re.fullmatch(r"(?:[0-9]+|ERR)?", row["count"])
                        or ident != stamp and not (RUN_ID.fullmatch(ident) and ident[:15] == stamp)):
                    raise ValueError(f"{path}:{reader.line_num}: invalid history row")
                if ident != stamp:
                    key = ident, row["block"], row["backend"]
                    if key in keys:
                        raise ValueError(f"{path}:{reader.line_num}: duplicate history key {key}")
                    keys.add(key)
                rows.append(row)
        except (csv.Error, UnicodeError) as e:
            raise ValueError(f"{path}:{reader.line_num}: {e}") from e
    return rows


@contextmanager
def _history_lock(path: Path, *, blocking=True):
    # A permanent sibling keeps all writers on the same inode across replacements.
    # Closing the handle releases the OS lock, including when a writer exits.
    with path.with_suffix(".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
                fcntl.flock(lock, flags)
        except OSError as exc:
            if not blocking and exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise ValueError("Archive has an active writer") from exc
            raise
        yield


def publish_run_history(run: Path) -> None:
    """Publish the final archive's counts without modifying or rerunning the search."""
    match = RUN_ID.fullmatch(run.name)
    if run.parent.name != "runs" or not match or not _valid_stamp(match[1]):
        raise ValueError(f"{run}: expected a timestamp-plus-UUID archive under runs/")
    stamp = match[1]
    state = run / "state.json"
    if state.exists():
        try:
            marker = json.loads(state.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"{state}: invalid archive finalization state: {e}") from e
        if not isinstance(marker, dict) or marker.get("status") not in ("complete", "partial"):
            raise ValueError(f"{state}: archive has not been finalized")
    meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
    counts = json.loads((run / "counts.json").read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or meta.get("run_id") != run.name or meta.get("stamp") != stamp
            or not isinstance(counts, dict)):
        raise ValueError(f"{run}: archive identity or counts do not match")
    if meta.get("archive_version") == 2 and not state.is_file():
        raise ValueError(f"{state}: missing archive finalization state")
    for field in ("blocks", "backends"):
        if not isinstance(meta.get(field), list) or not all(isinstance(n, str) and n for n in meta[field]):
            raise ValueError(f"{run}: invalid metadata field {field}")
    if meta.get("archive_version") == 2:
        for block in meta["blocks"]:
            row = counts.get(block, {})
            if not isinstance(row, dict):
                raise ValueError(f"{run}: invalid counts for {block}")
            for backend in meta["backends"]:
                if backend not in row:
                    raise ValueError(f"{run}: missing count for {block}/{backend}")
    pending = {}
    for block, backend_counts in counts.items():
        if (block not in meta["blocks"] or not isinstance(backend_counts, dict)
                or backend_counts.keys() - set(meta["backends"])):
            raise ValueError(f"{run}: unexpected counts for {block}")
        for backend in meta["backends"]:
            value = backend_counts.get(backend, "")
            if value not in ("", "ERR") and not (type(value) is int and value >= 0):
                raise ValueError(f"{run}: invalid count for {block}/{backend}")
            pending[block, backend] = str(value)

    path = run.parent.parent / "counts_history.csv"
    with _history_lock(path):
        rows = read_history(path)
        for row in rows:
            if row["run_id"] == run.name:
                key = row["block"], row["backend"]
                if pending.pop(key, None) != row["count"]:
                    raise ValueError(f"{path}: conflicting count for {run.name}/{key[0]}/{key[1]}")
        if not pending and any(row["run_id"] == run.name for row in rows):
            return
        tmp = path.with_name(f".counts_history-{uuid.uuid4()}.tmp")
        f = tmp.open("x", encoding="utf-8", newline="")
        try:
            with f:
                if path.exists():
                    tmp.chmod(path.stat().st_mode & 0o777)
                writer = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
                writer.writeheader()
                writer.writerows(rows)
                for (block, backend), count in pending.items():
                    writer.writerow(dict(timestamp=stamp, block=block, backend=backend,
                                         count=count, run_id=run.name))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _publish_or_report(run: Path) -> int:
    try:
        publish_run_history(run)
    except (OSError, ValueError) as e:
        print(f"Could not publish {run.parent.parent / 'counts_history.csv'} from {run}: {e}\n"
              f'Retry with: python librarian.py --publish-history "{run}"', file=sys.stderr)
        return 1
    print(f"Counts history saved to: {run.parent.parent / 'counts_history.csv'}")
    return 0


def reserve_run(outdir: Path, stamp: str) -> Path:
    parent = outdir / "runs"
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        run = parent / f"{stamp}-{uuid.uuid4()}"
        try:
            run.mkdir()
        except FileExistsError:
            continue
        return run


def retry_settings(meta):
    """Settings that affect which provider records the attempt can retrieve or keep."""
    counts_only, limit, keep_junk = (meta.get(k) for k in ("counts_only", "limit", "keep_junk"))
    if type(counts_only) is not bool or type(keep_junk) is not bool or type(limit) is not int or limit < 0:
        raise ValueError("missing or invalid retrieval settings")
    return {"counts_only": counts_only, "limit": 0 if counts_only else limit, "keep_junk": keep_junk}


def retry_lineage(runs_dir, parent_id, *, queries, definitions, settings):
    """Return the verified search root and its exploratory designation."""
    root, pilot, _ = _verified_retry_lineage(runs_dir, parent_id, queries=queries,
                                            definitions=definitions, settings=settings)
    return root, pilot


def _verified_retry_lineage(runs_dir, parent_id, *, queries, definitions, settings):
    """Count every verified ancestor in the same traversal that proves the root."""
    seen, roots, purposes = set(), set(), set()
    current = parent_id
    while True:
        if (not isinstance(current, str) or not (RUN_ID.fullmatch(current) or _valid_stamp(current))
                or not _valid_stamp(current[:15])):
            raise ValueError("expected a run ID in this project's runs directory")
        if current in seen:
            raise ValueError(f"{current}: cyclic retry lineage")
        seen.add(current)
        run = runs_dir / current
        if runs_dir.is_symlink() or run.is_symlink():
            raise ValueError(f"{current}: retry archive must be inside this project's runs directory")

        def read_evidence(name):
            path = run / name
            try:
                if path.is_symlink():
                    raise ValueError("linked archive evidence")
                if not path.is_file():
                    raise ValueError("missing archive evidence")
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("expected a JSON object")
                return data
            except (OSError, ValueError) as error:
                raise ValueError(f"{current}/{name}: {error}") from error

        if read_evidence("state.json").get("status") != "partial":
            raise ValueError(f"{current}: only a finalized partial run can be retried")
        meta = read_evidence("meta.json")
        if (meta.get("archive_version") != 2 or type(meta.get("junk_count")) is not int
                or meta["junk_count"] < 0):
            raise ValueError(f"{current}: incomplete or unsupported finalized archive metadata")
        if meta.get("run_id") != current:
            raise ValueError(f"{current}: archive identity does not match its directory")
        for field, expected in (("blocks", queries), ("backends", definitions)):
            names = meta.get(field)
            if (not isinstance(names, list) or not all(isinstance(v, str) for v in names)
                    or len(names) != len(expected) or set(names) != set(expected)):
                raise ValueError(f"{current}: retry must select the same {field}")
        if read_evidence("queries.json") != queries:
            raise ValueError(f"{current}: exact queries differ from the requested retry")
        if read_evidence("backends.json") != definitions:
            raise ValueError(f"{current}: provider definitions differ from the requested retry")
        if retry_settings(meta) != settings:
            raise ValueError(f"{current}: retrieval settings differ from the requested retry")
        exploratory = meta.get("exploratory", False)
        if type(exploratory) is not bool:
            raise ValueError(f"{current}: invalid exploratory designation")
        purposes.add(exploratory)
        root = meta.get("search_id", current if "retry_of" not in meta else None)
        if not isinstance(root, str):
            raise ValueError(f"{current}: missing or invalid retry search ID")
        roots.add(root)
        if "retry_of" not in meta:
            if roots != {current} or len(purposes) != 1:
                raise ValueError(f"{current}: inconsistent search ID or exploratory designation in retry lineage")
            return current, exploratory, len(seen)
        current = meta["retry_of"]


def _source_identity() -> dict:
    """Fingerprint the installed runtime, including local edits and standalone copies."""
    source = {}
    files = []
    digest = hashlib.sha256()
    try:
        for module in ("librarian", "project", "report", "render", "i18n", "journals", "wos_manual",
                       "librarian_audit", "review_decisions", "report_archive", "citation_search", "pdf_downloads",
                       "bibliography", "provider_contacts", "doi_verification", "screening_assistance"):
            path = Path(__file__) if module == "librarian" else HERE / (module + ".py")
            files.append(path.name)
            if path.is_file():
                digest.update(module.encode("ascii") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
        source["source_sha256"] = digest.hexdigest()
    except OSError:
        pass  # An unavailable source fingerprint must not prevent finalizing the acquired data.
    if (HERE / ".git").exists():
        try:
            result = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--verify", "HEAD"],
                                    capture_output=True, text=True, timeout=2)
            if result.returncode == 0 and re.fullmatch(r"[0-9a-f]{40,64}", result.stdout.strip()):
                source["source_revision"] = result.stdout.strip()
                changes = subprocess.run(["git", "-C", str(HERE), "status", "--porcelain=v1",
                                          "--untracked-files=all", "--", *files], capture_output=True, timeout=2)
                if changes.returncode == 0:
                    source["source_dirty"] = bool(changes.stdout.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
    return source


def run_meta(stamp: str, args, backends: list, t_start: float, interrupted: bool,
             run_id: str = "", definitions=None, source=None) -> dict:
    """Everything report.py needs to describe the run that is not in the
    counts/records themselves."""
    if definitions is None:
        _ensure_backends()
    cfg = {}
    for b in backends:
        e = definitions[b] if definitions is not None else _archived_backend(BACKENDS_CFG.get(b, {}), b)
        auth = e.get("auth") or {}
        cfg[b] = {"url": e.get("request", {}).get("url", "(driver: %s)" % e.get("driver", "?")),
                  "auth": auth.get("env", "none"),
                  "paging": e.get("request", {}).get("paging", {}).get("style", "-")}
    return {"version": VERSION, **(_source_identity() if source is None else source), "stamp": stamp, "run_id": run_id or stamp,
            "started": time.strftime("%Y-%m-%d %H:%M:%S", time.strptime(stamp, "%Y%m%dT%H%M%S")),
            "duration_s": round(time.time() - t_start, 1),
            "query_file": query_file_label(),
            "blocks": list(args.blocks), "backends": list(backends),
            "counts_only": bool(args.counts_only), "limit": args.limit, "timeout": getattr(args, "timeout", TIMEOUT),
            "exploratory": getattr(args, "exploratory", False),
            "pdf_blocks": list(getattr(args, "pdf_blocks", None) or args.blocks) if args.pdfs else [],
            "keep_junk": bool(args.keep_junk), "pdfs": bool(args.pdfs),
            "interrupted": interrupted, "backend_config": cfg, "backend_config_file": "backends.json",
            "outdir": str(OUTDIR),
            "environment": {"python": sys.version.split()[0],
                            "platform": f"{sys.platform}"}}


# ---------------------------------------------------------------------------
# Diagnosis: turn a run's counts and failures into plain statements about what
# went wrong and what to do next.
# ---------------------------------------------------------------------------
# Four questions a user cannot answer from a counts table alone, and the run
# has the data for all four:
#   "is my VPN off?"            every call to one backend refused with 401/403
#   "did a database break?"     it answered before (counts_history) and does not now
#   "is it silently ignoring me?"  0 hits on every block while others found records
#   "is my vocabulary wrong?"   0 hits on several databases that answered the
#                               other blocks of the same run
# The renderers live elsewhere: librarian.py prints these in English (its logs
# are never translated), report.py translates them into the report language.
# Both call this one function, so the rules exist once.

INSTITUTIONAL_ACCESS_HINT = ("Check your API key and institutional entitlement. If your institution "
                             "requires on-campus access, connect its VPN and retry.")


DIAG_CAUSE_TEXT = {
    "auth": "refused as unauthorised (HTTP {code})",
    "rate": "rate-limited (HTTP {code})",
    "query": "rejected as a malformed query (HTTP {code})",
    "server": "failed on the database's side (HTTP {code})",
    "network": "unreachable (network or timeout)",
    "config": "not configured",
    "other": "failed",
}


def _history_source(run):
    # The standalone search script can also compare archived counts.
    order, exploratory, retry = "", None, None
    if run.is_symlink() or run.parent.is_symlink():
        return order, exploratory, retry
    for name, fields in (("meta.json", ("recorded_at", "recorded_local", "started")), ("state.json", ("started",))):
        path = run / name
        if path.is_symlink():
            continue
        try:
            source = json.loads(path.read_bytes())
            if not isinstance(source, dict):
                raise ValueError("expected a JSON object")
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as error:
            print(f"Acquisition clock evidence unavailable for {path}: {error}", file=sys.stderr)
            continue
        if type(source.get("exploratory")) is bool:
            exploratory = source["exploratory"]
        if isinstance(source.get("retry_of"), str):
            retry = source["retry_of"]
        for field in fields:
            stamp = source.get(field)
            if not order and isinstance(stamp, str):
                try:
                    at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    if at.tzinfo is not None:
                        order = at.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
                except (ValueError, OverflowError):
                    continue
    return order, exploratory, retry


def _wall_key(ident):
    stamp = ident.partition("-")[0]
    return datetime.strptime(stamp, "%Y%m%dT%H%M%S").isoformat() if _valid_stamp(stamp) else stamp


def dated_history(run, rows):
    """Attach acquisition starts for display/comparison without changing the counts CSV."""
    sources = {}
    for ident in {r.get("run_id") or r["timestamp"] for r in rows or []} | {run.name}:
        if RUN_ID.fullmatch(ident) or _valid_stamp(ident):
            sources[ident] = _history_source(run.parent / ident)
    current = sources.get(run.name, ("", None, None))[0]
    current_key = current or _wall_key(run.name)
    result = []
    for row in rows or []:
        ident = row.get("run_id") or row["timestamp"]
        prior, pilot, retry = sources.get(ident, ("", None, None))
        prior_key = prior or _wall_key(row["timestamp"])
        earlier = prior_key < current_key
        uncertain = False
        if bool(current) != bool(prior) and _valid_stamp(run.name[:15]):
            # For a missing offset the true instant is within 24 hours of the
            # original wall reading. Do not count an overlapping pair as earlier.
            distance = datetime.fromisoformat(current_key) - datetime.fromisoformat(prior_key)
            uncertain = abs(distance.total_seconds()) < 86400
            earlier = distance.total_seconds() >= 86400
        result.append(dict(row, acquisition_order=prior_key, earlier=earlier, comparison_run=run.name,
                           known_instant=bool(prior), uncertain_order=uncertain,
                           exploratory=pilot, retry_of=retry))
    return result


def _history_before(row, ident):
    if row.get("comparison_run") == ident:
        return row["earlier"]
    return row["timestamp"] < ident.partition("-")[0]


def _history_order(row):
    return row.get("acquisition_order") or _wall_key(row["timestamp"]), row.get("run_id") or row["timestamp"]


def _prev_counts(history: list, stamp: str) -> tuple:
    """({backend: hits}, stamp) of the most recent earlier run in
    counts_history.csv, or ({}, "") when there is no earlier run."""
    cutoff = stamp.partition("-")[0]
    rows = [r for r in history if r.get("timestamp") and (not cutoff or _history_before(r, stamp))]
    if not rows:
        return {}, ""
    last = _history_order(max(rows, key=_history_order))[1]
    prev: dict = {}
    for r in rows:
        if (r.get("run_id") or r["timestamp"]) != last:
            continue
        try:
            n = int(r.get("count"))
        except (TypeError, ValueError):
            continue                       # an earlier "ERR" is not a hit count
        prev[r["backend"]] = prev.get(r["backend"], 0) + n
    return prev, last


def _comparison_requests(run):
    try:
        definitions = json.loads((run / "backends.json").read_text(encoding="utf-8"))
        if not isinstance(definitions, dict):
            return {}
    except (OSError, ValueError):
        return {}
    requests = {}
    for backend, entry in definitions.items():
        if not isinstance(entry, dict):
            continue
        request = entry.get("request")
        if (not entry.get("driver") and isinstance(request, dict) and isinstance(request.get("params"), dict)
                and isinstance(request.get("url"), str) and request["url"]):
            auth = entry.get("auth") or {}
            if isinstance(auth, dict):
                signature = (request, {key: value for key, value in auth.items() if key != "hint"})
                if "[redacted]" not in json.dumps(signature):
                    requests[backend] = signature
        elif entry.get("driver") == "arxiv":
            # A compiled driver chooses its own endpoint and static parameters.
            try:
                path = run / "meta.json"
                if not path.exists():
                    path = run / "state.json"
                meta = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            if isinstance(meta, dict) and meta.get("source_sha256"):
                requests[backend] = ("arxiv", meta["source_sha256"])
    return requests


def _comparison_purpose(run):
    purposes = []
    for name in ("state.json", "meta.json"):
        try:
            data = json.loads((run / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if "exploratory" in data:
            if type(data["exploratory"]) is not bool:
                return None
            purposes.append(data["exploratory"])
    return purposes[0] if purposes and len(set(purposes)) == 1 else None


def comparable_history(run, history, queries, exploratory):
    """Compare only queries with the same evidenced request and formal/pilot scope."""
    purpose = _comparison_purpose(run)
    if purpose is None or exploratory is not None and exploratory is not purpose:
        return []
    current = _comparison_requests(run)
    if history and history[0].get("comparison_run") != run.name:
        history = dated_history(run, history)
    archives = {}
    result = []
    for row in history or []:
        ident = row.get("run_id") or row["timestamp"]
        if not (RUN_ID.fullmatch(ident) or _valid_stamp(ident)) or ident == run.name:
            continue
        previous = run.parent / ident
        if ident not in archives:
            try:
                saved = json.loads((previous / "queries.json").read_text(encoding="utf-8"))
                compatible = _comparison_purpose(previous) is purpose
                archives[ident] = (saved, _comparison_requests(previous)) if compatible and isinstance(saved, dict) else ({}, {})
            except (OSError, ValueError):
                archives[ident] = {}, {}
        block, backend = row["block"], row["backend"]
        prior_queries, prior_requests = archives[ident]
        prior = prior_queries.get(block)
        query = queries.get(block, {}).get(backend)
        matched = (isinstance(prior, dict) and isinstance(query, str) and prior.get(backend) == query
                   and backend in current and current[backend] == prior_requests.get(backend))
        result.append(dict(row, comparable=matched))
    return result


def diagnose(counts: dict, errors: dict, backends: list, blocks: list,
             cfg: dict | None = None, history: list | None = None,
             stamp: str = "") -> list[dict]:
    """-> a list of findings, each a dict with `kind` and the fields its
    message needs. Pure: no I/O, no network, so both renderers and the test
    suite can call it with plain dictionaries.

    kinds: backend_failed (cause=auth|rate|query|server|network|config|other),
           regression, silent_zero, vocabulary."""
    cfg = DEFAULT_BACKENDS if cfg is None else cfg
    blocks = [n for n in blocks if n in counts]
    db = [b for b in backends if not str(b).startswith("manual:")]
    disputed = {(n, b) for n in blocks for b, error in (errors.get(n) or {}).items()
                if error and error.get("kind") == "count_mismatch"}
    out: list[dict] = []

    def hint(b):
        entry = cfg.get(b) or {}
        value = (entry.get("auth") or {}).get("hint", "")
        return _redact(value, _provider_secrets(entry, b), templates=True) if value else ""

    def val(n, b):
        return (counts.get(n) or {}).get(b)

    def num(n, b):
        v = val(n, b)
        return v if isinstance(v, int) and (n, b) not in disputed else None

    # --- failures, grouped per backend so one outage is one message ---------
    failed_all = set()
    for b in db:
        bad = []
        for n in blocks:
            error = (errors.get(n) or {}).get(b) or {}
            if error.get("kind") in ("interrupted", "not_attempted", "unknown_stage") or (
                    error and (n, b) not in disputed and (isinstance(val(n, b), int) or error.get("retrieved"))):
                out.append({"kind": "call_stage", "block": n, "backend": b, "cause": error.get("kind"),
                            "retrieved": error.get("retrieved", 0), "message": error.get("message", "")})
                continue
            if (n, b) not in disputed and error.get("kind") != "repeated_page" and (val(n, b) == "ERR" or error):
                bad.append((n, error))
        if not bad:
            continue
        causes = [e.get("kind") or "other" for _n, e in bad]
        cause = max(set(causes), key=causes.count)          # the dominant one
        code = next((e.get("code") for _n, e in bad if e.get("code")), None)
        if len(bad) == len(blocks):
            failed_all.add(b)
        out.append({"kind": "backend_failed", "backend": b, "cause": cause, "code": code,
                    "blocks": [n for n, _e in bad], "n_failed": len(bad), "n_total": len(blocks),
                    "all_failed": len(bad) == len(blocks), "hint": hint(b) if cause in ("auth", "config") else "",
                    "message": next((e.get("message", "") for _n, e in bad if e.get("message")), "")})

    # --- a backend that used to answer and does not any more ---------------
    for block in blocks:
        for backend in db:
            if num(block, backend) != 0:
                continue
            earlier = [r for r in history or [] if r.get("comparable") and r["block"] == block
                       and r["backend"] == backend and _history_before(r, stamp)]
            if earlier:
                last = max(earlier, key=_history_order)
                if str(last.get("count", "")).isdigit() and int(last["count"]) > 0:
                    out.append({"kind": "regression", "backend": backend, "block": block,
                                "prev": int(last["count"]), "when": last.get("run_id") or last["timestamp"]})

    # --- 0 hits everywhere while the others found records ------------------
    best_other = 0
    for b in db:
        best_other = max([best_other] + [v for v in (num(n, b) for n in blocks) if v])
    for b in db:
        got = [num(n, b) for n in blocks]
        if b in failed_all or not got or any(v is None for v in got):
            continue                       # never asked, or asked and errored
        if any(got) or not best_other:
            continue
        out.append({"kind": "silent_zero", "backend": b, "best_other": best_other})

    # --- a block that several healthy databases return exactly 0 for -------
    healthy = [b for b in db if any(num(n, b) for n in blocks)]
    if len(healthy) >= 3:
        for n in blocks:
            zero = [b for b in healthy if num(n, b) == 0]
            if len(zero) < 2 or not any(num(n, b) for b in db):
                continue                   # 1 zero is noise; all-zero is the empty-intersection case
            out.append({"kind": "vocabulary", "block": n, "zero_on": zero,
                        "healthy_max": max(max((num(m, b) or 0) for m in blocks)
                                           for b in zero)})
    return out


def diagnosis_lines(findings: list) -> list[str]:
    """The English rendering, for the console and run.log (never translated --
    runs made in different languages stay greppable together, rule 28)."""
    out = []
    for f in findings:
        if f["kind"] == "backend_failed":
            what = DIAG_CAUSE_TEXT.get(f["cause"], DIAG_CAUSE_TEXT["other"]).format(
                code=f.get("code") or "?")
            scope = ("every call was" if f["all_failed"]
                     else f"{f['n_failed']} of {f['n_total']} calls were")
            line = f"{f['backend']}: {scope} {what}."
            if f["cause"] == "auth":
                line += " This response concerns authorisation, not the query."
                if f["backend"] in ("scopus", "wos"):
                    line += " " + INSTITUTIONAL_ACCESS_HINT
                else:
                    line += " Check the API key and provider entitlement."
            elif f["cause"] == "rate":
                line += (" The database works; the calls came too fast or without a key."
                         " Rerun the affected blocks when it lets you.")
            elif f["cause"] == "query":
                line += (" This engine parsed the generated string and refused it -- check the"
                         " block's synonyms for characters it treats as operators, or --skip it.")
            elif f["cause"] in ("server", "network"):
                line += " Check the database and network connection."
            if f.get("hint"):
                line += f" Hint: {f['hint']}."
            if not f["all_failed"]:
                line += (f" Affected {f['backend']} blocks: {' '.join(f['blocks'])}"
                         f" (rerun: --blocks {' '.join(f['blocks'])} --backends {f['backend']}).")
            out.append(line)
        elif f["kind"] == "call_stage":
            out.append(f"{f['block']} / {f['backend']}: {f['cause']}, {f['retrieved']} retrieved. {f['message']}")
        elif f["kind"] == "regression":
            out.append(f"{f['block']} / {f['backend']}: the same query returned {f['prev']:,} hits "
                       f"in {f['when']} and 0 in this run.")
        elif f["kind"] == "silent_zero":
            out.append(
                f"{f['backend']} returned 0 hits on every block while other databases found up "
                f"to {f['best_other']:,}. Either it does not index this subject at all, or it "
                f"ignored the query silently -- check one block by hand in its web interface "
                f"before reporting its zero as evidence.")
        elif f["kind"] == "vocabulary":
            out.append(
                f"Block {f['block']}: exactly 0 hits on {', '.join(f['zero_on'])} -- databases "
                f"that answered other blocks of this run (up to {f['healthy_max']:,} hits). "
                f"Independent indexes returning zero point at the vocabulary, not at an empty "
                f"field: one synonym group probably holds no term these databases use. Drop one "
                f"group at a time and rerun the block before reading this as a gap.")
    return out


# ---------------------------------------------------------------------------

def _unique_records(everything, run, started, _project, *, legacy_bibliography=False):
    uniq = []
    if everything:
        if _project:                                  # one dedup rule for runs and projects
            uniq = _project.merge(everything, legacy_bibliography=legacy_bibliography)
        else:
            by_key = {}
            for r in sorted(everything, key=lambda x: x["cited_by"] if x.get("cited_by") is not None else -1,
                            reverse=True):
                key = r["doi"].casefold()
                title = " ".join(r["title"].casefold().split())
                authors = tuple(" ".join(a.casefold().split()) for a in r["authors"] if a.strip())
                if not key:
                    if (title and re.fullmatch(r"\d{4}", r["year"]) and authors
                            and not any("[redacted]" in v for v in (title, *authors))):
                        key = (title, r["year"], authors)
                    else:
                        key = r["occurrence_id"]
                if key not in by_key:
                    by_key[key] = dict(r, first_seen=started, found_by=[], blocks=[])
                    if key == r["occurrence_id"]:
                        by_key[key]["match_review"] = "insufficient bibliographic metadata"
                saved = by_key[key]
                source = f"{r['backend']}@{run.name}"
                if source not in saved["found_by"]:
                    saved["found_by"].append(source)
                if r["block"] not in saved["blocks"]:
                    saved["blocks"].append(r["block"])
            uniq = list(by_key.values())
    return uniq


_PROJECT_PROJECTION = "project-merge-v1"
_STANDALONE_PROJECTION = "standalone-v1"


def _recovery_projection(rows, run, started, project, state, original):
    """Check the combined acquisition baseline, after independently verifying any later OA writes."""
    marked = "combined_projection" in state
    profiles = [state["combined_projection"]] if marked else [_STANDALONE_PROJECTION, _PROJECT_PROJECTION]
    if not marked and original is None and project:
        profiles.reverse()  # First publication of this derivative, with no historical bytes to compare.
    for profile in profiles:
        companion = project if profile == _PROJECT_PROJECTION else None
        if profile == _PROJECT_PROJECTION and not callable(getattr(project, "merge", None)):
            raise ValueError("Verifying the project merge projection requires project.py and its bibliography companions")
        try:
            unique = _unique_records(rows, run, started, companion, legacy_bibliography="bibliography_version" not in state)
        except ImportError as error:
            raise ValueError(f"The project merge projection requires the missing companion {error.name}") from error
        if original is None or _page_digest(unique) == _page_digest(original):
            return unique, profile
    raise ValueError("combined records disagree with archived occurrences and verified OA evidence")


def _write_combined(run, uniq):
    if uniq:
        write_csv(uniq, run / "all_records.csv")
        write_ris(uniq, run / "all_records.ris")
        write_bibtex(uniq, run / "all_records.bib")
        write_csl(uniq, run / "all_records.csl.json")
    atomic_json(run / "all_records.json", uniq, indent=1)


def _recovery_json(path, expected, default=None):
    if not path.exists() and default is not None:
        return default
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, expected):
        raise ValueError(f"{path}: unexpected evidence type")
    return data


def _legacy_page_rows(page, definition, available, entry_digests, *, legacy_bibliography=True):
    """Reparse only the supplied provider response. Older checkpoints have no row digest."""
    body = page.get("response")
    if body is None:
        if available == 0 and "repeat_of" not in page:
            return [], None
        raise ValueError("Legacy retrieval page lacks its provider response")
    take = 0 if page.get("repeat_of") else available
    if definition.get("driver") == "arxiv":
        xml = ET.fromstring(body)
        entries = xml.findall(f"{_ATOM}entry")
        total = _reported_total(xml.findtext(f"{_OS}totalResults"))
        rows, problem = _parse_page(enumerate(entries[:take], 1), _arxiv_record)
        digest = _page_digest(_atom_entry_text(entries), archived=True)
    else:
        parse = definition["parse"]
        path = parse["total"]
        total = _reported_total(_extract(body, path["path"] if isinstance(path, dict) else path))
        items = _extract(body, parse["items"])
        if items is None and isinstance(body, dict):
            items = []
        entries = _numbered_entries(items, parse)
        if not isinstance(body, dict) or entries is None:
            raise ValueError("Cannot verify legacy provider response")
        record_id = parse.get("record_id", _WORK_ID_PATHS.get(definition["request"]["url"]))
        rows, problem = _parse_page(entries[:take], _json_record, parse["fields"], record_id, legacy_bibliography)
        digest = _page_digest([item for _, item in entries], archived=True)
    if total != page["reported_hits"]:
        raise ValueError("Legacy response disagrees with checkpoint count")
    if "repeat_of" in page:
        prior = page["repeat_of"]
        if type(prior) is not int or digest is None or entry_digests.get(prior) != digest:
            raise ValueError("Legacy repeated page disagrees with the cited earlier entries")
        problem = f"Page repeats page {page['repeat_of']}."
    entry_digests[page["page"]] = digest
    error = ProviderPage(total, rows, body, problem, len(entries), repeat_of=page.get("repeat_of")).failure()
    return rows, {"kind": error.kind, "message": str(error)} if error else None


def _recovery_call(run, state, block, backend, definition, started, limit):
    stem = f"{block}_{backend}"
    kept, dropped = [], []
    total, page_error = None, None
    entry_digests = {}
    index = 0
    for index, path in enumerate(sorted((run / "pages" / stem).glob("*.json")), 1):
        page = _recovery_json(path, dict)
        if (path.name != f"{index:06d}.json" or page.get("block") != block or page.get("backend") != backend
                or type(page.get("page")) is not int or page["page"] != index or page_error):
            raise ValueError(f"{path}: inconsistent page identity or sequence")
        hits = page["reported_hits"]
        if hits is not None and (type(hits) is not int or hits < 0):
            raise ValueError(f"{path}: invalid hit count")
        if total is None:
            total = hits
        offset = len(kept) + len(dropped)
        if state.get("writer_protocol"):
            digest = page.pop("sha256", None)
            if digest != _page_digest(page).hex() or not isinstance(page.get("rows"), list):
                raise ValueError(f"{path}: checkpoint integrity failed")
            rows = page["rows"]
            page_error = page.get("error")
        else:
            rows, page_error = _legacy_page_rows(page, definition, limit - offset, entry_digests,
                                                 legacy_bibliography="bibliography_version" not in state)
        if len(rows) > limit - offset:
            raise ValueError(f"{path}: persisted rows exceed the requested limit")
        for ordinal, row in enumerate(rows, offset):
            _require_reference(row)
            identity = dict(member=run.name, block=block, backend=backend, member_date=started,
                            occurrence_id=f"{run.name}/{stem}/{ordinal}")
            if state.get("writer_protocol") and any(row.get(k) != v for k, v in identity.items()):
                raise ValueError(f"{path}: inconsistent record identity")
            row.update(identity)
            (kept if state["keep_junk"] or not is_junk(row) else dropped).append(row)
    return total, kept, dropped, page_error, index


def _recover_run(outdir, args, project):
    ident = args.recover_run
    if not RUN_ID.fullmatch(ident) or not _valid_stamp(ident[:15]):
        raise ValueError("expected a run ID in this project's runs directory")
    run = outdir / "runs" / ident
    if any(p.is_symlink() for p in (run, run.parent, run / "state.json", run / "writer.lock", run / "all_records.lock")):
        raise ValueError("linked run directory, state or lock")
    who, reason = _operator(args)
    initial = _recovery_json(run / "state.json", dict)
    if (initial.get("status") == "running" and "writer_protocol" not in initial
            and not (args.confirm_stopped and who and reason)):
        raise ValueError("Stop the legacy worker and attest with --confirm-stopped --who NAME --reason TEXT")
    # Older OA writers hold only the combined-records lock. Keep both locks
    # through publication so no projection can change after validation.
    with _history_lock(run / "writer", blocking=False), _history_lock(run / "all_records.json", blocking=False):
        state = _recovery_json(run / "state.json", dict)
        if state.get("run_id") != ident:
            raise ValueError("state identity disagrees with archive directory")
        protocol = state.get("writer_protocol")
        if "writer_protocol" in state and (type(protocol) is not int or protocol != 1):
            raise ValueError("unsupported writer protocol")
        if state.get("status") not in ("running", "partial", "complete"):
            raise ValueError("unsupported archive state")
        if state["status"] == "running" and not protocol and not (args.confirm_stopped and who and reason):
            raise ValueError("Stop the legacy worker and attest with --confirm-stopped --who NAME --reason TEXT")
        if any(path.is_symlink() for path in run.rglob("*")):
            raise ValueError("linked archive evidence")
        _finalize_recovery(run, state, project, who, reason, not protocol)
        return _publish_or_report(run)


def _prior_oa_observations(run, targets, files, saved_rows):
    """The first protocol-1 writer committed whole record files before its OA summary."""
    observations = {}
    cache = None
    last_changed = None
    for stem, group in files.items():
        persisted = saved_rows[stem]
        for original, saved in zip(group, persisted):
            if _page_digest(original) == _page_digest(saved):
                continue
            if original["block"] not in targets or len(group) != len(persisted):
                raise ValueError(f"{stem}: unexpected record change before OA summary")
            if cache is None:
                cache = read_oa_cache(run.parent.parent / "unpaywall_cache.json")
            doi = doi_key(original.get("doi"))
            observation = {k: v for k, v in cache.get(doi, {}).items() if k in _OA_FIELDS}
            if (not doi or not observation or any(not isinstance(v, str) for k, v in observation.items() if k != "is_oa")
                    or _page_digest(dict(original, **observation)) != _page_digest(saved)):
                raise ValueError(f"{stem}: retained record disagrees with its DOI cache")
            observations[doi] = observation
            last_changed = stem
    if last_changed:
        # The old writer replaced full files in acquisition order. Later files
        # may still be unchanged, even if they repeat an already observed DOI.
        for stem, group in files.items():
            for index, original in enumerate(group):
                observation = observations.get(doi_key(original.get("doi")))
                if original["block"] in targets and observation:
                    expected = dict(original, **observation)
                    if index >= len(saved_rows[stem]) or _page_digest(saved_rows[stem][index]) != _page_digest(expected):
                        raise ValueError(f"{stem}: inconsistent prior OA file write")
            if stem == last_changed:
                break
    return observations


def _recovery_oa(run, state, previous, files, saved_rows, terminal):
    path = run / "oa.json"
    if not state["pdfs"]:
        if path.exists():
            raise ValueError("OA summary outside the requested search scope")
        return None, set(), {}, False
    saved = _recovery_json(path, dict) if path.exists() or terminal else None
    targets = state.get("pdf_blocks", previous.get("pdf_blocks", (saved or {}).get("blocks")))
    if (not isinstance(targets, list) or not targets or set(targets) - set(state["blocks"])
            or len(set(targets)) != len(targets)):
        raise ValueError("missing or invalid OA target scope")
    pool = {doi_key(r["doi"]) for group in files.values() for r in group if r.get("doi") and r["block"] in targets}
    if saved is None:
        observations = {}
        if state.get("writer_protocol") == 1 and "last_started" not in state and not previous:
            observations = _prior_oa_observations(run, targets, files, saved_rows)
        summary = {"blocks": targets, "dois": len(pool), "open": sum(v["is_oa"] for v in observations.values()),
                   "resolved": len(observations), "observations": observations,
                   "unresolved": {doi: {"kind": "interrupted", "code": None} for doi in sorted(pool - observations.keys())}}
        return summary, set(targets), observations, False

    unresolved, missing = saved.get("unresolved"), saved.get("not_found", {})
    if (saved.get("blocks") != targets or not isinstance(unresolved, dict) or not isinstance(missing, dict)
            or any(type(saved.get(k)) is not int or saved[k] < 0 for k in ("open", "resolved", "dois"))
            or saved["dois"] != len(pool) or set(unresolved) & set(missing)
            or (set(unresolved) | set(missing)) - pool
            or not all(isinstance(value, dict) and isinstance(value.get("kind"), str) and value["kind"]
                       for value in chain(unresolved.values(), missing.values()))
            or any(v.get("kind") != "not_found" or v.get("code") != 404 or not v.get("observed_at")
                   for v in missing.values())):
        raise ValueError("OA summary disagrees with requested scope or observed DOIs")
    keys = pool - set(unresolved) - set(missing)
    legacy = "observations" not in saved
    if legacy and keys:
        # Original writers committed every enriched record before their aggregate
        # summary. Both the record and its independent cached observation must agree.
        cache = read_oa_cache(run.parent.parent / "unpaywall_cache.json")
        observations = {key: {k: cache[key][k] for k in _OA_FIELDS if k in cache[key]} for key in keys if key in cache}
    else:
        observations = saved.get("observations", {})
    if (not isinstance(observations, dict) or set(observations) != keys or len(keys) != saved["resolved"]
            or any(not isinstance(v, dict) or type(v.get("is_oa")) is not bool or set(v) - set(_OA_FIELDS)
                   or any(not isinstance(v[k], str) for k in v if k != "is_oa") for v in observations.values())
            or sum(int(v["is_oa"]) for v in observations.values()) != saved["open"]):
        raise ValueError("OA observations disagree with the archived summary")
    return saved, set(targets), observations, legacy


def _verify_posthoc_oa(run, projections, combined_target):
    """Verify every current OA projection against acquisition and all completed writes to that target."""
    root = run.parent.parent
    receipts = defaultdict(dict)
    if (root / "audit" / "events").is_dir():
        try:
            import librarian_audit as audit
        except ImportError as exc:
            raise ValueError("Independent OA enrichment requires its audit evidence") from exc
        for event in audit.stored_events(root, groups=("events",)):
            target = event["target"]
            if (event["action"] != "oa_enrichment" or target not in projections
                    or event.get("status") not in (None, "applied")):
                continue
            evidence = event.get("evidence")
            after = event["after"]
            if (not isinstance(evidence, dict) or evidence.get("member") != run.name
                    or evidence.get("provider") != "Unpaywall" or not isinstance(after, str)
                    or after in receipts[target]):
                raise ValueError(f"{target}: unsupported or ambiguous OA enrichment")
            receipts[target][after] = event["before"]
    cache = read_oa_cache(root / "unpaywall_cache.json") if receipts else {}
    observations = {}

    def blob(key):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
            raise ValueError("invalid OA evidence digest")
        path = root / "audit" / "blobs" / key
        if any(p.is_symlink() for p in (path, path.parent, path.parent.parent)):
            raise ValueError("linked OA evidence")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != key:
            raise ValueError(f"{path}: OA evidence checksum mismatch")
        rows = json.loads(data)
        if not isinstance(rows, list):
            raise ValueError(f"{path}: invalid OA evidence")
        return rows

    for target, (expected, current) in projections.items():
        chain = receipts.get(target)
        if not chain:
            if target == combined_target:
                projections[target] = current, current
            elif _page_digest(expected) != _page_digest(current):
                raise ValueError(f"{target}: changes lack completed OA enrichment evidence")
            continue
        digest = hashlib.sha256((root / target).read_bytes()).hexdigest()
        while chain:
            if digest not in chain:
                raise ValueError(f"{target}: current version disagrees with completed OA receipts")
            prior = chain.pop(digest)
            before, after = blob(prior), blob(digest)
            if len(before) != len(after):
                raise ValueError(f"{target}: OA receipt changed the number of records")
            for old, new in zip(before, after):
                if _page_digest(old) == _page_digest(new):
                    continue
                key = doi_key(old.get("doi"))
                observation = cache.get(key) if key and "is_oa" not in old else None
                if not observation:
                    raise ValueError(f"{target}: unsupported cached observation")
                fields = {k: observation[k] for k in _OA_FIELDS if k in observation}
                if (any(not isinstance(v, str) for k, v in fields.items() if k != "is_oa")
                        or _page_digest(dict(old, **fields)) != _page_digest(new)):
                    raise ValueError(f"{target}: OA receipt disagrees with its DOI or cache")
                observations[key] = fields
            digest = prior
        if target == combined_target:
            projections[target] = before, current
        elif _page_digest(before) != _page_digest(expected):
            raise ValueError(f"{target}: OA receipt chain disagrees with acquisition")

    # oa_pass enriches every eligible occurrence and the combined bibliography.
    # A crash between versioned writes can leave one target on an older snapshot.
    if observations:
        for target, (expected, current) in projections.items():
            for original, saved in zip(expected, current):
                observation = observations.get(doi_key(original.get("doi")))
                if (observation and "is_oa" not in original
                        and _page_digest(dict(original, **observation)) != _page_digest(saved)):
                    raise ValueError(f"{target}: incomplete post-hoc OA enrichment")
    return projections[combined_target][0]


_MAX_RECOVERY_META = 16 * 1024 * 1024


def _recovery_target(state, previous_bytes):
    """Read an immutable publication target and locate the interrupted metadata replacement."""
    intent = state["recovery_projection"]
    if not isinstance(intent, dict):
        raise ValueError("invalid recovery projection checkpoint")
    version = intent.get("version")
    fields = {"version", "profile", "before", "after"}
    if version == 2:
        fields.add("meta_b64")
    if (state["status"] != "running" or "combined_projection" in state or set(intent) != fields
            or type(version) is not int or version not in (1, 2)
            or intent["profile"] not in (_PROJECT_PROJECTION, _STANDALONE_PROJECTION)):
        raise ValueError("invalid recovery projection checkpoint")
    for field in ("before", "after"):
        value = intent[field]
        if field == "before" and value is None:
            continue
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("invalid recovery metadata digest")
    digest = hashlib.sha256(previous_bytes).hexdigest() if previous_bytes is not None else None
    written = digest == intent["after"]
    if not written and digest != intent["before"]:
        raise ValueError("finalization metadata disagree with recovery checkpoint")
    if version == 1:
        if not written:
            raise ValueError("version-1 recovery checkpoint lacks the intended metadata bytes")
        encoded = previous_bytes
    else:
        payload = intent["meta_b64"]
        if not isinstance(payload, str) or len(payload) > 4 * ((_MAX_RECOVERY_META + 2) // 3):
            raise ValueError("invalid recovery metadata payload")
        encoded = base64.b64decode(payload, validate=True)
        if (len(encoded) > _MAX_RECOVERY_META or base64.b64encode(encoded).decode("ascii") != payload
                or hashlib.sha256(encoded).hexdigest() != intent["after"]):
            raise ValueError("recovery metadata payload disagrees with checkpoint")
    target = json.loads(encoded.decode("utf-8"))
    newline = "\r\n" if b"\r\n" in encoded else "\n"
    if json.dumps(target, ensure_ascii=False, indent=2).replace("\n", newline).encode("utf-8") != encoded:
        raise ValueError("recovery payload is not the exact output of the metadata writer")
    receipt = target.get("recovery") if isinstance(target, dict) else None
    confirmed = not state.get("writer_protocol")
    if (not isinstance(receipt, dict) or target.get("combined_projection") != intent["profile"]
            or receipt.get("combined_projection") != intent["profile"]
            or receipt.get("confirmed_stopped") is not confirmed
            or any(k not in receipt or receipt[k] is not None and not isinstance(receipt[k], str)
                   for k in ("who", "reason")) or not isinstance(receipt.get("at"), str)
            or datetime.fromisoformat(receipt["at"]).tzinfo is None):
        raise ValueError("invalid recovery attribution in planned metadata")
    return encoded, target, written


def _publish_recovery_bytes(path, encoded):
    # Keep the original writer's line endings when recovery moves between hosts.
    tmp = path.with_name(f".{path.name}-{uuid.uuid4()}.tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _validate_recovery_meta(run, state, meta, terminal):
    if "recovery_projection" in meta:
        raise ValueError("running recovery checkpoint present in finalized metadata")
    for source in (state, meta):
        recovery = source.get("recovery") or {}
        if "combined_projection" in recovery and recovery["combined_projection"] != source.get("combined_projection"):
            raise ValueError("recovery-selected projection disagrees with archive")
    if "recorded_local" in state:
        try:
            local = datetime.fromisoformat(state["recorded_local"])
            start = datetime.fromisoformat(state["started"])
        except (TypeError, ValueError) as error:
            raise ValueError("invalid acquisition clock evidence") from error
        if (local.tzinfo is None or start.tzinfo is None or local != start
                or local.strftime("%Y%m%dT%H%M%S") != run.name[:15]):
            raise ValueError("original local acquisition clock disagrees with run identity or start instant")
    if not meta and not terminal:
        return
    local_start = datetime.strptime(run.name[:15], "%Y%m%dT%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    if (meta.get("started") != local_start or meta.get("run_id") != run.name or meta.get("stamp") != run.name[:15] or meta.get("archive_version") != 2
            or meta.get("status") not in ("complete", "partial") or meta.get("recorded_at") != state["started"]
            or terminal and any(meta.get(k) != state.get(k) for k in ("status", "finished", "recovery"))):
        raise ValueError("finalization identity or chronology disagrees with state")
    # State.started is UTC. Meta.started is the original local timestamp. A running
    # marker may legitimately lack the final status/time and recovery attribution.
    shared = (state.keys() & meta.keys()) - {"inputs", "started", "status", "finished", "recovery"}
    provenance = {"recorded_local", "combined_projection", "bibliography_version", "who", "reason", "search_id", "retry_of", "run_id", "blocks", "backends",
                  "limit", "counts_only", "exploratory", "keep_junk", "pdfs"}
    for field in shared | provenance:
        if field in state or field in meta:
            if field not in state or field not in meta or _page_digest(state[field]) != _page_digest(meta[field]):
                raise ValueError(f"finalization disagrees with original {field}")


def _started_calls(state, order):
    if not state.get("writer_protocol") or "last_started" not in state:
        return None
    last = state["last_started"]
    if last is None:
        return set()
    if not isinstance(last, list) or tuple(last) not in order:
        raise ValueError("invalid last-started call")
    return set(order[:order.index(tuple(last)) + 1])


def _missing_call_error(started, pair, received, has_page):
    if started is not None and pair not in started:
        return {"kind": "not_attempted", "message": "No call was started for this selection.", "retrieved": 0}
    attempted = has_page or started is not None
    return {"kind": "interrupted" if attempted else "unknown_stage", "retrieved": received,
            "message": ("Call started, but completion was not recorded." if attempted else
                        "No saved evidence establishes whether this call started.")}


def _check_call_outcome(stem, call, entry, limits, backend, limit, hits, received, retained, error):
    figures = {"reported_hits": hits, "retrieved": received, "retained": retained, "requested_limit": limit}
    if (not isinstance(call, dict) or any(k not in call or _page_digest(call[k]) != _page_digest(v)
                                           for k, v in figures.items()) or not error and hits is None):
        raise ValueError(f"{stem}: saved outcome disagrees with page evidence")
    if "hit_count_kind" in call and (call["hit_count_kind"] != "estimate" or entry.get("hit_count_kind") != "estimate"):
        raise ValueError(f"{stem}: call hit classification disagrees with archived provider")
    # Earlier writers did not implement estimates. Only an explicitly classified
    # call can use the estimated-provider stopping rules.
    definition = dict(entry, hit_count_kind=call.get("hit_count_kind"))
    expected = _outcome(definition, limit, hits, received, retained, error)
    reasons = {expected["stop_reason"]}
    if error and expected["stop_reason"] in ("repeated_token", "provider_limit", "unknown_stage"):
        reasons.add("incomplete")  # older failure vocabulary
    if (call.get("stop_reason") not in reasons or "ordering" in call and call["ordering"] != expected["ordering"]
            or backend in limits and "effective_limit" in call
            and _page_digest(call["effective_limit"]) != _page_digest(limits[backend])):
        raise ValueError(f"{stem}: saved call semantics disagree with archived evidence")


def _finalize_recovery(run, state, project, who, reason, confirmed):
    """Validate all source checkpoints and existing derivatives before publishing any recovery output."""
    if "bibliography_version" in state and (type(state["bibliography_version"]) is not int
                                             or state["bibliography_version"] != 2):
        raise ValueError("unsupported bibliography version in archive")
    if "combined_projection" in state and state["combined_projection"] not in (_PROJECT_PROJECTION, _STANDALONE_PROJECTION):
        raise ValueError("unsupported combined projection in archive")
    terminal = state["status"] in ("partial", "complete")
    limit = retry_settings(state)["limit"]
    blocks, backends = state["blocks"], state["backends"]
    if (not all(isinstance(v, list) and v and all(isinstance(k, str) and k for k in v)
                for v in (blocks, backends))
            or not all(type(state.get(k)) is bool for k in ("pdfs", "exploratory"))):
        raise ValueError("invalid archived selection")
    stems = [f"{n}_{b}" for n in blocks for b in backends]
    _portable_names(stems)
    inputs = state.get("inputs", {})
    scope = {}
    for key, names in (("blocks", blocks), ("backends", backends), ("queries", blocks)):
        scope[key] = _recovery_json(run / (key + ".json"), dict, inputs.get(key))
        if (set(scope[key]) != set(names) or not all(isinstance(v, dict) for v in scope[key].values())
                or key in inputs and inputs[key] != scope[key]):
            raise ValueError(f"inconsistent archived {key}")
    if any(set(q) != set(backends) or not all(isinstance(v, str) for v in q.values())
           for q in scope["queries"].values()):
        raise ValueError("invalid archived queries")
    if (any(p.stem not in stems for p in (run / "records").glob("*.json"))
            or any(p.is_dir() and p.name not in stems for p in (run / "pages").glob("*"))):
        raise ValueError("unexpected block/provider evidence")
    started = datetime.strptime(run.name[:15], "%Y%m%dT%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    meta_path = run / "meta.json"
    prior_bytes = meta_path.read_bytes() if meta_path.exists() or terminal else None
    previous = json.loads(prior_bytes.decode("utf-8")) if prior_bytes is not None else {}
    if prior_bytes is not None and (not isinstance(previous, dict) or not previous):
        raise ValueError(f"{meta_path}: invalid finalization metadata")
    pending = state.get("recovery_projection")
    target = encoded = None
    meta_state, meta_written = state, False
    if "recovery_projection" in state:
        encoded, target, meta_written = _recovery_target(state, prior_bytes)
        bound_state = dict(state, combined_projection=pending["profile"])
        _validate_recovery_meta(run, bound_state, target, terminal=False)
        if meta_written:
            meta_state = bound_state
    _validate_recovery_meta(run, meta_state, previous, terminal)
    if meta_written and pending["before"] is None:
        # Reconstruct from the original absent manifest and independent call checkpoints.
        previous = {}
    written = terminal or pending is not None
    old_counts = _recovery_json(run / "counts.json", dict, None if written else {})
    errors = _recovery_json(run / "errors.json", dict, None if written else {})
    saved_calls = _recovery_json(run / "acquisition.json", dict, {})
    final_calls = previous.get("acquisition", {})
    for data in (old_counts, errors, saved_calls, final_calls):
        if set(data) - set(blocks) or any(not isinstance(v, dict) or set(v) - set(backends) for v in data.values()):
            raise ValueError("saved call scope disagrees with selection")
    if written and (set(errors) != set(blocks) or any(
            set(data) != set(blocks) or any(set(data[n]) != set(backends) for n in blocks)
            for data in ((old_counts, final_calls) if previous else (old_counts,)))):
        raise ValueError("terminal archive lacks finalized evidence for every call")
    counts, calls, files, junk = {}, {}, {}, []
    saved_rows = {}
    started_calls = _started_calls(state, [(n, b) for n in blocks for b in backends])
    had_errors = any(errors.values())
    for block in blocks:
        counts[block], calls[block] = {}, {}
        errors.setdefault(block, {})
        for backend in backends:
            stem = f"{block}_{backend}"
            entry = scope["backends"][backend]
            hits, kept, dropped, page_error, page_count = _recovery_call(run, state, block, backend, entry, started, limit)
            count = hits if hits is not None else "ERR"
            if _page_digest(old_counts.get(block, {}).get(backend, count)) != _page_digest(count):
                raise ValueError(f"{stem}: existing count disagrees with page evidence")
            counts[block][backend] = count
            rows = _recovery_json(run / "records" / (stem + ".json"), list, [])
            if len(rows) > len(kept) or written and len(rows) != len(kept):
                raise ValueError(f"{stem}: retained record count disagrees with page evidence")
            saved_rows[stem] = rows
            if kept:
                files[stem] = kept
            junk.extend(dropped)
            received = len(kept) + len(dropped)
            checkpoint_call = saved_calls.get(block, {}).get(backend)
            final_call = final_calls.get(block, {}).get(backend)
            if previous and (not isinstance(final_call, dict) or
                             checkpoint_call is not None and _page_digest(checkpoint_call) != _page_digest(final_call)):
                raise ValueError(f"{stem}: call checkpoint disagrees with finalization metadata")
            call = final_call if previous else checkpoint_call
            error = errors[block].get(backend)
            if error is not None and (not isinstance(error, dict) or not isinstance(error.get("kind"), str)
                                      or error.get("retrieved", received) != received):
                raise ValueError(f"{stem}: invalid saved call failure")
            if started_calls is not None:
                unstarted = (block, backend) not in started_calls
                if (unstarted and (page_count or error and error["kind"] != "not_attempted"
                                   or call and call.get("stop_reason") != "not_attempted")
                        or not unstarted and error and error["kind"] == "not_attempted"):
                    raise ValueError(f"{stem}: saved evidence conflicts with the call start marker")
            if page_error and error and page_error["kind"] != error["kind"]:
                raise ValueError(f"{stem}: call and page errors disagree")
            if call is not None:
                if page_error and not error:
                    raise ValueError(f"{stem}: page failure absent from saved call")
                _check_call_outcome(stem, call, entry, state.get("effective_limits", {}), backend,
                                    limit, hits, received, len(kept), error)
            else:
                if error is None:
                    error = (dict(page_error, retrieved=received) if page_error else
                             _missing_call_error(started_calls, (block, backend), received, page_count))
                    errors[block][backend] = error
                call = _outcome(entry, limit, hits, received, len(kept), error)
                call["effective_limit"] = (state.get("effective_limits") or {}).get(backend)
            calls[block][backend] = call
    old_junk = _recovery_json(run / "junk.json", list, [])
    if old_junk != junk[:len(old_junk)] or written and len(old_junk) != len(junk):
        raise ValueError("venue removals disagree with page evidence")
    if confirmed and not any((run / "pages").glob("*/*.json")) and not had_errors:
        raise ValueError("no legacy page or failed-call evidence to validate")
    rows = [r for group in files.values() for r in group]
    oa, targets, observations, old_oa_order = _recovery_oa(run, state, previous, files, saved_rows, written)
    projections = {}
    for stem, group in files.items():
        for index, observed in enumerate(group):
            key = doi_key(observed.get("doi"))
            enrichment = observations.get(key) if observed["block"] in targets else None
            enriched = dict(observed, **(enrichment or {}))
            old = saved_rows[stem][index] if index < len(saved_rows[stem]) else None
            if not terminal and old is not None and _page_digest(old) != _page_digest(enriched):
                if pending or old_oa_order and enrichment or _page_digest(old) != _page_digest(observed):
                    raise ValueError(f"{stem}: retained record disagrees with the scoped observation")
            if old is None and old_oa_order and enrichment:
                raise ValueError(f"{stem}: missing record for legacy OA summary")
            observed.update(enrichment or {})
        if terminal:
            projections[f"runs/{run.name}/records/{stem}.json"] = group, saved_rows[stem]
    original = None
    combined = run / "all_records.json"
    if written or combined.exists():
        original = _recovery_json(combined, list)
        if terminal:
            target = f"runs/{run.name}/all_records.json"
            projections[target] = None, original
            original = _verify_posthoc_oa(run, projections, target)
    projection_state = dict(state, combined_projection=pending["profile"]) if pending else state
    unique, profile = _recovery_projection(rows, run, started, project, projection_state, original)
    manifest = {stem + ".json": len(group) for stem, group in files.items()}
    if previous.get("status") == "complete" and (any(errors.values()) or oa and oa.get("unresolved")):
        raise ValueError("completed metadata disagrees with failed call evidence")
    if previous and (previous.get("record_files") != manifest or previous.get("junk_count") != len(junk)):
        raise ValueError("finalization record counts disagree with checkpoints")
    for row in read_history(run.parent.parent / "counts_history.csv"):
        if row["run_id"] == run.name and row["count"] != str(counts.get(row["block"], {}).get(row["backend"])):
            raise ValueError("published history disagrees with archived count evidence")
    if terminal:
        return  # Validated final derivatives are immutable; the caller can now publish history.
    receipt = previous.get("recovery") or (target or {}).get("recovery")
    if receipt is None:
        receipt = {"who": who, "reason": reason, "at": datetime.now(timezone.utc).isoformat(),
                   "confirmed_stopped": confirmed}
    final = {k: v for k, v in state.items() if k not in ("inputs", "recovery_projection")}
    bind_recovery = "combined_projection" not in state
    if bind_recovery:
        receipt = dict(receipt, combined_projection=profile)
        final["combined_projection"] = profile
    if previous and previous.get("status") not in ("partial", "complete"):
        raise ValueError("invalid finalization status")
    final.update(status=previous.get("status", "partial"), finished=previous.get("finished", receipt["at"]),
                 recovery=receipt)
    meta = dict(previous, **final)
    meta.update(stamp=run.name[:15], started=started, recorded_at=state["started"],
                interrupted=previous.get("interrupted", True),
                archive_version=2, record_files=manifest, junk_count=len(junk), acquisition=calls,
                checked_repeated_pages=bool(state.get("writer_protocol")))
    if target is not None:
        if _page_digest(meta) != _page_digest(target):
            raise ValueError("reconstructed metadata disagree with immutable recovery target")
        # The intent is committed only after validated derivatives are published.
        if not meta_written:
            _publish_recovery_bytes(meta_path, encoded)
        atomic_json(run / "state.json", final)
        return
    if bind_recovery:
        encoded = json.dumps(meta, ensure_ascii=False, indent=2).replace("\n", os.linesep).encode("utf-8")
        if len(encoded) > _MAX_RECOVERY_META:
            raise ValueError("planned recovery metadata exceed the 16 MiB checkpoint limit")
    for key, value in scope.items():
        if not (run / (key + ".json")).exists():
            atomic_json(run / (key + ".json"), value)
    (run / "ris").mkdir(exist_ok=True)
    for stem, group in files.items():
        atomic_json(run / "records" / (stem + ".json"), group, indent=1)
        write_ris(group, run / "ris" / (stem + ".ris"))
    if junk:
        atomic_json(run / "junk.json", junk, indent=1)
    if oa is not None:
        atomic_json(run / "oa.json", oa)
    atomic_json(run / "counts.json", counts)
    atomic_json(run / "errors.json", errors)
    _write_combined(run, unique)
    if not (run / "run.log").exists():
        (run / "run.log").write_text("Offline recovery after interruption. See meta.json and errors.json.\n",
                                     encoding="utf-8")
    if bind_recovery:
        intent = {"version": 2, "profile": profile,
                  "before": hashlib.sha256(prior_bytes).hexdigest() if prior_bytes is not None else None,
                  "after": hashlib.sha256(encoded).hexdigest(), "meta_b64": base64.b64encode(encoded).decode("ascii")}
        atomic_json(run / "state.json", dict(state, recovery_projection=intent))
        _publish_recovery_bytes(meta_path, encoded)
    else:
        atomic_json(meta_path, meta)
    atomic_json(run / "state.json", final)


def _portable_names(names):
    import unicodedata
    seen = set()
    for name in names:
        key = unicodedata.normalize("NFC", name).casefold()
        if (not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                or name.endswith((".", " ")) or re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                                                            name.split(".")[0].rstrip().upper())
                or len((name + ".json").encode("utf-8")) > 255):
            raise ValueError(f"Invalid portable archive file name {name!r}")
        if key in seen:
            raise ValueError(f"Archive file names must be distinct across filesystems: {name!r}")
        seen.add(key)


def _operator(args):
    try:
        import librarian_audit as audit
    except ImportError:  # A standalone search also archives its operator and reason.
        who = (args.who or os.environ.get("LIBRARIAN_ACTOR", "")).strip() or None
        reason = (args.reason or os.environ.get("LIBRARIAN_REASON", "")).strip() or None
    else:
        who, reason = audit.identity(args)
    return who, reason


def main() -> int:
    token = _invocation_grants.set(frozenset())
    try:
        return _main()
    finally:
        _invocation_grants.reset(token)


def _main() -> int:
    global TIMEOUT, BLOCKS, OUTDIR
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recover-run", metavar="RUN_ID", help="finalize an exited writer’s archive offline")
    ap.add_argument("--confirm-stopped", action="store_true",
                    help="attest that the worker for a legacy running archive exited (requires --who and --reason)")
    ap.add_argument("--publish-history", type=Path, metavar="RUN_DIR",
                    help="publish saved counts from a completed run to its project's history and exit")
    ap.add_argument("--queries", default=None,
                    help="path to the query JSON (default: ./queries.json)")
    ap.add_argument("--credential-host", action="append", type=_credential_grant, default=[], metavar="ENV=ORIGIN",
                    help="grant this invocation access to a credential at an exact HTTP(S) API origin; repeat as needed")
    ap.add_argument("--backends-file", default=None,
                    help="provider overlay for this invocation (default: shared installation backends.json)")
    ap.add_argument("--init-backends", action="store_true",
                    help=f"write defaults to {ROOT / 'backends.json'} (shared by projects using this installation), "
                         "or to the explicit --backends-file path, then exit")
    ap.add_argument("--blocks", nargs="+", action="extend", default=None)
    ap.add_argument("--backends", nargs="+", action="extend", default=None,
                    help="backends to search (default: the approved_backends list in project.json)")
    ap.add_argument("--skip", nargs="+", action="extend", default=[],
                    help="backends to exclude (e.g. --skip arxiv when it is misbehaving)")
    ap.add_argument("--counts-only", action="store_true", help="skip record fetch")
    ap.add_argument("--exploratory", action="store_true",
                    help="archive this pilot search and omit it from formal project totals")
    ap.add_argument("--retry-of", metavar="RUN_ID",
                    help="rerun a finalized partial search in a new archive linked to that attempt")
    ap.add_argument("--limit", type=int, default=300, help="max records per block/backend")
    ap.add_argument("--list", action="store_true", help="show blocks and backend status, then exit")
    ap.add_argument("--selftest", action="store_true",
                    help="probe explicitly selected or project-approved databases; add --pdfs to test Unpaywall")
    ap.add_argument("--timeout", type=int, default=TIMEOUT, help="per-request timeout, seconds")
    ap.add_argument("--pdfs", action="store_true",
                    help="after fetching, look up legal open-access PDFs via Unpaywall")
    ap.add_argument("--pdf-blocks", nargs="+", action="extend", default=[],
                    help="restrict the Unpaywall pass to these blocks (default: all). "
                         "One HTTP call per DOI, so restrict it for big runs.")
    ap.add_argument("--keep-junk", action="store_true",
                    help="retain records from venues normally filtered out (e.g. Zenodo, Figshare, SSRN)")
    ap.add_argument("--report-level", choices=("simple", "intermediate", "full"),
                    default="simple",
                    help="detail of the generated report (default: simple)")
    ap.add_argument("--report-format", nargs="+", default=["md"],
                    choices=("md", "html", "tex", "pdf", "txt"),
                    help="report formats to write (default: md). pdf uses LaTeX/pandoc "
                         "if installed, else a built-in plain-text writer")
    ap.add_argument("--report-lang", default=None, type=_report_lang, metavar="LANG",
                    help="report language: en, pt-BR, es, de, fr (default: project.json "
                         "defaults.lang, else en); logs and console stay English")
    ap.add_argument("--no-report", action="store_true", help="skip report generation")
    ap.add_argument("--version", action="version", version=f"scitech-librarian {VERSION}")
    try:
        import project as _project
        _project.add_common_args(ap, "research directory for lit/ output")
    except ImportError:
        _project = None
        ap.add_argument("--outdir", default=None, help="research directory (default ./lit)")
        ap.add_argument("--who", help="researcher or authorized agent running the search")
        ap.add_argument("--reason", help="reason for this search")
    args = ap.parse_args()
    _invocation_grants.set(frozenset(args.credential_host))

    if args.confirm_stopped and args.recover_run is None:
        ap.error("--confirm-stopped requires --recover-run")
    if args.recover_run is not None:
        if (args.retry_of or args.publish_history or args.selftest or args.list or args.init_backends or
                args.queries or args.backends_file or args.credential_host or args.backends or args.blocks or args.skip or args.pdfs or
                args.pdf_blocks or args.exploratory or args.keep_junk or args.counts_only):
            ap.error("--recover-run uses only archived search settings")
        outdir = Path(args.outdir).resolve() if args.outdir else default_outdir()
        try:
            return _recover_run(outdir, args, _project)
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ET.ParseError) as exc:
            print(f"Cannot recover {args.recover_run}: {exc}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("Recovery interrupted. Repeat --recover-run after the worker exits.", file=sys.stderr)
            return 130
    if args.retry_of is not None and (args.selftest or args.list or args.init_backends or args.publish_history):
        print("--retry-of applies only to an acquisition.", file=sys.stderr)
        return 2
    if args.publish_history is not None:
        return _publish_or_report(args.publish_history.resolve())

    if args.timeout <= 0:
        print("--timeout must be positive", file=sys.stderr)
        return 2
    TIMEOUT = args.timeout
    OUTDIR = Path(args.outdir).resolve() if args.outdir else default_outdir()
    if _project:
        _project.setup_logging("librarian", args, OUTDIR)

    if args.init_backends:
        out = Path(args.backends_file) if args.backends_file else ROOT / "backends.json"
        if out.exists():
            print(f"{out} already exists -- not overwriting.", file=sys.stderr)
            return 2
        out.write_text(json.dumps(DEFAULT_BACKENDS, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        print(f"Wrote {out.resolve()}. " + ("Select this overlay with --backends-file." if args.backends_file else
                                           "Shared by projects using this installation."))
        return 0

    try:
        if args.backends_file is not None or __name__ == "__main__":
            _configure_backends(args.backends_file)
        else:
            _ensure_backends()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"Cannot load provider configuration: {e}", file=sys.stderr)
        return 2
    try:
        BLOCKS = load_blocks(args.queries)
    except (ValueError, OSError) as e:
        print(f"Cannot load queries from {args.queries or 'queries.json'}: {e}", file=sys.stderr)
        return 2

    if Path(QUERY_FILE).name == "queries.example.json":
        print(f"Example query definitions: {query_file_label()}", flush=True)
    if args.list:
        print(f"BLOCKS  (from {query_file_label()}):")
        for n, b in BLOCKS.items():
            print(f"  {n:4s} {b['title']}")
        print("\nBACKENDS:")
        for b, (_, _, k) in BACKENDS.items():
            state = ("ready" if (k is None or os.environ.get(k))
                     else f"MISSING {k} in environment or .env")
            if b in DEFAULT_EXCLUDE:
                state += "  (no Boolean search support)"
            print(f"  {b:16s} {state}")
        print(f"  {'unpaywall (--pdfs)':16s} "
              + ("ready" if contact_for("unpaywall") else "MISSING UNPAYWALL_EMAIL or CONTACT_EMAIL in environment or .env"))
        return 0

    args.blocks = args.blocks or list(BLOCKS)
    selected = args.backends
    manifest = OUTDIR / "project.json"
    if selected is None and manifest.exists():
        try:
            project_settings = json.loads(manifest.read_text(encoding="utf-8"))
            selected = project_settings.get("approved_backends") if isinstance(project_settings, dict) else None
        except (OSError, ValueError) as e:
            print(f"Cannot read approved databases from {manifest}: {e}", file=sys.stderr)
            return 2
    if not isinstance(selected, list) or not selected or not all(isinstance(b, str) for b in selected):
        print("Select the databases with --backends, or set them for this project with "
              "project.py init --backends NAME ... --outdir DIR.", file=sys.stderr)
        return 2
    try:
        for label, values, choices in (("block", args.blocks, BLOCKS), ("backend", selected, BACKENDS),
                                       ("skip backend", args.skip, BACKENDS), ("PDF block", args.pdf_blocks, args.blocks)):
            if len(set(values)) != len(values):
                raise ValueError(f"Duplicate {label} selection: {values}")
            unknown = [v for v in values if v not in choices]
            if unknown:
                raise ValueError(f"Unknown {label}: {unknown}. Available: {', '.join(choices)}")
        backends = [b for b in selected if b not in args.skip]
        if not backends or args.limit < 0:
            raise ValueError("Select at least one database and use a nonnegative --limit.")
        _portable_names([f"{n}_{b}" for n in args.blocks for b in backends])
        if (not args.selftest and not args.queries and not args.exploratory
                and Path(QUERY_FILE).name == "queries.example.json"):
            raise ValueError("Example queries: use --queries FILE explicitly or --exploratory for a pilot.")
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2

    if args.selftest:
        probes = backends
        print("Pinging the selected backends with a trivial query "
              f"(timeout {TIMEOUT}s). This checks keys, entitlement and reachability.\n")
        probe = [["topological insulator"], ["Wilson term"]]
        ok, bad = [], []
        for b, (fn, qgen, keyname) in BACKENDS.items():
            if b not in probes:
                continue
            if keyname and not os.environ.get(keyname):
                print(f"  {b:16s} SKIP     no {keyname} in environment or .env")
                bad.append((b, f"no {keyname}"))
                continue
            print(f"  {b:16s} ...", end="", flush=True)
            t0 = time.time()
            try:
                total, _ = fn(qgen(probe), 0)
                print(f"\r  {b:16s} OK       {total:>8,} hits   ({time.time()-t0:.1f}s)")
                ok.append(b)
            except Exception as e:  # noqa: BLE001
                msg = _redact(str(e), _provider_secrets(BACKENDS_CFG[b], b)).replace("\n", " ")[:150]
                if b in ("scopus", "wos") and getattr(e, "kind", "") == "auth":
                    msg += " " + INSTITUTIONAL_ACCESS_HINT
                print(f"\r  {b:16s} FAIL     {msg}")
                bad.append((b, msg))
        if "openalex" in probes and os.environ.get("OPENALEX_API_KEY"):
            try:
                rl = _json("https://api.openalex.org/rate-limit?api_key="
                           + os.environ["OPENALEX_API_KEY"])
                print(f"  {'openalex key':16s} OK       daily budget: "
                      f"{rl.get('dailyRemainingUsd', rl.get('remaining', '?'))} remaining "
                      f"(resets {rl.get('resetsAt', rl.get('reset', 'midnight UTC'))})")
            except Exception as e:  # noqa: BLE001
                message = _redact(str(e), _provider_secrets(BACKENDS_CFG["openalex"]))[:120]
                print(f"  {'openalex key':16s} FAIL     {message}")
                bad.append(("openalex key", message))
        elif "openalex" in probes:
            print(f"  {'openalex key':16s} none     keyless daily budget; set OPENALEX_API_KEY "
                  f"for cursor pages after page one (https://openalex.org/settings/api)")
        if args.pdfs and contact_for("unpaywall"):
            print(f"  {'unpaywall':16s} ...", end="", flush=True)
            try:
                r = unpaywall("10.1103/PhysRevLett.62.2747")
                print(f"\r  {'unpaywall':16s} OK       is_oa={r.get('is_oa')}")
                ok.append("unpaywall")
            except Exception as e:  # noqa: BLE001
                message = _redact(str(e), tuple(v for v in (CONTACT, contact_for("unpaywall")) if v))[:120]
                print(f"\r  {'unpaywall':16s} FAIL     {message}")
                bad.append(("unpaywall", message))
        elif args.pdfs:
            # every other credential reports itself when it is missing; this one
            # used to stay silent, so --pdfs refused later with no warning here
            print(f"  {'unpaywall':16s} none     no CONTACT_EMAIL in the environment or .env; "
                  f"--pdfs cannot run (any address you can be reached at)")
            bad.append(("unpaywall", "no CONTACT_EMAIL"))
        print(f"\nworking: {', '.join(ok) or 'none'}")
        if bad:
            print("not working:")
            for b, m in bad:
                print(f"  {b}: {m}")
        return 0 if ok and not bad else 1

    args.counts_only = args.counts_only or args.limit == 0
    want = 0 if args.counts_only else args.limit
    queries = {}
    try:
        for n in args.blocks:
            queries[n] = {}
            for b in backends:
                queries[n][b] = BACKENDS[b][1](BLOCKS[n]["groups"], BLOCKS[n])
    except ValueError as exc:
        print(f"Invalid query for block {n!r}, backend {b!r}: {exc}", file=sys.stderr)
        return 2
    definitions = {b: _archived_backend(BACKENDS_CFG[b], b) for b in backends}
    search_id = None
    if args.retry_of is not None:
        try:
            search_id, exploratory = retry_lineage(OUTDIR / "runs", args.retry_of, queries=queries,
                                                   definitions=definitions, settings=retry_settings(vars(args)))
            if args.exploratory and not exploratory:
                raise ValueError("cannot designate a retry of a formal search as exploratory")
            args.exploratory = exploratory
        except ValueError as error:
            print(f"Cannot link retry: {error}", file=sys.stderr)
            if _project:
                _project.close_logging(logging.getLogger("librarian"))
            return 2
    t_start = time.time()
    start = datetime.fromtimestamp(t_start, timezone.utc).astimezone()
    stamp = start.strftime("%Y%m%dT%H%M%S")
    who, reason = _operator(args)
    run = None
    try:
        run = reserve_run(OUTDIR, stamp)
        with _history_lock(run / "writer"):
            return _run_search(run, args, backends, definitions, queries, search_id, t_start, stamp, start,
                               who, reason, want, _project)
    except KeyboardInterrupt:
        print(f"Interrupted. Finalize saved evidence offline with --outdir {OUTDIR} --recover-run {run.name}."
              if run is not None else "Interrupted before reserving a run.", file=sys.stderr)
        return 130
    except OSError as exc:
        print(f"Cannot persist archive under {OUTDIR / 'runs'}: {exc}", file=sys.stderr)
        return 1
    finally:
        if _project:
            _project.close_logging(logging.getLogger("librarian"))


def _run_search(run, args, backends, definitions, queries, search_id, t_start, stamp, start, who, reason, want, _project):
    started = start.strftime("%Y-%m-%d %H:%M:%S")
    state = {"status": "running", "started": start.astimezone(timezone.utc).isoformat(),
             "recorded_local": start.isoformat(),
             "who": who, "reason": reason, "run_id": run.name, "search_id": search_id or run.name,
             "blocks": args.blocks, "backends": backends, "limit": args.limit, "counts_only": args.counts_only,
             "keep_junk": args.keep_junk, "exploratory": args.exploratory, "pdfs": args.pdfs}
    if args.retry_of is not None:
        state["retry_of"] = args.retry_of
    source = _source_identity()
    state.update(source, version=VERSION, writer_protocol=1, bibliography_version=2, last_started=None,
                 combined_projection=_PROJECT_PROJECTION if _project else _STANDALONE_PROJECTION,
                 query_file=query_file_label(), timeout=args.timeout,
                 effective_limits={b: _effective_limit(definitions[b], want) for b in backends},
                 pdf_blocks=list(args.pdf_blocks or args.blocks) if args.pdfs else [],
                 source_selection="explicit" if args.backends else "project")
    inputs = {"queries": queries, "blocks": {n: BLOCKS[n] for n in args.blocks}, "backends": definitions}
    atomic_json(run / "state.json", dict(state, inputs=inputs))
    (run / "records").mkdir()
    (run / "ris").mkdir()
    log_lines, everything, junk_all = [], [], []
    counts = {n: {} for n in args.blocks}
    errors = {n: {} for n in args.blocks}  # block -> backend -> {kind, code, message}

    _audit = logging.getLogger("librarian")

    def log(s=""):
        print(s, flush=True)          # flush: otherwise Windows buffers and it LOOKS hung
        log_lines.append(s)
        for h in _audit.handlers:      # audit file only; the console already has it
            if isinstance(h, logging.FileHandler):
                h.emit(logging.LogRecord("librarian", logging.INFO, "", 0, s, None, None))

    log(f"scitech-librarian run {run.name}")
    if args.retry_of is not None:
        log(f"Retry of {args.retry_of} for search {search_id}.")
    if args.exploratory:
        log("Exploratory search. Project PRISMA totals omit this run.")
    log(f"blocks:   {' '.join(args.blocks)}")
    selection = "explicit one-run selection" if args.backends else "project defaults"
    log(f"backends: {' '.join(backends)} ({selection})")
    log(f"Operator: {who or 'unknown'}. Reason: {reason or 'unknown'}.")
    log(f"mode:     {'counts only' if args.counts_only else f'full fetch (limit {args.limit})'}")

    interrupted = False
    record_files = {}
    acquisition = {n: {} for n in args.blocks}
    for key, value in inputs.items():
        atomic_json(run / (key + ".json"), value)
    for name in args.blocks:
        blk = BLOCKS[name]
        log(f"\n=== Block {name}: {blk['title']}")
        log(f"    ({blk['note']})")
        for bk in backends:
            if interrupted:
                counts[name][bk] = "ERR"
                errors[name][bk] = {"kind": "not_attempted", "code": None,
                                    "message": "Not attempted after interruption", "retrieved": 0}
                acquisition[name][bk] = _outcome(definitions[bk], want, None, 0, 0, errors[name][bk])
                continue
            print(f"    {bk:16s} querying...", end="\r", flush=True)
            state["last_started"] = [name, bk]
            atomic_json(run / "state.json", dict(state, inputs=inputs))
            t0 = time.time()
            kept, retrieved, error = _acquire(run, started, name, bk, queries[name][bk], want,
                                              args.keep_junk, counts, junk_all)
            everything.extend(kept)
            if kept:
                record_files[f"{name}_{bk}.json"] = len(kept)
            if error is not None:
                errors[name][bk] = error
                interrupted = error["kind"] == "interrupted"
                log(f"    {bk:16s} ERROR on page {error['page']} [{error['kind']}]: {error['message']}")
            atomic_json(run / "counts.json", counts)
            atomic_json(run / "errors.json", errors)
            hits = counts[name][bk]
            acquisition[name][bk] = _outcome(definitions[bk], want, hits, retrieved, len(kept), error)
            atomic_json(run / "acquisition.json", acquisition)
            label = f"{hits:,}" if isinstance(hits, int) else "unknown"
            qualifier = "estimated" if definitions[bk].get("hit_count_kind") == "estimate" else "reported"
            log(f"    {bk:16s} {label} {qualifier} hits, {retrieved} retrieved, "
                f"{len(kept)} retained after venue filtering [{time.time()-t0:.1f}s]")
            try:
                time.sleep(0.2)
            except KeyboardInterrupt:
                interrupted = True

    oa_partial = False
    if args.pdfs:
        targets = args.pdf_blocks or args.blocks
        pool = sorted({doi_key(r["doi"]) for r in everything if r["doi"] and r["block"] in targets})
        cache, failures = {}, {}
        cache_error = ""
        if interrupted:
            failures = {d: {"kind": "interrupted", "code": None} for d in pool}
        elif pool and not contact_for("unpaywall"):
            log(f"\nUnpaywall: {NO_CONTACT_MSG}")
            failures = {d: {"kind": "missing_contact", "code": None} for d in pool}
        elif pool:
            log(f"\nUnpaywall: checking {len(pool)} distinct DOIs in blocks {' '.join(targets)}")
            cfile = OUTDIR / "unpaywall_cache.json"
            try:
                cache = unpaywall_cached(pool, cfile, errors=failures,
                                         progress=lambda i, n: print(f"    {i}/{n}", flush=True))
            except KeyboardInterrupt:
                for doi in pool:
                    failures.setdefault(doi, {"kind": "interrupted", "code": None})
            except (ValueError, OSError) as error:
                cache_error = f"{cfile}: {error}"
                log(f"Unpaywall cache unavailable: {cache_error}")
                for doi in pool:
                    failures.setdefault(doi, {"kind": "cache", "code": None})
            interrupted = any(error["kind"] == "interrupted" for error in failures.values())
        observations = {d: {k: cache[d][k] for k in _OA_FIELDS if k in cache[d]} for d in pool if d in cache}
        resolved = list(observations.values())
        not_found = {d: failures.pop(d) for d in list(failures) if failures[d]["kind"] == "not_found"}
        summary = {"observations": observations, "not_found": not_found, "blocks": list(targets), "dois": len(pool), "resolved": len(resolved),
                   "open": sum(r["is_oa"] for r in resolved), "unresolved": failures}
        if cache_error:
            summary["error"] = cache_error
        atomic_json(run / "oa.json", summary)
        groups = defaultdict(list)
        changed = set()
        for row in everything:
            if row["block"] in targets:
                stem = f"{row['block']}_{row['backend']}"
                groups[stem].append(row)
                observation = observations.get(doi_key(row["doi"]))
                if observation is not None:
                    row.update(observation)
                    changed.add(stem)
        for stem in sorted(changed):
            atomic_json(run / "records" / (stem + ".json"), groups[stem], indent=1)
        oa_partial = bool(failures)
        log(f"    {summary['open']} open, {len(resolved)} resolved, "
            f"{len(not_found)} not found (HTTP 404), {len(failures)} unresolved of {len(pool)} DOIs")

    # ---- always persist ----
    atomic_json(run / "counts.json", counts)
    atomic_json(run / "errors.json", errors)

    done = [n for n in args.blocks if not errors[n]]
    hdr = "| Block | " + " | ".join(backends) + " | Title |"
    sep = "|---" * (len(backends) + 2) + "|"
    rows = [f"| {n} | " + " | ".join(str(counts[n].get(b, "-")) for b in backends)
            + f" | {BLOCKS[n]['title']} |" for n in args.blocks]
    table = "\n".join([hdr, sep, *rows])
    (run / "counts.md").write_text(table + "\n", encoding="utf-8")
    log("\n\n" + table)

    # ---- diagnosis: say what went wrong while the numbers are on screen ----
    try:
        hist_rows = read_history(OUTDIR / "counts_history.csv")
    except (OSError, ValueError) as e:
        log(f"Historical comparisons unavailable: {e}")
        hist_rows = []
    hist_rows = comparable_history(run, hist_rows, queries, args.exploratory)
    findings = diagnose(counts, errors, backends, args.blocks, BACKENDS_CFG, hist_rows, run.name)
    if findings:
        log("\nDIAGNOSIS -- read this before the counts")
        for line in diagnosis_lines(findings):
            log("  * " + line)
        log("  (the same findings, in the report language, are in the report's "
            "Diagnostics section)")

    uniq = _unique_records(everything, run, started, _project)
    _write_combined(run, uniq)
    log(f"\n{len(everything) + len(junk_all)} records retrieved, {len(junk_all)} venue removals, "
        f"{len(uniq)} unique retained records")
    negative_citations = Counter((r["block"], r["backend"]) for r in chain(everything, junk_all)
                                 if "reported_cited_by" in r)
    for (block, backend), number in negative_citations.items():
        log(f"    {block}/{backend}: negative citation counts on {number} record(s). "
            "Citations are unknown for those observations. See the archived provider pages.")

    bibliography_issues = Counter()
    for row in chain(everything, junk_all):
        if row.get("year_raw"):
            bibliography_issues[row["block"], row["backend"], "unresolved publication year"] += 1
        for label in row.get("issns") or ([row["issn"]] if row.get("issn") else []):
            problem = _issn_problem(label)
            if problem:
                bibliography_issues[row["block"], row["backend"], problem] += 1
    for (block, backend, problem), number in bibliography_issues.items():
        log(f"    {block}/{backend}: {problem} on {number} supplied value(s). See the archived records.")

    (run / "run.log").write_text("\n".join(log_lines), encoding="utf-8")
    meta = run_meta(stamp, args, backends, t_start, interrupted, run.name, definitions, source)
    partial = interrupted or oa_partial or bool(negative_citations) or any(errors.values())
    state.update(status="partial" if partial else "complete",
                 finished=datetime.fromtimestamp(time.time(), timezone.utc).isoformat())
    meta.update(state, started=started, recorded_at=state["started"], archive_version=2, record_files=record_files,
                junk_count=len(junk_all), acquisition=acquisition, checked_repeated_pages=True)
    atomic_json(run / "meta.json", meta)
    atomic_json(run / "state.json", state)
    status = _publish_or_report(run)
    if partial:
        details = ["errors.json"] if any(errors.values()) else []
        if oa_partial:
            details.append("oa.json")
        details.append("run.log")
        print(f"\nPARTIAL RUN: {len(done)}/{len(args.blocks)} blocks completed without retrieval errors. "
              f"See {', '.join(details)} in {run}.", file=sys.stderr)
        status = 130 if interrupted else 1
    if not args.no_report:
        try:
            import report
            report.write_reports(run, args.report_level, args.report_format,
                                 lang=args.report_lang, who=who, reason=reason)
        except Exception as e:  # noqa: BLE001
            print(f"Report generation failed: {e}. Retry with: python report.py \"{run}\"", file=sys.stderr)
            status = status or 1
    print(f"\nSearch archive: {run}")
    print("Database coverage and query syntax affect reported hits. See queries.json for the exact searches.")
    if _project:
        _project.close_logging(logging.getLogger("librarian"))
    return status


if __name__ == "__main__":
    # Companion scripts import librarian for its version and search configuration.
    sys.modules.setdefault("librarian", sys.modules[__name__])
    sys.exit(main())
