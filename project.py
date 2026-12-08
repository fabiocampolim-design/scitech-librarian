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
import threading
import time
import uuid
import unicodedata
from collections import Counter
from contextlib import contextmanager, ExitStack
from datetime import date, datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    # Resolve companions from this installation, never from the working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import librarian_audit as audit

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
    ap.add_argument("--who", help="operator attribution (or LIBRARIAN_ACTOR); review commands enforce recorded agent grants")
    ap.add_argument("--reason", help="why the action is being taken (or LIBRARIAN_REASON)")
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
    return ((ROOT if HERE.name == "tools" and cwd.is_relative_to(ROOT) else cwd) / "lit").resolve()


def has_project_evidence(outdir: Path, *, allow_unpublished=False) -> bool:
    """Recognize standalone research evidence before opening a read-only invocation log."""
    if allow_unpublished and (outdir / "manual").is_dir() and any((outdir / "logs").glob("project_*.log")):
        return True  # A failed standalone import can have a staging directory and log but no published member.
    return any((outdir / file).is_file() for file in
               ("project.json", "screening.json", "counts_history.csv", "journals/metrics.json", "manual_wos/CHECKLIST.md")) or any(
        path.is_file() for pattern in (
            "runs/*/*.json", "runs/*/records/*.json", "manual/*/*.json", "manual_wos/*.json", "manual_wos/queries/*.txt", "manual_wos/ris/**/*.ris",
            "audit/*/*.json", "audit/reports/*/receipt.json", "audit/pending/*/*.json",
            "inbox/*", "inbox/.ingesting-*/*", "citation_searches/*/state.json",
            "pdfs/downloads/*/*.json", "verification/*/artifact.json", "screening_assistance/*/artifact.json")
        for path in outdir.glob(pattern))


def pdf_reference(key):
    """Portable PDF-only selector derived from the exact UTF-8 project record key."""
    return "pdf-record:" + hashlib.sha256(key.encode("utf-8")).hexdigest()


def _pdf_log_command(argv):
    # Preserve the options and their order, including repeated/abbreviated
    # --keys options, without copying a title-based key into the invocation log.
    result, placeholder = [], ""
    # The download worker records equivalent references after resolving every
    # operand in the selected members. Unverified spellings can contain titles.
    for argument in argv:
        if placeholder == "[see PDF attribution]":
            # A successfully parsed required value can start with a dash (e.g. "- use copy").
            result.append(placeholder)
            placeholder = ""
            continue
        if argument.startswith("-"):
            option, equals, _ = argument.partition("=")
            placeholder = ""
            if option in ("--k", "--ke", "--key", "--keys"):
                placeholder = "[PDF selector]"
            elif option in ("--w", "--wh", "--who", "--rea", "--reas", "--reaso", "--reason"):
                placeholder = "[see PDF attribution]"
            result.append(option + equals + placeholder if placeholder and equals else argument)
            if equals and placeholder == "[see PDF attribution]":
                placeholder = ""
        else:
            result.append(placeholder or argument)
    return result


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
        argv = _pdf_log_command(sys.argv) if getattr(args, "cmd", None) == "download-pdfs" else sys.argv
        log.debug("invocation: %s", " ".join(argv))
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
    from bibliography import byline, issn_fields, metadata, publication_year
    au = r.get("authors") or []
    if isinstance(au, str):
        au = byline(au)
    if not isinstance(au, (list, tuple)) or not all(isinstance(a, str) for a in au):
        raise ValueError("expected author names as text")
    doi = (r.get("doi") or "").strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
    cited = next((r[name] for name in ("cited_by", "cited", "citations")
                  if r.get(name) not in (None, "")), None)
    if isinstance(cited, str) and re.fullmatch(r"[0-9]+", cited.strip()):
        cited = int(cited)
    if cited is not None and not _nonnegative(cited):
        raise ValueError(f"invalid citation count {cited!r}")
    raw_year = r.get("year")
    year = publication_year(raw_year)
    if "issns" in r and not _strings(r["issns"]):
        raise ValueError("expected issns as an array of text labels")
    result = {"title": (r.get("title") or "").strip(), "year": year,
            "doi": doi, "journal": (r.get("journal") or r.get("venue") or "").strip(),
            "authors": [a.strip() for a in au if a.strip()], "url": (r.get("url") or "").strip(),
            "abstract": (r.get("abstract") or "").strip(), "cited_by": cited,
            **issn_fields(r.get("issns") or r.get("issn"), r.get("eissn")),
            "block": r.get("block", ""), "backend": r.get("backend", "")}
    for field in (*_OA_FIELDS, "oa_evidence", "citation_links"):
        if r.get(field) is not None:
            result[field] = r[field]
    if r.get("issns") and r.get("issn") and result["issn"] != r["issn"]:
        raise ValueError("primary issn disagrees with supplied issns")
    result.update(metadata(r))
    if not year and raw_year is not None and str(raw_year).strip():
        result["year_raw"] = str(raw_year)
    return result


def _ris_fields(text: str):
    """Yield complete tag values, joining lines wrapped by the exporter."""
    tag_re = re.compile(r"^\ufeff?([A-Z][A-Z0-9])  -\s?(.*)$")

    def joined():
        if tag in ("AB", "N2"):
            return "\n\n".join(" ".join(lines.splitlines()) for lines in
                               re.split(r"\n{2,}", "\n".join(parts).strip()))
        return " ".join(part for part in parts if part).strip()

    tag, parts = None, []
    for raw in text.splitlines():
        m = tag_re.match(raw)
        if m:
            if tag is not None:
                yield tag, joined()
            tag, parts = m.group(1), [m.group(2).strip()]
        elif tag is not None:
            parts.append(raw.strip())
    if tag is not None:
        yield tag, joined()


def parse_ris(text: str) -> list[dict]:
    """RIS -> common schema (Zotero, Mendeley, EndNote, Web of Science)."""
    recs, cur, authors, editors = [], {}, [], []
    from bibliography import issn_values, publication_year
    in_record = False
    venue_tags = ("JF", "JO", "T2", "BT", "JA", "J9")
    year_tags = ("PY", "Y1", "DA")
    dates, venues, extension_fields = [], {}, {}
    for tag, val in _ris_fields(text):
        if not in_record and tag != "TY":
            raise ValueError(f"RIS tag {tag} outside a record; expected TY")
        if tag == "TY":
            if in_record:
                raise ValueError("RIS record is missing its ER terminator")
            in_record = True
            cur["publication_type"] = {"JOUR": "article-journal", "JFULL": "article-journal", "EJOUR": "article-journal",
                                       "BOOK": "book", "CHAP": "chapter", "CPAPER": "paper-conference",
                                       "CONF": "proceedings", "RPRT": "report", "THES": "thesis",
                                       "UNPB": "article", "GEN": "document"}.get(val, val)
            if val == "EJOUR":
                cur["publication_type_raw"] = val
        elif tag in ("AU", "A1"):
            authors.append(val)
        elif tag in ("A2", "ED"):
            editors.append(val)
        elif tag in ("TI", "T1"):
            cur["title"] = val
        elif tag in year_tags and val:
            dates.append((tag, val, publication_year(val)))
        elif tag in venue_tags:
            if val:
                venues.setdefault(tag, val)
            if val and tag in ("T2", "BT"):
                cur.setdefault("container_title", val)
        elif tag == "DO":
            cur["doi"] = val
        elif tag in ("AB", "N2"):
            cur.setdefault("abstract", val)
        elif tag == "UR":
            cur.setdefault("url", val)
        elif tag == "SN":
            for label in issn_values(val):
                compact = re.sub(r"[\s-]", "", label)
                if re.fullmatch(r"[0-9]{7}[0-9Xx]", compact):
                    field = "issn"
                elif re.fullmatch(r"(?:[0-9]{9}[0-9Xx]|[0-9]{13})", compact):
                    field = "isbn"
                else:
                    field = "isbn" if cur.get("publication_type") in ("book", "chapter", "proceedings") else "issn"
                if field == "issn":
                    cur.setdefault("issn", []).append(label)
                else:
                    cur.setdefault("isbn", label)
        elif tag in ("VL", "IS", "PB", "M3"):
            cur[{"VL": "volume", "IS": "issue", "PB": "publisher", "M3": "genre"}[tag]] = val
        elif tag == "SP":
            cur["pages"] = val
        elif tag == "EP":
            cur["pages"] = cur.get("pages", "") + ("-" if cur.get("pages") else "") + val
        elif tag == "N1" and val.startswith("librarian:"):
            # Our exports retain fields RIS cannot distinguish in a namespaced note.
            extension = json.loads(val[len("librarian:"):])
            if not isinstance(extension, dict):
                raise ValueError("invalid bibliography RIS extension")
            from bibliography import FIELDS as bibliography_fields
            extension_fields.update({field: extension[field] for field in (*bibliography_fields, "issn") if field in extension})
        elif tag == "KW" and val.startswith("block:") and val[6:].strip():
            cur.setdefault("block", val[6:].strip())
        elif tag == "ER":
            cur["journal"] = next((venues[tag] for tag in venue_tags if tag in venues), "")
            cur["year"] = next((year for priority in year_tags for tag, _, year in dates
                                if tag == priority and year), "")
            invalid = [{"tag": tag, "value": value} for tag, value, year in dates if not year]
            if invalid and not cur["year"]:
                cur["year_raw"] = invalid[0]["value"]
            cur.update(extension_fields)
            if invalid:
                prior = cur.get("invalid_ris_dates", [])
                if not isinstance(prior, list):
                    raise ValueError("invalid RIS date evidence")
                cur["invalid_ris_dates"] = invalid + prior
            dates, venues, extension_fields = [], {}, {}
            cur["authors"] = authors
            if editors:
                cur["editors"] = editors
            recs.append(norm_rec(cur))
            cur, authors, editors = {}, [], []
            in_record = False
    if in_record:
        raise ValueError("RIS record is missing its ER terminator")
    if text.strip() and not recs:
        raise ValueError("no recognizable RIS records")
    return recs


_BIB_ABSTRACT_TEXT = {r"\textbraceleft{}": "{", r"\textbraceright{}": "}", r"\textbackslash{}": "\\",
                      r"\textasciitilde{}": "~", r"\textasciicircum{}": "^",
                      **{"\\" + c: c for c in "&%$#_{}"}, "{": "", "}": ""}
_BIB_ACCENTS = {"'": "\u0301", "\x60": "\u0300", '"': "\u0308", "^": "\u0302", "~": "\u0303",
                "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b",
                "c": "\u0327", "k": "\u0328", "r": "\u030a"}
_BIB_LETTERS = {"ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "ss": "ß", "aa": "å", "AA": "Å",
                "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ"}
_BIB_TEXT_TOKEN = re.compile("|".join(map(re.escape, _BIB_ABSTRACT_TEXT)) +
    r"|\\(?P<accent>['\x60\"^~=.]|[uvHckr](?![A-Za-z]))\s*(?:\{(?P<braced>\\[ij]|[A-Za-z])\}|(?P<letter>[A-Za-z]))"
    r"|\\(?P<format>textit|textbf|textrm|textsf|texttt|textsc|emph)(?=\s*\{)"
    r"|\\(?P<command>[A-Za-z]+)(?:\{\})?")
_BIB_SPACE = re.compile(r"(?:\s+|%[^\n]*(?:\n|$))*")
_BIB_ENTRY = re.compile(r"@([A-Za-z][A-Za-z0-9_-]*)\s*([({])")
_BIB_CITATION = re.compile(r"[^,\s{}()]+\s*,")
_BIB_NUMBER = re.compile(r"[0-9]+")
_BIB_AND = re.compile(r"\s+and\s+")
_BIB_FIELD = re.compile(r"([A-Za-z][\w:-]*)\s*=\s*")


