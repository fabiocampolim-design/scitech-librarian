#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
journals.py -- journal metrics for a research directory (impact-factor-like
figures, kept by year so their evolution is visible).

    python journals.py fetch                      # every journal seen in lit/, all providers available
    python journals.py fetch --providers openalex --refresh
    python journals.py import-scimago scimagojr_2024.csv --year 2024 [--all]
    python journals.py import-jcr JCR_JournalResults_*.csv       # Journal Citation Reports downloads
    python journals.py list --missing jcr_if                      # what to look up by hand
    python journals.py import-csv jcr.csv --provider jcr_if --year 2023 --name-col "Journal name" --value-col "JIF"
    python journals.py show [--metric openalex_2yr]

Store: <outdir>/journals/metrics.json, one entry per journal keyed by ISSN
(else normalised name). Metric values and quartiles are keyed by metric and
year. Importing the same metric/year again updates that observation. Older
year-only quartiles retain their unknown provider.

Providers
---------
openalex   no key. 2yr_mean_citedness (an impact-factor-like 2-year mean
           citations per work), h-index, i10, works and citations by year.
           OpenAlex serves only the current value, so it is stored under the
           fetch year: a snapshot series builds up over time.
scopus     SCOPUS_API_KEY. Serial Title API: CiteScore per year, SJR, SNIP --
           full history in one call.
scimago    no key, no API: download the year's CSV from scimagojr.com
           (Journal Rankings -> Download data) and import it. SJR, H index,
           quartile for ~30,000 journals -- this is the "all journals" path.
jcr        Clarivate's Journal Impact Factor is proprietary and has no free
           API; licensed users export a CSV from JCR and import it with
           import-csv --provider jcr_if.

Metric names used everywhere (reports, --min-metric):
  openalex_2yr  openalex_h  scopus_citescore  sjr  scopus_sjr  scimago_sjr  snip  scimago_h  jcr_if
  plus any --provider name you import.

Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import logging
from copy import deepcopy
import math
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

if __name__ == "__main__":
    # Resolve companions from this installation, never from the working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import librarian_audit as audit
try:
    import librarian
except ImportError:                       # drop-in installs may keep the old name
    import litscan as librarian           # type: ignore
_extract = librarian._extract
VERSION = librarian.VERSION
from bibliography import issn_values, issn_problem
from project import (add_common_args, close_logging, has_project_evidence, load_project, member_records, members,
                     resolve_outdir, setup_logging, read_json, file_lock)

METRICS = {"openalex_2yr": "OpenAlex 2-yr mean citedness", "openalex_h": "OpenAlex h-index",
           "scopus_citescore": "Scopus CiteScore", "sjr": "SCImago Journal Rank",
           "scimago_sjr": "SJR from SCImago", "scopus_sjr": "SJR from Scopus",
           "snip": "Scopus SNIP", "scimago_h": "SCImago H index", "jcr_if": "JCR Impact Factor"}
PROVIDERS = ("openalex", "scopus")


