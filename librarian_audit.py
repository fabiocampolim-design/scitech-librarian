# SPDX-License-Identifier: Apache-2.0
"""Portable decision events and content-addressed evidence for a local literature review."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path


def identity(args, required=False):
    who = (getattr(args, "who", None) or os.environ.get("LIBRARIAN_ACTOR", "")).strip()
    reason = (getattr(args, "reason", None) or os.environ.get("LIBRARIAN_REASON", "")).strip()
    if required and not (who and reason):
        raise ValueError("Supply --who (or LIBRARIAN_ACTOR) and --reason (or LIBRARIAN_REASON) for this decision.")
    return who or None, reason or None


def event(action, target, before, after, who, reason, *, evidence=None):
    return {"id": str(uuid.uuid4()), "at": datetime.now(timezone.utc).isoformat(),
            "action": action, "target": target, "before": copy.deepcopy(before), "after": copy.deepcopy(after),
            "who": who or None, "reason": reason or None, "supersedes": None, "evidence": copy.deepcopy(evidence)}


def validate(events):
    if not isinstance(events, list):
        raise ValueError("project.json: history must be a list of decision events")
    ids = set()
    for index, e in enumerate(events):
        if (not isinstance(e, dict)
                or not all(isinstance(e.get(k), str) and e[k] for k in ("id", "action", "target"))
                or not all(k in e for k in ("at", "before", "after", "who", "reason", "supersedes"))
                or any(e[k] is not None and not isinstance(e[k], str) for k in ("at", "who", "reason"))
                or (e["supersedes"] is not None and (not isinstance(e["supersedes"], str)
                                                      or e["supersedes"] not in ids))
                or e["id"] in ids):
            ident = e.get("id") if isinstance(e, dict) else None
            raise ValueError(f"project.json: invalid or duplicate decision history event at history[{index}] ({ident})")
        ids.add(e["id"])


_AUTO = object()


def record(project, action, target, before, after, who, reason, *, evidence=None, prior=_AUTO):
    """Caller persists this event and the state it describes in one locked project.json replacement."""
    events = project.setdefault("history", [])
    entry = event(action, target, before, after, who, reason, evidence=evidence)
    if prior is _AUTO:
        prior = next((e for e in reversed(events) if (e["action"], e["target"]) == (action, target)), None)
    if prior:
        entry["supersedes"] = prior["id"]
    events.append(entry)
    return entry


def _json_bytes(value, indent=2):
    return json.dumps(value, indent=indent, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def blob(outdir, data):
    """Store identical evidence once, including prior versions of mutable input and output."""
    sha = hashlib.sha256(data).hexdigest()
    path = Path(outdir) / "audit" / "blobs" / sha
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"{path}: existing audit evidence failed its checksum")
    else:
        _atomic(path, data)
    return sha


def operation(outdir, action, target, before, after, who, reason, *, evidence=None):
    entry = event(action, target, before, after, who, reason, evidence=evidence)
    _atomic(Path(outdir) / "audit" / "events" / (entry["id"] + ".json"), _json_bytes(entry))
    return entry


def _read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        validate([value])
        return value
    except (ValueError, OSError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def _state_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _pending_status(entry, digest):
    if entry["before"] == entry["after"] == digest:
        return "unchanged; publication unknown"
    if digest == entry["after"]:
        return "applied"
    if digest == entry["before"]:
        return "not applied"
    return "unverified"


def versioned_write(outdir, path, value, action, who, reason, *, evidence=None, indent=2):
    """Caller holds the target's lock. Preserve both versions before replacing the projection."""
    root, path = Path(outdir).resolve(), Path(path).resolve()
    target = path.relative_to(root).as_posix()
    old = blob(root, path.read_bytes()) if path.exists() else None
    pending, completed = _settle_pending(root, target, old)
    data = _json_bytes(value, indent)
    new = blob(root, data)
    entry = event(action, target, old, new, who, reason, evidence=evidence)
    return _publish_version(path, data, entry, pending, completed)


def _settle_pending(root, target, old):
    folder = root / "audit"
    pending = folder / "pending" / hashlib.sha256(target.encode("utf-8")).hexdigest()
    completed = folder / "events"
    completed.mkdir(parents=True, exist_ok=True)
    for previous_path in pending.glob("*.json"):
        # A different target may finish its transaction while we enumerate receipts.
        try:
            previous = json.loads(previous_path.read_bytes())
        except FileNotFoundError:
            continue
        if previous["target"] == target:
            previous["status"] = _pending_status(previous, old)
            _atomic(previous_path, _json_bytes(previous))
            previous_path.replace(completed / previous_path.name)
    return pending, completed