def _bib_delimited(text, start):
    """Read a braced or quoted literal, protecting nested braces and escaped characters."""
    stack = [{"{": "}", '"': '"', "(": ")"}[text[start]]]
    i = start + 1
    while i < len(text):
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == stack[-1]:
            stack.pop()
            if not stack:
                return text[start + 1:i], i + 1
        elif char == "{":
            stack.append("}")
        elif char == "(" and stack[-1] == ")":
            stack.append(")")
        elif char == "}":
            raise ValueError("unexpected closing brace in BibTeX value")
        i += 1
    raise ValueError(f"unclosed BibTeX value starting at character {start + 1}")


def _bib_entries(text):
    """Parse entry and field boundaries. Never expand macros, preambles or commands."""
    i = 0
    while i < len(text):
        # BibTeX permits free text outside entries. A percent comment may contain '@'.
        i = _BIB_SPACE.match(text, i).end()
        if i >= len(text):
            return
        if text[i] != "@":
            i += 1
            continue
        entry = _BIB_ENTRY.match(text, i)
        if not entry:
            raise ValueError(f"expected BibTeX entry at character {i + 1}")
        kind, opening = entry.groups()
        kind = kind.lower()
        close = "}" if opening == "{" else ")"
        if kind == "preamble":
            i = _BIB_SPACE.match(text, entry.end()).end()
            if i >= len(text) or text[i] not in ('"', "{"):
                raise ValueError("unsupported BibTeX preamble; expected a quoted or braced literal")
            _, i = _bib_delimited(text, i)
            i = _BIB_SPACE.match(text, i).end()
            if i >= len(text) or text[i] != close:
                raise ValueError("expected closing delimiter after BibTeX preamble literal")
            i += 1
            continue
        if kind == "comment":
            _, i = _bib_delimited(text, entry.end() - 1)
            continue
        if kind == "string":
            raise ValueError("BibTeX string macros are unsupported; expand the values before importing")
        i = _BIB_SPACE.match(text, entry.end()).end()
        citation = _BIB_CITATION.match(text, i)
        if not citation:
            raise ValueError(f"expected BibTeX citation key and comma at character {i + 1}")
        i = citation.end()
        fields = {}
        while True:
            i = _BIB_SPACE.match(text, i).end()
            if i >= len(text):
                raise ValueError("unclosed BibTeX entry")
            if text[i] == close:
                i += 1
                break
            field = _BIB_FIELD.match(text, i)
            if not field:
                raise ValueError(f"expected BibTeX field at character {i + 1}")
            name = field[1].lower()
            i = _BIB_SPACE.match(text, field.end()).end()
            if i < len(text) and text[i] in '{"':
                value, i = _bib_delimited(text, i)
            else:
                literal = _BIB_NUMBER.match(text, i)
                if not literal:
                    raise ValueError(f"unsupported BibTeX string or missing literal for {name}")
                value = literal[0]
                i = literal.end()
            if name in fields:
                raise ValueError(f"duplicate BibTeX field {name}")
            fields[name] = value
            i = _BIB_SPACE.match(text, i).end()
            if i == len(text):
                raise ValueError("unclosed BibTeX entry")
            if text[i] == "#":
                raise ValueError(f"BibTeX concatenation in {name} is unsupported; supply the complete literal")
            if text[i] == ",":
                i += 1
            elif text[i] != close:
                raise ValueError(f"expected BibTeX comma or {close} after {name}")
        yield kind, fields


def _bib_text(value, *, abstract=False):
    def decode(token):
        if token[0] in _BIB_ABSTRACT_TEXT:
            return _BIB_ABSTRACT_TEXT[token[0]]
        if token["accent"]:
            letter = (token["braced"] or token["letter"]).lstrip("\\")
            return unicodedata.normalize("NFC", letter + _BIB_ACCENTS[token["accent"]])
        if token["format"]:
            return ""
        if token["command"] in _BIB_LETTERS:
            return _BIB_LETTERS[token["command"]]
        raise ValueError(f"unsupported TeX command {token[0]!r} in bibliography text")
    # A decoded literal backslash must never turn into a second command.
    value = _BIB_TEXT_TOKEN.sub(decode, value)
    return (value if abstract else value.replace("\n", " ")).strip()


def _bib_people(value):
    names, start, depth, position = [], 0, 0, 0
    while position < len(value):
        if value[position] == "\\":
            position += 2
            continue
        depth += {"{": 1, "}": -1}.get(value[position], 0)
        separator = _BIB_AND.match(value, position) if depth == 0 else None
        if separator:
            names.append(_bib_text(value[start:position]))
            position = separator.end()
            start = position
        else:
            position += 1
    names.append(_bib_text(value[start:]))
    return [name for name in names if name]


def parse_bibtex(text: str) -> list[dict]:
    """Translate literal BibTeX entries and grouped bylines into the common schema."""
    # Decode physical text lines consistently; the import keeps its original bytes.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    recs = []
    for kind, raw in _bib_entries(text):
        f = {key: _bib_text(value, abstract=key == "abstract") for key, value in raw.items()}
        row = {"title": f.get("title"), "year": f.get("year"), "doi": f.get("doi"),
               "journal": f.get("journal") or f.get("booktitle"),
               "authors": _bib_people(raw.get("author", "")), "url": f.get("url"),
               "abstract": f.get("abstract"), "issn": f.get("issn"),
               "publication_type": f.get("librarian_type") or {
                   "article": "article-journal", "incollection": "chapter", "inbook": "chapter",
                   "inproceedings": "paper-conference", "conference": "paper-conference",
                   "phdthesis": "thesis", "mastersthesis": "thesis", "techreport": "report",
                   "misc": "document", "unpublished": "article"}.get(kind, kind)}
        for source, dest in (("booktitle", "container_title"), ("volume", "volume"), ("number", "issue"),
                             ("pages", "pages"), ("publisher", "publisher"), ("isbn", "isbn"),
                             ("school", "institution"), ("institution", "institution"), ("type", "genre")):
            if f.get(source):
                row[dest] = f[source]
        if row["publication_type"] in ("report", "thesis") and f.get("number"):
            row.pop("issue", None)
            row["number"] = f["number"]
        for field in ("container_title", "issue", "number", "publication_type_raw", "year_raw"):
            if f.get("librarian_" + field):
                row[field] = f["librarian_" + field]
        if raw.get("editor"):
            row["editors"] = _bib_people(raw["editor"])
        for field in ("author_names", "editor_names", "invalid_ris_dates"):
            if f.get("librarian_" + field):
                row[field] = json.loads(f["librarian_" + field])
        if kind in ("phdthesis", "mastersthesis") and not row.get("genre"):
            row["genre"] = {"phdthesis": "PhD thesis", "mastersthesis": "Master's thesis"}[kind]
        recs.append(norm_rec(row))
    return recs


_CSV_ALIASES = {"title": ("title", "article title", "document title", "ti"),
                "year": ("year", "publication year", "py", "date"),
                "doi": ("doi", "di"),
                "journal": ("journal", "source title", "venue", "so", "publication"),
                "authors": ("authors", "author", "au", "author full names"),
                "authors_json": ("authors_json",),
                "editors": ("editors", "editor"), "editors_json": ("editors_json",),
                "invalid_ris_dates_json": ("invalid_ris_dates_json",),
                "author_names_json": ("author_names_json",), "editor_names_json": ("editor_names_json",),
                "publication_type": ("publication_type", "document type", "type"),
                "publication_type_raw": ("publication_type_raw",), "year_raw": ("year_raw",),
                "container_title": ("container_title", "container-title", "booktitle", "book title"),
                "volume": ("volume", "vl"), "issue": ("issue", "is"), "pages": ("pages", "page"),
                "publisher": ("publisher", "pb"), "isbn": ("isbn",),
                "institution": ("institution", "school"), "genre": ("genre",), "number": ("number",),
                "url": ("url", "link"), "abstract": ("abstract", "ab"),
                "cited_by": ("cited_by", "cited by", "times cited", "citations", "tc"),
                "issn": ("issn", "sn"), "eissn": ("eissn", "e-issn", "electronic issn"), "block": ("block",)}
_CSV_READ_LOCK = threading.Lock()


def _csv_record(row, pick, line):
    if None in row:
        raise ValueError(f"extra CSV fields on line {line}")
    fields = {field: row[col] for field, col in pick.items()}
    label = fields.get("publication_type") or ""
    if pick.get("publication_type", "").strip().casefold() in ("document type", "type"):
        canonical = {"article": "article-journal", "review": "article-journal",
                     "conference paper": "paper-conference"}.get(label.strip().casefold())
        if canonical:
            fields["publication_type"] = canonical
            fields.setdefault("publication_type_raw", label)
    for field in ("authors", "editors"):
        column = field + "_json"
        if column not in fields:
            continue
        byline = fields.pop(column)
        if byline is None:
            raise ValueError(f"missing {column} cell on CSV line {line}")
        if byline:
            try:
                names = json.loads(byline)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid {column} on CSV line {line}: {error.msg}") from error
            if not _strings(names):
                raise ValueError(f"expected an array of names in {column} on CSV line {line}")
            fields[field] = names
    for field in ("author_names", "editor_names", "invalid_ris_dates"):
        column = field + "_json"
        if column in fields:
            value = fields.pop(column)
            if value is None:
                raise ValueError(f"missing {column} cell on CSV line {line}")
            if value:
                try:
                    fields[field] = json.loads(value)
                except json.JSONDecodeError as error:
                    raise ValueError(f"invalid {column} on CSV line {line}: {error.msg}") from error
    return norm_rec(fields)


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
    # A collaboration's byline can exceed the default field limit. The csv
    # module shares its limit between readers, so serialize the temporary change.
    with _CSV_READ_LOCK:
        previous = csv.field_size_limit()
        try:
            if any(field.endswith("_json") for field in pick) and len(text) > previous:
                csv.field_size_limit(len(text))
            return [_csv_record(row, pick, rd.line_num) for row in rd]
        finally:
            csv.field_size_limit(previous)


def _csl_record(r):
    """Translate the bibliographic fields of a CSL item into Librarian's schema."""
    out = dict(r)
    for source, dest in (("DOI", "doi"), ("URL", "url"), ("container-title", "journal"), ("ISSN", "issn"),
                         ("ISBN", "isbn"), ("page", "pages")):
        value = r.get(source)
        if isinstance(value, list) and dest != "issn":
            value = next((item for item in value if item), "")
        if value:
            out[dest] = value
    if r.get("type"):
        out["publication_type"] = r["type"]
    if r.get("container-title"):
        out["container_title"] = out.get("journal", "")
    if r.get("type") in ("thesis", "report") and r.get("publisher"):
        out["institution"] = r["publisher"]
        out.pop("publisher", None)
    # Lossy type mappings (proceedings -> book) and distinct issuing/publishing
    # bodies use an optional namespaced interchange extension, ignored by citeproc.
    custom = r.get("custom") or {}
    extension = custom.get("librarian") or {} if isinstance(custom, dict) else {}
    if not isinstance(extension, dict):
        raise ValueError("invalid CSL bibliography extension")
    from bibliography import FIELDS as bibliography_fields
    out.update({field: extension[field] for field in bibliography_fields if field in extension})
    for source, dest in (("author", "authors"), ("editor", "editors")):
        if source not in r:
            continue
        from bibliography import csl_name
        names, details = [], []
        detail_field = source + "_names"
        saved_details = extension.get(detail_field) or []
        for index, person in enumerate(r[source]):
            name = csl_name(person)
            if name:
                if index < len(saved_details) and isinstance(saved_details[index], dict):
                    saved = saved_details[index]
                    if {field: value for field, value in saved.items() if field != "display"} == person:
                        name = saved.get("display") or name
                names.append(name)
                details.append(dict(person, display=name))
        out[dest] = names
        if details:
            out[detail_field] = details
    issued = r.get("issued") or {}
    parts = issued.get("date-parts") or []
    if parts:
        from bibliography import publication_year
        years = []
        if isinstance(parts, list) and len(parts) <= 2:
            for endpoint in parts:
                if not isinstance(endpoint, list) or not 1 <= len(endpoint) <= 3:
                    break
                years.append(publication_year("-".join(map(str, endpoint))))
        if years and len(years) == len(parts) and years[0] and all(year == years[0] for year in years):
            out["year"] = years[0]
        else:
            out["year"] = ""
            out["year_raw"] = json.dumps(parts, ensure_ascii=False)
    elif issued.get("raw") or issued.get("literal"):
        out["year"] = issued.get("raw") or issued["literal"]
    keyword = r.get("keyword")
    if isinstance(keyword, str) and keyword.startswith("block:"):
        out["block"] = keyword[6:].strip()
    return out


