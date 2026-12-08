# SPDX-License-Identifier: Apache-2.0
"""Optional, auditable screening aids. No function records a screening decision."""
from __future__ import annotations

from argparse import Namespace
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import uuid

import librarian_audit as audit
import project
import report
import review_decisions as review


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _path(outdir, relative):
    """Keep saved evidence inside the project without following archive symlinks."""
    root, rel = Path(outdir).resolve(), Path(relative)
    if rel.is_absolute() or not rel.parts or ".." in rel.parts:
        raise ValueError("invalid screening assistance archive path")
    path = root / rel
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink():
            raise ValueError("screening assistance archive path must not contain symlinks")
    return path


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field: " + key)
        result[key] = value
    return result


def _json(data):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_object)
    except (UnicodeError, ValueError) as exc:
        raise ValueError("invalid screening assistance JSON: " + str(exc)) from exc


def _rules(data):
    value = _json(data)
    if (not isinstance(value, dict) or set(value) != {"version", "rules"}
            or type(value["version"]) is not int or value["version"] != 1
            or not isinstance(value["rules"], list) or not value["rules"]):
        raise ValueError("rules require version 1 and a nonempty rules list")
    compiled, labels = [], set()
    for rule in value["rules"]:
        if (not isinstance(rule, dict) or set(rule) - {"label", "all", "any"}
                or not isinstance(rule.get("label"), str) or not rule["label"].strip()
                or rule["label"] in labels):
            raise ValueError("each rule needs a distinct nonempty label and all/any criteria")
        labels.add(rule["label"])
        conditions = []
        for group in ("all", "any"):
            entries = rule.get(group, [])
            if not isinstance(entries, list):
                raise ValueError("rule all/any criteria must be lists")
            for item in entries:
                if (not isinstance(item, dict) or set(item) != {"field", "regex"}
                        or item["field"] not in ("title", "abstract")
                        or not isinstance(item["regex"], str) or not item["regex"]):
                    raise ValueError("criteria require field title/abstract and a nonempty regex")
                try:
                    expression = re.compile(item["regex"], re.IGNORECASE)
                except (re.error, OverflowError, RecursionError) as exc:
                    raise ValueError("invalid regex for rule " + rule["label"] + ": " + str(exc)) from exc
                conditions.append((group, item, expression))
        if not conditions:
            raise ValueError("each rule needs at least one all/any criterion")
        compiled.append((rule["label"], conditions))
    return value, compiled


def _scope(outdir, p, requested):
    available = {m["path"].relative_to(Path(outdir)).as_posix(): m
                 for m in project.members(Path(outdir), p) if not m.get("exploratory")}
    if requested is None:
        return sorted(available)
    if (not isinstance(requested, (list, tuple)) or not requested
            or any(not isinstance(v, str) or not v for v in requested)):
        raise ValueError("members must be a nonempty list of included formal archive IDs")
    selected = []
    for ident in requested:
        matches = [ref for ref, member in available.items() if ref == ident or member["id"] == ident]
        if len(matches) != 1:
            raise ValueError("unknown, ambiguous, excluded or exploratory member: " + ident)
        selected.append(matches[0])
    if len(set(selected)) != len(selected):
        raise ValueError("members contains repeated archive IDs")
    return sorted(selected)


