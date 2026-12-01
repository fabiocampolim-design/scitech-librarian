#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
project.py -- the research directory: index, ingest, status.

A research directory (default lit/, --outdir) holds every search a project
makes over time -- automated runs from librarian.py under runs/, records
brought in from outside under manual/ -- plus project.json (index),
screening.json (PRISMA manual stages), journals/ (metrics) and logs/.
report.py --project merges all of it. See docs/DESIGN_RESEARCH_DIRECTORY.md.

    python project.py init --name "Topological materials review"
    python project.py status
    python project.py ingest export.ris --name zotero-aug --block CD --method citation
    python project.py ingest --inbox                 # everything dropped in lit/inbox/
    python project.py exclude 20260814T223331        # hide a run from project reports
    python project.py label 20260828T095041 "August full scan"

Ingest accepts RIS (Zotero, Mendeley, EndNote, Web of Science exports),
BibTeX, CSV (title, year, doi, journal, authors, url, abstract, block) and
JSON (a list of records, e.g. all_records.json from another machine). Kind
is detected from the extension unless --kind is given. Each import action gets
a permanent ID under manual/ and retains its input files under originals/.
source.json records their hashes and provenance. records.json contains the
parsed rows tagged backend = "manual:<name>". Use --same-search-as ID to link
exports from one search, and --supersedes ID --who NAME to record a revision.

--method uses PRISMA 2020's "identification via other methods" categories:
database | citation | website | organisation | expert | other.

Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import re
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

try:
    from librarian import VERSION          # single source of the version number
except ImportError:
    try:
        from litscan import VERSION        # type: ignore
    except ImportError:
        VERSION = "unknown"
METHODS = ("database", "citation", "website", "organisation", "expert", "other")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "tools" else HERE
_UNSET = object()


# ---------------------------------------------------------------------------
# Logging / audit -- shared by every script (they import this)
# ---------------------------------------------------------------------------

def add_common_args(ap: argparse.ArgumentParser, outdir_help: str = "research directory") -> None:
    ap.add_argument("--outdir", default=None,
                    help=f"{outdir_help} (default: ./lit, or the project root's lit/ when "
                         f"running inside a project with a tools/ installation)")
    ap.add_argument("--verbose", "-v", action="store_true", help="chatty console output")
    ap.add_argument("--quiet", "-q", action="store_true", help="errors only on the console")
    ap.add_argument("--log-dir", default=None,
                    help="where audit logs go (default: <outdir>/logs)")


def resolve_outdir(value) -> Path:
    if value:
        return Path(value).resolve()
    cwd = Path.cwd()
    return (ROOT if HERE.name == "tools" and cwd.is_relative_to(ROOT) else cwd) / "lit"


def setup_logging(script: str, args, outdir: Path | None = None) -> logging.Logger:
    """Console at INFO (WARNING with --quiet, DEBUG with --verbose) and a full
    DEBUG audit file <log-dir>/<script>_<stamp>.log that records the exact
    invocation, versions and every message. Returns the logger."""
    outdir = outdir or resolve_outdir(getattr(args, "outdir", None))
    log_dir = Path(args.log_dir) if getattr(args, "log_dir", None) else outdir / "logs"
    for stream in (sys.stdout, sys.stderr):      # journal and author names are not cp1252
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    log = logging.getLogger(script)
    log.setLevel(logging.DEBUG)
    log.handlers.clear()
    con = logging.StreamHandler(sys.stdout)
    con.setLevel(logging.DEBUG if getattr(args, "verbose", False)
                 else logging.WARNING if getattr(args, "quiet", False) else logging.INFO)
    con.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(con)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_dir / f"{script}_{time.strftime('%Y%m%dT%H%M%S')}_{os.getpid()}.log",
                                 encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(fh)
        log.debug("invocation: %s", " ".join(sys.argv))
        log.debug("script %s v%s, python %s", script, VERSION, sys.version.split()[0])
        log.debug("outdir %s", outdir)
    except OSError as e:  # noqa: BLE001
        log.warning("audit log not written: %s", e)
    return log


def close_logging(log: logging.Logger) -> None:
    """Flush and release the audit file (Windows keeps it locked otherwise)."""
    for h in list(log.handlers):
        try:
            h.flush()
            h.close()
        except (OSError, ValueError):
            pass
        log.removeHandler(h)


# ---------------------------------------------------------------------------
# Record parsers -> common schema
# ---------------------------------------------------------------------------

FIELDS = ("title", "year", "doi", "journal", "authors", "url", "abstract", "cited_by",
          "issn", "block", "backend")
_OA_FIELDS = ("is_oa", "oa_pdf", "oa_url", "oa_version")


def norm_rec(r: dict) -> dict:
    """Coerce anything record-like into the common schema."""
    au = r.get("authors") or []
    if isinstance(au, str):
        au = [a.strip() for a in re.split(r";|\band\b", au) if a.strip()]
    if not isinstance(au, (list, tuple)) or not all(isinstance(a, str) for a in au):
        raise ValueError("expected author names as text")
    doi = (r.get("doi") or "").strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
    cited = next((r[name] for name in ("cited_by", "cited", "citations")
                  if r.get(name) not in (None, "")), 0)
    if isinstance(cited, str) and re.fullmatch(r"[0-9]+", cited.strip()):
        cited = int(cited)
    if not _nonnegative(cited):
        raise ValueError(f"invalid citation count {cited!r}")
    result = {"title": (r.get("title") or "").strip(), "year": str(r.get("year") or "")[:4],
            "doi": doi, "journal": (r.get("journal") or r.get("venue") or "").strip(),
            "authors": [a.strip() for a in au if a.strip()], "url": (r.get("url") or "").strip(),
            "abstract": (r.get("abstract") or "").strip(), "cited_by": cited,
            "issn": (r.get("issn") or "").strip(),
            "block": r.get("block", ""), "backend": r.get("backend", "")}
    for field in (*_OA_FIELDS, "oa_evidence"):
        if r.get(field) is not None:
            result[field] = r[field]
    return result


def _ris_fields(text: str):
    """Yield complete tag values, joining lines wrapped by the exporter."""
    tag_re = re.compile(r"^\ufeff?([A-Z][A-Z0-9])  -\s?(.*)$")
    tag, parts = None, []
    for raw in text.splitlines():
        m = tag_re.match(raw)
        if m:
            if tag is not None:
                yield tag, " ".join(parts).strip()
            tag, parts = m.group(1), [m.group(2).strip()]
        elif tag is not None and raw.strip():
            parts.append(raw.strip())
    if tag is not None:
        yield tag, " ".join(parts).strip()