def parse_json(text: str) -> list[dict]:
    data = json.loads(text.removeprefix("\ufeff"))
    if isinstance(data, dict):
        if any(field in data for field in ("title", "type", "doi", "DOI")):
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


def _records_sha256(records):
    """Hash ordered record content independently of JSON formatting and platform newlines."""
    encoded = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _matches_replay(saved, parsed, archive, *, named=False, verified_oa=False):
    if len(saved) != len(parsed):
        return False
    cache = None
    from bibliography import FIELDS as bibliography_fields
    for old, expected in zip(saved, parsed):
        row = dict(old)
        # Earlier parsers discarded these optional fields. Their recovery from
        # original evidence cannot invalidate an unchanged legacy snapshot.
        # Values that were actually saved still have to match the originals.
        expected = {key: value for key, value in expected.items()
                    if key not in bibliography_fields or key in old}
        # Later OA additions need a verified update or the original cached lookup.
        if expected.get("doi") and "is_oa" not in expected and "is_oa" in row:
            if verified_oa:
                observation = row
            else:
                if cache is None:
                    try:
                        cache = {rec_key({"doi": doi}): obs for doi, obs in
                                 read_json(archive.parent.parent / "unpaywall_cache.json", {}).items()}
                    except ValueError:
                        return False
                observation = cache.get(rec_key(expected))
            if isinstance(observation, dict) and type(observation.get("is_oa")) is bool:
                expected = dict(expected, **{k: observation[k] for k in _OA_FIELDS if k in observation})
        if named:
            # Early named archives omitted empty fields and used zero for a missing citation count.
            for key in FIELDS:
                if key in expected and expected[key] in ("", None, []):
                    row.setdefault(key, expected[key])
            if expected.get("cited_by") is None and type(row.get("cited_by")) is int and row["cited_by"] == 0:
                row["cited_by"] = None
        if row != expected:
            return False
    return True


def manual_inputs(member: dict, *, records=None) -> list:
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
        saved = read_json(path / "records.json", [], required=True) if records is None else records
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    if len(recs) == src.get("n_records", len(saved)) and _matches_replay(
            saved, recs, path, named=True, verified_oa=_verified_oa(src, saved)):
        return entries
    if records is not None:
        raise ValueError(f"{path / 'records.json'}: parsed rows disagree with the surviving originals "
                         "using the current parser")
    return []


def _is_import_id(value: str) -> bool:
    return bool(value) and value not in {".", ".."} and Path(value).name == value and "\\" not in value


def _prior_import(manual: Path, prior: str) -> dict:
    if not _is_import_id(prior):
        raise ValueError(f"invalid prior import ID: {prior!r}")
    path = manual / prior
    if not (path / "records.json").is_file():
        raise ValueError(f"unknown prior import: {prior}")
    return _source(path)


def _linked_search_defaults(manual: Path, ident: str, source: dict) -> dict:
    """Use the nearest explicit correction on this batch's path, or its archived search root."""
    root = source.get("search_id") or ident
    current = source
    visited = {ident}
    while ident != root and not current.get("supersedes"):
        linked = current.get("same_search_as")
        ident = linked or root  # Some legacy batches recorded only their search ID.
        if not _is_import_id(ident):
            if linked:
                raise ValueError(f"invalid linked import ID: {ident!r}")
            return source  # An older external search ID need not name an archived import.
        if ident in visited:
            raise ValueError(f"cycle in linked manual imports at {ident}")
        visited.add(ident)
        if not (manual / ident / "source.json").is_file():
            return source  # Only the selected batch can corroborate its defaults.
        current = _prior_import(manual, ident)
        if (current.get("search_id") or ident) != root:
            if linked:
                raise ValueError(f"linked import {ident} belongs to a different search")
            return source
    return current


def _import_links(manual: Path, who: str, same_search_as: str, supersedes: str, method: str | None) -> tuple[dict, dict]:
    if supersedes and not who.strip():
        raise ValueError("--supersedes requires --who to identify who recorded the revision")
    links = {ident: _prior_import(manual, ident) for ident in {same_search_as, supersedes} if ident}
    if same_search_as and method is not None and links[same_search_as].get("method", "other") != method:
        raise ValueError("--same-search-as requires the same acquisition method as the linked import")
    source = links.get(same_search_as or supersedes, {})
    defaults = _linked_search_defaults(manual, same_search_as, source) if same_search_as else source
    return links, defaults


def manual_source_name(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "manual"


def validate_editions(editions):
    if not isinstance(editions, list) or not all(isinstance(e, str) and e.strip() for e in editions):
        raise ValueError("editions must be a list of nonempty edition names")
    return list(editions)


def ingest(outdir: Path, files: list, name: str | None = None, block: str | None = None, kind: str = "auto",
           who: str = "", origin: str | None = None, method: str | None = None, note: str = "",
           log: logging.Logger | None = None, *, same_search_as: str = "", supersedes: str = "",
           inbox_claim: str = "", reported_hits=_UNSET, search_date: str | None = None,
           acquisition_id: str | None = None, search_query: str | None = None, platform: str | None = None,
           exploratory: bool | None = None, reason: str | None = None,
           citation_search: dict | None = None, editions: list | None = None) -> dict:
    """Publish one manual import action and return its portable source manifest."""
    log = log or logging.getLogger("project")
    who = who or os.environ.get("LIBRARIAN_ACTOR", "")
    reason = reason or os.environ.get("LIBRARIAN_REASON", "")
    manual = Path(outdir) / "manual"
    linked, defaults = _import_links(manual, who, same_search_as, supersedes, method)
    if supersedes and not reason.strip():
        raise ValueError("--supersedes requires --reason to explain the correction")
    search_link = same_search_as or supersedes
    search_source = linked.get(search_link, {})
    if exploratory is not None and not isinstance(exploratory, bool):
        raise ValueError("exploratory must be a boolean")
    if search_link:
        linked_purpose = search_source.get("exploratory", False)
        if exploratory is not None and exploratory != linked_purpose:
            raise ValueError("A linked import must keep its search's exploratory or formal designation.")
        exploratory = linked_purpose
    search_id = search_source.get("search_id") or search_link
    previous = linked.get(supersedes, {})
    if supersedes and (previous.get("search_id") or supersedes) == search_id:
        previous_name = previous.get("display_name") or previous.get("name") or supersedes
    else:
        # A different explicit search link cannot inherit the old search's evidence.
        previous = {}
        previous_name = None
    if method is None:
        method = search_source.get("method", "other")
    if block is None:
        block = previous.get("block") or defaults.get("block") or search_source.get("block") or "MANUAL"
    if name is None:
        name = (previous_name or defaults.get("display_name") or defaults.get("name")
                or search_source.get("display_name") or search_source.get("name")
                or (Path(files[0]).stem if files else "manual"))
    if reported_hits is _UNSET and method == "database":
        reported_hits = previous.get("reported_hits", _UNSET)
    if search_date is None:
        # Keep the selected correction's dated or undated snapshot. An ordinary
        # batch can store a blank alongside its observed hits without correcting the date.
        if defaults.get("supersedes"):
            search_date = defaults.get("search_date", "")
        elif previous.get("supersedes"):
            search_date = previous.get("search_date", "")
        else:
            search_date = (previous.get("search_date") or defaults.get("search_date")
                           or search_source.get("search_date", ""))
    if origin is None:
        origin = previous.get("origin", "")
    if acquisition_id is None:
        acquisition_id = previous.get("acquisition_id", "")
    if search_query is None:
        search_query = previous.get("search_query", "")
    if editions is None:
        editions = previous.get("editions")
    if editions is not None:
        editions = validate_editions(editions)
    if platform is None:
        platform = previous.get("platform", "")
    if not isinstance(platform, str) or not isinstance(search_query, str):
        raise ValueError("platform and search_query must be text")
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
    if citation_search is not None and (method != "citation" or len(files) != 1):
        raise ValueError("citation search evidence requires one citation-method JSON export")
    display_name = name
    name = manual_source_name(name)
    started = datetime.now(timezone.utc).astimezone()
    manual.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".preparing-", dir=manual) as staging:
        # Membership discovery looks one level beneath manual/. It cannot see this
        # nested action before the final directory rename, even during a crash.
        bundle = Path(staging) / "action"
        bundle.mkdir()
        recs, inputs = [], []
        from bibliography import issn_problem
        for i, f in enumerate(map(Path, files), 1):
            relative = Path("originals") / str(i) / f.name
            entry, parsed = _import_input(f, relative, kind, block, name, bundle)
            if not parsed:
                log.warning("%s contains no records. See the source manifest for any observed database count.", f.name)
            for number, row in enumerate(parsed, 1):
                if row.get("invalid_ris_dates"):
                    for item in row["invalid_ris_dates"]:
                        log.warning("%s row %d: unusable RIS publication year in %s: %r.",
                                    f.name, number, item["tag"], item["value"])
                elif row.get("year_raw"):
                    log.warning("%s row %d: unresolved publication year retained in year_raw.", f.name, number)
                for label in row.get("issns") or ([row["issn"]] if row.get("issn") else []):
                    problem = issn_problem(label)
                    if problem:
                        log.warning("%s row %d: %s for %r; source label retained.", f.name, number, problem, label)
            inputs.append(entry)
            recs.extend(parsed)
            log.info("  %-24s %5d records  <- %s", name, len(parsed), f.name)
        for item in inputs:
            if item["kind"] != "json":
                continue
            original = json.loads((bundle / item["path"]).read_bytes())
            if not isinstance(original, dict) or "citation_search" not in original:
                continue
            summary = original["citation_search"]
            if method != "citation" or len(inputs) != 1:
                raise ValueError("citation search evidence requires one citation-method JSON export")
            if (not _citation_summary_valid(summary)
                    or sum(call["retrieved"] for call in summary["calls"]) != len(recs)
                    or citation_search is not None and citation_search != summary
                    or acquisition_id and acquisition_id != summary["acquisition_id"]):
                raise ValueError("invalid citation search evidence in the original export")
            designation = original.get("settings", {}).get("exploratory")
            if type(designation) is not bool or exploratory is not None and exploratory != designation:
                raise ValueError("citation search export must keep its exploratory designation")
            exploratory = designation
            citation_search = summary
            acquisition_id = summary["acquisition_id"]
        (bundle / "records.json").write_text(json.dumps(recs, indent=1, ensure_ascii=False),
                                             encoding="utf-8")
        src = {"name": name, "display_name": display_name, "kind": kind, "inputs": inputs,
               "files": [x["name"] for x in inputs], "who": who, "origin": origin,
               "method": method, "exploratory": bool(exploratory), "note": note, "reason": reason,
               "recorded_at": started.astimezone(timezone.utc).isoformat(), "block": block, "n_records": len(recs),
               "records_sha256": _records_sha256(recs),
               "recorded_local": started.isoformat(),
               "ingested": started.replace(tzinfo=None).isoformat(" ", timespec="microseconds"), "tool_version": VERSION}
        if citation_search is not None:
            original = json.loads((bundle / inputs[0]["path"]).read_bytes())
            if original.get("citation_search") != citation_search:
                raise ValueError("citation search evidence disagrees with the original export")
            src["citation_search"] = citation_search
        if reported_hits is not _UNSET or search_date:
            src["reported_hits"] = None if reported_hits is _UNSET else reported_hits
            src["search_date"] = search_date
        if acquisition_id:
            src["acquisition_id"] = acquisition_id
        if editions is not None:
            src["editions"] = editions
        if platform:
            src["platform"] = platform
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
            prior_at = audit.known_stamp(earlier.get("recorded_at"), earlier.get("recorded_local"), earlier.get("ingested"))
            if (audit.parse_clock(prior_at) == started or
                    not prior_at and audit.parse_clock(earlier.get("ingested")) == started.replace(tzinfo=None)):
                src["same_time_order"] = max(src.get("same_time_order", 0),
                                             earlier.get("same_time_order", 0) + 1)
        while True:
            ident = f"import-{started:%Y%m%dT%H%M%S}-{uuid.uuid4()}"
            dest = manual / ident
            if os.path.lexists(dest):
                continue
            src.update(import_id=ident, search_id=search_id or ident)
            (bundle / "source.json").write_text(json.dumps(src, indent=2, ensure_ascii=False),
                                                encoding="utf-8")
            try:
                bundle.rename(dest)
            except OSError:
                if os.path.lexists(dest):  # another writer published the same candidate
                    continue
                raise
            break
    if search_date and search_date > started.date().isoformat():
        log.warning("Import %s records a future search date (%s). Check the original search evidence.", ident, search_date)
    if method == "database" and reported_hits == 0 and recs:
        log.warning("Import %s reports 0 hits but contains %d record(s). Check the database count and export.",
                    ident, len(recs))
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
                src = ingest(outdir, [claimed], name or None, log=log, inbox_claim=claim_dir.name, **kw)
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

