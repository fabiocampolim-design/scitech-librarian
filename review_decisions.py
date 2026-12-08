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
          "reports_assessed", "excluded_reasons", "other_title_excluded", "other_sought", "other_not_retrieved",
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
            parser.add_argument("--pending", action="store_true", help="list only papers with unfinished screening")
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


_PAPER_ACTIONS = ("screen-title", "screen-fulltext", "study")


class _PaperRevisions:
    """Track unsuperseded events independently of today's confirmed identities."""
    def __init__(self):
        self.by_key = defaultdict(set)
        self.entries = {}
        self.order = 0

    def previous(self, action, keys):
        candidates = {ident for key in keys for ident in self.by_key.get((action, key), ())}
        relevant = [self.entries[ident] for ident in candidates
                    if keys.issuperset(self.entries[ident][1]["evidence"]["records"])]
        return [event for _, event in sorted(relevant)]

    def apply(self, entry, previous, *, obligations=False):
        # Earlier releases linked same-target corrections explicitly and recorded
        # the complete cluster even when the operand differed from its predecessor.
        retired = {e["id"] for e in previous}
        if not obligations:
            # A legacy scalar can retire the authority of a larger group.
            # Its remaining members still need re-review after the group splits.
            retired.add(entry["supersedes"])
        for ident in retired:
            pair = self.entries.pop(ident, None)
            if pair:
                prior = pair[1]
                for key in prior["evidence"]["records"]:
                    self.by_key[prior["action"], key].discard(ident)
        self.order += 1
        self.entries[entry["id"]] = self.order, entry
        for key in entry["evidence"]["records"]:
            self.by_key[entry["action"], key].add(entry["id"])


def _paper_revisions(project, *, obligations=False):
    revisions = _PaperRevisions()
    for entry in project.get("history", ()):
        if entry["action"] in _PAPER_ACTIONS:
            prior = revisions.previous(entry["action"], set(entry["evidence"]["records"]))
            revisions.apply(entry, prior, obligations=obligations)
    return revisions


def _prior_values(entries):
    return [{"id": e["id"], "value": e["after"]} for e in entries]


def validate_history(events):
    """Check review-specific payloads and the authority that existed when each action was taken."""
    prior, grants = {}, {}
    revisions = _PaperRevisions()
    for index, e in enumerate(events):
        action, target = e["action"], e["target"]
        if action not in {"authorization", "study", "screen-title", "screen-fulltext", "duplicate", "aggregate", "reconcile"}:
            continue
        evidence, value = e.get("evidence"), e["after"]
        previous = prior.get((action, target), {})
        if not e["who"] or not e["reason"] or not isinstance(evidence, dict):
            raise ValueError(f"missing review evidence in history[{index}] event {e['id']}")
        if action in _PAPER_ACTIONS:
            keys = evidence.get("records")
            if not _strings(keys):
                raise ValueError(f"invalid record evidence in history[{index}] event {e['id']}")
            relevant = revisions.previous(action, set(keys))
            if "prior_decisions" in evidence:
                if evidence["prior_decisions"] != _prior_values(relevant):
                    raise ValueError(f"invalid prior decisions in history[{index}] event {e['id']}")
                previous = relevant[-1] if relevant else {}
            revisions.apply(e, relevant)
        if e["before"] != previous.get("after") or e["supersedes"] != previous.get("id"):
            raise ValueError(f"invalid revision or missing review evidence in history[{index}] event {e['id']}")
        actor = e["who"].casefold()
        if actor in grants:
            grant = grants[actor]
            authorized = grant["after"] is True and evidence.get("authority") == grant["id"] and action != "authorization"
        else:
            authorized = evidence.get("authority") == "reviewer"
        if not authorized:
            raise ValueError(f"invalid review authorization in history[{index}] event {e['id']}")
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
            raise ValueError(f"invalid {action} evidence in review history[{index}] event {e['id']}")
        prior[(action, target)] = e
    references = {tuple(e["evidence"]["records"]): f"history[{index}] event {e['id']}"
                  for index, e in enumerate(events) if e["action"] == "duplicate"}
    _duplicate_groups(_pair_decisions(prior), references)


def _pair_decisions(latest):
    return {tuple(e["evidence"]["records"]): e["evidence"]["decision"]
            for (action, _), e in latest.items() if action == "duplicate"}