def parse_ris(text: str) -> list[dict]:
    """RIS -> common schema (Zotero, Mendeley, EndNote, Web of Science)."""
    recs, cur, authors = [], {}, []
    in_record = False
    for tag, val in _ris_fields(text):
        if tag == "TY":
            if in_record or cur or authors:
                raise ValueError("RIS record is missing its ER terminator")
            in_record = True
        elif tag in ("AU", "A1", "A2"):
            authors.append(val)
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in ("PY", "Y1"):
            cur["year"] = val[:4]
        elif tag == "DA" and re.match(r"\d{4}", val):     # WoS writes DA as "JUN 10"
            cur.setdefault("year", val[:4])
        elif tag in ("JO", "JF", "T2", "J9", "JA"):
            cur.setdefault("journal", val)
        elif tag == "DO":
            cur["doi"] = val
        elif tag in ("AB", "N2"):
            cur.setdefault("abstract", val)
        elif tag == "UR":
            cur.setdefault("url", val)
        elif tag == "SN":
            cur.setdefault("issn", val)
        elif tag == "KW" and val.startswith("block:") and val[6:].strip():
            cur.setdefault("block", val[6:].strip())
        elif tag == "ER":
            cur["authors"] = authors
            recs.append(norm_rec(cur))
            cur, authors = {}, []
            in_record = False
    if in_record or cur or authors:
        raise ValueError("RIS record is missing its ER terminator")
    if text.strip() and not recs:
        raise ValueError("no recognizable RIS records")
    return recs


_BIB_FIELD = re.compile(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)\s*,?", re.S)


def _bib_entries(text: str):
    """Yield (kind, body) by brace matching -- robust to one-line entries and
    nested braces, which a regex is not."""
    i = 0
    while True:
        at = text.find("@", i)
        if at < 0:
            return
        open_ = text.find("{", at)
        if open_ < 0:
            return
        kind = text[at + 1:open_].strip().lower()
        depth, j = 1, open_ + 1
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        body = text[open_ + 1:j - 1]
        comma = body.find(",")
        yield kind, (body[comma + 1:] if comma >= 0 else "")
        i = j


def parse_bibtex(text: str) -> list[dict]:
    """BibTeX -> common schema. Handles braces/quotes, nested braces one deep,
    'and'-separated authors, doi/url/abstract/journal/booktitle/year."""
    recs = []
    for kind, body in _bib_entries(text):
        if kind in ("comment", "string", "preamble"):
            continue
        f = {}
        for fm in _BIB_FIELD.finditer(body):
            k, v = fm.group(1).lower(), fm.group(2).strip()
            if v[:1] in "{\"" and v[-1:] in "}\"":
                v = v[1:-1]
            f[k] = re.sub(r"[{}]", "", v).replace("\n", " ").strip()
        recs.append(norm_rec({"title": f.get("title"), "year": f.get("year"),
                              "doi": f.get("doi"), "journal": f.get("journal") or f.get("booktitle"),
                              "authors": [a.strip() for a in re.split(r"\s+and\s+", f.get("author", ""))
                                          if a.strip()],
                              "url": f.get("url"), "abstract": f.get("abstract"),
                              "issn": f.get("issn")}))
    return recs


_CSV_ALIASES = {"title": ("title", "article title", "document title", "ti"),
                "year": ("year", "publication year", "py", "date"),
                "doi": ("doi", "di"),
                "journal": ("journal", "source title", "venue", "so", "publication"),
                "authors": ("authors", "author", "au", "author full names"),
                "url": ("url", "link"), "abstract": ("abstract", "ab"),
                "cited_by": ("cited_by", "cited by", "times cited", "citations", "tc"),
                "issn": ("issn", "sn"), "block": ("block",)}


def parse_csv(text: str) -> list[dict]:
    """CSV with a header row; column names matched case-insensitively against
    common aliases (Scopus and WoS exports included)."""
    text = text.removeprefix("\ufeff")
    aliases = {alias for names in _CSV_ALIASES.values() for alias in names}
    # Inspect the header alone so punctuation inside bibliographic text cannot
    # change the choice of delimiter. A single-column title file is valid.
    usable = []
    for delimiter in (",", ";", "\t"):
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True)
        try:
            cols = {c.strip().casefold(): c for c in reader.fieldnames or []}
        except csv.Error:
            continue
        recognized = len(cols.keys() & aliases)
        if recognized:
            usable.append((recognized, len(cols), reader, cols))
    if not usable:
        raise ValueError("no recognized bibliographic CSV columns")
    _, _, rd, cols = max(usable, key=lambda item: item[:2])
    pick = {field: next(cols[n] for n in names if n in cols)
            for field, names in _CSV_ALIASES.items() if any(n in cols for n in names)}
    rows = []
    for row in rd:
        if None in row:
            raise ValueError(f"extra CSV fields on line {rd.line_num}")
        rows.append(norm_rec({field: row[col] for field, col in pick.items()}))
    return rows


def _csl_record(r):
    """Translate the bibliographic fields of a CSL item into Librarian's schema."""
    out = dict(r)
    for source, dest in (("DOI", "doi"), ("URL", "url"), ("container-title", "journal"), ("ISSN", "issn")):
        value = r.get(source)
        if isinstance(value, list):
            value = next((item for item in value if item), "")
        if value:
            out[dest] = value
    if "author" in r:
        authors = []
        for person in r["author"]:
            family = " ".join(filter(None, (person.get("non-dropping-particle"), person.get("family"))))
            name = person.get("literal") or ", ".join(filter(None, (family, person.get("given"), person.get("suffix"))))
            if name:
                authors.append(name)
        out["authors"] = authors
    issued = r.get("issued") or {}
    parts = issued.get("date-parts") or []
    if parts and parts[0]:
        out["year"] = parts[0][0]
    elif issued.get("raw") or issued.get("literal"):
        out["year"] = issued.get("raw") or issued["literal"]
    keyword = r.get("keyword")
    if isinstance(keyword, str) and keyword.startswith("block:"):
        out["block"] = keyword[6:].strip()
    return out