def read_json(path: Path, default, *, required=False, provider_records=False):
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
        _validate_records(value, path, provider_records=provider_records)
    return value


def _validate_records(records, path, *, provider_records=False):
    from bibliography import TEXT_FIELDS, NAME_FIELDS, validate_conflicts, validate_names, validate_ris_dates
    for row, r in enumerate(records, 1):
        if not isinstance(r, dict):
            raise ValueError(f"{path}: expected a record object at row {row}")
        for field in ("title", "doi", "journal", "url", "abstract", "block", "backend", "issn", "occurrence_id",
                      "oa_url", "oa_pdf", "oa_version", *TEXT_FIELDS):
            if r.get(field) is not None and not isinstance(r[field], str):
                raise ValueError(f"{path}: invalid {field} at row {row}")
        for field in ("authors", "editors", "issns", "blocks", "found_by"):
            if r.get(field) is not None and not _strings(r[field]):
                raise ValueError(f"{path}: invalid {field} at row {row}")
        if r.get("issns") and r["issns"][0] != r.get("issn"):
            raise ValueError(f"{path}: primary issn disagrees with issns at row {row}")
        if "invalid_ris_dates" in r:
            validate_ris_dates(r["invalid_ris_dates"])
        for field, names in zip(NAME_FIELDS, ("authors", "editors")):
            if field in r:
                try:
                    validate_names(r[field])
                    if [person["display"] for person in r[field]] != (r.get(names) or []):
                        raise ValueError("structured names disagree with the ordered display names")
                except ValueError as error:
                    raise ValueError(f"{path}: invalid {field} at row {row}: {error}") from error
        for field in ("bibliography_conflicts", "bibliography_evidence"):
            if field in r:
                try:
                    validate_conflicts(r[field])
                except ValueError as error:
                    raise ValueError(f"{path}: invalid {field} at row {row}: {error}") from error
        cited = r.get("cited_by")
        if provider_records and type(cited) is int and cited < 0:
            # Older automatic archives could store a negative integer as a valid count.
            r.update(reported_cited_by=cited, cited_by=None)
        elif cited is not None and not _nonnegative(cited):
            raise ValueError(f"{path}: invalid citation count at row {row}")
        if "oa_evidence" in r and (not isinstance(r["oa_evidence"], list)
                or any(not isinstance(item, dict) or type(item.get("is_oa")) is not bool
                       or any(not isinstance(item.get(k, ""), str) for k in ("source", "block", *_OA_FIELDS[1:]))
                       for item in r["oa_evidence"])):
            raise ValueError(f"{path}: invalid open-access evidence at row {row}")
        if r.get("is_oa") is not None and type(r["is_oa"]) is not bool:
            raise ValueError(f"{path}: invalid open-access status at row {row}")
        if "citation_links" in r and (not isinstance(r["citation_links"], list)
                or any(not isinstance(link, dict)
                       or any(not isinstance(link.get(k), str)
                              for k in ("seed", "direction", "provider", "provider_record_id"))
                       or link.get("direction") not in ("backward", "forward")
                       for link in r["citation_links"])):
            raise ValueError(f"{path}: invalid citation links at row {row}")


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


def load_project(outdir: Path, *, editing=False, allow_damaged_history=False, manifest=None) -> dict:
    path = Path(outdir) / "project.json"
    p = read_json(path, {}) if manifest is None else dict(manifest)
    try:
        audit.validate(p.get("history", []))
        if p.get("history"):
            from review_decisions import validate_history
            validate_history(p["history"])
    except ValueError as exc:
        if not allow_damaged_history or editing:
            raise ValueError(f"{path}: {exc}") from exc
        p["history"], p["_history_error"] = [], str(exc)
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


def _check_database_approver(history, who):
    if any(e["action"] == "authorization" and e["target"] == who.casefold() for e in history):
        raise ValueError("A screening agent cannot approve a change of databases. Record the researcher's approval.")


def _check_backend_names(names, backends_file):
    try:
        from librarian import load_backends
    except ImportError:
        try:
            from litscan import load_backends
        except ImportError as error:
            raise ValueError("Database approval requires the installed provider catalog.") from error
    available = load_backends(backends_file)
    unknown = sorted(set(names) - available.keys())
    if unknown:
        raise ValueError(f"Unknown databases: {', '.join(unknown)}. Available: {', '.join(sorted(available))}")


def _qualify_member_edits(outdir, current, candidate, before, after):
    """Qualify touched member settings for both comparison and storage, preserving legacy evidence."""
    touched = {key for key in before.keys() | after.keys() if key[0] in ("exclude", "label")
               and before.get(key) != after.get(key)}
    if not touched:
        return {}
    index = _archive_index(outdir, current)
    targets = {}
    for action, operand in touched:
        if (action, operand) not in after and len(index.get(operand, ())) != 1:
            continue  # An obsolete legacy setting may still be removed.
        ref = resolve_member(index, operand)
        bare = ref.split("/", 1)[1]
        targets[action, ref] = [bare, ref] if index.get(bare) == [ref] else [ref]

    labels, excluded = dict(candidate["labels"]), set(candidate["exclude"])
    for (action, ref), operands in targets.items():
        # Both spellings can coexist while a caller edits a legacy dictionary.
        # Prefer its explicit edit; do not guess between inconsistent new values.
        edits = {after[action, k] for k in operands if (action, k) in touched and (action, k) in after}
        if len(edits) > 1:
            raise ValueError(f"conflicting {action} settings for {ref}")
        for state in (before, after):
            values = [state.pop((action, k)) for k in operands if (action, k) in state]
            if values:
                state[action, ref] = next(iter(edits)) if state is after and edits else values[-1]
        if action == "label":
            for k in operands:
                labels.pop(k, None)
            if (action, ref) in after:
                labels[ref] = after[action, ref]
        else:
            excluded.difference_update(operands)
            if (action, ref) in after:
                excluded.add(ref)
    candidate.update(labels=labels, exclude=sorted(excluded))
    return targets


def save_project(outdir: Path, p: dict, *, who=None, reason=None, backends_file=None) -> None:
    """Persist Python API settings changes with their history, serialized against other writers."""
    path = Path(outdir) / "project.json"
    with file_lock(path):
        raw = read_json(path, {})
        current = load_project(outdir, editing=True, manifest=raw)
        if current.get("history", []) != p.get("history", []):
            raise ValueError("Project history changed. Please reload the project before saving settings.")
        candidate = load_project(outdir, editing=True, manifest=p)
        before, after = audit.project_settings(current), audit.project_settings(candidate)
        member_operands = _qualify_member_edits(outdir, current, candidate, before, after)
        changes = []
        for action, target in sorted(before.keys() | after.keys()):
            absent = False if action == "exclude" else None
            key = action, target
            # Explicit qualification can preserve a value while correcting the target.
            if key in member_operands or before.get(key, absent) != after.get(key, absent):
                changes.append((action, target, before.get(key, absent), after.get(key, absent)))
        events = list(current.get("history", []))
        events.extend(audit.project_observations(raw, events))
        candidate["history"] = events
        if changes:
            who, reason = audit.identity(argparse.Namespace(who=who, reason=reason), required=True)
            if candidate["block_aliases"] != current["block_aliases"]:
                resolved_aliases(candidate["block_aliases"])
            for action, target, old, new in changes:
                if action == "approved_backends":
                    _check_database_approver(events, who)
                    _check_backend_names(new or [], backends_file)
                operands = member_operands.get((action, target), [target])
                prior = next((e for e in reversed(events) if e["action"] == action and e["target"] in operands), None)
                audit.record(candidate, action, target, old, new, who, reason, prior=prior)
        write_json(path, candidate)
        p.update(history=events, labels=candidate["labels"], exclude=candidate["exclude"])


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
    date = meta.get("started") or meta.get("recorded_local") or _stamp_to_date(path.name)
    at = audit.known_stamp(meta.get("recorded_at"), read_json(path / "state.json", {}).get("started"),
                           meta.get("recorded_local"), date)
    if "exploratory" in meta and not isinstance(meta["exploratory"], bool):
        raise ValueError(f"{path / 'meta.json'}: invalid exploratory designation")
    if not isinstance(date, str):
        raise ValueError(f"{path / 'meta.json'}: invalid start date")
    return {"id": path.name, "kind": "run", "path": path, "meta": meta,
            "date": date, "recorded_at": at, "method": "database", "exploratory": meta.get("exploratory", False)}


def _damaged_member(path, kind, error):
    # The permanent ID of a modern archive still identifies the date when its
    # manifest cannot be read. A legacy manual label need not contain a date.
    stamp = path.name[len("import-"):] if path.name.startswith("import-") else path.name
    day = _stamp_to_date(stamp) if re.match(r"^\d{8}T\d{6}(?:-|$)", stamp) else ""
    return {"id": path.name, "kind": kind, "path": path, "date": day,
            "meta": {}, "source": {}, "method": "database" if kind == "run" else "",
            "damage": {"manifest": [str(error)]}}


def _tied_run_orders(clocks):
    if not any(parent for _, parent in clocks.values()):
        return {}
    try:
        from report import _tied_run_orders as verified_orders
    except ImportError:
        frequency = Counter(clock for clock, _ in clocks.values())
        if any(parent and frequency[clock] > 1 for clock, parent in clocks.values()):
            print("Equal-time retry ordering unavailable without the report companion.", file=sys.stderr)
        return {}
    return verified_orders(clocks)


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
    orders = _tied_run_orders({m["path"]: (member_clock(m), m["meta"].get("retry_of")) for m in runs})
    for m in runs:
        if m["path"] in orders:
            m["retry_order"] = orders[m["path"]]
    return sorted(runs, key=member_order)