def _collect(outdir, member_ids):
    outdir = Path(outdir)
    # Reuse the archive reader's containment checks without downloading anything.
    from pdf_downloads import guard_sources
    guard_sources(outdir)
    p = project.load_project(outdir)
    members = _scope(outdir, p, member_ids)
    d = report.load_project(outdir, member_refs=members)
    if d["screening_members"] != members:
        raise ValueError("project membership changed while reading the assistance population; retry")
    # The report's identity projection and the review evidence must describe the
    # same manifest revision, including a duplicate revision made during reading.
    p = d["project"]
    if p.get("_history_error"):
        raise ValueError("unverified project history: " + p["_history_error"])
    for member in d["members"]:
        if {"records", "manifest", "junk"}.intersection(member.get("damage", {})):
            raise ValueError("damaged or unverified record integrity in " + member["id"])
    mapping = d["review_mapping"]
    decisions = review._decisions(p, mapping, d["retry_aliases"])
    aliases, sources = defaultdict(set), defaultdict(set)
    kinds = {m["id"]: ("manual/" if m["kind"] == "manual" else "runs/") for m in d["members"]}
    for rows in d["raw"].values():
        for row in rows:
            original = project.rec_key(row)
            base = row.get("_retry_reference") or original
            canonical = mapping.get(base, base)
            aliases[canonical].update((base, canonical))
            if original not in d["ambiguous_retry_keys"]:
                aliases[canonical].add(original)
            sources[canonical].add(kinds[row["member"]] + row["member"])
    for alias, canonical in mapping.items():
        if canonical in aliases:
            aliases[canonical].add(alias)
    records = []
    decision_summary = {"excluded": 0, "included": 0, "unknown": 0}
    for row in sorted(d["unique"], key=report._key):
        key = report._key(row)
        title_decision = review._decision(decisions, "screen-title", key)[0]
        decision_summary[{"exclude": "excluded", "include": "included"}.get(title_decision, "unknown")] += 1
        entries = decisions.get(("screen-title", key), [])
        records.append({"key": key, "aliases": sorted(aliases[key]), "members": sorted(sources[key]),
                        "title": row.get("title") or "", "abstract": row.get("abstract") or "",
                        "missing_abstract": not bool((row.get("abstract") or "").strip()),
                        "title_decision": title_decision,
                        "decision_events": [{field: e[field] for field in ("id", "at", "who", "reason", "after")}
                                            for e in sorted(entries, key=lambda e: (e["at"], e["id"]))]})
    inputs = {"members": members, "records": [{k: r[k] for k in ("key", "aliases", "members", "title", "abstract")}
                                              for r in records]}
    notes = []
    for member in d["members"]:
        if member.get("unverified_import"):
            notes.append("original import evidence unavailable: " + member["id"])
    if d["failed_calls"]:
        notes.append("partial acquisition: " + str(len(d["failed_calls"])) + " failed or unknown provider calls")
    return members, records, _sha(_encoded(inputs)), decision_summary, notes


def _new(kind, who, reason, members, input_sha256, notes):
    ident = "screen-" + ("suggest-" if kind == "suggestions" else "sample-") + uuid.uuid4().hex
    return {"version": 1, "id": ident, "kind": kind, "at": datetime.now(timezone.utc).isoformat(),
            "who": who, "reason": reason, "members": members, "input_sha256": input_sha256,
            "artifact_file": "screening_assistance/" + ident + "/artifact.json",
            "notes": notes, "authoritative_decisions_changed": False}


def _save(outdir, value, rules_data=None):
    path = _path(outdir, value["artifact_file"])
    _path(outdir, "audit/blobs")
    _path(outdir, "audit/events")
    _path(outdir, "audit/pending")
    path.parent.mkdir(parents=True, exist_ok=False)
    if rules_data is not None:
        _path(outdir, value["rules_file"]).write_bytes(rules_data)
        audit.blob(outdir, rules_data)
    audit.versioned_write(outdir, path, value,
                          "screening_suggestions" if value["kind"] == "suggestions" else "screening_sample",
                          value["who"], value["reason"],
                          evidence={"id": value["id"], "members": value["members"],
                                    "input_sha256": value["input_sha256"], "assistance_only": True})
    return value


def suggest(outdir, rules_file, *, member_ids=None, who=None, reason=None):
    """Save rule match evidence over unique records, without changing review decisions."""
    who, reason = audit.identity(Namespace(who=who, reason=reason), required=True)
    try:
        raw = Path(rules_file).read_bytes()
    except OSError as exc:
        raise ValueError("cannot read rules file: " + str(exc)) from exc
    rules, compiled = _rules(raw)
    members, records, digest, _, notes = _collect(outdir, member_ids)
    for record in records:
        evaluations, labels = [], []
        for label, conditions in compiled:
            criteria, all_matches, any_matches = [], [], []
            for group, item, expression in conditions:
                text = record[item["field"]]
                match = expression.search(text) if text.strip() else None
                passed = match is not None
                (all_matches if group == "all" else any_matches).append(passed)
                criteria.append(dict(item, group=group, matched=passed,
                                     status="missing" if not text.strip() else "matched" if passed else "not_matched",
                                     text=match.group(0) if match else None,
                                     span=list(match.span()) if match else None))
            matched = all(all_matches) and (any(any_matches) if any_matches else True)
            evaluations.append({"label": label, "matched": matched, "criteria": criteria})
            if matched:
                labels.append(label)
        record.update(labels=labels, rules=evaluations)
    value = _new("suggestions", who, reason, members, digest, notes)
    value.update(rules=rules, rules_sha256=_sha(raw),
                 rules_file="screening_assistance/" + value["id"] + "/rules.json",
                 regex_flags=["IGNORECASE", "UNICODE"], records=records,
                 summary={"unique_records": len(records), "matched_records": sum(bool(r["labels"]) for r in records),
                          "unmatched_records": sum(not r["labels"] for r in records),
                          "missing_abstracts": sum(r["missing_abstract"] for r in records)})
    return _save(outdir, value, raw)


