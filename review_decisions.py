# SPDX-License-Identifier: Apache-2.0
"""Reviewer decisions and their projection onto the population of a project report."""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict

import librarian_audit as audit

COMMANDS = {"authorize", "revoke", "screen", "records", "aggregate", "reconcile",
            "link-study", "unlink-study", "confirm-duplicate", "revoke-duplicate", "reject-duplicate"}
FIELDS = ("records_screened", "records_excluded", "reports_sought", "reports_not_retrieved",
          "reports_assessed", "excluded_reasons", "other_sought", "other_not_retrieved",
          "other_assessed", "other_excluded_reasons", "reports_included", "studies_included")


def add_parsers(sub):
    help_text = {
        "authorize": "record a researcher's authorization for a named screening agent",
        "revoke": "withdraw an agent's authorization for future decisions",
        "records": "list reviewable record keys and their titles",
        "screen": "record or correct a decision on an archived paper",
        "aggregate": "record an aggregate screening observation for the selected members",
        "reconcile": "resolve a conflict between screening observations",
        "link-study": "assign included publications to a confirmed study",
        "unlink-study": "withdraw one publication's study assignment",
        "confirm-duplicate": "confirm that two record keys identify one publication",
        "revoke-duplicate": "withdraw a duplicate confirmation",
        "reject-duplicate": "record a reviewer's rejection of a proposed match",
    }
    for name, description in help_text.items():
        parser = sub.add_parser(name, help=description)
        if name == "records":
            continue
        parser.add_argument("--agent", action="store_true", help="act under the named agent's recorded grant")
        if name in ("authorize", "revoke"):
            parser.add_argument("delegate", metavar="NAME")
        elif name == "screen":
            parser.add_argument("record", metavar="RECORD")
            parser.add_argument("stage", choices=("title", "fulltext"))
            parser.add_argument("outcome", choices=("include", "exclude", "sought", "not-retrieved"))
        elif name == "link-study":
            parser.add_argument("study", metavar="STUDY_ID")
            parser.add_argument("records", metavar="RECORD", nargs="+")
        elif name == "unlink-study":
            parser.add_argument("record", metavar="RECORD")
        elif name.endswith("-duplicate"):
            parser.add_argument("left", metavar="RECORD")
            parser.add_argument("right", metavar="RECORD")
        elif name in ("aggregate", "reconcile"):
            parser.add_argument("field", choices=FIELDS)
            parser.add_argument("--members", metavar="KIND/ID", nargs="+",
                                help="covered formal archives (default: all included formal members)")
            if name == "aggregate":
                parser.add_argument("value", help="nonnegative integer or JSON object of exclusion reason counts")
            else:
                parser.add_argument("--use", required=True, choices=("aggregate", "records", "form"))


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_encoded(value).encode("utf-8")).hexdigest()


def _latest(project):
    return {(e["action"], e["target"]): e for e in project.get("history", [])}


def _strings(value):
    return isinstance(value, list) and all(isinstance(s, str) and s.strip() for s in value)


def _valid_total(field, value):
    if field.endswith("excluded_reasons"):
        return isinstance(value, dict) and all(key.strip() and type(n) is int and n >= 0 for key, n in value.items())
    return type(value) is int and value >= 0