def _is_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _citation_summary_valid(summary):
    if (not isinstance(summary, dict) or not isinstance(summary.get("acquisition_id"), str)
            or not isinstance(summary.get("started"), str) or not _nonnegative(summary.get("limit"))
            or not summary["limit"] or summary.get("status") not in ("complete", "partial")
            or not isinstance(summary.get("calls"), list) or not summary["calls"]):
        return False
    for call in summary["calls"]:
        if (not isinstance(call, dict)
                or any(not isinstance(call.get(key), str) for key in ("key", "seed", "provider", "direction", "stop"))
                or call.get("status") not in ("complete", "partial")
                or call["direction"] not in ("backward", "forward")
                or "reported_hits" not in call
                or not _strings(call.get("errors"))
                or any(not _nonnegative(call.get(key)) for key in ("received", "retrieved"))
                or call.get("reported_hits") is not None and not _nonnegative(call["reported_hits"])):
            return False
    return True


def _source(path):
    file = path / "source.json"
    src = read_json(file, {}, required=True)
    if "exploratory" in src and not isinstance(src["exploratory"], bool):
        raise ValueError(f"{file}: invalid exploratory designation")
    if "editions" in src:
        validate_editions(src["editions"])
    if "citation_search" in src and (not _citation_summary_valid(src["citation_search"])
            or src.get("method") != "citation"
            or src["citation_search"]["acquisition_id"] != src.get("acquisition_id")
            or sum(call["retrieved"] for call in src["citation_search"]["calls"]) != src.get("n_records")):
        raise ValueError(f"{file}: invalid citation search evidence")
    for k in ("name", "display_name", "block", "ingested", "search_id", "method", "supersedes",
              "same_search_as", "platform", "search_query"):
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
        for key in ("records_sha256", "oa_records_sha256", "pending_oa_records_sha256"):
            if key in src and ("records_sha256" not in src or not isinstance(src[key], str)
                               or not re.fullmatch("[0-9a-f]{64}", src[key])):
                raise ValueError(f"{file}: invalid {key}")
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


def member_ref(member):
    return ("runs/" if member["kind"] == "run" else "manual/") + member["id"]


def member_index(refs):
    index = {}
    for ref in refs:
        index[ref] = [ref]
        index.setdefault(ref.split("/", 1)[1], []).append(ref)
    return index


def _archive_index(outdir, project):
    return member_index(member_ref(m) for m in members(outdir, dict(project, exclude=[]), draft=True))


def resolve_member(index, operand):
    matches = index.get(operand, [])
    if len(matches) != 1:
        detail = "ambiguous" if matches else "unknown"
        raise ValueError(f"{detail} archive member: {operand}" + (f" ({', '.join(matches)})" if matches else ""))
    return matches[0]


def member_settings(project, index):
    """Resolve old bare settings only when their target is unambiguous."""
    excluded, labels, notes = set(), {}, []
    for operand in project["exclude"]:
        try:
            excluded.add(resolve_member(index, operand))
        except ValueError as error:
            notes.append(f"project.json exclusion: {error}")
    for operand, label in project["labels"].items():
        try:
            labels[resolve_member(index, operand)] = label
        except ValueError as error:
            notes.append(f"project.json label: {error}")
    return excluded, labels, notes


def resolved_aliases(aliases, problems=None):
    resolved, cyclic = {}, set()
    for start in aliases:
        trail = {}
        key = start
        while key in aliases and key not in resolved and key not in cyclic:
            if key in trail:
                message = "block alias cycle: " + " -> ".join([*trail, key])
                if problems is None:
                    raise ValueError(message)
                problems.append(message)
                cyclic.update(trail)
                break
            trail[key] = None
            key = aliases[key]
        if key in cyclic:
            cyclic.update(trail)
        else:
            resolved.update(dict.fromkeys(trail, resolved.get(key, key)))
    return resolved


def member_clock(member):
    return audit.clock_key(member.get("recorded_at") or member["date"])


def member_order(member):
    return (member_clock(member), member.get("retry_order") or member.get("source", {}).get("same_time_order", 0),
            member["kind"] == "manual", member["id"])


def members(outdir: Path, project: dict | None = None, *, draft=False) -> list[dict]:
    """Included completed runs and archived manual sources, oldest first."""
    outdir = Path(outdir)
    p = project or load_project(outdir)
    runs = run_members(outdir, draft=draft)
    manual = sorted(d for d in (outdir / "manual").glob("*") if d.is_dir() and not d.name.startswith(".")
                    and any((d / name).exists() for name in ("source.json", "records.json", "originals")))
    index = member_index([member_ref(m) for m in runs] + ["manual/" + d.name for d in manual])
    excluded, labels, _ = member_settings(p, index)
    out = [m for m in runs if member_ref(m) not in excluded]
    for m in out:
        m["label"] = labels.get(member_ref(m), "")
    for d in manual:
        if "manual/" + d.name in excluded:
            continue
        try:
            src = _source(d)
            if not draft and not (d / "records.json").is_file():
                raise ValueError(f"{d / 'records.json'}: required evidence is missing")
            member = {"id": d.name, "kind": "manual", "path": d, "date": src.get("ingested") or src.get("recorded_local") or "",
                      "recorded_at": audit.known_stamp(src.get("recorded_at"), src.get("recorded_local"), src.get("ingested")),
                      "source": src, "method": src.get("method", "other"), "exploratory": src.get("exploratory", False)}
        except (OSError, ValueError) as error:
            if not draft:
                raise
            member = _damaged_member(d, "manual", error)
        member["label"] = labels.get(member_ref(member), "")
        out.append(member)
    return sorted(out, key=member_order)


def select_members(outdir, available, operands):
    """Resolve explicit operands against the archive before applying workflow eligibility."""
    if operands is None:
        return available
    index = _archive_index(outdir, load_project(outdir))
    refs = {resolve_member(index, operand) for operand in operands}
    eligible = {member_ref(m) for m in available}
    if refs - eligible:
        raise ValueError("excluded or ineligible archive member: " + ", ".join(sorted(refs - eligible)))
    return [m for m in available if member_ref(m) in refs]


def tag_occurrences(records, prefix):
    for index, r in enumerate(records):
        if not r.get("occurrence_id"):
            r["occurrence_id"] = f"{prefix}/{index}"


def _accepted_records(src, digest):
    return digest in (src.get("oa_records_sha256", src.get("records_sha256")), src.get("pending_oa_records_sha256"))


def _verified_oa(src, rows):
    hashes = (src.get("oa_records_sha256"), src.get("pending_oa_records_sha256"))
    return any(hashes) and _records_sha256(rows) in hashes


def _read_manual_records(member):
    path = member["path"]
    src = member["source"] = _source(path)
    file = path / "records.json"
    rows = read_json(file, [], required=True)
    if src.get("n_records", len(rows)) != len(rows):
        raise ValueError(f"{file}: row count disagrees with source.json")
    sealed = "records_sha256" in src
    if sealed:
        digest = _records_sha256(rows)
        if not _accepted_records(src, digest):
            # A concurrent OA pass may have published a new verified snapshot
            # since membership discovery. Its digest is recorded before the rows.
            if not _accepted_records(_source(path), digest):
                raise ValueError(f"{file}: parsed-record SHA-256 disagrees with source.json")
    inputs = manual_inputs(member, records=rows)
    if "import_id" not in src:
        member["unverified_import"] = bool(rows and not inputs)
        return rows, inputs
    offset = 0
    for item in inputs:
        rel = Path(item["path"])
        if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] != "originals":
            raise ValueError(f"{path / 'source.json'}: invalid original path")
        original = path / rel
        end = offset + item["n_records"]
        try:
            if sealed:
                original_hash = hashlib.sha256(original.read_bytes()).hexdigest()
            else:
                entry, parsed = _import_input(original, rel, item["kind"], src.get("block", "MANUAL"),
                                              src.get("name") or member["id"])
                original_hash = entry["sha256"]
        except OSError as error:
            raise ValueError(f"{original}: cannot read archived input: {error}") from error
        if original_hash != item["sha256"]:
            raise ValueError(f"{original}: SHA-256 disagrees with source.json")
        if item["kind"] == "json":
            evidence = json.loads(original.read_bytes())
            summary = evidence.get("citation_search") if isinstance(evidence, dict) else None
            if (summary is not None or "citation_search" in src) and (
                    src.get("method") != "citation" or len(inputs) != 1
                    or summary != src.get("citation_search")
                    or not isinstance(summary, dict)
                    or summary.get("acquisition_id") != src.get("acquisition_id")
                    or evidence.get("settings", {}).get("exploratory") != src.get("exploratory")):
                raise ValueError(f"{original}: citation search evidence disagrees with source.json")
        if not sealed and not _matches_replay(rows[offset:end], parsed, path):
            raise ValueError(f"{file}: parsed rows disagree with {original} using the current parser")
        offset = end
    return rows, inputs


def member_records(m: dict, aliases: dict | None = None, *, problems=None) -> list[dict]:
    """Raw records with stable occurrence IDs. Check expected evidence before merging."""
    aliases = resolved_aliases(aliases or {}, problems=[])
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
                batch = read_json(f, [], required=True, provider_records=True)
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
            combined = read_json(path / "all_records.json", [], required=modern, provider_records=True)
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
        recs, inputs = _read_manual_records(m)
        src = m["source"]
        m["verified_inputs"] = inputs
        start = 0
        for item in inputs:
            end = start + item["n_records"]
            tag_occurrences(recs[start:end], f"{src.get('search_id') or m['id']}/{item['sha256']}/{item['kind']}")
            start = end
        if not inputs:
            tag_occurrences(recs, m["id"])
    for r in recs:
        r["block"] = aliases.get(r.get("block", ""), r.get("block", ""))
        r["member"] = m["id"]
        r["member_date"] = m["date"]
        r.pop("member_recorded_at", None)
        if m.get("recorded_at"):
            r["member_recorded_at"] = m["recorded_at"]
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
    if title and re.fullmatch(r"\d{4}", year) and authors and not any("[redacted]" in v for v in [title, *authors]):
        return "bibliography:" + json.dumps([title, year, authors], ensure_ascii=False)
    return "occurrence:" + r["occurrence_id"] if r.get("occurrence_id") else ""


def _oa_observations(record, source):
    if record.get("oa_evidence"):
        return record["oa_evidence"]
    if type(record.get("is_oa")) is not bool:
        return []
    fields = {k: record[k] for k in _OA_FIELDS if k in record}
    return [dict(fields, source=source, block=record.get("block", ""))]


def _merge_venue(chosen, other, legacy):
    """Choose identifiers together with their source venue, never across different venues."""
    venue = chosen.get("journal") or ""
    candidate = other.get("journal") or ""
    replace = candidate and (not venue or venue.lower().startswith("arxiv") and not candidate.lower().startswith("arxiv"))
    if legacy:
        # The original archive writer chose the scalar ISSN and venue independently.
        if not chosen.get("issn") and other.get("issn"):
            chosen["issn"] = other["issn"]
        if replace:
            chosen["journal"] = candidate
        return
    if replace:
        chosen["journal"] = candidate
        chosen["issn"] = other.get("issn", "")
        chosen.pop("issns", None)
        chosen.pop("container_title", None)
    elif venue != candidate:
        return
    container, incoming = chosen.get("container_title"), other.get("container_title")
    if container and incoming and container != incoming:
        return
    if not container and incoming:
        if chosen.get("issn") and other.get("issn") != chosen["issn"]:
            return
        # Changing the effective export container must retain direct support for
        # every selected identifier, including the secondary identifiers.
        if incoming != venue and chosen.get("issns") and chosen["issns"] != other.get("issns"):
            return
        chosen["container_title"] = incoming
    if container and not incoming and (other.get("journal") or "") != container:
        return
    if not chosen.get("issn") and other.get("issn"):
        chosen["issn"] = other["issn"]
    if not chosen.get("issns") and other.get("issns") and other["issns"][0] == chosen.get("issn"):
        chosen["issns"] = other["issns"]