def parse_json(text: str) -> list[dict]:
    data = json.loads(text.removeprefix("\ufeff"))
    if isinstance(data, dict):
        if "title" in data or "type" in data:
            data = [data]
        else:
            data = data.get("records", data.get("items", list(data.values())))
    if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
        raise ValueError("expected an array of record objects")
    return [norm_rec(_csl_record(r) if any(k in r for k in ("type", "issued", "DOI", "container-title", "author"))
                     else r) for r in data]


PARSERS = {"ris": parse_ris, "bib": parse_bibtex, "bibtex": parse_bibtex,
           "csv": parse_csv, "json": parse_json, "txt": parse_ris}


def _parse_input(path: Path, kind: str) -> tuple[bytes, str, list]:
    parser = path.suffix.lstrip(".").lower() if kind == "auto" else kind
    parser = {"txt": "ris", "bib": "bibtex"}.get(parser, parser)
    if parser not in PARSERS:
        raise ValueError(f"cannot parse {path.name}: unknown kind {parser!r} "
                         f"(use --kind ris|bibtex|csv|json)")
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        records = PARSERS[parser](data.decode(encoding))
        _validate_records(records, path)
        for row, r in enumerate(records, 1):
            if not any(r.get(k) for k in ("title", "doi", "authors", "journal", "url", "abstract", "issn", "year")):
                raise ValueError(f"no bibliographic fields at row {row}")
    except UnicodeDecodeError as e:
        raise ValueError(f"{path}: cannot decode {encoding} input; export as UTF-8 or UTF-16 with a BOM") from e
    except (ValueError, TypeError, AttributeError, csv.Error) as e:
        raise ValueError(f"{path}: cannot parse {parser} records: {e}") from e
    return data, parser, records


def parse_records(path: Path, kind: str = "auto") -> list[dict]:
    _, _, records = _parse_input(Path(path), kind)
    return records


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------

def _import_input(path: Path, relative: Path, kind: str, block: str, name: str,
                  archive: Path | None = None) -> tuple[dict, list]:
    """Parse, fingerprint and optionally archive the same byte snapshot."""
    data, parser, recs = _parse_input(path, kind)
    for r in recs:
        r["block"] = r.get("block") or block
        r["backend"] = f"manual:{name}"
    if archive is not None:
        dest = archive / relative
        dest.parent.mkdir(parents=True)
        dest.write_bytes(data)
    return {"name": path.name, "path": relative.as_posix(), "kind": parser,
            "sha256": hashlib.sha256(data).hexdigest(), "n_records": len(recs)}, recs


def manual_inputs(member: dict) -> list:
    """Return manifest entries, or corroborate a legacy archive's surviving originals."""
    src = member["source"]
    if "import_id" in src:
        return src.get("inputs", [])
    files = src.get("files")
    if not isinstance(files, list) or not files:
        return []
    reserved = {"records.json", "source.json"}
    path = member["path"]
    entries, recs = [], []
    try:
        for filename in files:
            if (not isinstance(filename, str) or Path(filename).name != filename or "\\" in filename
                    or filename.casefold() in reserved or (path / filename).is_symlink()):
                return []
            reserved.add(filename.casefold())  # same-basename copies could have replaced one another
            entry, parsed = _import_input(path / filename, Path(filename), src.get("kind", "auto"),
                                          src.get("block", "MANUAL"), src.get("name") or member["id"])
            entries.append(entry)
            recs.extend(parsed)
        saved = json.loads((path / "records.json").read_text(encoding="utf-8"))
        if (not isinstance(saved, list) or len(saved) != len(recs) or len(recs) != src.get("n_records")
                or any(not isinstance(old, dict) or any(old.get(k) != v for k, v in new.items())
                       for old, new in zip(saved, recs))):
            return []
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    return entries


def _prior_import(manual: Path, prior: str) -> dict:
    if prior in {".", ".."} or Path(prior).name != prior or "\\" in prior:
        raise ValueError(f"invalid prior import ID: {prior!r}")
    path = manual / prior
    if not (path / "records.json").is_file():
        raise ValueError(f"unknown prior import: {prior}")
    return _source(path)


def _import_links(manual: Path, who: str, same_search_as: str, supersedes: str, method: str | None) -> dict:
    if supersedes and not who.strip():
        raise ValueError("--supersedes requires --who to identify who recorded the revision")
    links = {ident: _prior_import(manual, ident) for ident in {same_search_as, supersedes} if ident}
    if same_search_as and method is not None and links[same_search_as].get("method", "other") != method:
        raise ValueError("--same-search-as requires the same acquisition method as the linked import")
    return links