def validate_history(events):
    """Check review-specific payloads and the authority that existed when each action was taken."""
    prior, grants = {}, {}
    for e in events:
        action, target = e["action"], e["target"]
        if action not in {"authorization", "study", "screen-title", "screen-fulltext", "duplicate", "aggregate", "reconcile"}:
            continue
        evidence, value = e.get("evidence"), e["after"]
        previous = prior.get((action, target), {})
        if (not e["who"] or not e["reason"] or not isinstance(evidence, dict)
                or e["before"] != previous.get("after") or e["supersedes"] != previous.get("id")):
            raise ValueError(f"invalid revision or missing review evidence in event {e['id']}")
        actor = e["who"].casefold()
        if actor in grants:
            grant = grants[actor]
            authorized = grant["after"] is True and evidence.get("authority") == grant["id"] and action != "authorization"
        else:
            authorized = evidence.get("authority") == "reviewer"
        if not authorized:
            raise ValueError(f"invalid review authorization in event {e['id']}")
        keys = evidence.get("records")
        if action == "authorization":
            name = evidence.get("agent")
            valid = isinstance(name, str) and name.casefold() == target != actor and type(value) is bool
            grants[target] = e
        elif action == "duplicate":
            valid = (_strings(keys) and len(keys) == 2 and keys[0] < keys[1] and target == _encoded(keys)
                     and evidence.get("decision") in ("confirm-duplicate", "reject-duplicate", "revoke-duplicate")
                     and value is (evidence["decision"] == "confirm-duplicate") and _strings(evidence.get("members")))
        elif action in ("screen-title", "screen-fulltext", "study"):
            valid = _strings(keys) and target in keys and _strings(evidence.get("members"))
            if action == "study":
                valid = valid and (value is None or isinstance(value, str) and bool(value.strip()))
            else:
                valid = valid and (value in ("include", "exclude")
                                   or action == "screen-fulltext" and value in ("sought", "not-retrieved"))
        else:
            support = evidence.get("inputs") if action == "reconcile" else evidence
            valid = (isinstance(support, dict) and _strings(support.get("members")) and support.get("field") in FIELDS
                     and target == _encoded([support["members"], support["field"]]))
            if valid and action == "aggregate":
                valid = _valid_total(support["field"], value)
            elif valid:
                valid = (value in ("aggregate", "records", "form") and isinstance(support.get("values"), dict)
                         and value in support["values"] and isinstance(support.get("versions"), dict))
        if not valid:
            raise ValueError(f"invalid {action} evidence in review event {e['id']}")
        prior[(action, target)] = e
    _duplicate_groups(_pair_decisions(prior))


def _pair_decisions(latest):
    return {tuple(e["evidence"]["records"]): e["evidence"]["decision"]
            for (action, _), e in latest.items() if action == "duplicate"}


def _duplicate_groups(decisions):
    parents = {}

    def root(key):
        while key in parents and parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    for (left, right), decision in decisions.items():
        if decision == "confirm-duplicate":
            parents.setdefault(left, left)
            parents.setdefault(right, right)
            a, b = sorted((root(left), root(right)))
            parents[b] = a
    for (left, right), decision in decisions.items():
        if decision == "reject-duplicate" and root(left) == root(right):
            raise ValueError(f"confirmed links conflict with the rejected pair {left}, {right}; review its decisions")
    return {key: root(key) for key in parents}


def duplicate_map(project):
    """Return the equivalences established by currently confirmed duplicate pairs."""
    return _duplicate_groups(_pair_decisions(_latest(project)))