def _confirmation_path(decisions, left, right):
    # Construct a path only for a damaged ledger. Parent pointers used for
    # grouping compress paths and cannot identify the original decision edges.
    edges = defaultdict(list)
    for pair, decision in decisions.items():
        if decision == "confirm-duplicate":
            a, b = pair
            edges[a].append((b, pair))
            edges[b].append((a, pair))
    previous = {left: None}
    pending = [left]
    while pending:
        current = pending.pop()
        if current == right:
            break
        for neighbour, pair in edges[current]:
            if neighbour not in previous:
                previous[neighbour] = (current, pair)
                pending.append(neighbour)
    path = []
    while right != left:
        right, pair = previous[right]
        path.append(pair)
    return reversed(path)


def _duplicate_groups(decisions, references=None):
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
            message = f"confirmed links conflict with the rejected pair {left}, {right}"
            if references:
                confirmed = ", ".join(references[pair] for pair in _confirmation_path(decisions, left, right))
                message += f" (rejection: {references[left, right]}; confirmations: {confirmed})"
            raise ValueError(message + "; review its decisions")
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
    for _, e in _paper_revisions(project).entries.values():
        action, target = e["action"], e["target"]
        keys = e["evidence"]["records"]
        canonical = mapping.get(target, target)
        if any(mapping.get(key, key) != canonical for key in keys):
            continue
        for key in keys:
            versions[(action, canonical)][retry_aliases.get(key, key)] = e
    return {index: list({e["id"]: e for e in by_key.values()}.values())
            for index, by_key in versions.items()}


def correction_orphans(data):
    """Check the acquired population before a report filters its displayed papers."""
    mapping = data["review_mapping"]
    prior_members = {ref for refs in data["correction_ancestors"].values() for ref in refs}
    _, routes, _ = _selected(data, mapping)
    notes = []
    for _, event in _paper_revisions(data["project"]).entries.values():
        evidence = event["evidence"]
        if not prior_members.intersection(evidence["members"]):
            continue
        if all(mapping.get(key, key) not in routes for key in evidence["records"]):
            notes.append(f"Decision {event['id']} ({event['action']}) for {event['target']} has no selected target "
                         "after import correction. Verify the archived occurrences before using confirm-duplicate.")
    return notes


def review_notes(d):
    """Identify selected papers needing adjudication and decisions left without a target."""
    p, mapping = d["project"], d["review_mapping"]
    _, routes, sources = _selected(d, mapping)
    methods = {"manual/" + m["id"]: m["method"] for m in d["members"] if m["kind"] == "manual"}
    other_methods = defaultdict(set)
    for key, members in sources.items():
        other_methods[mapping.get(key, key)].update(methods[m] for m in members if m in methods)
    events = _decisions(p, mapping, d["retry_aliases"])
    notes = list(d.get("orphan_notes", ()))
    for _, event in _paper_revisions(p, obligations=True).entries.values():
        evidence, action = event["evidence"], event["action"]
        group = {mapping.get(key, key) for key in evidence["records"]}
        pending = [key for key in sorted(group.intersection(routes)) if not events.get((action, key))]
        if len(group) > 1 and pending:
            notes.append(f"Decision {event['id']} ({action}) needs re-review after its duplicate group split: "
                         + ", ".join(pending))
    for (action, canonical), entries in events.items():
        if canonical not in routes:
            continue
        outcome, _ = _decision(events, action, canonical)
        if outcome is None and len(entries) > 1:
            notes.append(f"Conflicting {action} decisions for {canonical} require re-review: "
                         + ", ".join(e["id"] for e in entries))
        if action == "screen-title" and outcome == "exclude" and routes[canonical] == {"other"}:
            reasons = dict.fromkeys(e["reason"] for e in entries)
            route = ", ".join(sorted(other_methods[canonical]))
            notes.append(f"Other methods ({route}): {canonical} excluded at title screening before retrieval. "
                         + " / ".join(reasons))
    return notes


def _screening_rows(data):
    mapping = data["review_mapping"]
    refs, routes, _ = _selected(data, mapping)
    events = _decisions(data["project"], mapping, data["retry_aliases"])
    for key, title in sorted(refs.items()):
        canonical = mapping.get(key, key)
        stage = _decision(events, "screen-title", canonical)[0]
        full = _decision(events, "screen-fulltext", canonical)[0]
        if stage == "exclude":
            full = "ineligible"
        title_needed = "database" in routes[canonical]
        yield key, title, stage or ("pending" if title_needed else "optional"), full or "pending"