def ingest(outdir: Path, files: list, name: str, block: str = "MANUAL", kind: str = "auto",
           who: str = "", origin: str = "", method: str | None = None, note: str = "",
           log: logging.Logger | None = None, *, same_search_as: str = "", supersedes: str = "",
           inbox_claim: str = "", reported_hits=_UNSET, search_date: str = "",
           acquisition_id: str = "", search_query: str = "") -> dict:
    """Publish one manual import action and return its portable source manifest."""
    log = log or logging.getLogger("project")
    manual = Path(outdir) / "manual"
    linked = _import_links(manual, who, same_search_as, supersedes, method)
    if method is None:
        method = linked.get(same_search_as, {}).get("method", "other")
    if method not in METHODS:
        raise ValueError(f"--method must be one of {METHODS}")
    if reported_hits is not _UNSET and method != "database":
        raise ValueError("--reported-hits applies to --method database")
    if reported_hits is not _UNSET and reported_hits is not None and not _nonnegative(reported_hits):
        raise ValueError("--reported-hits must be a nonnegative integer")
    if search_date and not _is_date(search_date):
        raise ValueError("--search-date must be a valid YYYY-MM-DD date")
    if not files and (method != "database" or reported_hits != 0):
        raise ValueError("give at least one input file")
    display_name = name
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "manual"
    started = datetime.now()
    manual.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".preparing-", dir=manual) as staging:
        # Membership discovery looks one level beneath manual/. It cannot see this
        # nested action before the final directory rename, even during a crash.
        bundle = Path(staging) / "action"
        bundle.mkdir()
        recs, inputs = [], []
        for i, f in enumerate(map(Path, files), 1):
            relative = Path("originals") / str(i) / f.name
            entry, parsed = _import_input(f, relative, kind, block, name, bundle)
            inputs.append(entry)
            recs.extend(parsed)
            log.info("  %-24s %5d records  <- %s", name, len(parsed), f.name)
        (bundle / "records.json").write_text(json.dumps(recs, indent=1, ensure_ascii=False),
                                             encoding="utf-8")
        src = {"name": name, "display_name": display_name, "kind": kind, "inputs": inputs,
               "files": [x["name"] for x in inputs], "who": who, "origin": origin,
               "method": method, "note": note, "block": block, "n_records": len(recs),
               "ingested": started.isoformat(" ", timespec="microseconds"), "tool_version": VERSION}
        if reported_hits is not _UNSET or search_date:
            src["reported_hits"] = None if reported_hits is _UNSET else reported_hits
            src["search_date"] = search_date
        if acquisition_id:
            src["acquisition_id"] = acquisition_id
        if search_query:
            src["search_query"] = search_query
        if supersedes:
            src["supersedes"] = supersedes
        if same_search_as:
            src["same_search_as"] = same_search_as
        if inbox_claim:
            src["inbox_claim"] = inbox_claim
        # A fixed or coarse system clock can date both actions identically. Record
        # their known dependency so a repeat never receives first-discovery credit.
        for earlier in linked.values():
            if earlier.get("ingested") == src["ingested"]:
                src["same_time_order"] = max(src.get("same_time_order", 0),
                                             earlier.get("same_time_order", 0) + 1)
        while True:
            ident = f"import-{started:%Y%m%dT%H%M%S}-{uuid.uuid4()}"
            dest = manual / ident
            if os.path.lexists(dest):
                continue
            search_id = linked.get(same_search_as, {}).get("search_id") or same_search_as or ident
            src.update(import_id=ident, search_id=search_id)
            (bundle / "source.json").write_text(json.dumps(src, indent=2, ensure_ascii=False),
                                                encoding="utf-8")
            try:
                bundle.rename(dest)
            except OSError:
                if os.path.lexists(dest):  # another writer published the same candidate
                    continue
                raise
            break
    log.info("%d records -> %s", len(recs), dest)
    return src


def _inbox_recovery(outdir: Path) -> list[str]:
    pending = [f for f in sorted((outdir / "inbox").glob(".ingesting-*/*")) if f.is_file()]
    if not pending:
        return []
    # An interruption after the atomic publish leaves both copies. Identify
    # the exact action even when it has since been excluded from reports.
    archived = {m["source"]["inbox_claim"]: m["id"]
                for m in members(outdir, dict(load_project(outdir), exclude=[]))
                if m.get("source", {}).get("inbox_claim")}
    lines = []
    for f in pending:
        ident = archived.get(f.parent.name)
        if ident:
            lines.append(f"{f} already archived as {ident}. "
                         "After the worker exits, verify the archived original before removing this copy.")
        else:
            lines.append(f"Pending inbox input: {f}. If no import is running, move this file "
                         "back into inbox under an unused name and run project.py ingest --inbox.")
    return lines


def ingest_inbox(outdir: Path, log: logging.Logger | None = None, *, name: str = "", **kw) -> list:
    """Archive each inbox file separately. Claim it before processing so a new
    delivery of the same name is never removed when the older import finishes."""
    log = log or logging.getLogger("project")
    if kw.get("method") is not None and kw["method"] not in METHODS:
        raise ValueError(f"--method must be one of {METHODS}")
    _import_links(Path(outdir) / "manual", kw.get("who", ""), kw.get("same_search_as", ""),
                  kw.get("supersedes", ""), kw.get("method"))
    inbox = Path(outdir) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    for message in _inbox_recovery(Path(outdir)):
        log.warning("%s", message)
    done = []
    for f in sorted(inbox.iterdir()):
        if not f.is_file() or f.suffix.lstrip(".").lower() not in PARSERS:
            continue
        claim_dir = Path(tempfile.mkdtemp(prefix=".ingesting-", dir=inbox))
        claimed = claim_dir / f.name
        try:
            try:
                f.rename(claimed)
            except FileNotFoundError:  # another inbox worker claimed this entry
                continue
            try:
                src = ingest(outdir, [claimed], name or f.stem, log=log, inbox_claim=claim_dir.name, **kw)
            except Exception as e:  # noqa: BLE001 -- preserve malformed or unpublishable inputs
                try:
                    os.link(claimed, f)  # restore without overwriting a newer delivery
                except OSError:
                    log.warning("inbox: recover %s from %s -- %s", f.name, claimed, e)
                else:
                    claimed.unlink()
                    log.warning("inbox: %s left in place -- %s", f.name, e)
                continue
            claimed.unlink()
            done.append(src)
        finally:
            if not claimed.exists():
                claim_dir.rmdir()
    if not done and not any(inbox.iterdir()):
        log.info("inbox empty: drop .ris / .bib / .csv / .json files into %s", inbox)
    return done


# ---------------------------------------------------------------------------
# Project index and members
# ---------------------------------------------------------------------------