def retry_review_map(project, rows):
    """Carry historical keys forward only where linked attempts identify one reference."""
    from project import rec_key
    decisions = _pair_decisions(_latest(project))
    candidates = defaultdict(set)
    native_matches = defaultdict(dict)
    for row in rows:
        base = rec_key(row)
        match = row.get("_retry_reference")
        if match and base and base != match:
            candidates[base].add(match)
    if not candidates:
        return _duplicate_groups(decisions), {}, {}
    native_dois = defaultdict(set)
    for row in rows:
        native = row.get("provider_record_id")
        if not isinstance(native, str) or not native.strip() or "[redacted]" in native.casefold():
            continue
        base = rec_key(row)
        provider = row.get("backend")
        native = native.strip()
        byline = base
        if row.get("doi"):
            native_dois[provider, native].add(base)
            byline = rec_key(dict(row, doi=""))
        for key in {base, byline} & candidates.keys():
            native_matches[provider, key].setdefault(native, set()).add(row.get("_retry_reference") or base)
    for (provider, base), by_id in native_matches.items():
        for native, matches in by_id.items():
            matches.update(native_dois[provider, native])
            if len(by_id) > 1 or len(native_dois[provider, native]) > 1:
                candidates[base].update(matches - {base} or {base})

    edges = {(a, b): "confirm-duplicate" for a, matches in candidates.items() for b in matches}
    retry_groups = _groups(_duplicate_groups(edges))
    aliases = {}
    ambiguous = {}
    for group in retry_groups.values():
        # Two native records can share the same old byline and acquire distinct
        # DOIs. Their individual retry matches do not identify the old key globally.
        destinations = group - candidates.keys()
        if len(destinations) == 1 and all(len(candidates.get(key, ())) <= 1 for key in group):
            destination, = destinations
            aliases.update((key, destination) for key in group if key != destination)
        else:
            for key in group & candidates.keys():
                ambiguous[key] = sorted(group)

    # When one of several provider records still has only their shared old
    # byline, expose its archived occurrence as its independently reviewable key.
    # A later DOI can still be traced to that exact occurrence.
    slot_keys = {}
    for row in rows:
        base = rec_key(row)
        if base in ambiguous:
            occurrence = "occurrence:" + row["occurrence_id"]
            match = row.get("_retry_reference", base)
            native = row.get("provider_record_id")
            native = native.strip() if isinstance(native, str) else ""
            provider = row.get("backend")
            reused = len(native_dois[provider, native]) > 1
            if reused and not row.get("doi"):
                row.pop("_retry_slot", None)
                match = base
            if match == base:
                by_id = native_matches.get((provider, base), {})
                known = by_id.get(native, set()) - {base}
                if len(known) == 1:
                    match, = known
                else:
                    slot = (provider, native, base) if native in by_id and not reused else occurrence
                    match = slot_keys.setdefault(slot, occurrence)
                row["_retry_reference"] = match
            if occurrence != match:
                aliases[occurrence] = match

    confirmed = {pair: decision for pair, decision in decisions.items() if decision == "confirm-duplicate"}
    def combined(aliases):
        pairs = dict(confirmed)
        pairs.update(dict.fromkeys(aliases.items(), "confirm-duplicate"))
        return _duplicate_groups(pairs)

    mapping = combined(aliases)
    rejected = {mapping[a] for (a, b), decision in decisions.items()
                if decision == "reject-duplicate" and a in mapping and mapping[a] == mapping.get(b)}
    if rejected:
        # Explicit reviewer rejections take precedence over new provider evidence.
        for row in rows:
            key = rec_key(row)
            if mapping.get(key) in rejected and row.get("_retry_reference", key) != key:
                row.pop("_retry_reference", None)
                row.pop("_retry_slot", None)
        aliases = {key: dest for key, dest in aliases.items() if mapping[key] not in rejected}
        mapping = combined(aliases)
    return mapping, aliases, ambiguous


def _selected(d, mapping):
    """Index raw, pre-review references and the selected routes on which they occurred."""
    import project
    routes = defaultdict(set)
    refs = {}
    sources = defaultdict(set)
    methods = {(m["kind"], m["id"]): m["method"] for m in d.get("members", ())}
    for rows in d.get("raw", {}).values():
        for r in rows:
            original = project.rec_key(r)
            key = r.get("_retry_reference") or original
            canonical = mapping.get(key, key)
            kind = "manual" if r.get("backend", "").startswith("manual:") else "run"
            member = r.get("member")
            route = "other" if methods.get((kind, member), "database") != "database" else "database"
            refs[key] = r.get("title", "")
            routes[canonical].add(route)
            member_ref = ("manual/" if kind == "manual" else "runs/") + str(member)
            sources[key].add(member_ref)
            if original != key and mapping.get(original) == canonical:
                refs[original] = refs[key]
                sources[original].add(member_ref)
    return refs, routes, sources


def _groups(mapping):
    groups = defaultdict(set)
    for key, canonical in mapping.items():
        groups[canonical].add(key)
    return groups