def norm_name(s: str) -> str:
    s = (s or "").casefold()
    s = re.sub(r"^(the|die|le|la|il)\s+", "", s)
    s = re.sub(r"[\W_]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_issn(s: str) -> str:
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-?[0-9]{3}[0-9Xx]", s.strip()):
        return ""
    s = s.strip().upper().replace("-", "")
    return f"{s[:4]}-{s[4:]}"


def _identifiers(value):
    return list(dict.fromkeys(i for label in issn_values(value) if (i := norm_issn(label))))


def _remember_ids(entry, provider, fields):
    observation = {key: issn_values(value) for key, value in fields.items() if value}
    if observation:
        history = entry.setdefault("identifier_evidence", {}).setdefault(provider, [])
        if observation not in history:
            history.append(observation)
            for labels in observation.values():
                for label in labels:
                    issue = issn_problem(label)
                    if issue:
                        logging.getLogger("journals").warning("%s %s %r: %s", provider, entry["name"], label, issue)


def _extend_ids(entry, ids):
    # Extend only when one complete source observation supports the resulting set.
    known = set(_identifiers(entry["issn"]))
    if known.issubset(ids):
        entry["issn"].extend(i for i in ids if i not in known)


def _record_ids(rec):
    return _identifiers(rec.get("issns") or rec.get("issn"))


def _year(value):
    if not re.fullmatch(r"[0-9]{4}", str(value)):
        raise ValueError(f"expected a four-digit metric year, got {value!r}")
    return str(value)


def metric_years(series):
    return sorted((y for y in series if re.fullmatch(r"[0-9]{4}", y)), key=int)


def year_warnings(store):
    for entry in store.values():
        for metric, series in entry.get("metrics", {}).items():
            for year in series.keys() - set(metric_years(series)):
                yield f"{entry['name']} / {metric}: ignored invalid stored metric year {year!r}"


def check_metric(store, metric):
    if metric not in METRICS and not any(metric in e.get("metrics", {}) for e in store.values()):
        raise ValueError(f"unknown journal metric: {metric}")


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def store_path(outdir: Path) -> Path:
    return Path(outdir) / "journals" / "metrics.json"


def load_store(outdir: Path) -> dict:
    p = store_path(outdir)
    data = read_json(p, {})
    for key, entry in data.items():
        if (not isinstance(entry, dict) or not isinstance(entry.get("name"), str)
                or any(not isinstance(entry.get(k, []), list)
                       or any(not isinstance(v, str) for v in entry[k])
                       for k in ("aliases", "issn") if k in entry)
                or any(not isinstance(entry.get(k, {}), dict)
                       for k in ("metrics", "fetched", "quartile", "quartiles"))):
            raise ValueError(f"{p}: invalid metrics entry for {key!r}")
        evidence = entry.get("identifier_evidence", {})
        if not isinstance(evidence, dict):
            raise ValueError(f"{p}: invalid identifier evidence for {key!r}")
        for observations in evidence.values():
            if not isinstance(observations, list) or any(
                    not isinstance(fields, dict) or any(not isinstance(labels, list) or
                        not all(isinstance(label, str) for label in labels) for labels in fields.values())
                    for fields in observations):
                raise ValueError(f"{p}: invalid identifier evidence for {key!r}")
        for metric, years in entry.get("metrics", {}).items():
            if (not isinstance(years, dict) or any(type(v) not in (int, float) or not math.isfinite(v)
                                                   for v in years.values())):
                raise ValueError(f"{p}: invalid {metric} series for {key!r}")
        if not all(isinstance(q, str) for q in entry.get("quartile", {}).values()):
            raise ValueError(f"{p}: invalid legacy quartile series for {key!r}")
        for metric, years in entry.get("quartiles", {}).items():
            if not isinstance(years, dict) or not all(isinstance(q, str) for q in years.values()):
                raise ValueError(f"{p}: invalid {metric} quartile series for {key!r}")
    return data


def _save_store(outdir, store, who, reason, evidence):
    load_store(outdir)
    who, reason = audit.identity(argparse.Namespace(who=who, reason=reason))
    audit.versioned_write(outdir, store_path(outdir), store, "journal_metrics", who, reason,
                          evidence=evidence, indent=1)


def save_store(outdir: Path, store: dict, *, who=None, reason=None, evidence=None) -> None:
    with file_lock(store_path(outdir)):
        _save_store(outdir, store, who, reason, evidence)


def _index_entry(idx, keys, entry):
    for key in keys:
        if key:
            if key in idx and idx[key] is not entry:
                idx[key] = None  # several known journals have this alias
            else:
                idx[key] = entry


def _owners(index, identifiers):
    return {id(index[key]): index[key] for issn in identifiers if (key := "issn:" + issn) in index}


class _UnusableISSNs(ValueError):
    """An explicitly supplied identifier failed shape validation."""


def _entry(store: dict, name: str, issns: list, idx: dict | None = None) -> dict:
    """Match any known ISSN. Name-only entries can acquire a confirmed ISSN."""
    idx = alias_index(store) if idx is None else idx
    labels = issn_values(issns)
    issns = _identifiers(labels)
    if labels and not issns:
        raise _UnusableISSNs(f"{name!r}: no usable ISSN in {labels!r}")
    matches = _owners(idx, issns)
    if id(None) in matches:
        raise ValueError(f"ambiguous ISSN for {name!r}: {', '.join(issns)}")
    if len(matches) > 1:
        raise ValueError(f"{name!r}: ISSNs identify distinct journals: {', '.join(issns)}")
    alias = norm_name(name)
    nk = "name:" + alias
    if matches:
        e = next(iter(matches.values()))
    elif issns:
        e = {}
        if nk in store and not store[nk].get("issn") and idx.get(alias) is store[nk]:
            e = store.pop(nk)
        store[issns[0]] = e
    elif alias in idx:
        e = idx[alias]
        if e is None:
            raise ValueError(f"ambiguous journal name {name!r}: an ISSN is required")
    else:
        e = store.setdefault(nk, {})
    e.setdefault("name", name)
    e.setdefault("issn", [])
    _extend_ids(e, issns)
    e.setdefault("aliases", [])
    for a in (norm_name(name), norm_name(e["name"])):
        if a and a not in e["aliases"]:
            e["aliases"].append(a)
    _index_entry(idx, e["aliases"] + ["issn:" + i for i in _identifiers(e["issn"])], e)
    e.setdefault("metrics", {})
    e.setdefault("quartiles", {})
    e.setdefault("fetched", {})
    return e


def _number(value):
    try:
        number = float(str(value).strip().replace(",", "."))
    except ValueError:
        return None
    return round(number, 3) if math.isfinite(number) else None


def put(e: dict, metric: str, year, value, quartile=None) -> None:
    number = _number(value)
    if number is None or year is None:
        return
    year = _year(year)
    e["metrics"].setdefault(metric, {})[year] = number
    if quartile:
        e.setdefault("quartiles", {}).setdefault(metric, {})[year] = quartile
    elif quartile is not None:
        e.get("quartiles", {}).get(metric, {}).pop(year, None)


def _put_sjr(entry, provider, year, value, quartile=None):
    if year is None or _number(value) is None:
        return
    year = _year(year)
    metrics = entry["metrics"]
    existing = metrics.get("sjr", {}).get(year)
    if existing is not None and all(year not in metrics.get(key, {}) for key in ("scimago_sjr", "scopus_sjr")):
        # Older stores shared one SJR slot. Only attribute it when the recorded
        # supplier is unambiguous, and retain unattributed observations separately.
        suppliers = entry.get("fetched", {}).keys() & {"scimago", "scopus", "sjr"}
        old_key = "legacy_sjr"
        if suppliers == {"scimago"}:
            old_key = "scimago_sjr"
        elif suppliers == {"scopus"}:
            old_key = "scopus_sjr"
        old_q = entry.get("quartiles", {}).get("sjr", {}).get(year, "")
        put(entry, old_key, year, existing, old_q)
    key = provider + "_sjr"
    put(entry, key, year, value, quartile)
    # Keep the historical selector available. A direct SCImago table has
    # priority over the Scopus copy in the same year, regardless of arrival order.
    if provider == "scimago" or year not in metrics.get("scimago_sjr", {}):
        # The selector inherits the chosen supplier’s own observation.
        put(entry, "sjr", year, value, entry.get("quartiles", {}).get(key, {}).get(year, ""))


def lookup(store: dict, rec: dict, _index: dict | None = None) -> dict | None:
    """Entry for a record, by ISSN then by normalised journal name."""
    ids = _record_ids(rec)
    idx = _index if _index is not None else alias_index(store)
    matches = _owners(idx, ids)
    if matches:
        if id(None) in matches or len(matches) > 1:
            return None
        return next(iter(matches.values()))
    entry = idx.get(norm_name(rec.get("journal") or ""))
    if issn_values(rec.get("issns") or rec.get("issn")) and (not ids or (entry and entry.get("issn"))):
        return None
    return entry


def alias_index(store: dict) -> dict:
    idx = {}
    for key, e in store.items():
        names = [norm_name(e.get("name") or "")] + e.get("aliases", [])
        ids = e.get("issn", []) + ([key] if not key.startswith("name:") else [])
        issns = _identifiers(ids)
        _index_entry(idx, names + ["issn:" + i for i in issns if i], e)
    return idx


def report_index(store: dict, records) -> dict:
    """Resolve venue names against both stored journals and ISSNs in this report."""
    idx = alias_index(store)
    identified = {id(entry) for key, entry in idx.items() if key.startswith("issn:") and entry}
    names_by_issn = {}
    conflicted_names = set()
    candidates = {}
    candidate_issns = {}
    for record in records:
        ids = _record_ids(record)
        name = (record.get("journal") or "").strip()
        owners = _owners(idx, ids)
        if id(None) in owners or len(owners) > 1:
            conflicted_names.add(norm_name(name))
            continue
        # A known secondary ISSN already resolves this observation. Creating a
        # placeholder for its unindexed primary would manufacture a conflict.
        issn = next((i for i in ids if "issn:" + i in idx), ids[0] if ids else "")
        if not issn:
            continue
        names_by_issn.setdefault(issn, {})[name] = None
        entry = idx.get(norm_name(name))
        if entry and id(entry) not in identified:
            candidates.setdefault(issn, {})[id(entry)] = entry
            candidate_issns.setdefault(id(entry), set()).add(issn)

    for name in conflicted_names:
        idx[name] = None
    for issn, names in names_by_issn.items():
        key = "issn:" + issn
        if key not in idx:
            # A name-only metric needs an unambiguous match in both directions.
            matches = candidates.get(issn, {})
            if (len(matches) == 1 and candidate_issns[next(iter(matches))] == {issn}
                    and not any(norm_name(name) in conflicted_names for name in names)):
                idx[key] = next(iter(matches.values()))
            else:
                idx[key] = {"name": next((n for n in names if n), issn), "issn": [issn]}
        _index_entry(idx, (norm_name(n) for n in names), idx[key])
    return idx


def metric_value(e: dict | None, metric: str):
    """(value, year) of the most recent year on file, or (None, None)."""
    if not e:
        return None, None
    series = e.get("metrics", {}).get(metric) or {}
    years = metric_years(series)
    if not years:
        return None, None
    y = years[-1]
    return series[y], y


def quartile_values(e: dict, metric: str, year: str) -> tuple[str, str]:
    """The selected metric's quartile and any older, unattributed observation."""
    q = e.get("quartiles", {}).get(metric, {}).get(year, "")
    legacy = e.get("quartile", {}).get(year, "")
    mixed_legacy_sjr = (metric == "sjr" and {"scimago", "scopus"} <= e.get("fetched", {}).keys()
                        and all(year not in e.get("metrics", {}).get(key, {})
                                for key in ("scimago_sjr", "scopus_sjr")))
    if q and (mixed_legacy_sjr or metric == "legacy_sjr"):
        return "", ", ".join(dict.fromkeys(v for v in (q, legacy) if v))
    return q, legacy


def collect(outdir: Path) -> dict:
    """{name: [issns]} for every journal seen in the directory's records."""
    seen = {}
    for name, ids in _venues(outdir):
        seen.setdefault(name, set()).update(_identifiers(ids))
    return {k: sorted(v) for k, v in seen.items()}


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

def fetch_openalex(name: str, issns: list) -> dict | None:
    base = "https://api.openalex.org/sources"
    contact = librarian.contact_for("openalex")
    parameters = {"mailto": contact} if contact else {}
    parameters.update(librarian._auth_params(librarian.DEFAULT_BACKENDS["openalex"], base))
    extra = urllib.parse.urlencode(parameters)
    mail = "&" + extra if extra else ""
    for i in issns:
        d = librarian._json(f"{base}?filter=issn:{i}&per-page=1{mail}")
        if d.get("results"):
            return d["results"][0]
    if issns:
        return None
    d = librarian._json(f"{base}?search={urllib.parse.quote(name)}&per-page=1{mail}")
    res = d.get("results") or []
    if res and norm_name(res[0].get("display_name", "")) == norm_name(name):
        return res[0]
    return None


def _add_provider_ids(entry, provider, fields):
    labels = [label for value in fields.values() for label in issn_values(value)]
    ids = _identifiers(labels)
    if labels and not ids:
        raise _UnusableISSNs(f"supplied {provider} fields contain no usable ISSN: {fields!r}")
    known = _identifiers(entry["issn"])
    if ids and known and set(known).isdisjoint(ids):
        raise ValueError(f"supplied {provider} ISSNs {fields!r} disagree with {known}")
    _remember_ids(entry, provider, fields)
    _extend_ids(entry, ids)


def apply_openalex(e: dict, src: dict, year: str) -> None:
    _add_provider_ids(e, "openalex", {"issn": src.get("issn")})
    e["openalex_id"] = src.get("id", "")
    ss = src.get("summary_stats") or {}
    put(e, "openalex_2yr", year, ss.get("2yr_mean_citedness"))
    put(e, "openalex_h", year, ss.get("h_index"))
    put(e, "openalex_i10", year, ss.get("i10_index"))
    for cy in src.get("counts_by_year") or []:
        put(e, "openalex_works", cy.get("year"), cy.get("works_count"))
        put(e, "openalex_cites", cy.get("year"), cy.get("cited_by_count"))
    e["fetched"]["openalex"] = time.strftime("%Y-%m-%d")


def fetch_scopus(issn: str = "", name: str = "") -> dict | None:
    """Serial Title API by ISSN, else by title (exact normalised match)."""
    hdr = librarian._auth_headers(librarian.DEFAULT_BACKENDS["scopus"])
    if issn:
        d = librarian._json(f"https://api.elsevier.com/content/serial/title/issn/{issn}"
                            f"?view=CITESCORE", hdr)
        ent = _extract(d, "serial-metadata-response.entry") or []
        return ent[0] if ent else None
    if not name:
        return None
    d = librarian._json("https://api.elsevier.com/content/serial/title?view=CITESCORE&count=5&title="
                        + urllib.parse.quote(name), hdr)
    for ent in _extract(d, "serial-metadata-response.entry") or []:
        if norm_name(ent.get("dc:title", "")) == norm_name(name):
            return ent
    return None


def apply_scopus(e: dict, src: dict) -> None:
    _add_provider_ids(e, "scopus", {k: src[k] for k in ("prism:issn", "prism:eIssn") if k in src})
    for item in _extract(src, "SJRList.SJR") or []:
        _put_sjr(e, "scopus", item.get("@year"), item.get("$"))
    for item in _extract(src, "SNIPList.SNIP") or []:
        put(e, "snip", item.get("@year"), item.get("$"))
    for yi in _extract(src, "citeScoreYearInfoList.citeScoreYearInfo") or []:
        if str(yi.get("@status", "")).lower().startswith("in"):   # In-Progress tracker, not a year
            continue
        val = _extract(yi, "citeScoreInformationList[0].citeScoreInfo[0].citeScore")
        put(e, "scopus_citescore", yi.get("@year"), val)
    e["fetched"]["scopus"] = time.strftime("%Y-%m-%d")


def _metric_entry(store, title, ids, idx, observation, skipped):
    try:
        return _entry(store, title, ids, idx)
    except _UnusableISSNs as exc:
        message = f"{exc}; skipped {observation}"
        logging.getLogger("journals").warning("%s", message)
        if skipped is not None:
            skipped.append(message)
        return None


def import_scimago(text: str, year: str, store: dict, only: dict | None = None, *, skipped=None) -> int:
    """SCImago Journal Rankings CSV (semicolon-separated, comma decimals).
    `only` = {norm_name: True} restricts to journals seen in the directory."""
    _year(year)
    rd = _csv_rows(text, "Title", ";")
    n = 0
    idx = alias_index(store)
    for row in rd:
        title = (row.get("Title") or "").strip()
        issns = issn_values(row.get("Issn"))
        if only is not None and norm_name(title) not in only \
                and not any(norm_issn(i) in only for i in issns):
            continue
        observation = f"{year} SJR {row.get('SJR')!r}, H index {row.get('H index')!r}"
        e = _metric_entry(store, title, issns, idx, observation, skipped)
        if e is None:
            continue
        _remember_ids(e, "scimago", {"Issn": row.get("Issn")})
        q = _quartile_cell(row, "SJR Best Quartile")
        _put_sjr(e, "scimago", year, row.get("SJR"), q)
        put(e, "scimago_h", year, row.get("H index"))
        e["fetched"]["scimago"] = time.strftime("%Y-%m-%d")
        n += 1
    return n


def _csv_rows(text: str, must_have: str, delimiter: str = ",") -> csv.DictReader:
    """DictReader that starts at the header line containing `must_have` --
    JCR and other exports put title/date lines before the table -- and
    ignores a BOM."""
    if len(delimiter) != 1:
        raise ValueError("CSV delimiter must be one character")
    stream = io.StringIO(text.lstrip("\ufeff"), newline="")
    for row in csv.reader(stream, delimiter=delimiter):
        names = [cell.strip() for cell in row]
        if any(name.casefold() == must_have.casefold() for name in names):
            return csv.DictReader(stream, fieldnames=names, delimiter=delimiter)
    raise ValueError(f"missing CSV column {must_have!r}")


def _quartile_cell(row, column):
    cell = row.get(column) if column else None
    return cell.strip() if cell is not None else None


def _custom_number(value, convention):
    if convention == "auto":
        if re.fullmatch(r"[+-]?[0-9]{1,3}(?:[.,][0-9]{3})+(?:[eE][+-]?[0-9]+)?", value):
            raise ValueError(f"ambiguous value {value!r}: choose --number-format decimal-point or decimal-comma")
        return _number(value)
    decimal, group = (",", ".") if convention == "decimal-comma" else (".", ",")
    decimal_re, group_re = re.escape(decimal), re.escape(group)
    pattern = rf"[+-]?(?:[0-9]+|[0-9]{{1,3}}(?:{group_re}[0-9]{{3}})+)(?:{decimal_re}[0-9]+)?(?:[eE][+-]?[0-9]+)?"
    if not re.fullmatch(pattern, value):
        return None
    return _number(value.replace(group, "").replace(decimal, "."))


def import_csv(text: str, provider: str, year: str, store: dict, name_col: str,
               value_col: str, issn_col: str = "", delimiter: str = ",",
               quartile_col: str = "", number_format: str = "auto", *, skipped=None) -> int:
    _year(year)
    if number_format not in ("auto", "decimal-point", "decimal-comma"):
        raise ValueError(f"unknown number format {number_format!r}")
    rd = _csv_rows(text, name_col, delimiter)
    for col in (name_col, value_col, issn_col, quartile_col):
        if col and rd.fieldnames.count(col) != 1:
            raise ValueError(f"missing or ambiguous CSV column {col!r}")
    pending = []
    for row in rd:
        title = (row.get(name_col) or "").strip()
        value = (row.get(value_col) or "").strip()
        if not title or not value:
            continue
        number = _custom_number(value, number_format)
        if number is None:
            raise ValueError(f"data row {rd.line_num}: invalid number {value!r} in column {value_col!r}")
        pending.append((title, number, issn_values(row.get(issn_col)),
                        _quartile_cell(row, quartile_col)))
    idx = alias_index(store)
    imported = 0
    for title, value, issns, quartile in pending:
        e = _metric_entry(store, title, issns, idx, f"{year} {provider} {value}", skipped)
        if e is None:
            continue
        imported += 1
        _remember_ids(e, provider, {issn_col: issns})
        if provider in ("scimago_sjr", "scopus_sjr"):
            _put_sjr(e, provider.split("_")[0], year, value, quartile)
        else:
            put(e, provider, year, value, quartile)
        e["fetched"][provider] = time.strftime("%Y-%m-%d")
    return imported


def import_jcr(text: str, store: dict, year: str = "", *, skipped=None) -> tuple:
    """A Journal Citation Reports 'Download' CSV: columns are detected
    (Journal name, ISSN/eISSN, '<year> JIF', JIF Quartile). Returns
    (journals imported, year used). The JIF year is read from the column
    name unless given."""
    rd = _csv_rows(text, "Journal name")
    cols = rd.fieldnames or []
    dated = [c for c in cols if re.fullmatch(r"[0-9]{4} JIF", c, re.I)]
    if year:
        _year(year)
    if dated:
        matches = [c for c in dated if not year or c[:4] == str(year)]
        if len(matches) != 1:
            raise ValueError(f"choose a matching --year for the JIF columns: {', '.join(dated)}")
        jif = matches[0]
        yr = jif[:4]
    else:
        matches = [c for c in cols if c.casefold() == "jif"]
        if len(matches) != 1:
            raise ValueError(f"no unambiguous JIF column in {cols}")
        if not year:
            raise ValueError("undated JIF column: supply the verified publication metric year with --year")
        jif, yr = matches[0], str(year)
    name_col = next(c for c in cols if c.lower() == "journal name")
    issn_cols = [c for c in cols if c.upper() in ("ISSN", "EISSN")]
    q_cols = {c.casefold(): c for c in cols}
    q_col = q_cols.get(f"{yr} jif quartile")
    if not q_col and len(dated) <= 1:
        q_col = q_cols.get("jif quartile")
    n = 0
    idx = alias_index(store)
    for row in rd:
        title = (row.get(name_col) or "").strip()
        value = (row.get(jif) or "").strip()
        if not title or not value:
            continue                     # trailer lines and blanks
        if _number(value) is None:
            message = f"{title}: skipped unsupported {yr} JIF {value!r}"
            logging.getLogger("journals").warning("%s", message)
            if skipped is not None:
                skipped.append(message)
            continue
        issns = [row.get(c, "") for c in issn_cols if (row.get(c) or "").strip() not in ("", "N/A")]
        e = _metric_entry(store, title, issns, idx, f"{yr} JIF {value!r}", skipped)
        if e is None:
            continue
        _remember_ids(e, "jcr", {k: row[k] for k in issn_cols if row.get(k) in issns})
        put(e, "jcr_if", yr, row[jif], _quartile_cell(row, q_col))
        e["fetched"]["jcr"] = time.strftime("%Y-%m-%d")
        n += 1
    return n, yr


def _venues(outdir):
    # Preserve one source's ordered pair. Competing, overlapping observations
    # remain individual identifiers until a provider corroborates ownership.
    observations = set()
    by_id = {}
    for member in members(outdir, load_project(outdir)):
        for row in member_records(member):
            name = (row.get("journal") or "").strip()
            if not name or librarian.is_junk(row) or name.lower().startswith("arxiv"):
                continue
            ids = tuple(_record_ids(row))
            supplied = tuple(issn_values(row.get("issns") or row.get("issn")))
            observations.add((name, ids or supplied))
            if len(ids) > 1:
                for i in ids:
                    by_id.setdefault(i, set()).add(frozenset(ids))
    venues = set()
    for name, ids in observations:
        if any(len(by_id.get(i, ())) > 1 for i in ids):
            venues.update((name, (i,)) for i in ids)
        else:
            venues.add((name, ids))
    names_with_ids = {name for name, ids in venues if _identifiers(ids)}
    paired = {(name, i) for name, ids in venues if len(ids) > 1 for i in ids}
    for name, ids in sorted(venues):
        if (not ids and name in names_with_ids) or (len(ids) == 1 and (name, ids[0]) in paired):
            continue
        yield name, list(ids)


def journal_list(outdir: Path, missing: str = "") -> str:
    """Every journal seen in the directory, with the value of each metric on
    file; --missing METRIC keeps only those without that metric (the list to
    look up by hand, e.g. in JCR)."""
    store = load_store(outdir)
    idx = alias_index(store)
    if missing:
        check_metric(store, missing)
    rows = []
    for name, issns in _venues(outdir):
        e = lookup(store, {"journal": name, "issns": issns}, idx)
        vals = {m: metric_value(e, m)[0] for m in METRICS} if e else {}
        if missing and metric_value(e, missing)[0] is not None:
            continue
        rows.append((name, ", ".join((e or {}).get("issn") or issns), vals))
    out = [f"{len(rows)} journals" + (f" without {missing}" if missing else "") + f" in {outdir}",
           f"{'journal':55s} {'issn':20s} " + " ".join(f"{m[:12]:>12s}" for m in METRICS)]
    for name, issn, vals in rows:
        out.append(f"{name[:55]:55s} {issn[:20]:20s} "
                   + " ".join(f"{vals.get(m):>12g}" if vals.get(m) is not None else f"{'-':>12s}"
                              for m in METRICS))
    return "\n".join([*out, *year_warnings(store)])


def fetch(outdir: Path, providers=PROVIDERS, refresh=False, log=None, *, who=None, reason=None) -> dict:
    """Fetch every journal seen in the directory from each provider that is
    available; skip journals already fetched this year unless refresh."""
    with file_lock(store_path(outdir)):
        return _fetch(outdir, providers, refresh, log, who, reason)


def _fetch(outdir, providers, refresh, log, who, reason):
    log = log or logging.getLogger("journals")
    store = load_store(outdir)
    todo = list(_venues(outdir))
    year = time.strftime("%Y")
    stats = {"journals": len(todo), "failed": 0, "openalex": 0, "scopus": 0, "missed": 0}
    log.info("%d journals in %s", len(todo), outdir)
    providers = list(providers)
    evidence = {"command": "fetch", "providers": list(providers), "refresh": refresh, "year": year}
    secrets = {p: librarian._provider_secrets(librarian.DEFAULT_BACKENDS[p]) for p in PROVIDERS}
    failures = []
    evidence["failures"] = failures
    idx = alias_index(store)
    # Snapshot the evidence for each project claim before fetch adds any aliases.
    # Each indexed ISSN retains its own owner. The other identifiers in a
    # claim supply ownership evidence only for a previously unindexed ISSN.
    reservations = {}
    for _, ids in todo:
        claim = frozenset(_identifiers(ids))
        claim_owners = frozenset(_owners(idx, claim))
        for issn in claim:
            owners = frozenset(_owners(idx, [issn])) or claim_owners
            reservations.setdefault(issn, set()).add((claim, owners))

    def claim_conflicts(issn, entry, project_ids, stored_ids):
        for claim, owners in reservations.get(issn, ()):
            if owners:
                if owners != {id(entry)}:
                    return True
            elif not any(issn in group and (claim <= group or group <= claim)
                         for group in (project_ids, stored_ids)):
                # An unindexed work item can corroborate its own identifiers.
                # A title, or an identifier asserted only by the provider, cannot.
                return True
        return False

    def accept(entry, project_ids, provider, raw):
        # Validate the complete observation in isolation, including metric years.
        candidate = deepcopy(entry)
        src = librarian._safe_response(raw, secrets[provider])
        if provider == "openalex":
            apply_openalex(candidate, src, year)
        else:
            apply_scopus(candidate, src)
        fields = ([src.get("issn")] if provider == "openalex" else [src.get("prism:issn"), src.get("prism:eIssn")])
        supplied = _identifiers([label for field in fields for label in issn_values(field)])
        stored_ids = set(_identifiers(entry["issn"]))
        project_ids = set(_identifiers(project_ids))
        for issn in supplied:
            key = "issn:" + issn
            if (key in idx and idx[key] is not entry) or claim_conflicts(issn, entry, project_ids, stored_ids):
                raise ValueError(f"conflicting ownership of {issn} in {fields!r}")
        entry.update(candidate)
        _index_entry(idx, ["issn:" + i for i in _identifiers(entry["issn"])], entry)

    def failed(name, provider, message):
        stats["failed"] += 1
        failures.append({"journal": name, "provider": provider, "reason": message})
        log.warning("%s %r: %s", provider, name, message)

    def enrich(name, issns):
        try:
            e = _entry(store, name, issns, idx)
        except ValueError as ex:
            failed(name, "journal", str(ex))
            return
        if "openalex" in providers and (refresh or e["fetched"].get("openalex", "")[:4] != year):
            try:
                src = fetch_openalex(name, _identifiers(e["issn"]) or issns)
                if src:
                    accept(e, issns, "openalex", src)
                    stats["openalex"] += 1
                else:
                    stats["missed"] += 1
                    log.debug("openalex: no match for %r", name)
            except Exception as ex:  # noqa: BLE001
                message = librarian._redact(str(ex), secrets["openalex"])
                failed(name, "openalex", message)
                if isinstance(ex, librarian.OpenAlexBudgetError):
                    log.warning("openalex: %s", message.split("->")[-1].strip())
                    log.warning("openalex skipped for the remaining journals; rerun tomorrow "
                                "or set OPENALEX_API_KEY")
                    providers.remove("openalex")
            time.sleep(0.12)
        if "scopus" in providers and os.environ.get("SCOPUS_API_KEY") \
                and (refresh or e["fetched"].get("scopus", "")[:4] != year):
            try:
                src = None
                # Provider-linked print and electronic identifiers can have
                # different availability in the Serial Title API.
                for issn in _identifiers(e["issn"]) or [""]:
                    try:
                        src = fetch_scopus(issn, name)
                    except librarian.BackendError as ex:
                        if ex.code != 404:
                            raise
                        log.debug("scopus: no match for %r (ISSN %s)", name, issn)
                        continue
                    if src:
                        break
                if src:
                    accept(e, issns, "scopus", src)
                    stats["scopus"] += 1
                else:
                    log.debug("scopus: no match for %r", name)
            except Exception as ex:  # noqa: BLE001
                failed(name, "scopus", librarian._redact(str(ex), secrets["scopus"]))
            time.sleep(0.35)

    for i, (name, issns) in enumerate(todo, 1):
        enrich(name, issns)
        if i % 25 == 0 and i < len(todo):
            _save_store(outdir, store, who, reason, dict(evidence, processed=i, totals=stats))
            log.info("  %d/%d", i, len(todo))
    _save_store(outdir, store, who, reason, dict(evidence, processed=len(todo), totals=stats))
    log.info("openalex %d, scopus %d, unmatched %d -> %s", stats["openalex"], stats["scopus"],
             stats["missed"], store_path(outdir))
    return stats


def show(outdir: Path, metric: str = "openalex_2yr", limit: int = 50) -> str:
    store = load_store(outdir)
    check_metric(store, metric)
    rows = []
    for e in store.values():
        v, y = metric_value(e, metric)
        if v is not None:
            rows.append((v, y, e["name"], ", ".join(e.get("issn", [])),
                         *quartile_values(e, metric, y)))
    rows.sort(reverse=True)
    displayed = rows[:limit]
    legacy = any(row[-1] for row in displayed)
    out = [f"{metric} ({METRICS.get(metric, metric)}), {len(rows)} journals with a value",
           f"{'value':>8s} {'year':4s}  {'journal':50s} {'issn':20s} Q"
           + ("    Legacy Q (provider unknown)" if legacy else "")]
    for v, y, n, i, q, old in displayed:
        out.append(f"{v:8.2f} {y:4s}  {n[:50]:50s} {i:20s} {q:4s} {old}".rstrip())
    return "\n".join([*out, *year_warnings(store)])


# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"scitech-librarian {VERSION}")
    common = argparse.ArgumentParser(add_help=False)
    add_common_args(common)
    sub = ap.add_subparsers(dest="cmd", parser_class=lambda **kw: argparse.ArgumentParser(
        parents=[common], **kw))
    s = sub.add_parser("fetch", help="fetch metrics for every journal seen in the directory")
    s.add_argument("--providers", nargs="+", default=list(PROVIDERS), choices=PROVIDERS)
    s.add_argument("--refresh", action="store_true", help="refetch even if done this year")
    s = sub.add_parser("import-scimago", help="import a SCImago Journal Rankings CSV")
    s.add_argument("file")
    s.add_argument("--year", required=True)
    s.add_argument("--all", action="store_true",
                   help="import every journal in the file (default: only those seen in the directory)")
    s = sub.add_parser("import-csv", help="import any name/value CSV (e.g. a JCR export)")
    s.add_argument("file")
    s.add_argument("--provider", required=True, help="metric name, e.g. jcr_if")
    s.add_argument("--year", required=True)
    s.add_argument("--name-col", required=True)
    s.add_argument("--value-col", required=True)
    s.add_argument("--issn-col", default="")
    s.add_argument("--delimiter", default=",")
    s.add_argument("--quartile-col", default="", help="quartile column; an explicit empty cell clears the quartile")
    s.add_argument("--number-format", choices=("auto", "decimal-point", "decimal-comma"), default="auto",
                   help="custom CSV decimal separator (default auto rejects ambiguous grouped numbers)")
    s = sub.add_parser("import-jcr", help="import a Journal Citation Reports download (CSV)")
    s.add_argument("files", nargs="+")
    s.add_argument("--year", default="", help="JIF year (required for undated or multi-year JIF tables)")
    s = sub.add_parser("list", help="journals seen in the directory and their metrics")
    s.add_argument("--missing", default="", metavar="METRIC",
                   help="only journals without this metric (e.g. jcr_if): the manual look-up list")
    s = sub.add_parser("show", help="table of journals by a metric")
    s.add_argument("--metric", default="openalex_2yr")
    s.add_argument("--limit", type=int, default=50)
    args = ap.parse_args()
    if not args.cmd:
        ap.print_help()
        return 2
    outdir = resolve_outdir(args.outdir)
    if args.cmd in ("list", "show") and not has_project_evidence(outdir):
        print(f"No research workspace evidence in {outdir}", file=sys.stderr)
        return 2
    log = setup_logging("journals", args, outdir)
    try:
        if args.cmd.startswith("import-"):
            with file_lock(store_path(outdir)):
                return _dispatch(args, outdir, log)
        return _dispatch(args, outdir, log)
    except (OSError, ValueError) as e:
        log.error("%s", e)
        return 2
    finally:
        close_logging(log)


def _dispatch(args, outdir, log):
    who, reason = args.who, args.reason
    evidence = {"command": args.cmd, "inputs": []}

    def read_input(filename):
        path = Path(filename)
        data = path.read_bytes()
        evidence["inputs"].append({"name": path.name, "sha256": hashlib.sha256(data).hexdigest()})
        return data.decode("utf-8", errors="replace")

    if args.cmd == "fetch":
        stats = fetch(outdir, args.providers, args.refresh, log, who=who, reason=reason)
        if stats["failed"]:
            log.warning("Partial journal enrichment: %s failed observations", stats["failed"])
            return 1
    elif args.cmd == "import-scimago":
        store = load_store(outdir)
        only = None
        if not args.all:
            only = {}
            for name, issns in collect(outdir).items():
                only[norm_name(name)] = True
                for i in issns:
                    only[i] = True
        n = import_scimago(read_input(args.file), args.year, store, only, skipped=evidence.setdefault("skipped", []))
        evidence.update(year=args.year, all_journals=args.all, imported=n)
        _save_store(outdir, store, who, reason, evidence)
        log.info("%d journals imported for %s", n, args.year)
    elif args.cmd == "import-csv":
        store = load_store(outdir)
        n = import_csv(read_input(args.file), args.provider, args.year, store, args.name_col, args.value_col,
                       args.issn_col, args.delimiter, args.quartile_col, args.number_format,
                       skipped=evidence.setdefault("skipped", []))
        evidence.update(provider=args.provider, year=args.year, imported=n, name_col=args.name_col,
                        value_col=args.value_col, issn_col=args.issn_col, delimiter=args.delimiter,
                        quartile_col=args.quartile_col, number_format=args.number_format)
        _save_store(outdir, store, who, reason, evidence)
        log.info("%d journals imported as %s/%s", n, args.provider, args.year)
    elif args.cmd == "import-jcr":
        store = load_store(outdir)
        total = 0
        for f in args.files:
            skipped = []
            n, yr = import_jcr(read_input(f), store, args.year, skipped=skipped)
            evidence["inputs"][-1].update(year=yr, imported=n, skipped=skipped)
            log.info("%d journals from %s (JIF %s)", n, Path(f).name, yr)
            total += n
        _save_store(outdir, store, who, reason, evidence)
        log.info("%d journals imported -> %s", total, store_path(outdir))
    elif args.cmd == "list":
        print(journal_list(outdir, args.missing))
    elif args.cmd == "show":
        print(show(outdir, args.metric, args.limit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