def merge(records: list[dict], *, record_key=rec_key, legacy_bibliography=False) -> list[dict]:
    """Deduplicate across members. Keeps the richest copy (longest abstract,
    highest citation count, first DOI seen) and records provenance:
    found_by = ["backend@member", ...], first_seen = earliest member date."""
    by = {}
    first_clocks = {}
    titles = {}
    observations = {}
    bibliography_observations = {}
    from bibliography import FIELDS as bibliography_fields
    for r in records:
        k = record_key(r)
        if not k:
            r = dict(r, occurrence_id=f"unarchived/{uuid.uuid4()}")
            k = rec_key(r)
        title = " ".join((r.get("title") or "").casefold().split())
        if title:
            titles.setdefault(title, set()).add(k)
        source = f"{r.get('backend', '?')}@{r.get('member', '?')}"
        tags = list(r.get("found_by") or [source])
        metadata_evidence = bibliography_observations.setdefault(k, {})
        for field in bibliography_fields:
            candidates = list(r.get("bibliography_evidence", {}).get(field, []))
            candidates.extend(r.get("bibliography_conflicts", {}).get(field, []))
            if candidates or r.get(field):
                if r.get(field) and not any(item["value"] == r[field] for item in candidates):
                    # A legacy merged row cannot identify which member supplied
                    # this field. Keep that attribution explicitly unknown.
                    candidates.insert(0, {"value": r[field], "source": tags[0] if len(tags) == 1 else "unknown"})
                field_evidence = metadata_evidence.setdefault(field, [])
                for observation in candidates:
                    if observation not in field_evidence:
                        field_evidence.append(observation)
        for observation in _oa_observations(r, source):
            evidence = observations.setdefault(k, [])
            if observation not in evidence:
                evidence.append(observation)
        first_date = r.get("first_seen") or r.get("member_date", "")
        first_at = r.get("first_seen_at")
        if not first_at and first_date == r.get("member_date"):
            first_at = r.get("member_recorded_at")
        clock = audit.clock_key(first_at or first_date)
        if k not in by:
            c = dict(r)
            c["found_by"] = tags                      # an already-merged record keeps its provenance
            c["first_seen"] = first_date
            if first_at:
                c["first_seen_at"] = first_at
            first_clocks[k] = clock
            c["blocks"] = list(r.get("blocks") or [r.get("block", "")])
            if k.startswith("occurrence:"):
                c["match_review"] = "insufficient bibliographic metadata"
            by[k] = c
        else:
            c = by[k]
            if r.get("citation_links"):
                links = list(c.get("citation_links", []))
                links.extend(link for link in r["citation_links"] if link not in links)
                c["citation_links"] = links
            for tag in tags:
                if tag not in c["found_by"]:
                    c["found_by"].append(tag)
            if r.get("block") and r["block"] not in c["blocks"]:
                c["blocks"].append(r["block"])
            if len(r.get("abstract") or "") > len(c.get("abstract") or ""):
                c["abstract"] = r["abstract"]
            if r.get("cited_by") is not None and (c.get("cited_by") is None or r["cited_by"] > c["cited_by"]):
                c["cited_by"] = r["cited_by"]
                c.pop("reported_cited_by", None)
            _merge_venue(c, r, legacy_bibliography)
            for f in ("doi", "url", "year", "title", "authors", *bibliography_fields):
                if not c.get(f) and r.get(f):
                    if f == "issns" or (f == "container_title" and not legacy_bibliography):
                        continue
                    if f == "publication_type_raw" and r.get("publication_type") != c.get("publication_type"):
                        continue
                    if f == "year_raw" and c.get("year"):
                        continue
                    if f in ("author_names", "editor_names"):
                        byline = "authors" if f == "author_names" else "editors"
                        if [person["display"] for person in r[f]] != (c.get(byline) or []):
                            continue
                    c[f] = r[f]
            if c.get("year"):
                c.pop("year_raw", None)
            if first_date and (not first_clocks[k] or clock < first_clocks[k]):
                first_clocks[k] = clock
                c["first_seen"] = first_date
                c.pop("first_seen_at", None)
                if first_at:
                    c["first_seen_at"] = first_at
    for key, fields in bibliography_observations.items():
        conflicts = {field: evidence for field, evidence in fields.items()
                     if any(item["value"] != evidence[0]["value"] for item in evidence[1:])}
        if conflicts:
            by[key]["bibliography_conflicts"] = conflicts
        if fields:
            by[key]["bibliography_evidence"] = fields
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
    return sorted(by.values(), key=lambda x: x["cited_by"] if x.get("cited_by") is not None else -1, reverse=True)


def _finish_oa_update(manifest, src, digest, write):
    # On retry the records may still be the previous snapshot or already be the new one.
    if src.pop("pending_oa_records_sha256") == digest:
        src["oa_records_sha256"] = digest
    write(manifest, src)


def oa_pass(outdir: Path, member_ids=None, log: logging.Logger | None = None, *, who=None, reason=None) -> dict:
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
    who = who or os.environ.get("LIBRARIAN_ACTOR")
    reason = reason or os.environ.get("LIBRARIAN_REASON")
    stats = {"members": 0, "dois": 0, "fetched": 0, "oa": 0, "unresolved": 0}
    checked, opened, failures = set(), set(), {}
    selected = select_members(outdir, members(outdir), member_ids)
    for m in selected:
        manual = m["kind"] == "manual"
        manifest = m["path"] / "source.json"

        def save(path, value, *, indent=2):
            audit.versioned_write(outdir, path, value, "oa_enrichment", who, reason, indent=indent,
                                  evidence={"provider": "Unpaywall", "member": m["id"]})

        with ExitStack() as locks:
            if not manual:
                # Serialize with recovery before taking the projection or cache lock.
                writer_lock = m["path"] / "writer.lock"
                if writer_lock.is_symlink():
                    raise ValueError(f"{writer_lock}: linked writer lock")
                if writer_lock.is_file():
                    locks.enter_context(file_lock(writer_lock))
            locks.enter_context(file_lock(manifest if manual else m["path"] / "all_records.json"))
            if manual:
                recs, _ = _read_manual_records(m)
                if "pending_oa_records_sha256" in m["source"]:
                    _finish_oa_update(manifest, m["source"], _records_sha256(recs), save)
                loaded = [(m["path"] / "records.json", recs)]
            else:
                files = sorted((m["path"] / "records").glob("*.json")) + [m["path"] / "all_records.json"]
                loaded = [(f, json.loads(f.read_text(encoding="utf-8"))) for f in files if f.exists()]
            dois = {librarian.doi_key(r.get("doi")) for _, recs in loaded for r in recs
                    if (r.get("doi") or "").strip() and "is_oa" not in r}
            before = librarian.read_oa_cache(cfile)
            cache = librarian.unpaywall_cached(sorted(dois - checked), cfile, errors=failures)
            checked.update(dois)
            stats["fetched"] += sum(1 for d in dois if d in cache and d not in before)
            touched = False
            for f, recs in loaded:
                changed = False
                seal_update = manual and ("records_sha256" in m["source"] or
                              any(cache.get(d) != before[d] for d in dois & before.keys()))
                if seal_update and "records_sha256" not in m["source"]:
                    # Older imports used the raw OA cache for replay. A scrubbed copy needs its own digest.
                    m["source"]["records_sha256"] = _records_sha256(recs)
                for r in recs:
                    d = librarian.doi_key(r.get("doi"))
                    if d and "is_oa" not in r and cache.get(d):
                        r.update({k: cache[d][k] for k in _OA_FIELDS if k in cache[d]})
                        changed = True
                if changed:
                    if seal_update:
                        _validate_records(recs, f)
                        digest = _records_sha256(recs)
                        # Authorize both snapshots until the atomic record replacement succeeds.
                        m["source"]["pending_oa_records_sha256"] = digest
                        save(manifest, m["source"])
                    save(f, recs, indent=1)
                    if seal_update:
                        _finish_oa_update(manifest, m["source"], digest, save)
                    touched = True
        stats["members"] += 1
        opened.update(d for d in dois if cache.get(d, {}).get("is_oa"))
        log.info("  %-24s %s", m["id"], "updated" if touched else "nothing to add")
    not_found = {doi: failures.pop(doi) for doi in list(failures) if failures[doi]["kind"] == "not_found"}
    stats.update(dois=len(checked), oa=len(opened), unresolved=len(failures), not_found=len(not_found))
    audit.operation(outdir, "oa_lookup", "project", None, stats, who, reason,
                    evidence={"provider": "Unpaywall", "selected_members": [member_ref(m) for m in selected], "unresolved": failures,
                              "not_found": not_found})
    if not_found:
        log.info("Unpaywall returned HTTP 404 for %d DOIs. Open-access status is unknown.", len(not_found))
    for doi, error in failures.items():
        log.warning("Unresolved Unpaywall DOI %s (%s, %s)", doi, error["kind"], error["code"])
    log.info("%d members, %d distinct DOIs, %d fetched, %d open access, %d unresolved",
             stats["members"], stats["dois"], stats["fetched"], stats["oa"], stats["unresolved"])
    return stats


def correction_notes(selected):
    included = {m["id"] for m in selected if m["kind"] == "manual" and not m.get("exploratory")}
    notes = []
    for member in selected:
        prior = member.get("source", {}).get("supersedes")
        if prior in included and member["id"] in included:
            notes.append(f"Both the correction {member['id']} and original {prior} are included. "
                         f"After checking the correction, use project.py exclude manual/{prior} to omit the original.")
    return notes