def _decisions(project, mapping, retry_aliases=None):
    """A consolidated decision applies while that set of papers is still confirmed as one."""
    versions = defaultdict(dict)
    retry_aliases = retry_aliases or {}
    for e in project.get("history", ()):
        action, target = e["action"], e["target"]
        if action not in ("screen-title", "screen-fulltext", "study"):
            continue
        keys = e["evidence"]["records"]
        canonical = mapping.get(target, target)
        if any(mapping.get(key, key) != canonical for key in keys):
            continue
        for key in keys:
            versions[(action, canonical)][retry_aliases.get(key, key)] = e
    return {index: list({e["id"]: e for e in by_key.values()}.values())
            for index, by_key in versions.items()}


def _decision(events, stage, key):
    entries = events.get((stage, key), ())
    values = {(e["after"], e["reason"] if stage == "screen-fulltext" and e["after"] == "exclude" else "")
              for e in entries}
    return next(iter(values)) if len(values) == 1 else (None, "")


def _event_ids(events, action, keys):
    return {event["id"] for key in keys for event in events.get((action, key), ())}


def _derived(stats, routes, events):
    """Derive a stage only after its entire relevant population has been accounted for."""
    if not routes or not events:
        return {}, []
    db = {k for k in routes if "database" in routes[k]}
    other = set(routes) - db
    title = {k: _decision(events, "screen-title", k)[0] for k in routes}
    full = {k: _decision(events, "screen-fulltext", k) for k in routes}
    studies = {k: _decision(events, "study", k)[0] for k in routes}
    touched = any(("screen-title", k) in events or ("screen-fulltext", k) in events for k in routes)
    if not touched:
        return {}, []
    facts, notes = {}, []
    title_done = stats["db_unique"] is not None and all(title[k] in ("include", "exclude") for k in db)
    title_ids = _event_ids(events, "screen-title", db)
    if db:
        if title_done:
            excluded = sum(title[k] == "exclude" for k in db)
            facts["records_screened"] = (len(db), title_ids)
            facts["records_excluded"] = (excluded, title_ids)
        else:
            reviewed = sum(title[k] is not None for k in db)
            notes.append(f"records_screened: {reviewed}/{len(db)}")
    included = set()
    complete = title_done and stats["other_only"] is not None
    all_ids = set(title_ids)
    for keys, prefix in ((db, "reports_"), (other, "other_")):
        if not keys or (prefix == "reports_" and not title_done) or (prefix == "other_" and stats["other_only"] is None):
            continue
        eligible = {k for k in keys if title[k] != "exclude"}
        dependencies = _event_ids(events, "screen-title", keys) | _event_ids(events, "screen-fulltext", eligible)
        all_ids.update(dependencies)
        sought = {k for k in eligible if full[k][0] is not None}
        if sought == eligible:
            facts[prefix + "sought"] = (len(eligible), dependencies)
        resolved = {k for k in sought if full[k][0] != "sought"}
        if resolved != eligible:
            complete = False
            notes.append(f"{prefix}assessed + {prefix}not_retrieved: {len(resolved)}/{len(eligible)}")
            continue
        missing = sum(full[k][0] == "not-retrieved" for k in eligible)
        reasons = Counter(full[k][1] for k in eligible if full[k][0] == "exclude")
        facts[prefix + "not_retrieved"] = (missing, dependencies)
        facts[prefix + "assessed"] = (len(eligible) - missing, dependencies)
        facts["other_excluded_reasons" if prefix == "other_" else "excluded_reasons"] = (dict(reasons), dependencies)
        included.update(k for k in eligible if full[k][0] == "include")
    if complete:
        facts["reports_included"] = (len(included), all_ids)
        if all(studies[k] for k in included):
            study_ids = all_ids | _event_ids(events, "study", included)
            facts["studies_included"] = (len({studies[k] for k in included}), study_ids)
    return facts, notes


