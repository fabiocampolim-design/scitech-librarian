# SPDX-License-Identifier: Apache-2.0
"""Freeze report evidence and restore the exact published outputs offline."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from uuid import UUID

import librarian_audit as audit


def _bytes(value):
    return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")


def valid_basename(name):
    if (not isinstance(name, str) or name in ("", ".", "..") or name != Path(name).name
            or re.search(r"[/\\:\x00-\x1f]", name)):
        raise ValueError("report basename must be a filename without a directory")


def publish(data, document, statistics, flow, options, written, who, reason, arguments, *, renderer=None):
    """Publish one immutable event after its document and referenced blobs are complete."""
    root = Path(data["outdir"])
    project = data.get("project")
    members, acquisition, transient = [], {}, []
    if not project:
        if Path(data["run"]).parent.name != "runs":
            return
        members.append("runs/" + Path(data["run"]).name)
    for member in data.get("members", []):
        if "_input_bytes" in member:
            item = {"id": member["id"], "name": member["path"].name, "kind": member["_input_kind"],
                    "sha256": audit.blob(root, member["_input_bytes"])}
            transient.append(item)
            ref = "transient/" + member["id"]
        else:
            ref = member["path"].relative_to(root).as_posix()
        members.append(ref)
        acquisition[ref] = {key: member[key] for key in
                            ("meta", "source", "date", "label", "method", "queries", "counts", "state",
                             "oa", "damage", "archived_call_scope", "retry_error", "retry_root") if key in member}
    inputs = {key: data.get(key) for key in (
        "meta", "blocks", "queries", "counts", "errors", "failed_calls", "raw", "junk", "unique",
        "acquired_unique", "display_missing", "provenance", "journals", "history", "oa", "screening_members",
        "screening_scoped", "exploratory_members", "project_exclusions", "known_counts",
        "manual_known_counts", "search_count_issues", "visible_count_issues", "review_mapping", "retry_aliases",
        "ambiguous_retry_keys", "retry_record_keys")}
    inputs["acquisitions"] = acquisition
    inputs["retry_count_conflicts"] = [
        {"search_id": search, "block": block, "backend": backend, "observations": counts}
        for (search, block, backend), counts in data.get("retry_conflicts", {}).items()]
    inputs["retry_identity_conflicts"] = [
        {"search_id": search, "block": block, "backend": backend, "provider_record_id": native, "dois": dois}
        for ((search, block, backend), native), dois in data.get("retry_identity_conflicts", {}).items()]
    mode = "project" if project else "run"
    snapshot = {"version": 1, "mode": mode, "members": members, "arguments": arguments, "options": options,
                "filters": data.get("filters", {}), "project": project or data.get("project_settings"),
                "screening_input": data.get("prisma"), "transient_inputs": transient,
                "inputs_sha256": audit.blob(root, _bytes(inputs)), "statistics": statistics, "flow": flow,
                "document": document,
                "outputs": {fmt: {"name": p.name, "sha256": audit.blob(root, p.read_bytes())}
                            for fmt, p in written.items()}}
    if renderer is not None:
        snapshot["renderer"] = renderer
    body = _bytes(snapshot)
    digest = hashlib.sha256(body).hexdigest()
    form = data.get("prisma", {})
    observed = {key: value for key, value in form.items()
                if key not in ("_comment", "members") and value not in (None, "", {})}
    if observed and "members" in form:
        observed["members"] = form["members"]
    record = audit.event("report", "project" if project else members[0], None, digest, who, reason,
                         evidence={"snapshot": "snapshot.json", "sha256": digest, "members": members,
                                   "screening_input": observed})
    reports = root / "audit" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=reports, prefix=".writing-") as folder:
        staging = Path(folder) / "receipt"
        staging.mkdir()
        (staging / "snapshot.json").write_bytes(body)
        (staging / "receipt.json").write_bytes(_bytes(record))
        staging.rename(reports / record["id"])
    return record["id"]


def _checked(path, expected):
    if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("invalid report evidence checksum")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{path}: report evidence checksum mismatch")
    return data


def replay(root, ident, dest):
    """Verify all artifacts before restoring any output, including in a moved project."""
    if str(UUID(ident)) != ident:
        raise ValueError("expected a report receipt UUID")
    archive = Path(root) / "audit"
    folder = archive / "reports" / ident
    record = json.loads((folder / "receipt.json").read_bytes())
    if (not isinstance(record, dict) or record.get("id") != ident or record.get("action") != "report"
            or not isinstance(record.get("evidence"), dict)
            or record["evidence"].get("sha256") != record.get("after")):
        raise ValueError(f"{folder}: inconsistent report receipt identity")
    snapshot = json.loads(_checked(folder / "snapshot.json", record.get("after")))
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        raise ValueError("unsupported report snapshot")
    blobs = archive / "blobs"
    def read_blob(digest):
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid report blob reference")
        return _checked(blobs / digest, digest)

    read_blob(snapshot.get("inputs_sha256"))
    transient = snapshot.get("transient_inputs")
    if not isinstance(transient, list) or not all(isinstance(item, dict) for item in transient):
        raise ValueError("invalid transient report inputs")
    for item in transient:
        read_blob(item.get("sha256"))
    outputs = snapshot.get("outputs")
    if not isinstance(outputs, dict) or not outputs:
        raise ValueError("report snapshot lacks outputs")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest, prefix=".replay-") as tmp:
        staged = []
        for fmt, item in outputs.items():
            if not isinstance(item, dict) or fmt not in ("md", "html", "tex", "pdf", "txt"):
                raise ValueError("invalid format in report snapshot")
            filename = item.get("name")
            valid_basename(filename)
            if not filename.endswith("." + fmt):
                raise ValueError("invalid report artifact filename")
            path = Path(tmp) / filename
            path.write_bytes(read_blob(item.get("sha256")))
            staged.append(path)
        for path in staged:
            os.replace(path, dest / path.name)