def _publish_version(path, data, entry, pending, completed):
    filename = entry["id"] + ".json"
    _atomic(pending / filename, _json_bytes(entry))
    _atomic(path, data)
    (pending / filename).replace(completed / filename)
    return entry


def _proof_paths(root, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid progress checksum")
    folder = Path(root) / "audit"
    full = folder / "blobs" / digest
    delta = folder / "progress" / digest / "recipe.json"
    if any(path.is_symlink() for path in (folder, full.parent, delta.parent.parent, delta.parent, full, delta)):
        raise ValueError("linked progress proof")
    return full, delta


def progress_bytes(root, digest):
    """Recover exact bytes from a full snapshot or a sequence of verified record changes."""
    steps = []
    seen = set()
    while digest not in seen:
        seen.add(digest)
        full, delta = _proof_paths(root, digest)
        if full.is_file():
            data = full.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("audit checkpoint checksum mismatch")
            break
        if not delta.is_file():
            raise ValueError("missing audit checkpoint proof")
        recipe = json.loads(delta.read_bytes())
        if (not isinstance(recipe, dict) or set(recipe) != {"version", "parent", "fields", "rows"}
                or type(recipe["version"]) is not int or recipe["version"] != 1
                or not isinstance(recipe["fields"], dict) or "records" in recipe["fields"]
                or not isinstance(recipe["rows"], list)):
            raise ValueError("invalid progress recipe")
        steps.append((digest, recipe))
        digest = recipe["parent"]
        _proof_paths(root, digest)
    else:
        raise ValueError("cyclic progress recipe")
    if steps:
        value = json.loads(data)
        if not isinstance(value, dict) or not isinstance(value.get("records"), list):
            raise ValueError("invalid progress base")
        for expected, recipe in reversed(steps):
            value.update(recipe["fields"])
            previous = -1
            for pair in recipe["rows"]:
                if (not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not int
                        or not previous < pair[0] < len(value["records"]) or not isinstance(pair[1], dict)):
                    raise ValueError("invalid progress row")
                previous = pair[0]
                value["records"][previous] = pair[1]
            data = _json_bytes(value)
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("progress recipe checksum mismatch")
    return data


class ProgressBudget:
    """Newly retained delta bytes in this writer's current checkpoint interval."""
    def __init__(self):
        self.parent = None
        self.credit = 0


def progress_write(outdir, path, value, action, who, reason, *, budget=None):
    """Publish a workflow's fixed selection. Retain exact row changes between full checkpoints."""
    root, path = Path(outdir).resolve(), Path(path).resolve()
    target = path.relative_to(root).as_posix()
    data = _json_bytes(value)
    new = hashlib.sha256(data).hexdigest()
    full, delta = _proof_paths(root, new)
    old = _state_hash(path)
    budget = budget if budget is not None else ProgressBudget()
    credit = budget.credit if old == budget.parent else 0
    prior = progress_bytes(root, old) if old else None
    pending, completed = _settle_pending(root, target, old)
    if full.exists() or delta.parent.exists():
        progress_bytes(root, new)
        if old != new:
            credit = 0  # Returning to another version cannot revive its old credit.
    elif old is None or value["status"] != "running" or credit >= len(data):
        blob(root, data)
        credit = 0
    else:
        before = json.loads(prior)
        if list(value)[:len(before)] != list(before) or len(before["records"]) != len(value["records"]):
            raise ValueError("progress checkpoint changed the projection layout")
        changes = {k: v for k, v in value.items()
                   if k != "records" and (k not in before or _json_bytes(before[k]) != _json_bytes(v))}
        rows = [[i, row] for i, row in enumerate(value["records"])
                if _json_bytes(before["records"][i]) != _json_bytes(row)]
        recipe = _json_bytes({"version": 1, "parent": old, "fields": changes, "rows": rows})
        folder = delta.parent.parent
        folder.mkdir(parents=True, exist_ok=True)
        # Renaming a nonempty directory never replaces an existing nonempty
        # proof directory. This also works on volumes without hard links.
        with tempfile.TemporaryDirectory(dir=folder, prefix=".writing-") as stage:
            staged = Path(stage) / "proof"
            _atomic(staged / delta.name, recipe)
            try:
                staged.rename(delta.parent)
                credit += len(recipe)
            except OSError:
                if not delta.parent.exists():
                    raise
                progress_bytes(root, new)
                credit = 0
    entry = event(action, target, old, new, who, reason)
    _publish_version(path, data, entry, pending, completed)
    budget.parent, budget.credit = new, credit
    return entry


def unavailable(root, path, error):
    target = path.relative_to(root).as_posix()
    return {"id": "unavailable/" + target, "at": None, "who": None, "reason": None, "action": "unavailable",
            "target": target, "before": None, "after": None, "supersedes": None, "evidence": str(error)}


def stored_events(root, *, groups=("pending", "events", "reports")):
    root = Path(root)
    folder = root / "audit"
    entries = {}
    # Read pending first. A transaction published during enumeration retains the same event ID.
    for group, pattern in (("pending", "**/*.json"), ("events", "*.json"), ("reports", "*/receipt.json")):
        if group not in groups:
            continue
        for path in sorted((folder / group).glob(pattern)):
            if path.parent.name.startswith("."):
                continue
            try:
                item = _read(path)
                if group == "reports":
                    proof = item.get("evidence")
                    if (item["action"] != "report" or not isinstance(proof, dict)
                            or not isinstance(proof.get("screening_input", {}), dict)
                            or path.parent.name != item["id"]):
                        raise ValueError(f"{path}: invalid report receipt")
                if group == "pending":
                    target = (root / item["target"]).resolve()
                    target.relative_to(root.resolve())
                    item["status"] = _pending_status(item, _state_hash(target))
            except (ValueError, OSError) as error:
                if group == "pending" and not path.exists():
                    continue
                item = unavailable(root, path, error)
            entries[item["id"]] = item
    return list(entries.values())


def parse_clock(stamp):
    """Read an archived ISO wall time, retaining its offset only when supplied."""
    if isinstance(stamp, str):
        try:
            return datetime.fromisoformat(stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp)
        except ValueError:
            pass
    return None


def known_stamp(*values):
    for stamp in values:
        value = parse_clock(stamp)
        if value is not None and value.tzinfo is not None:
            return stamp
    return None


def clock_key(stamp):
    value = parse_clock(stamp)
    if value is None:
        return stamp if isinstance(stamp, str) and re.fullmatch(r"[0-9]{4}(-[0-9]{2})?", stamp) else ""
    if value.tzinfo is not None:
        try:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        except OverflowError:
            return ""
    # Naive observations occupy their recorded wall-clock position for display.
    # Its relative order against another zone is necessarily provisional.
    return value.isoformat()


def clock_zone(stamp):
    value = parse_clock(stamp)
    if value is None or value.tzinfo is None:
        return "timezone unknown"
    return "UTC" if not value.utcoffset() else value.strftime("%z")


def chronological_key(entry):
    return clock_key(entry.get("at"))


def project_settings(raw):
    settings = {}
    for field in ("name", "description", "approved_backends", "defaults"):
        if field in raw:
            settings[field, "project"] = raw[field]
    for key, value in raw.get("labels", {}).items():
        settings["label", key] = value
    for key, value in raw.get("block_aliases", {}).items():
        settings["alias", key] = value
    for key in raw.get("exclude", []):
        settings["exclude", key] = True
    return settings


def project_observations(raw, events):
    """Expose surviving legacy settings without inventing change dates or previous owners."""
    latest = {(e["action"], e["target"]): e for e in events}
    settings = {key: value for key, value in project_settings(raw).items() if value or key in latest}
    superseded = {e["supersedes"] for e in events}
    for pair, event in latest.items():
        if event["id"] in superseded and pair not in settings:
            continue   # An attributed correction can qualify an older bare member target.
        if pair[0] == "exclude":
            settings.setdefault(pair, False)
        elif pair[0] in ("label", "alias"):
            settings.setdefault(pair, None)
        elif pair[0] in ("name", "description", "approved_backends", "defaults"):
            settings.setdefault(pair, None)
    result = []
    for (action, target), value in sorted(settings.items()):
        old = latest.get((action, target))
        if old and old["after"] == value:
            continue
        prior = old["id"] if old else None
        raw_id = json.dumps([action, target, value, prior], sort_keys=True, ensure_ascii=False)
        result.append({"id": "observed-" + hashlib.sha256(raw_id.encode()).hexdigest(), "at": None,
                       "who": None, "reason": None, "action": action, "target": target, "before": None,
                       "after": value, "supersedes": prior, "evidence": "project.json"})
    return result


def form_observations(path, form):
    """A surviving aggregate is evidence of a value, not evidence of the identity of its editor."""
    for field, value in form.items():
        if field.startswith("_") or field == "members" or value is None or value == "" or value == {}:
            continue
        target = path + "#" + field
        population = form.get("members")
        token = json.dumps([target, population, value], sort_keys=True, ensure_ascii=False)
        yield {"id": "form-" + hashlib.sha256(token.encode()).hexdigest(), "at": None,
               "action": "screening-form", "target": target, "before": None, "after": value,
               "who": None, "reason": None, "supersedes": None, "evidence": {"file": path, "members": population}}