def _compare(d, stats, observed):
    p = d.get("project") or {}
    latest = _latest(p)
    mapping = d["review_mapping"]
    _, routes, _ = _selected(d, mapping)
    links = sorted(e["id"] for (action, _), e in latest.items() if action == "duplicate" and e["after"]
                   and mapping[e["evidence"]["records"][0]] in routes)
    events = _decisions(p, mapping, d["retry_aliases"])
    derived, notes = _derived(stats, routes, events)
    scope = d.get("screening_members")
    usable = dict(observed)
    conflicts = {}
    for field in FIELDS:
        target = _encoded([scope, field])
        aggregate = latest.get(("aggregate", target)) if scope is not None else None
        sources, versions = {}, {}
        if aggregate:
            sources["aggregate"] = aggregate["after"]
            versions["aggregate"] = aggregate["id"]
        if observed.get(field) is not None:
            # The generated template uses empty maps even before review begins.
            if observed[field] != {} or not field.endswith("excluded_reasons"):
                sources["form"] = observed[field]
                versions["form"] = _digest(observed)
        if field in derived:
            sources["records"], ids = derived[field]
            versions["records"] = sorted(ids)
        if not sources:
            continue
        values = {_encoded(value) for value in sources.values()}
        if len(values) == 1:
            usable[field] = next(iter(sources.values()))
            continue
        evidence = {"members": scope, "field": field, "values": sources, "versions": versions,
                    "duplicate_confirmations": links,
                    "population_sha256": _digest({k: sorted(v) for k, v in routes.items()})}
        conflicts[field] = evidence
        resolved = latest.get(("reconcile", target))
        if resolved and resolved["evidence"].get("inputs") == evidence and resolved["after"] in sources:
            usable[field] = sources[resolved["after"]]
        else:
            usable.pop(field, None)
            shown = ", ".join(f"{name}={_encoded(val)}" for name, val in sources.items())
            notes.append(f"{field} ({shown})")
    return usable, notes, conflicts


def screening_evidence(d, stats, observed):
    """Combine scoped aggregates, a legacy form and completed paper decisions for this report."""
    if not any(e["action"] in ("screen-title", "screen-fulltext", "aggregate", "reconcile", "study")
               for e in (d.get("project") or {}).get("history", ())):
        return dict(observed), []
    usable, notes, _ = _compare(d, stats, observed)
    return usable, notes


def _total(field, value):
    try:
        n = json.loads(value)
    except ValueError as error:
        raise ValueError("the screening total must be a number or JSON object of reason counts") from error
    if _valid_total(field, n):
        return n
    raise ValueError(f"invalid screening total for {field}")