def screening_progress(data):
    rows = {data["review_mapping"].get(key, key): (title, full)
            for key, _, title, full in _screening_rows(data)}
    titles = [title for title, _ in rows.values() if title != "optional"]
    fulltexts = [full for title, full in rows.values() if title != "pending" and full != "ineligible"]
    return (f"Title screening: {sum(t != 'pending' for t in titles)}/{len(titles)}. "
            f"Full-text outcomes for eligible records: {sum(f not in ('pending', 'sought') for f in fulltexts)}"
            f"/{len(fulltexts)}.")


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
    title_done = stats["db_to_screen"] is not None and all(title[k] in ("include", "exclude") for k in db)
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
        if prefix == "other_" and all(title[k] in ("include", "exclude") or k in sought for k in keys):
            facts["other_title_excluded"] = (len(keys - eligible), dependencies)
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
    usable = {k: v for k, v in observed.items() if not (k.endswith("excluded_reasons") and v == {})}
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
        return {k: v for k, v in observed.items() if not (k.endswith("excluded_reasons") and v == {})}, []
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
    import project
    cmd = args.cmd
    if cmd == "records":
        data = report.load_project(outdir)
        for key, title, stage, full in _screening_rows(data):
            if not args.pending or stage == "pending" or full in ("sought", "pending"):
                print(f"{key}\t{title}\ttitle={stage}\tfulltext={full}")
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

    revisions = _paper_revisions(p)

    def record(action, target, value, **proof):
        prev = latest.get((action, target))
        previous = [prev] if prev else []
        if action in _PAPER_ACTIONS:
            previous = revisions.previous(action, set(proof["records"]))
            proof["prior_decisions"] = _prior_values(previous)
            prev = previous[-1] if previous else None
        entry = audit.record(p, action, target, prev["after"] if prev else None, value,
                             who, reason, evidence=dict(evidence, **proof), prior=prev)
        if action in _PAPER_ACTIONS:
            revisions.apply(entry, previous)
        latest[(action, target)] = entry
        for earlier in previous:
            print(f"Corrected {earlier['id']} recorded by {earlier['who']}.")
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
    if requested:
        index = project._archive_index(outdir, p)
        requested = [project.resolve_member(index, operand) for operand in requested]
        if len(set(requested)) != len(requested):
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

    def operand(key):
        normalized = project.rec_key({"doi": key})
        return normalized if normalized.startswith("10.") else key

    if cmd == "screen":
        key = operand(args.record)
        canonical = paper(key)
        title = _decision(events, "screen-title", canonical)[0]
        if args.stage == "title" and args.outcome not in ("include", "exclude"):
            raise ValueError(f"{args.outcome} applies only to fulltext")
        if args.stage == "fulltext" and (title == "exclude" or ("database" in routes[canonical] and title != "include")):
            raise ValueError("a database record needs an included title decision before full-text screening")
        action = "screen-" + args.stage
        record(action, key, args.outcome, **proof(key))
    elif cmd in ("link-study", "unlink-study"):
        keys = args.records if cmd == "link-study" else [args.record]
        study = args.study.strip() if cmd == "link-study" else None
        if cmd == "link-study" and not study:
            raise ValueError("supply a study ID")
        papers = [(key, paper(key)) for key in dict.fromkeys(map(operand, keys))]
        for key, canonical in papers:
            if cmd == "link-study" and _decision(events, "screen-fulltext", canonical)[0] != "include":
                raise ValueError(f"{key} needs an included full-text decision")
        for key, _ in papers:
            record("study", key, study, **proof(key))
    elif cmd.endswith("-duplicate"):
        a, b = sorted(map(operand, (args.left, args.right)))
        prior_pair = latest.get(("duplicate", _encoded([a, b])))
        historical = d["historical_sources"]
        for key, other in ((a, b), (b, a)):
            if key in refs:
                continue
            if cmd == "revoke-duplicate" and prior_pair and prior_pair["after"]:
                # Withdrawal refers to this exact saved confirmation even if an archive is gone.
                sources[key].update(prior_pair["evidence"]["members"])
                continue
            # Resolve a former occurrence only against an included correction
            # descended from that exact verified archive, never from row similarity.
            allowed = {prior for member in sources[other]
                       for prior in d["correction_ancestors"].get(member, ())}
            matched = allowed.intersection(historical.get(key, ()))
            if other not in refs or not matched:
                paper(key)   # issue the ordinary unknown-record error
            sources[key].update(matched)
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