def load_artifact(outdir, ident):
    """Read an assistance artifact only after checking its operation receipt and rules."""
    if not isinstance(ident, str) or not re.fullmatch(r"screen-(?:suggest|sample)-[0-9a-f]{32}", ident):
        raise ValueError("invalid screening assistance ID")
    relative = "screening_assistance/" + ident + "/artifact.json"
    path = _path(outdir, relative)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError("cannot read screening assistance artifact: " + str(exc)) from exc
    digest = _sha(raw)
    action = "screening_suggestions" if ident.startswith("screen-suggest-") else "screening_sample"
    _path(outdir, "audit/events")
    receipts = [e for e in audit.stored_events(outdir) if e["target"] == relative and e["action"] == action]
    if not receipts or not any(e["after"] == digest and e["before"] is None for e in receipts):
        raise ValueError("screening assistance artifact integrity checksum disagrees with its receipt")
    blob = _path(outdir, "audit/blobs/" + digest)
    if not blob.is_file() or _sha(blob.read_bytes()) != digest:
        raise ValueError("screening assistance audit blob failed its integrity checksum")
    value = _json(raw)
    if not isinstance(value, dict) or value.get("id") != ident or value.get("artifact_file") != relative:
        raise ValueError("invalid screening assistance artifact identity")
    if action == "screening_suggestions":
        rules_file = "screening_assistance/" + ident + "/rules.json"
        if value.get("rules_file") != rules_file:
            raise ValueError("invalid saved rules path")
        try:
            rules_data = _path(outdir, rules_file).read_bytes()
        except OSError as exc:
            raise ValueError("saved rules integrity evidence is missing") from exc
        if _sha(rules_data) != value.get("rules_sha256"):
            raise ValueError("saved rules failed their integrity checksum")
        rules_blob = _path(outdir, "audit/blobs/" + value["rules_sha256"])
        if not rules_blob.is_file() or _sha(rules_blob.read_bytes()) != value["rules_sha256"]:
            raise ValueError("saved rules audit blob failed its integrity checksum")
    return value


def sample(outdir, *, size, seed, population="excluded", suggestions_id=None,
           member_ids=None, who=None, reason=None):
    """Save a deterministic review sample of title exclusions or explicit unmatched candidates."""
    who, reason = audit.identity(Namespace(who=who, reason=reason), required=True)
    if type(size) is not int or size <= 0:
        raise ValueError("sample size must be a positive integer")
    if type(seed) not in (int, str) or isinstance(seed, str) and not seed.strip():
        raise ValueError("sample seed must be an integer or nonempty string")
    if population not in ("excluded", "unmatched"):
        raise ValueError("sample population must be excluded or unmatched")
    if (population == "unmatched") != (suggestions_id is not None):
        raise ValueError("unmatched population requires a suggestions ID; excluded population does not use one")
    suggestions = load_artifact(outdir, suggestions_id) if suggestions_id is not None else None
    if suggestions is not None:
        if suggestions.get("kind") != "suggestions":
            raise ValueError("unmatched population needs a suggestions artifact")
        if member_ids is None:
            member_ids = suggestions["members"]
    members, records, digest, decision_summary, notes = _collect(outdir, member_ids)
    if suggestions is not None:
        if suggestions["members"] != members or suggestions["input_sha256"] != digest:
            raise ValueError("suggestions scope or input population changed; create new suggestions")
        eligible = {r["key"] for r in suggestions["records"] if not r["labels"]}
        candidates = [r for r in records if r["key"] in eligible]
    else:
        candidates = [r for r in records if r["title_decision"] == "exclude"]
    # Hash ranks give a version-independent order over portable, unique keys.
    ordered = sorted(candidates, key=lambda r: (_sha(_encoded([seed, r["key"]])), r["key"]))
    selected = ordered[:size]
    value = _new("sample", who, reason, members, digest, notes)
    value.update(population=population, population_keys=sorted(r["key"] for r in candidates),
                 population_size=len(candidates), population_sha256=_sha(_encoded(candidates)),
                 population_records=candidates, requested_size=size, sample_size=len(selected), seed=seed,
                 algorithm="sha256-json-seed-key-v1", selected_keys=[r["key"] for r in selected],
                 records=selected, decision_summary=decision_summary,
                 suggestions_id=suggestions_id, recall_estimate=None,
                 interpretation="Review candidates only; relevance and false negatives remain unassessed.")
    return _save(outdir, value)