def handle(args, outdir, p):
    """Apply the requested command to the locked manifest. Its caller commits the result."""
    import report
    cmd = args.cmd
    if cmd == "records":
        data = report.load_project(outdir)
        refs, _, _ = _selected(data, data["review_mapping"])
        for key, title in sorted(refs.items()):
            print(f"{key}\t{title}")
        return 0
    who, reason = audit.identity(args, required=True)
    latest = _latest(p)
    grant = latest.get(("authorization", who.casefold()))
    as_agent = args.agent or grant is not None
    if as_agent and (not grant or not grant["after"]):
        raise ValueError(f"{who} has no current researcher authorization")
    if cmd in ("authorize", "revoke") and as_agent:
        raise ValueError("only a human researcher can authorize or revoke an agent")
    evidence = {"authority": grant["id"]} if as_agent else {"authority": "reviewer"}

    def record(action, target, value, **proof):
        prev = latest.get((action, target))
        entry = audit.record(p, action, target, prev["after"] if prev else None, value,
                             who, reason, evidence=dict(evidence, **proof))
        latest[(action, target)] = entry
        if prev:
            print(f"Corrected {prev['id']} recorded by {prev['who']}.")
        print(f"{entry['id']}  {action}  {target}")
        return entry

    if cmd in ("authorize", "revoke"):
        name = args.delegate.strip()
        if not name or name.casefold() == who.casefold():
            raise ValueError("supply a different named agent")
        if cmd == "revoke" and not latest.get(("authorization", name.casefold()), {}).get("after"):
            raise ValueError(f"{name} has no active authorization")
        record("authorization", name.casefold(), cmd == "authorize", agent=name)
        return 0

    requested = getattr(args, "members", None)
    if requested and len(set(requested)) != len(requested):
        raise ValueError("--members contains repeated archive IDs")
    d = report.load_project(outdir, member_refs=requested) if requested else report.load_project(outdir)
    scope = d["screening_members"]
    if requested and set(requested) != set(scope or ()):
        raise ValueError("--members must identify included formal archives")
    mapping = d["review_mapping"]
    refs, routes, sources = _selected(d, mapping)
    groups = _groups(mapping)
    aliases = d["retry_aliases"]
    events = _decisions(p, mapping, aliases)

    def paper(key):
        if key not in refs:
            raise ValueError(f"unknown record in this population: {key}. List keys with project.py records")
        return mapping.get(key, key)

    def proof(key):
        canonical = paper(key)
        cluster = sorted(groups.get(canonical, {key}))
        return {"records": cluster, "members": sorted({m for k in cluster for m in sources[k]})}

    def correction_key(action, key):
        if aliases:
            for entry in reversed(p.get("history", [])):
                old = entry["target"]
                if entry["action"] == action and aliases.get(old, old) == aliases.get(key, key):
                    return old
        return key

    if cmd == "screen":
        canonical = paper(args.record)
        title = _decision(events, "screen-title", canonical)[0]
        if args.stage == "title" and args.outcome not in ("include", "exclude"):
            raise ValueError(f"{args.outcome} applies only to fulltext")
        if args.stage == "fulltext" and (title == "exclude" or ("database" in routes[canonical] and title != "include")):
            raise ValueError("a database record needs an included title decision before full-text screening")
        action = "screen-" + args.stage
        record(action, correction_key(action, args.record), args.outcome, **proof(args.record))
    elif cmd in ("link-study", "unlink-study"):
        keys = args.records if cmd == "link-study" else [args.record]
        study = args.study.strip() if cmd == "link-study" else None
        if cmd == "link-study" and not study:
            raise ValueError("supply a study ID")
        papers = [(key, paper(key)) for key in dict.fromkeys(keys)]
        for key, canonical in papers:
            if cmd == "link-study" and _decision(events, "screen-fulltext", canonical)[0] != "include":
                raise ValueError(f"{key} needs an included full-text decision")
        for key, _ in papers:
            record("study", correction_key("study", key), study, **proof(key))
    elif cmd.endswith("-duplicate"):
        a, b = sorted((args.left, args.right))
        paper(a)
        paper(b)
        if a == b:
            raise ValueError("duplicate decisions require two distinct record keys")
        target = _encoded([a, b])
        if aliases and ("duplicate", target) not in latest:
            pair = sorted((aliases.get(a, a), aliases.get(b, b)))
            matches = [e for (action, _), e in latest.items() if action == "duplicate"
                       and sorted(aliases.get(k, k) for k in e["evidence"]["records"]) == pair]
            if len(matches) == 1:
                a, b = matches[0]["evidence"]["records"]
                target = matches[0]["target"]
        if cmd == "revoke-duplicate" and not latest.get(("duplicate", target), {}).get("after"):
            raise ValueError("no current confirmation for this pair")
        decisions = _pair_decisions(latest)
        decisions[a, b] = cmd
        _duplicate_groups(decisions)
        record("duplicate", target, cmd == "confirm-duplicate", records=[a, b], decision=cmd,
               members=sorted(sources[a] | sources[b]))
    elif cmd in ("aggregate", "reconcile"):
        if not scope:
            raise ValueError("screening totals need an identified formal archive population")
        target = _encoded([scope, args.field])
        if cmd == "aggregate":
            record("aggregate", target, _total(args.field, args.value), members=scope, field=args.field)
        else:
            observed = {} if d["screening_scoped"] else d["prisma"]
            _, _, conflicts = _compare(d, report.stats(d), observed)
            inputs = conflicts.get(args.field)
            if not inputs or args.use not in inputs["values"]:
                raise ValueError("no conflicting observations with that source for this field and population")
            record("reconcile", target, args.use, inputs=inputs)
    return 0