def status(outdir: Path) -> str:
    import report
    import review_decisions
    p = load_project(outdir)
    ms = members(outdir, p)
    lines = [f"project: {p['name']}  ({outdir})", p["description"] or "", ""]
    draft = report.load_project(outdir)
    children = {}
    for child, parent in draft["retry_parents"].items():
        children.setdefault(parent, []).append(child)
    for m in ms:
        source = m.get("source", {})
        label = " / ".join(filter(None, [source.get("display_name") or source.get("name"), m["label"]]))
        if m["kind"] == "run":
            data = report.load_run(m["path"], with_context=False)
            counts = report.stats(data)
            reported, retrieved, retained = counts["n_identified"], counts["n_retrieved"], counts["n_fetched"]
            state = data.get("state") or "legacy (state unknown)"
        else:
            retained = retrieved = len(member_records(m))
            reported = source.get("reported_hits")
            state = source.get("citation_search", {}).get("status", "archived")
        flags = ["exploratory"] if m.get("exploratory") else []
        relation = source or m.get("meta", {})
        for field in ("retry_of", "same_search_as", "supersedes", "search_id"):
            if relation.get(field):
                flags.append(f"{field}={relation[field]}")
        if m["kind"] == "run" and m["id"] in children:
            flags.append("retried_by=" + ", ".join(children[m["id"]]))
        zone = audit.clock_zone(relation.get("recorded_local") or m["date"])
        lines.append(f"{member_ref(m)}  {m['date'][:19]} {zone}  {m['method']}  {label}  {state}  "
                     f"reported={reported if reported is not None else 'unknown'} "
                     f"retrieved={retrieved} retained={retained}  " + " ".join(flags))
        if m["kind"] == "run":
            if m["id"] in draft["invalid_retry_links"]:
                lines.append(f"Invalid retry link for {m['id']}: {draft['invalid_retry_links'][m['id']]}")
            for _, block, backend, detail in report._failed_calls(data):
                lines.append(f"Failed call {block}/{backend}: {detail.get('message') or 'details unknown'}")
    if not ms and not p["exclude"]:
        lines.append("No published archives. Check the invocation logs for prior attempts.")
    if draft["members"]:
        totals = report.stats(draft)
        hits, retrieved, unique = (totals[k] if totals[k] is not None else "unknown"
                                   for k in ("n_identified", "n_retrieved", "n_unique"))
        lines.append(f"Formal project: database hits={hits} retrieved={retrieved} unique={unique}")
        lines.append(review_decisions.screening_progress(draft))
    lines.extend(draft["project_notes"])
    lines.extend(correction_notes(ms))
    lines.extend(review_decisions.review_notes(draft))
    if p["exclude"]:
        lines.append(f"\nexcluded: {', '.join(p['exclude'])}")
    for state_file in sorted((Path(outdir) / "citation_searches").glob("*/state.json")):
        state = read_json(state_file, {}, required=True)
        if not state.get("import_id"):
            lines.append(f"\nUnpublished citation search: {state_file.parent.name}. After the worker exits, "
                         f"publish saved pages offline: project.py snowball --publish {state_file.parent.name}")
    inbox = Path(outdir) / "inbox"
    if inbox.exists() and any(inbox.iterdir()):
        lines.append("\ninbox has files waiting: python project.py ingest --inbox")
        lines.extend(_inbox_recovery(Path(outdir)))
    receipts = [e for e in audit.stored_events(outdir, groups=("reports",))
                if e["action"] == "report" and e["target"] == "project"]
    if receipts:
        last = max(receipts, key=lambda e: (audit.chronological_key(e), e["id"]))
        lines.append(f"\nlast project report: {last['at']} (receipt {last['id']})")
    if (Path(outdir) / "pdfs").exists():
        import pdf_downloads
        lines.extend(pdf_downloads.status_lines(outdir))
    for file in sorted((Path(outdir) / "verification").glob("verify-*/artifact.json")):
        artifact = read_json(file, {}, required=True)
        lines.append(f"DOI verification {file.parent.name}: {artifact.get('status', 'unknown')}")
    for file in sorted((Path(outdir) / "screening_assistance").glob("*/artifact.json")):
        lines.append(f"Screening assistance: {file.parent.name}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------

def history_entries(outdir, p, raw):
    """Combine project decisions with the immutable acquisition and publication evidence."""
    decisions = p.get("history", [])
    rows = list(decisions) + audit.project_observations(raw, decisions)
    rows.extend(audit.stored_events(outdir))

    def read_evidence(file):
        try:
            return read_json(file, {})
        except ValueError as error:
            rows.append(audit.unavailable(outdir, file, error))
            return {}

    forms = {}
    for entry in rows:
        if entry["action"] == "report":
            observed = (entry.get("evidence") or {}).get("screening_input") or {}
            file = "screening.json" if entry["target"] == "project" else entry["target"] + "/prisma.json"
            forms.update((e["id"], e) for e in audit.form_observations(file, observed))
    for file in [outdir / "screening.json", *(outdir / "runs").glob("*/prisma.json")]:
        observed = read_evidence(file)
        forms.update((e["id"], e) for e in audit.form_observations(file.relative_to(outdir).as_posix(), observed))
    known = {e["id"] for e in rows}
    rows.extend(e for key, e in forms.items() if key not in known)

    tie_orders = {}
    run_clocks = {}

    def acquisition(action, key, ident, source, at, evidence, supersedes=None):
        local = source.get("recorded_local") or source.get("ingested")
        rows.append({"id": key, "at": at or None, "recorded_local": local, "recording_zone": audit.clock_zone(local or at),
                     "action": action, "target": ident,
                     "who": source.get("who") or None, "reason": source.get("reason") or None,
                     "before": None, "after": ident, "supersedes": supersedes, "evidence": evidence})

    for folder in sorted((outdir / "manual").glob("*")):
        if folder.is_dir() and not folder.name.startswith("."):
            try:
                src = _source(folder)
            except (OSError, ValueError) as error:
                rows.append(audit.unavailable(outdir, folder / "source.json", error))
                continue
            prior = src.get("supersedes")
            tie_orders["manual/" + folder.name] = src.get("same_time_order", 0)
            acquisition("import", "manual/" + folder.name, folder.name, src,
                        src.get("recorded_at") or src.get("recorded_local") or src.get("ingested"), "manual/" + folder.name + "/source.json",
                        "manual/" + prior if prior else None)
    for folder in sorted((outdir / "runs").glob("*")):
        if folder.is_dir() and not folder.name.startswith("."):
            meta = read_evidence(folder / "meta.json")
            state = read_evidence(folder / "state.json")
            if meta or state or (folder / "counts.json").exists():
                fallback = _stamp_to_date(folder.name)
                at = (meta.get("recorded_at") or state.get("started") or meta.get("recorded_local")
                      or meta.get("started") or (fallback if audit.parse_clock(fallback) else None))
                source = {**state, **meta, "recorded_local": (meta.get("recorded_local") or state.get("recorded_local")
                                                             or meta.get("started") or fallback)}
                run_clocks[folder] = (audit.clock_key(at), meta.get("retry_of"))
                acquisition("search", "runs/" + folder.name, folder.name, source, at,
                            {"archive": "runs/" + folder.name, "status": state.get("status"),
                             "retry_of": meta.get("retry_of", state.get("retry_of")),
                             "search_id": meta.get("search_id", state.get("search_id")),
                             "finished": meta.get("finished") or state.get("finished")})
    for folder in sorted((outdir / "citation_searches").glob("citation-*")):
        if not folder.is_dir():
            continue
        settings = read_evidence(folder / "settings.json")
        state = read_evidence(folder / "state.json")
        acquisition("citation-search", "citation_searches/" + folder.name, folder.name,
                    settings, settings.get("started"),
                    {"archive": "citation_searches/" + folder.name, "status": state.get("status"),
                     "import_id": state.get("import_id")})
    wos = read_evidence(outdir / "manual_wos" / "counts.json")
    for block, session in wos.items():
        earlier = session.get("previous_searches", []) if isinstance(session, dict) else []
        if not isinstance(earlier, list):
            rows.append(audit.unavailable(outdir, outdir / "manual_wos/counts.json", f"invalid sessions for {block}"))
            continue
        for i, item in enumerate([*earlier, session]):
            item = item if isinstance(item, dict) else {"reported_hits": item}
            key = item.get("search_id") or f"{block}/{i}"
            if not isinstance(key, str):
                rows.append(audit.unavailable(outdir, outdir / "manual_wos/counts.json", f"invalid ID for {block}"))
                continue
            acquisition("wos-search", "wos/" + key, block, item, item.get("recorded_at"),
                        {"file": "manual_wos/counts.json", "search_id": key, "reported_hits": item.get("reported_hits"),
                         "search_date": item.get("search_date")})
    # For old observations the time is unknown. The stable list order retains
    # the transaction order when a clock resolution is shared by two events.
    tie_orders.update(("runs/" + run.name, rank) for run, rank in _tied_run_orders(run_clocks).items())
    return sorted(rows, key=lambda e: (audit.chronological_key(e), tie_orders.get(e["id"], 0)))


def main() -> int:
    import review_decisions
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
    s.add_argument("--backends-file", help="provider configuration for validating the approved names")
    s = sub.add_parser("approve-backends", help="record a researcher-approved database list")
    s.add_argument("backends", nargs="+")
    s.add_argument("--backends-file", help="provider configuration for validating the approved names")
    s = sub.add_parser("history", help="show project decisions, corrections and archived actions")
    s.add_argument("--json", action="store_true", help="return the event list as JSON (unknown fields are null)")
    s = sub.add_parser("clarify", help="append a dated clarification to an existing event")
    s.add_argument("event_id")
    s.add_argument("text")
    s = sub.add_parser("verify-evidence", help="record a dated checksum of a project evidence file (point-in-time verification)")
    s.add_argument("file", help="path relative to the research directory")
    review_decisions.add_parsers(sub)
    sub.add_parser("status", help="members, counts, inbox, last report")
    s = sub.add_parser("verify-dois", help="save read-only DOI metadata and publication-status observations")
    s.add_argument("--backends", nargs="+", required=True, choices=("crossref", "openalex"))
    s.add_argument("--members", nargs="+", help="included formal archive IDs or runs/ID/manual/ID refs")
    s.add_argument("--keys", nargs="+", help="portable record keys")
    s.add_argument("--limit", type=int, default=25)
    s.add_argument("--find-candidates", action="store_true", help="ask Crossref for DOI candidates requiring review")
    s.add_argument("--candidate-limit", type=int, default=3)
    s.add_argument("--notice-limit", type=int, default=100)
    s.add_argument("--timeout", type=float, default=45)
    s = sub.add_parser("suggest-screening", help="save researcher-authored rule suggestions without deciding screening")
    s.add_argument("--rules", required=True, help="rules JSON in the researcher's workspace")
    s.add_argument("--members", nargs="+", help="included formal archive IDs or portable refs")
    s = sub.add_parser("sample-screening", help="save a reproducible review sample of exclusions or unmatched candidates")
    s.add_argument("--size", type=int, required=True)
    s.add_argument("--seed", required=True)
    s.add_argument("--population", choices=("excluded", "unmatched"), default="excluded")
    s.add_argument("--suggestions-id", help="suggestions artifact for an unmatched population")
    s.add_argument("--members", nargs="+", help="included formal archive IDs or portable refs")
    s = sub.add_parser("snowball", help="one generation of citation searching from explicit seed DOIs")
    s.add_argument("--seeds", nargs="+", help="seed DOIs (no recursive expansion)")
    s.add_argument("--backends", nargs="+", choices=("openalex", "semanticscholar"))
    s.add_argument("--direction", choices=("backward", "forward", "both"))
    s.add_argument("--limit", type=int, help="maximum received rows per seed/provider/direction")
    s.add_argument("--timeout", type=float, default=45)
    s.add_argument("--exploratory", action="store_true")
    s.add_argument("--publish", metavar="SEARCH_ID", help="publish saved pages offline after interruption")
    s = sub.add_parser("ingest", help="bring external records in as a manual source")
    s.add_argument("files", nargs="*", help="RIS / BibTeX / CSV / JSON files")
    s.add_argument("--inbox", action="store_true", help="ingest every file in <outdir>/inbox")
    s.add_argument("--exploratory", action="store_true", default=None,
                   help="archive a pilot export outside formal project totals (linked batches inherit this setting)")
    s.add_argument("--name", help="source name (default: corrected source name or first file's stem)")
    s.add_argument("--block", help="block to file the records under (default: corrected block or MANUAL)")
    s.add_argument("--kind", default="auto", choices=("auto", "ris", "bibtex", "bib", "csv", "json"))
    s.add_argument("--origin", help="where from (e.g. 'Zotero library X', 'WoS UI')")
    s.add_argument("--method", choices=METHODS,
                   help="PRISMA 2020 identification method (inherits the linked search method, otherwise other)")
    s.add_argument("--note", default="")
    s.add_argument("--reported-hits", type=int, default=_UNSET, help="database hit count recorded by the operator")
    s.add_argument("--platform", help="platform used for the original search")
    s.add_argument("--search-query", help="verbatim search string used on the original platform")
    s.add_argument("--search-date", help="operator-recorded database search date (YYYY-MM-DD)")
    s.add_argument("--same-search-as", metavar="IMPORT_ID", default="",
                   help="link these exports to a prior manual search for repeat retrieval accounting")
    s.add_argument("--supersedes", metavar="IMPORT_ID", default="",
                   help="record a correction using the original search details by default (requires actor and reason)")
    s = sub.add_parser("oa", help="open-access lookup (Unpaywall) over members that lack it")
    s.add_argument("--members", nargs="+", default=None, help="restrict to these member ids")
    s = sub.add_parser("download-pdfs", help="download PDFs from saved positive open-access links")
    s.add_argument("--members", nargs="+", help="included member IDs (default: included formal members)")
    s.add_argument("--keys", nargs="+", help="portable record keys from project.py records")
    s.add_argument("--limit", type=int, help="maximum eligible records (default: 25)")
    s.add_argument("--timeout", type=float, help="deadline in seconds per PDF transfer, including redirects (default: 45)")
    s.add_argument("--allow-local-network", action="store_true", default=None,
                   help="allow PDF downloads from local and institutional network addresses")
    s.add_argument("--max-bytes", type=int, help="maximum bytes per downloaded PDF (default: 104857600)")
    s.add_argument("--retry", metavar="DOWNLOAD_ID", help="retry failed or unfinished files from this invocation")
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
    if args.cmd in ("status", "records", "history") and not has_project_evidence(outdir, allow_unpublished=args.cmd == "status"):
        print(f"No research project evidence in {outdir}", file=sys.stderr)
        return 2
    changes = {"init", "label", "exclude", "include", "alias", "approve-backends", "clarify", "verify-evidence"}
    changes.update(review_decisions.COMMANDS - {"records"})
    log = setup_logging("project", args, outdir)
    try:
        if args.cmd in ("download-pdfs", "verify-dois", "suggest-screening", "sample-screening"):
            import pdf_downloads
            pdf_downloads.guard_sources(outdir)
        if args.cmd in changes:
            with file_lock(outdir / "project.json"):
                return _dispatch(args, outdir, log, editing=True)
        return _dispatch(args, outdir, log)
    except KeyboardInterrupt:
        log.error("Interrupted %s. Check status and history for completed actions.", args.cmd)
        return 130
    except (RuntimeError, ValueError, OSError) as e:
        # a refusal from the tool itself (no CONTACT_EMAIL for the Unpaywall
        # pass, say) is a message, not a traceback -- librarian.py --pdfs has
        # said so since 3.5.1 and this second caller had been left behind
        log.error("%s", e)
        return 2
    finally:
        close_logging(log)


def _dispatch(args, outdir: Path, log: logging.Logger, *, editing=False) -> int:
    import review_decisions

    raw = read_json(outdir / "project.json", {})
    p = load_project(outdir, editing=editing, manifest=raw)
    who, reason = audit.identity(args)
    if editing:
        who, reason = audit.identity(args, required=True)
        history = p.setdefault("history", [])
        history.extend(audit.project_observations(raw, history))
        if args.cmd == "approve-backends" or args.cmd == "init" and args.backends:
            _check_database_approver(history, who)
            _check_backend_names(args.backends, args.backends_file)
        if args.cmd in ("include", "exclude", "label"):
            index = _archive_index(outdir, p)
            ref = resolve_member(index, args.member)
            operands = {key for key in (ref, ref.split("/", 1)[1]) if index.get(key) == [ref]}
            action = "label" if args.cmd == "label" else "exclude"
            previous = next((e for e in reversed(history) if e["action"] == action and e["target"] in operands), None)
    if args.cmd in review_decisions.COMMANDS:
        review_decisions.handle(args, outdir, p)
        if editing:
            write_json(outdir / "project.json", p)
        return 0
    if args.cmd == "history":
        rows = history_entries(outdir, p, raw)
        if args.json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))
        else:
            for e in rows:
                stamp = e["at"] or "time unknown"
                if e["at"] and audit.clock_zone(e["at"]) == "timezone unknown":
                    stamp += " (timezone unknown, cross-zone order uncertain)"
                print(f"{e['id']}  {stamp}  {e['who'] or 'actor unknown'}  "
                      f"{e['action']} {e['target']}  {json.dumps(e['after'], ensure_ascii=False)}  "
                      f"({e['reason'] or 'reason unknown'})"
                      + (f"  supersedes {e['supersedes']}" if e.get("supersedes") else "")
                      + (f"  [{e['status']}]" if e.get("status") else ""))
        return 0
    if args.cmd == "init":
        for key, val in (("name", args.name), ("description", args.description)):
            audit.record(p, key, "project", raw.get(key), val, who, reason)
        if args.backends:
            p["approved_backends"] = list(dict.fromkeys(args.backends))
            audit.record(p, "approved_backends", "project", raw.get("approved_backends"), p["approved_backends"],
                         who, reason)
        outdir.mkdir(parents=True, exist_ok=True)
        p.update({"name": args.name, "description": args.description,
                  "created": p.get("created") or time.strftime("%Y-%m-%d")})
        for sub_ in ("runs", "manual", "inbox", "logs"):
            (outdir / sub_).mkdir(exist_ok=True)
        log.info("initialised %s -> %s", p["name"], outdir / "project.json")
    elif args.cmd == "status":
        print(status(outdir))
    elif args.cmd == "ingest":
        if args.inbox and args.files:
            raise ValueError("Choose explicit import files or --inbox.")
        options = dict(block=args.block, kind=args.kind, who=who or "", reason=reason, origin=args.origin,
                       method=args.method, note=args.note, log=log,
                       supersedes=args.supersedes, same_search_as=args.same_search_as,
                       reported_hits=args.reported_hits, search_date=args.search_date, platform=args.platform,
                       search_query=args.search_query, exploratory=args.exploratory)
        try:
            if args.inbox:
                done = ingest_inbox(outdir, name=args.name, **options)
                log.info("%d source(s) ingested from inbox", len(done))
            elif args.files or args.supersedes:
                ingest(outdir, args.files, args.name or None, **options)
            else:
                log.error("give files or --inbox")
                return 2
        except (ValueError, OSError) as e:
            raise RuntimeError(f"could not archive import: {e}") from e
    elif args.cmd == "snowball":
        import citation_search
        if args.publish:
            if args.seeds or args.backends or args.direction or args.limit is not None or args.exploratory:
                raise ValueError("--publish uses archived settings; omit acquisition options")
            src = citation_search.publish(outdir, args.publish)
        else:
            if not args.seeds or not args.backends or not args.direction or args.limit is None:
                raise ValueError("snowball requires --seeds, --backends, --direction and --limit")
            src = citation_search.search(outdir, args.seeds, args.backends, args.direction, args.limit,
                                         who=who, reason=reason, exploratory=args.exploratory, timeout=args.timeout)
        log.info("Citation search %s -> %s (%s): %d retrieved records", src["acquisition_id"],
                 src["import_id"], src["citation_search"]["status"], src["n_records"])
        return int(src["citation_search"]["status"] == "partial")
    elif args.cmd == "oa":
        return int(bool(oa_pass(outdir, args.members, log, who=who, reason=reason)["unresolved"]))
    elif args.cmd == "verify-dois":
        import doi_verification
        result = doi_verification.verify(outdir, args.backends, member_ids=args.members, keys=args.keys,
                                         limit=args.limit, find_candidates=args.find_candidates,
                                         candidate_limit=args.candidate_limit, notice_limit=args.notice_limit,
                                         timeout=args.timeout, who=who, reason=reason)
        log.info("DOI verification %s: %s; %d records; %d beyond cap", result["id"], result["status"],
                 len(result["records"]), result["not_selected"])
        return int(result["status"] != "complete")
    elif args.cmd == "suggest-screening":
        import screening_assistance
        result = screening_assistance.suggest(outdir, args.rules, member_ids=args.members, who=who, reason=reason)
        summary = result["summary"]
        log.info("Screening suggestions %s: %d unique records, %d matched, %d unmatched, %d missing abstracts",
                 result["id"], summary["unique_records"], summary["matched_records"], summary["unmatched_records"], summary["missing_abstracts"])
        return 0
    elif args.cmd == "sample-screening":
        import screening_assistance
        result = screening_assistance.sample(outdir, size=args.size, seed=args.seed, population=args.population,
                                            suggestions_id=args.suggestions_id, member_ids=args.members, who=who, reason=reason)
        log.info("Screening sample %s: %d of %d candidates (requested %d)", result["id"], result["sample_size"],
                 result["population_size"], result["requested_size"])
        return 0
    elif args.cmd == "download-pdfs":
        import pdf_downloads
        if args.retry:
            if any(value is not None for value in (args.members, args.keys, args.limit, args.timeout, args.max_bytes, args.allow_local_network)):
                raise ValueError("--retry uses archived scope and limits; omit selection and transfer options")
            state = pdf_downloads.retry(outdir, args.retry, who=who, reason=reason)
        else:
            state = pdf_downloads.download(outdir, args.members, args.keys,
                                          25 if args.limit is None else args.limit,
                                          timeout=45 if args.timeout is None else args.timeout,
                                          max_bytes=pdf_downloads.MAX_BYTES if args.max_bytes is None else args.max_bytes,
                                          allow_local_network=bool(args.allow_local_network),
                                          who=who, reason=reason)
        log.debug("PDF attribution: %s / %s", state.get("who"), state.get("reason"))
        for diagnostic in state.get("diagnostics", []):
            log.warning("%s", diagnostic)
        counts = state["summary"]
        log.info("PDF download %s: %s; %d downloaded, %d cached, %d failed; %d skipped, %d eligible beyond cap",
                 state["id"], state["status"], counts["downloaded"], counts["cached"], counts["failed"],
                 counts["skipped"], counts["not_selected"])
        if "original_selection" in counts:
            original = counts["original_selection"]
            log.info("Retry targets: %d from %s pending parent records. Original PDF download %s: cap %s, selected %s, beyond cap %s.",
                     counts["retry_targets"], counts.get("pending_parent_records", "unknown"), original["id"] or "unknown",
                     *("unknown" if original[k] is None else original[k] for k in ("limit", "selected", "not_selected")))
        return int(state["status"] != "complete")
    elif args.cmd in ("exclude", "include"):
        ex = set(p["exclude"])
        audit.record(p, "exclude", ref, bool(ex & operands), args.cmd == "exclude", who, reason, prior=previous)
        ex.difference_update(operands)
        if args.cmd == "exclude":
            ex.add(ref)
        p["exclude"] = sorted(ex)
        log.info("%s %s", args.cmd, args.member)
    elif args.cmd == "label":
        old = next((p["labels"][k] for k in (ref, args.member, ref.split("/", 1)[1])
                    if k in operands and k in p["labels"]), None)
        audit.record(p, "label", ref, old, args.text, who, reason, prior=previous)
        for key in operands:
            p["labels"].pop(key, None)
        p["labels"][ref] = args.text
        log.info("Labelled %s: %s", ref, args.text)
    elif args.cmd == "alias":
        resolved_aliases({**p["block_aliases"], args.old: args.new})
        audit.record(p, "alias", args.old, p["block_aliases"].get(args.old), args.new, who, reason)
        p["block_aliases"][args.old] = args.new
        log.info("Block alias %s -> %s", args.old, args.new)
    elif args.cmd == "approve-backends":
        approved = list(dict.fromkeys(args.backends))
        audit.record(p, "approved_backends", "project", p.get("approved_backends"), approved, who, reason)
        p["approved_backends"] = approved
        log.info("Approved databases: %s", ", ".join(approved))
    elif args.cmd == "clarify":
        entry = next((e for e in history_entries(outdir, p, raw) if e["id"] == args.event_id), None)
        if entry is None:
            raise ValueError("Unknown event ID. Find the original event with project.py history.")
        if entry["action"] == "screening-form" and entry["id"] not in {e["id"] for e in p["history"]}:
            p["history"].append(entry)
        audit.record(p, "clarification", args.event_id, None, args.text, who, reason, prior=None)
    elif args.cmd == "verify-evidence":
        file = (outdir / args.file).resolve()
        parts = file.relative_to(outdir).parts
        if (not parts or parts[0] not in {"runs", "manual", "manual_wos", "journals", "screening.json"}
                or not file.is_file()):
            raise ValueError("Choose an archived research evidence file in this project.")
        digest = audit.blob(outdir, file.read_bytes())
        audit.record(p, "verification", file.relative_to(outdir).as_posix(), None, digest, who, reason)
    if editing:
        write_json(outdir / "project.json", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