def read_json(path: Path, default, *, required=False):
    """Read archive evidence. Only an absent optional file gets a default."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        if not required and not path.is_symlink():
            return default
        raise ValueError(f"{path}: required evidence is missing") from e
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: unreadable evidence: {e}") from e
    if not isinstance(value, type(default)):
        raise ValueError(f"{path}: expected a JSON {type(default).__name__}")
    if isinstance(value, list):
        _validate_records(value, path)
    return value


def _validate_records(records, path):
    for row, r in enumerate(records, 1):
        if not isinstance(r, dict):
            raise ValueError(f"{path}: expected a record object at row {row}")
        for field in ("title", "doi", "journal", "url", "abstract", "block", "backend", "issn", "occurrence_id",
                      "oa_url", "oa_pdf", "oa_version"):
            if r.get(field) is not None and not isinstance(r[field], str):
                raise ValueError(f"{path}: invalid {field} at row {row}")
        for field in ("authors", "blocks", "found_by"):
            if r.get(field) is not None and not _strings(r[field]):
                raise ValueError(f"{path}: invalid {field} at row {row}")
        if r.get("cited_by") is not None and not _nonnegative(r["cited_by"]):
            raise ValueError(f"{path}: invalid citation count at row {row}")
        if "oa_evidence" in r and (not isinstance(r["oa_evidence"], list)
                or any(not isinstance(item, dict) or type(item.get("is_oa")) is not bool
                       or any(not isinstance(item.get(k, ""), str) for k in ("source", "block", *_OA_FIELDS[1:]))
                       for item in r["oa_evidence"])):
            raise ValueError(f"{path}: invalid open-access evidence at row {row}")
        if r.get("is_oa") is not None and type(r["is_oa"]) is not bool:
            raise ValueError(f"{path}: invalid open-access status at row {row}")


@contextmanager
def file_lock(path):
    """Serialize changes across processes. The OS releases the lock on exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from librarian import _history_lock
    except ImportError:
        try:
            from litscan import _history_lock
        except ImportError:
            _history_lock = None
    if _history_lock is not None:
        with _history_lock(path):
            yield
        return
    # project.py also supports standalone installation without the search client.
    with path.with_suffix(".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def write_json(path: Path, value, *, indent=2) -> None:
    """Replace a JSON file only after its full replacement has been written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix="." + path.name + "-", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, indent=indent, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _nonnegative(value):
    return type(value) is int and value >= 0


def load_project(outdir: Path, *, editing=False) -> dict:
    path = Path(outdir) / "project.json"
    p = read_json(path, {})
    p.setdefault("name", Path(outdir).resolve().name)
    p.setdefault("description", "")
    p.setdefault("exclude", [])
    p.setdefault("labels", {})
    p.setdefault("block_aliases", {})
    p.setdefault("defaults", {})
    for key in ("labels", "block_aliases"):
        if not isinstance(p[key], dict) or any(not isinstance(v, str) for v in p[key].values()):
            raise ValueError(f"{path}: invalid {key} (expected a mapping to strings)")
    for key in ("exclude", "approved_backends"):
        if key in p and not _strings(p[key]):
            raise ValueError(f"{path}: invalid {key} (expected a list of strings)")
    for key in ("name", "description"):
        if not isinstance(p[key], str):
            raise ValueError(f"{path}: invalid {key} (expected a string)")
    if not isinstance(p["defaults"], dict):
        if editing:
            raise ValueError(f"{path}: invalid defaults (expected a JSON object)")
        p["defaults"] = {}  # legacy display-only fallback for hand-edited preferences
    return p


def save_project(outdir: Path, p: dict) -> None:
    load_project(outdir, editing=True)
    write_json(Path(outdir) / "project.json", p)


def _stamp_to_date(stamp: str) -> str:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})", stamp.partition("-")[0])
    return "{}-{}-{} {}:{}:{}".format(*m.groups()) if m else stamp


def run_ready(path: Path, meta=None) -> bool:
    """Modern writers publish state last. A pre-marker archive is still readable."""
    state_path = path / "state.json"
    state = read_json(state_path, {})
    if state or state_path.exists():
        status = state.get("status")
        if status == "running":
            return False
        if status not in ("complete", "partial"):
            raise ValueError(f"{state_path}: invalid finalization status")
        meta = read_json(path / "meta.json", {}, required=True) if meta is None else meta
        if meta.get("archive_version") != 2:
            raise ValueError(f"{path / 'meta.json'}: missing or unsupported finalized archive version")
        if not _nonnegative(meta.get("junk_count")):
            raise ValueError(f"{path / 'meta.json'}: missing or invalid junk_count")
    else:
        meta = meta if meta is not None else read_json(path / "meta.json", {})
        if "archive_version" in meta:
            raise ValueError(f"{state_path}: finalization marker missing")
    return True


def _run_member(path, *, draft=False):
    if not run_ready(path):
        print(f"Skipping unfinished run: {path}", file=sys.stderr)
        return None
    meta = read_json(path / "meta.json", {})
    if not (path / "counts.json").is_file():
        if not (meta or any(path.glob("*.json")) or any((path / "records").glob("*.json"))):
            return None
        if not draft:
            raise ValueError(f"{path / 'counts.json'}: required evidence is missing")
    date = meta.get("started") or _stamp_to_date(path.name)
    if not isinstance(date, str):
        raise ValueError(f"{path / 'meta.json'}: invalid start date")
    return {"id": path.name, "kind": "run", "path": path, "meta": meta,
            "date": date, "method": "database"}


def _damaged_member(path, kind, error):
    # The permanent ID of a modern archive still identifies the date when its
    # manifest cannot be read. A legacy manual label need not contain a date.
    stamp = path.name[len("import-"):] if path.name.startswith("import-") else path.name
    day = _stamp_to_date(stamp) if re.match(r"^\d{8}T\d{6}(?:-|$)", stamp) else ""
    return {"id": path.name, "kind": kind, "path": path, "date": day,
            "meta": {}, "source": {}, "method": "database" if kind == "run" else "",
            "damage": {"manifest": [str(error)]}}


def run_members(outdir: Path, *, draft=False) -> list[dict]:
    """Discover finalized archives, including legacy archives with counts."""
    runs = []
    for path in (outdir / "runs").glob("*"):
        if not path.is_dir() or path.name.startswith("."):
            continue
        try:
            member = _run_member(path, draft=draft)
        except (ValueError, OSError) as error:
            if not draft:
                raise
            member = _damaged_member(path, "run", error)
        if member is not None:
            runs.append(member)
    return sorted(runs, key=lambda m: (m["date"], m["id"]))


def _is_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _source(path):
    file = path / "source.json"
    src = read_json(file, {}, required=True)
    for k in ("name", "display_name", "block", "ingested", "search_id", "method"):
        if k in src and not isinstance(src[k], str):
            raise ValueError(f"{file}: invalid {k}")
    if any(not _nonnegative(src[k]) for k in ("n_records", "same_time_order") if k in src):
        raise ValueError(f"{file}: invalid record count or timestamp ordering")
    if "reported_hits" in src and src["reported_hits"] is not None and not _nonnegative(src["reported_hits"]):
        raise ValueError(f"{file}: invalid reported_hits")
    if "search_date" in src and src["search_date"] != "" and not _is_date(src["search_date"]):
        raise ValueError(f"{file}: invalid search_date")
    if (path / "originals").is_dir() and "import_id" not in src:
        raise ValueError(f"{file}: missing import identity for archived originals")
    if "import_id" in src:
        inputs = src.get("inputs")
        if (src["import_id"] != path.name or not isinstance(inputs, list)
                or (not inputs and (src.get("reported_hits") != 0 or src.get("method") != "database"))
                or not src.get("search_id")):
            raise ValueError(f"{file}: invalid import identity or inputs")
        for item in inputs:
            if (not isinstance(item, dict) or not _nonnegative(item.get("n_records"))
                    or not isinstance(item.get("sha256"), str)
                    or not re.fullmatch("[0-9a-f]{64}", item["sha256"])
                    or not isinstance(item.get("kind"), str)
                    or not isinstance(item.get("path"), str)):
                raise ValueError(f"{file}: invalid input-file manifest")
        if sum(i["n_records"] for i in inputs) != src.get("n_records"):
            raise ValueError(f"{file}: input-file counts disagree with n_records")
    return src


def members(outdir: Path, project: dict | None = None, *, draft=False) -> list[dict]:
    """Included completed runs and archived manual sources, oldest first."""
    outdir = Path(outdir)
    p = project or load_project(outdir)
    out = [m for m in run_members(outdir, draft=draft) if m["id"] not in p["exclude"]]
    for m in out:
        m["label"] = p["labels"].get(m["id"], "")
    for d in sorted((outdir / "manual").glob("*")):
        if not d.is_dir() or d.name.startswith(".") or d.name in p["exclude"]:
            continue
        try:
            src = _source(d)
            if not draft and not (d / "records.json").is_file():
                raise ValueError(f"{d / 'records.json'}: required evidence is missing")
            member = {"id": d.name, "kind": "manual", "path": d, "date": src.get("ingested", ""),
                      "source": src, "method": src.get("method", "other")}
        except (OSError, ValueError) as error:
            if not draft:
                raise
            member = _damaged_member(d, "manual", error)
        member["label"] = p["labels"].get(d.name, "")
        out.append(member)
    return sorted(out, key=lambda m: (m["date"], m.get("source", {}).get("same_time_order", 0)))


def tag_occurrences(records, prefix):
    for index, r in enumerate(records):
        r.setdefault("occurrence_id", f"{prefix}/{index}")


def member_records(m: dict, aliases: dict | None = None, *, problems=None) -> list[dict]:
    """Raw records with stable occurrence IDs. Check expected evidence before merging."""
    aliases = aliases or {}
    path = m["path"]
    recs = []
    if m["kind"] == "run":
        meta = m.get("meta", {})
        modern = "archive_version" in meta
        expected = meta.get("record_files", {})
        if modern and (not isinstance(expected, dict) or "record_files" not in meta
                       or any(not _nonnegative(n) for n in expected.values())):
            raise ValueError(f"{path / 'meta.json'}: missing or invalid record_files")
        files = sorted((path / "records").glob("*.json"))
        if modern:
            disagrees = set(expected).symmetric_difference(f.name for f in files)
            if disagrees:
                message = f"{path / 'records'}: files disagree with meta.json: {', '.join(sorted(disagrees))}"
                if problems is None:
                    raise ValueError(message)
                problems.extend((message, Path(name).stem) for name in sorted(disagrees))
                files = [f for f in files if f.name in expected]
        for f in files:
            try:
                batch = read_json(f, [], required=True)
                if modern and len(batch) != expected[f.name]:
                    raise ValueError(f"{f}: row count disagrees with meta.json")
            except (OSError, ValueError) as error:
                if problems is None:
                    raise
                problems.append((str(error), f.stem))
                continue
            tag_occurrences(batch, f"{m['id']}/{f.stem}")
            for r in batch:
                r.setdefault("block", f.stem.rsplit("_", 1)[0])
                r.setdefault("backend", f.stem.rsplit("_", 1)[-1])
            recs.extend(batch)
        try:
            combined = read_json(path / "all_records.json", [], required=modern)
        except (OSError, ValueError) as error:
            if problems is None:
                raise
            problems.append((str(error), None))
            combined = []
        if combined:
            # Old combined records may enrich author/year metadata or use the old
            # title rule. Their DOI or whole retained title must still appear in raw evidence.
            raw_dois = {rec_key(r) for r in recs if r.get("doi")}
            raw_titles = {(r.get("title") or "").casefold() for r in recs}
            # Some historical archives put DOI-level OA only in the combined file.
            # Prefer actual raw observations when present so conflicts remain inspectable.
            observed = {rec_key(r) for r in recs if "is_oa" in r or r.get("oa_evidence")}
            legacy_oa = {}
            for item in combined:
                present = (rec_key(item) in raw_dois if item.get("doi")
                           else (item.get("title") or "").casefold() in raw_titles)
                if not present:
                    message = f"{path / 'records'}: raw occurrence missing for a record in all_records.json"
                    if problems is None:
                        raise ValueError(message)
                    stem = (f"{item['block']}_{item['backend']}"
                            if item.get("block") and item.get("backend") else None)
                    if (message, stem) not in problems:
                        problems.append((message, stem))
                    continue
                if item.get("doi") and rec_key(item) not in observed:
                    observations = _oa_observations(item, "all_records.json@" + m["id"])
                    if observations:
                        legacy_oa.setdefault(rec_key(item), []).extend(observations)
            for r in recs:
                if rec_key(r) in legacy_oa:
                    r["oa_evidence"] = legacy_oa[rec_key(r)]
    else:
        f = path / "records.json"
        src = m["source"]
        recs = read_json(f, [], required=True)
        if src.get("n_records", len(recs)) != len(recs):
            raise ValueError(f"{f}: row count disagrees with source.json")
        inputs = manual_inputs(m)
        start = 0
        for item in inputs:
            if "import_id" in src:
                rel = Path(item["path"])
                if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] != "originals":
                    raise ValueError(f"{path / 'source.json'}: invalid original path")
                original = path / rel
                try:
                    digest = hashlib.sha256(original.read_bytes()).hexdigest()
                except OSError as e:
                    raise ValueError(f"{original}: cannot read archived input: {e}") from e
                if digest != item["sha256"]:
                    raise ValueError(f"{original}: SHA-256 disagrees with source.json")
            end = start + item["n_records"]
            tag_occurrences(recs[start:end], f"{src.get('search_id') or m['id']}/{item['sha256']}/{item['kind']}")
            start = end
        if not inputs:
            tag_occurrences(recs, m["id"])
    for r in recs:
        r["block"] = aliases.get(r.get("block", ""), r.get("block", ""))
        r["member"] = m["id"]
        r["member_date"] = m["date"]
    return recs


def rec_key(r: dict) -> str:
    """DOI, full title/year/authors, or an individual archived occurrence."""
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (r.get("doi") or "").strip(), flags=re.I)
    if doi:
        return doi.casefold()
    title = " ".join((r.get("title") or "").casefold().split())
    year = str(r.get("year") or "").strip()
    authors = r.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    authors = [" ".join(author.casefold().split()) for author in authors if author and author.strip()]
    if title and re.fullmatch(r"\d{4}", year) and authors:
        return "bibliography:" + json.dumps([title, year, authors], ensure_ascii=False)
    return "occurrence:" + r["occurrence_id"] if r.get("occurrence_id") else ""


def _oa_observations(record, source):
    if record.get("oa_evidence"):
        return record["oa_evidence"]
    if type(record.get("is_oa")) is not bool:
        return []
    fields = {k: record[k] for k in _OA_FIELDS if k in record}
    return [dict(fields, source=source, block=record.get("block", ""))]


def merge(records: list[dict]) -> list[dict]:
    """Deduplicate across members. Keeps the richest copy (longest abstract,
    highest citation count, first DOI seen) and records provenance:
    found_by = ["backend@member", ...], first_seen = earliest member date."""
    by = {}
    titles = {}
    observations = {}
    for r in records:
        k = rec_key(r)
        if not k:
            r = dict(r, occurrence_id=f"unarchived/{uuid.uuid4()}")
            k = rec_key(r)
        title = " ".join((r.get("title") or "").casefold().split())
        if title:
            titles.setdefault(title, set()).add(k)
        source = f"{r.get('backend', '?')}@{r.get('member', '?')}"
        tags = list(r.get("found_by") or [source])
        for observation in _oa_observations(r, source):
            evidence = observations.setdefault(k, [])
            if observation not in evidence:
                evidence.append(observation)
        if k not in by:
            c = dict(r)
            c["found_by"] = tags                      # an already-merged record keeps its provenance
            c["first_seen"] = r.get("first_seen") or r.get("member_date", "")
            c["blocks"] = list(r.get("blocks") or [r.get("block", "")])
            if k.startswith("occurrence:"):
                c["match_review"] = "insufficient bibliographic metadata"
            by[k] = c
        else:
            c = by[k]
            for tag in tags:
                if tag not in c["found_by"]:
                    c["found_by"].append(tag)
            if r.get("block") and r["block"] not in c["blocks"]:
                c["blocks"].append(r["block"])
            if len(r.get("abstract") or "") > len(c.get("abstract") or ""):
                c["abstract"] = r["abstract"]
            if (r.get("cited_by") or 0) > (c.get("cited_by") or 0):
                c["cited_by"] = r["cited_by"]
            for f in ("doi", "issn", "url", "journal", "year", "title", "authors"):
                if not c.get(f) and r.get(f):
                    c[f] = r[f]
            # a preprint label loses to the published venue another source knows
            if (c.get("journal") or "").lower().startswith("arxiv") and r.get("journal") \
                    and not r["journal"].lower().startswith("arxiv"):
                c["journal"] = r["journal"]
            if r.get("member_date", "") and (not c["first_seen"] or r["member_date"] < c["first_seen"]):
                c["first_seen"] = r["member_date"]
    for key, evidence in observations.items():
        record = by[key]
        record["oa_evidence"] = evidence
        if len({e["is_oa"] for e in evidence}) > 1:
            record["oa_conflict"] = True
            for field in _OA_FIELDS:
                record.pop(field, None)
        else:
            record["is_oa"] = evidence[0]["is_oa"]
            for observation in evidence:
                for field in _OA_FIELDS[1:]:
                    if observation.get(field) and not record.get(field):
                        record[field] = observation[field]
    for keys in titles.values():
        if len(keys) > 1:
            for k in keys:
                if not by[k].get("doi"):
                    by[k]["match_review"] = "title shared by distinct occurrences"
    return sorted(by.values(), key=lambda x: -(x.get("cited_by") or 0))


def oa_pass(outdir: Path, member_ids=None, log: logging.Logger | None = None) -> dict:
    """Post-hoc open-access lookup (Unpaywall, legal copies only) over every
    member's records that lack it -- runs made without --pdfs and manual
    sources alike. Results are written back into the member files and
    cached in <outdir>/unpaywall_cache.json like librarian.py does."""
    log = log or logging.getLogger("project")
    try:
        import librarian
    except ImportError:
        import litscan as librarian  # type: ignore
    cfile = Path(outdir) / "unpaywall_cache.json"
    stats = {"members": 0, "dois": 0, "fetched": 0, "oa": 0, "unresolved": 0}
    checked, opened, failures = set(), set(), {}
    for m in members(outdir):
        if member_ids and m["id"] not in member_ids:
            continue
        files = sorted((m["path"] / "records").glob("*.json")) + [m["path"] / "all_records.json"] \
            if m["kind"] == "run" else [m["path"] / "records.json"]
        files = [f for f in files if f.exists()]
        loaded = [(f, json.loads(f.read_text(encoding="utf-8"))) for f in files]
        dois = {librarian.doi_key(r.get("doi")) for _, recs in loaded for r in recs
                if (r.get("doi") or "").strip() and "is_oa" not in r}
        before = librarian.read_oa_cache(cfile)
        cache = librarian.unpaywall_cached(sorted(dois - checked), cfile, errors=failures)
        checked.update(dois)
        stats["fetched"] += sum(1 for d in dois if d in cache and d not in before)
        touched = False
        for f, recs in loaded:
            changed = False
            for r in recs:
                d = librarian.doi_key(r.get("doi"))
                if d and "is_oa" not in r and cache.get(d):
                    r.update(cache[d])
                    changed = True
            if changed:
                write_json(f, recs, indent=1)
                touched = True
        stats["members"] += 1
        opened.update(d for d in dois if cache.get(d, {}).get("is_oa"))
        log.info("  %-24s %s", m["id"], "updated" if touched else "nothing to add")
    stats.update(dois=len(checked), oa=len(opened), unresolved=len(failures))
    for doi, error in failures.items():
        log.warning("Unresolved Unpaywall DOI %s (%s, %s)", doi, error["kind"], error["code"])
    log.info("%d members, %d distinct DOIs, %d fetched, %d open access, %d unresolved",
             stats["members"], stats["dois"], stats["fetched"], stats["oa"], stats["unresolved"])
    return stats


def status(outdir: Path) -> str:
    p = load_project(outdir)
    ms = members(outdir, p)
    lines = [f"project: {p['name']}  ({outdir})", p["description"] or "", ""]
    lines.append(f"{'member':28s} {'kind':7s} {'date':19s} {'records':>8s}  {'method':12s} source / label")
    for m in ms:
        n = len(member_records(m))
        source = m.get("source", {})
        label = " / ".join(filter(None, [source.get("display_name") or source.get("name"), m["label"]]))
        lines.append(f"{m['id']:28s} {m['kind']:7s} {m['date'][:19]:19s} {n:8d}  "
                     f"{m['method']:12s} {label}")
    if p["exclude"]:
        lines.append(f"\nexcluded: {', '.join(p['exclude'])}")
    inbox = Path(outdir) / "inbox"
    if inbox.exists() and any(inbox.iterdir()):
        lines.append("\ninbox has files waiting: python project.py ingest --inbox")
        lines.extend(_inbox_recovery(Path(outdir)))
    reports = sorted((Path(outdir) / "reports").glob("*")) if (Path(outdir) / "reports").exists() else []
    if reports:
        lines.append(f"\nlast project report: {reports[-1]}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"scitech-librarian {VERSION}")
    common = argparse.ArgumentParser(add_help=False)
    add_common_args(common)
    sub = ap.add_subparsers(dest="cmd", parser_class=lambda **kw: argparse.ArgumentParser(
        parents=[common], **kw))
    s = sub.add_parser("init", help="write project.json")
    s.add_argument("--name", required=True)
    s.add_argument("--description", default="")
    s.add_argument("--backends", nargs="+", help="record the databases approved for this project")
    sub.add_parser("status", help="members, counts, inbox, last report")
    s = sub.add_parser("ingest", help="bring external records in as a manual source")
    s.add_argument("files", nargs="*", help="RIS / BibTeX / CSV / JSON files")
    s.add_argument("--inbox", action="store_true", help="ingest every file in <outdir>/inbox")
    s.add_argument("--name", default=None, help="source name (default: first file's stem)")
    s.add_argument("--block", default="MANUAL", help="block to file the records under")
    s.add_argument("--kind", default="auto", choices=("auto", "ris", "bibtex", "bib", "csv", "json"))
    s.add_argument("--who", default="", help="who obtained these records")
    s.add_argument("--origin", default="", help="where from (e.g. 'Zotero library X', 'WoS UI')")
    s.add_argument("--method", choices=METHODS,
                   help="PRISMA 2020 identification method (inherits the linked search method, otherwise other)")
    s.add_argument("--note", default="")
    s.add_argument("--reported-hits", type=int, default=_UNSET, help="database hit count recorded by the operator")
    s.add_argument("--search-date", default="", help="operator-recorded database search date (YYYY-MM-DD)")
    s.add_argument("--same-search-as", metavar="IMPORT_ID", default="",
                   help="link these exports to a prior manual search for repeat retrieval accounting")
    s.add_argument("--supersedes", metavar="IMPORT_ID", default="",
                   help="record a revision of this import (requires --who); keep both actions")
    s = sub.add_parser("oa", help="open-access lookup (Unpaywall) over members that lack it")
    s.add_argument("--members", nargs="+", default=None, help="restrict to these member ids")
    s = sub.add_parser("exclude", help="hide a member from project reports")
    s.add_argument("member")
    s = sub.add_parser("include", help="undo exclude")
    s.add_argument("member")
    s = sub.add_parser("label", help="attach a label to a member")
    s.add_argument("member")
    s.add_argument("text")
    s = sub.add_parser("alias", help="map an old block name to a canonical one")
    s.add_argument("old")
    s.add_argument("new")
    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        return 2
    outdir = resolve_outdir(args.outdir)
    log = setup_logging("project", args, outdir)
    try:
        if args.cmd in ("init", "label", "exclude", "include", "alias"):
            with file_lock(outdir / "project.json"):
                return _dispatch(args, outdir, log)
        return _dispatch(args, outdir, log)
    except (RuntimeError, ValueError, OSError) as e:
        # a refusal from the tool itself (no CONTACT_EMAIL for the Unpaywall
        # pass, say) is a message, not a traceback -- librarian.py --pdfs has
        # said so since 3.5.1 and this second caller had been left behind
        log.error("%s", e)
        return 2
    finally:
        close_logging(log)


def _dispatch(args, outdir: Path, log: logging.Logger) -> int:
    p = load_project(outdir, editing=args.cmd in ("init", "label", "exclude", "include", "alias"))
    if args.cmd == "init":
        if args.backends:
            p["approved_backends"] = list(dict.fromkeys(args.backends))
        outdir.mkdir(parents=True, exist_ok=True)
        p.update({"name": args.name, "description": args.description,
                  "created": p.get("created") or time.strftime("%Y-%m-%d")})
        save_project(outdir, p)
        for sub_ in ("runs", "manual", "inbox", "logs"):
            (outdir / sub_).mkdir(exist_ok=True)
        log.info("initialised %s -> %s", p["name"], outdir / "project.json")
    elif args.cmd == "status":
        print(status(outdir))
    elif args.cmd == "ingest":
        options = dict(block=args.block, kind=args.kind, who=args.who, origin=args.origin,
                       method=args.method, note=args.note, log=log,
                       supersedes=args.supersedes, same_search_as=args.same_search_as,
                       reported_hits=args.reported_hits, search_date=args.search_date)
        try:
            if args.inbox:
                done = ingest_inbox(outdir, name=args.name, **options)
                log.info("%d source(s) ingested from inbox", len(done))
            elif args.files:
                ingest(outdir, args.files, args.name or Path(args.files[0]).stem, **options)
            else:
                log.error("give files or --inbox")
                return 2
        except (ValueError, OSError) as e:
            raise RuntimeError(f"could not archive import: {e}") from e
    elif args.cmd == "oa":
        return int(bool(oa_pass(outdir, args.members, log)["unresolved"]))
    elif args.cmd in ("exclude", "include"):
        ex = set(p["exclude"])
        (ex.add if args.cmd == "exclude" else ex.discard)(args.member)
        p["exclude"] = sorted(ex)
        save_project(outdir, p)
        log.info("%s %s", args.cmd, args.member)
    elif args.cmd == "label":
        p["labels"][args.member] = args.text
        save_project(outdir, p)
    elif args.cmd == "alias":
        p["block_aliases"][args.old] = args.new
        save_project(outdir, p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
