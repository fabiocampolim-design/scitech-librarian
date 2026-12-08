#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
wos_manual.py -- minimise the hand-work for Web of Science.

WoS Expanded API is not licensed to us, so WoS queries must be run in the web
UI. This script reduces that to: paste, export, next. It never touches the WoS
website itself -- scraping it would breach Clarivate's terms.

    python wos_manual.py prep         write query files + a checklist
    python wos_manual.py walk         interactive: copies each query to the
                                      clipboard in turn, you paste and export
    python wos_manual.py ingest       read exported RIS back into librarian's
                                      record schema and register them as manual
                                      sources of the research directory
    python wos_manual.py status       what has been collected so far

Typical session
---------------
1. `python wos_manual.py prep`
2. Open Web of Science -> Advanced search. Set database to
   **Web of Science Core Collection** (NOT "All Databases" -- NEAR/n is
   unsupported there). Select the editions specified in your review protocol.
3. `python wos_manual.py walk` -- for each block it puts the query on your
   clipboard. Ctrl-V into WoS, run it, type the hit count back into the script,
   then Export -> RIS -> save into lit/manual_wos/ris/<BLOCK>.ris
4. Run `python wos_manual.py ingest` before replacing the RIS with the next
   batch. Combined JSON and CSV exports include all archived, included batches.

Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import tempfile
import uuid
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    # Resolve companions from this installation, never from the working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import librarian_audit as audit
try:
    import librarian
except ImportError:                       # drop-in installs may keep the old name
    import litscan as librarian           # type: ignore
OUTDIR, load_blocks, q_wos, q_wos_bare, write_csv = (
    librarian.OUTDIR, librarian.load_blocks, librarian.q_wos, librarian.q_wos_bare, librarian.write_csv)
from project import (add_common_args, close_logging, file_lock, has_project_evidence, ingest as project_ingest,
                     load_project, manual_inputs, member_records, members, merge, read_json, resolve_outdir,
                     setup_logging, validate_editions, write_json, _is_date)
from project import parse_ris as _parse_ris

parse_ris = _parse_ris  # historical public parser

# librarian.py populates its module-level BLOCKS only inside main(), so importing
# that name would bind an empty dict. The query file is loaded lazily (first
# use, or --queries in main) so importing this module never needs one.


class _LazyBlocks(dict):
    def _load(self):
        if dict.__len__(self) == 0 and not getattr(self, "_loaded", False):
            self._loaded = True                  # set first: load_blocks may raise
            self.update(load_blocks())

    def items(self):
        self._load()
        return super().items()

    def values(self):
        self._load()
        return super().values()

    def __iter__(self):
        self._load()
        return super().__iter__()

    def __len__(self):
        self._load()
        return super().__len__()

    def __getitem__(self, k):
        self._load()
        return super().__getitem__(k)

    def __contains__(self, k):
        self._load()
        return super().__contains__(k)

    def get(self, k, default=None):
        self._load()
        return super().get(k, default)

    def keys(self):
        self._load()
        return super().keys()


BLOCKS = _LazyBlocks()

HERE = Path(__file__).resolve().parent
BASE = OUTDIR / "manual_wos"    # same lit/ root as librarian's automated runs
QDIR, RDIR = BASE / "queries", BASE / "ris"
UI_URL = "https://www.webofscience.com/wos/woscc/advanced-search"


def to_clipboard(text: str) -> bool:
    """Windows `clip`, macOS `pbcopy`, Linux `xclip`. Returns success."""
    for cmd in (["clip"], ["pbcopy"], ["xclip", "-selection", "clipboard"]):
        try:
            p = subprocess.run(cmd, input=text.encode("utf-16-le" if cmd[0] == "clip" else "utf-8"),
                               check=True, capture_output=True)
            return p.returncode == 0
        except (FileNotFoundError, subprocess.CalledProcessError):
            continue
    return False


def prep(editions=()) -> None:
    librarian._portable_names(BLOCKS.keys())
    for name, blk in BLOCKS.items():
        _check_block(name, QDIR)
        try:
            q_wos(blk["groups"], blk)
            q_wos_bare(blk["groups"], blk)
        except ValueError as exc:
            raise ValueError(f"Invalid Web of Science query for block {name!r}: {exc}") from exc
    QDIR.mkdir(parents=True, exist_ok=True)
    RDIR.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Web of Science — manual run checklist", "",
        f"Advanced search: <{UI_URL}>", "",
        "Settings that MUST be right, or the queries silently misbehave:", "",
        "- Database: **Web of Science Core Collection** (not *All Databases* — `NEAR/n` is unsupported there)",
        "- Search mode: **Advanced** (not Basic — `TS=` tags only work there)",
        "- Editions: " + (", ".join(editions) if editions else "record the editions selected for this search"),
        "", "Then for each block: paste the query, record the count, Export → RIS →",
        "save as `lit/manual_wos/ris/<BLOCK>.ris`.", "",
        "| Block | Hits | RIS saved | Title |", "|---|---:|:---:|---|",
    ]
    lines.insert(4, "**Two forms are provided for every block. Pick by which box you are in:**\n"
                    "- *Advanced search* free-text query box → use the **TAGGED** form (`TS=(...)`)\n"
                    "- Any box where a field is already chosen from a dropdown "
                    "(\"Topic\", \"All Fields\") → use the **BARE** form, with no tag.\n\n"
                    "Pasting a tagged query into a dropdown-selected field gives "
                    "*Search Error: Invalid query*.\n")
    for name, blk in BLOCKS.items():
        (QDIR / f"{name}.txt").write_text(
            f"# TAGGED (Advanced search free-text box)\n{q_wos(blk['groups'], blk)}\n\n"
            f"# BARE (a field is already selected from the dropdown)\n"
            f"{q_wos_bare(blk['groups'], blk)}\n", encoding="utf-8")
        lines.append(f"| {name} |  | ☐ | {blk['title']} |")
    lines += ["", "## Queries", ""]
    for name, blk in BLOCKS.items():
        lines += [f"### {name} — {blk['title']}", "",
                  "Tagged (Advanced search box):", "```",
                  q_wos(blk["groups"], blk), "```", "",
                  "Bare (field chosen from dropdown):", "```",
                  q_wos_bare(blk["groups"], blk), "```", ""]
    try:
        with (BASE / "CHECKLIST.md").open("x", encoding="utf-8") as checklist:
            checklist.write("\n".join(lines))
    except FileExistsError:
        print("Kept the existing checklist, including any researcher edits.")
    print(f"Wrote {len(BLOCKS)} query files -> {QDIR}")
    print(f"Checklist -> {BASE / 'CHECKLIST.md'}")
    print("\nNOTE: the generated queries drop proximity operators (NEAR/n). If you "
          "maintain\nhand-tuned proximity queries for the paper, keep those authoritative.")


def _count(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", value.strip()):
        return int(value.strip().replace(",", ""))
    raise ValueError(f"invalid reported hit count {value!r}")


def _check_block(block, path):
    try:
        librarian._portable_names([block, block + "_wos"])
        if block.casefold() == "all":
            raise ValueError("reserved combined export name")
    except ValueError as ex:
        raise ValueError(f"{path}: invalid block ID {block!r}: {ex}") from ex


def _search_evidence(block, value, path):
    if not isinstance(value, dict):
        value = {"reported_hits": value}
    try:
        hits = _count(value["reported_hits"])
        day = value.get("search_date", "")
        if day != "" and not _is_date(day):
            raise ValueError(f"invalid search date {day!r}")
        token, query = value.get("search_id", ""), value.get("query", "")
        if "exploratory" in value and not isinstance(value["exploratory"], bool):
            raise ValueError("invalid exploratory designation")
        if not isinstance(token, str) or not isinstance(query, str):
            raise ValueError("expected text for the search ID and query")
    except (ValueError, KeyError) as e:
        raise ValueError(f"{path}: {block}: {e}") from e
    info = dict(reported_hits=hits, search_date=day, acquisition_id=token, search_query=query,
                exploratory=value.get("exploratory"))
    for field in ("recorded_at", "recorded_local"):
        if field in value:
            info[field] = value[field]
    if "editions" in value:
        info["editions"] = validate_editions(value["editions"])
    if value.get("separate_export_dir"):
        if not re.fullmatch(r"[a-zA-Z0-9-]+", token):
            raise ValueError(f"{path}: invalid export directory for {block}")
        info["ris_path"] = path.parent / "ris" / token / (block + ".ris")
    return info


def _evidence(base=None):
    """Return dated sessions in recording order, including historical scalar counts."""
    path = (base or BASE) / "counts.json"
    result = {}
    saved = read_json(path, {})
    librarian._portable_names(saved)
    for block, value in saved.items():
        _check_block(block, path)
        earlier = value.get("previous_searches", []) if isinstance(value, dict) else []
        if not isinstance(earlier, list):
            raise ValueError(f"{path}: invalid previous searches for {block}")
        result[block] = [_search_evidence(block, session, path) for session in [*earlier, value]]
    return result


def walk(new_search=False, exploratory=False, *, who=None, reason=None, editions=()) -> None:
    who, reason = audit.identity(argparse.Namespace(who=who, reason=reason))
    prep(editions)
    cfile = BASE / "counts.json"
    counts = read_json(cfile, {})
    evidence = _evidence()
    print(f"\nOpen {UI_URL}\nCore Collection, Advanced search. Editions: {', '.join(editions) or 'unspecified'}.\n")
    print("Enter = copy next query.  s = skip.  q = quit (progress is saved).\n")
    for name, blk in BLOCKS.items():
        if name in counts and not new_search:
            session = evidence[name][-1]
            purpose = "exploratory" if session.get("exploratory") else "formal"
            print(f"  {name:4s} already recorded: {session['reported_hits']} hits ({purpose}). "
                  "Use --new-search for a separate search.")
            continue
        print(f"\n--- Block {name}: {blk['title']}")
        cmd = input("    [Enter=tagged / b=bare / s=skip / q=quit] ").strip().lower()
        if cmd == "q":
            break
        if cmd == "s":
            continue
        bare = cmd == "b"
        q = q_wos_bare(blk["groups"], blk) if bare else q_wos(blk["groups"], blk)
        if to_clipboard(q):
            print(f"    {'BARE' if bare else 'TAGGED'} query copied to clipboard"
                  f" — paste into {'the dropdown-selected field' if bare else 'Advanced search'}")
        else:
            print("    (clipboard unavailable, query below)\n")
            print(f"    {q}")
        while True:
            n = input("    hits (Enter to skip): ").strip()
            if not n:
                break
            try:
                hits = _count(n)
                break
            except ValueError:
                print("Enter a nonnegative integer, for example 1234 or 1,234.")
        if n:
            while True:
                day = input("    actual search date YYYY-MM-DD (Enter if unknown): ").strip()
                if not day or _is_date(day):
                    break
                print(f"Invalid search date {day!r}. Enter a calendar date in YYYY-MM-DD format.")
            token = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            record = {"reported_hits": hits, "search_date": day, "search_id": token, "query": q,
                      "exploratory": exploratory, "who": who, "reason": reason,
                      "recorded_at": now.isoformat(), "recorded_local": now.astimezone().isoformat()}
            if editions:
                record["editions"] = list(editions)
            destination = RDIR / (name + ".ris")
            if new_search:
                # A previous export can remain in place without becoming evidence
                # for this new search before the operator has exported it.
                record["separate_export_dir"] = True
                destination = RDIR / token / destination.name
                destination.parent.mkdir(exist_ok=True)
            with file_lock(cfile):
                counts = read_json(cfile, {})
                if name in counts:
                    previous = counts[name]
                    previous = dict(previous) if isinstance(previous, dict) else {"reported_hits": previous}
                    history = previous.pop("previous_searches", [])
                    if not isinstance(history, list):
                        raise ValueError(f"{cfile}: invalid previous searches for {name}")
                    record["previous_searches"] = history + [previous]
                counts[name] = record
                write_json(cfile, counts)
            print(f"    recorded. Now Export → RIS → {destination}")
    print(f"\nCounts saved to {cfile}")


_ORIGIN = "Web of Science Core Collection, web UI export"
_NOTE = "manual UI run via wos_manual.py"


def _from_wos_helper(src):
    return src.get("origin") == _ORIGIN and src.get("note") == _NOTE


def _archive(block, file, info, previous, who, reason):
    # Snapshot the bytes once for the hash check, archive and parsed exports.
    with tempfile.TemporaryDirectory(prefix=".wos-", dir=BASE) as tmp:
        snapshot = None
        digest = ""
        if file:
            snapshot = Path(tmp) / file.name
            shutil.copyfile(file, snapshot)
            digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        prior = ""
        for m in previous:
            src = m["source"]
            if src.get("block") != block or not _from_wos_helper(src):
                continue
            inputs = manual_inputs(m)
            same_bytes = (any(item["sha256"] == digest for item in inputs) if file else
                          src.get("n_records") == 0 and not src.get("files") and not inputs)
            token = info["acquisition_id"]
            if token:
                same_search = token == src.get("acquisition_id")
            else:
                # Legacy scalar counts did not identify a specific search session.
                # Different file contents alone do not establish the same search.
                same_search = (not src.get("acquisition_id") and same_bytes
                               and src.get("reported_hits") in (None, info["reported_hits"])
                               and src.get("search_date", "") in ("", info["search_date"]))
            if same_search:
                if info.get("exploratory") is not None and info["exploratory"] != src.get("exploratory", False):
                    raise ValueError(f"{block}: exploratory designation disagrees with archived import {m['id']}")
                prior = src.get("import_id") or m["id"]
                if (same_bytes and "reported_hits" in src
                        and src["reported_hits"] == info["reported_hits"]
                        and src.get("search_date", "") == info["search_date"]
                        and src.get("search_query", "") == info["search_query"]
                        and src.get("editions") == info.get("editions")):
                    audit.operation(OUTDIR, "wos_import_reused", prior, prior, prior, who, reason,
                                    evidence={"block": block, "acquisition_id": token or None,
                                              "input_sha256": digest or None,
                                              "input_name": file.name if file else None})
                    print(f"  {block}: export already archived as {prior}")
                    return m
        src = project_ingest(OUTDIR, [snapshot] if snapshot else [], f"wos-{block}", block=block,
                             kind="ris", origin=_ORIGIN, method="database", note=_NOTE, who=who, reason=reason,
                             same_search_as=prior, **info)
        return {"id": src["import_id"], "kind": "manual", "date": src["ingested"], "source": src,
                "path": OUTDIR / "manual" / src["import_id"]}


def _export_files(directory, known_blocks, mappings=None, *, strict=True, selected=None, loose=None):
    files = {}
    for file in sorted(directory.glob("*")):
        if file.suffix.casefold() != ".ris" or not file.is_file():
            continue
        block = (mappings or {}).get(file, file.stem)
        if block not in known_blocks:
            matches = [name for name in known_blocks if name.casefold() == block.casefold()]
            if len(matches) > 1:
                raise ValueError(f"{file}: ambiguous block, use the exact case of the block ID")
            if not matches and file not in (mappings or {}):
                if loose is not None:
                    loose.append(file)
                    continue
                if strict:
                    raise ValueError(f"{file}: unrecognized RIS block; supply --map-ris FILE BLOCK")
            block = matches[0] if matches else block
        if block in known_blocks:
            if selected is not None and block not in selected:
                continue
            _check_block(block, file)
        if block in files:
            raise ValueError(f"{file}: multiple exports named for block {block}")
        files[block] = file
    return files


def _write_exports(archived, excluded):
    """Rebuild from included imports linked to a search recorded by this helper."""
    search_blocks = {}
    for m in archived:
        src = m["source"]
        if _from_wos_helper(src):
            block = src.get("block", "")
            _check_block(block, m["path"] / "source.json")
            search_blocks[src.get("search_id") or m["id"]] = block
    if not search_blocks:
        print("No archived Web of Science batches to combine.")
        return

    by_block = {block: [] for block in search_blocks.values()}
    seen = set()
    for m in archived:
        search = m["source"].get("search_id") or m["id"]
        if search not in search_blocks or m["id"] in excluded or m["source"].get("exploratory"):
            continue
        block = search_blocks[search]
        for row in member_records(m):
            # One occurrence per row of a given export within the same search.
            occurrence = row["occurrence_id"]
            if occurrence not in seen:
                seen.add(occurrence)
                row.update(block=block, backend="wos_manual")
                by_block[block].append(row)

    allrecs = [row for rows in by_block.values() for row in rows]
    unique = merge(allrecs)
    with tempfile.TemporaryDirectory(prefix=".wos-exports-", dir=BASE) as tmp:
        staging = Path(tmp)
        for block, rows in by_block.items():
            write_json(staging / f"{block}_wos.json", rows, indent=1)
        write_json(staging / "all_wos.json", unique, indent=1)
        write_csv(unique, staging / "all_wos.csv")
        for file in staging.iterdir():
            file.replace(BASE / file.name)
    print(f"{len(allrecs)} retrieved records, {len(unique)} unique -> {BASE / 'all_wos.json'}")


def _archived_files(batches, evidence):
    """Bind actual filenames and byte fingerprints to the recorded search directory."""
    folders = {(block, info["acquisition_id"]): info.get("ris_path", RDIR / (block + ".ris")).parent
               for block, history in evidence.items() for info in history}
    files, imports = {}, {}
    for member in batches:
        src = member["source"]
        if not _from_wos_helper(src):
            continue
        key = (src["block"], src.get("acquisition_id", ""))
        folder = folders.get(key, RDIR)
        inputs = manual_inputs(member)
        imports[member["id"]] = (key, folder, {item["sha256"] for item in inputs})
        for item in inputs:
            files.setdefault((folder / item["name"], item["sha256"]), set()).add(key)
    # A later explicit reuse can name the same bytes differently. Corroborate
    # its session, target and digest against the actual archived source.
    for event in audit.stored_events(OUTDIR, groups=("events",)):
        if event["action"] != "wos_import_reused" or event["target"] not in imports:
            continue
        key, folder, digests = imports[event["target"]]
        proof = event.get("evidence")
        if not isinstance(proof, dict) or (proof.get("block"), proof.get("acquisition_id") or "") != key:
            continue
        filename, digest = proof.get("input_name"), proof.get("input_sha256")
        if isinstance(filename, str) and Path(filename).name == filename and isinstance(digest, str) and digest in digests:
            files.setdefault((folder / filename, digest), set()).add(key)
    return files


def _intake_sessions(evidence, known_blocks, mappings, search_id, batches):
    chosen = [(block, session) for block, history in evidence.items() for session in history
              if not search_id or session["acquisition_id"] == search_id]
    if search_id and not chosen:
        raise ValueError(f"unknown search ID: {search_id}")
    root_blocks = {block for block, info in chosen if "ris_path" not in info}
    files = {}
    already_archived = set()
    unassigned = []
    if root_blocks or not search_id:
        files = _export_files(RDIR, known_blocks, mappings, strict=not search_id,
                              selected=root_blocks if search_id else None, loose=unassigned if search_id else None)
    if not search_id:
        for block in files.keys() - evidence.keys():
            chosen.append((block, dict(reported_hits=None, search_date="", acquisition_id="", search_query="")))
    elif unassigned:
        archived = _archived_files(batches, evidence)
        for file in unassigned:
            owners = archived.get((file, hashlib.sha256(file.read_bytes()).hexdigest()), set())
            if owners:
                # Reuse evidence identifies bytes already archived. A historical
                # mapping cannot authorize another intake of a mutable file.
                already_archived.update(owners)
            elif root_blocks.issubset(files):
                print(f"  {file}: outside selected block filenames, left unassigned")
            else:
                raise ValueError(f"{file}: unrecognized RIS block; supply --map-ris FILE BLOCK")
    sessions = []
    for block, session in chosen:
        info = dict(session)
        info.pop("recorded_local", None)
        info.pop("recorded_at", None)  # The import records its own timestamp.
        expected = info.pop("ris_path", None)
        file = _export_files(expected.parent, {block}, mappings).get(block) if expected else files.get(block)
        if file is None and (block, info["acquisition_id"]) in already_archived:
            print(f"  {block}: previously mapped export already archived")
        else:
            sessions.append((block, info, file))
    unused = mappings.keys() - {file for _, _, file in sessions}
    if unused:
        raise ValueError(f"RIS mapping outside selected search: {next(iter(unused))}")
    return sessions


def ingest(search_id="", *, who=None, reason=None, map_ris=()) -> None:
    who, reason = audit.identity(argparse.Namespace(who=who, reason=reason))
    evidence = _evidence()
    if not map_ris and not RDIR.exists() and not evidence and not (OUTDIR / "manual").is_dir():
        if search_id:
            raise ValueError(f"unknown search ID: {search_id}")
        print(f"No {RDIR} — run `prep` first, then export RIS files there.")
        return
    known_blocks = set(evidence) | {f.stem for f in QDIR.glob("*.txt")}
    if getattr(BLOCKS, "_loaded", False):
        known_blocks.update(BLOCKS)
    mappings = {}
    for filename, block in map_ris:
        relative = Path(filename)
        if relative.is_absolute() or len(relative.parts) not in (1, 2):
            raise ValueError(f"--map-ris requires a file relative to {RDIR}")
        for part in relative.parts:
            librarian._portable_names([part])
        file = RDIR / relative
        _check_block(block, file)
        if file.suffix.casefold() != ".ris" or not file.is_file() or file in mappings:
            raise ValueError(f"missing, repeated or invalid RIS mapping: {file}")
        if known_blocks and block not in known_blocks:
            raise ValueError(f"{file}: unknown target block {block!r}")
        mappings[file] = block
    known_blocks.update(mappings.values())
    librarian._portable_names(known_blocks)
    stems = {name.casefold(): name for name in known_blocks}
    for file, block in mappings.items():
        if stems.get(file.stem.casefold(), block) != block:
            raise ValueError(f"{file}: filename identifies a different known block from {block!r}")
    with file_lock(BASE / "ingest.json"):
        archived = {m["id"]: m for m in members(OUTDIR, dict(load_project(OUTDIR), exclude=[]))
                    if m["kind"] == "manual"}
        sessions = _intake_sessions(evidence, known_blocks, mappings, search_id, archived.values())
        for block, info, file in sessions:
            if file is None and info["reported_hits"] != 0:
                print(f"  {block} {info['acquisition_id']}: {info['reported_hits']} reported hits, RIS export pending")
                continue
            member = _archive(block, file, info, archived.values(), who, reason)
            archived[member["id"]] = member
            print(f"  {block}: reported hits {info['reported_hits'] if info['reported_hits'] is not None else 'unknown'}, "
                  f"retrieved {member['source']['n_records']} in this batch")
        included = {m["id"] for m in members(OUTDIR) if m["kind"] == "manual"}
        _write_exports(archived.values(), archived.keys() - included)


def status() -> None:
    evidence = _evidence()
    names = dict.fromkeys([*evidence, *(f.stem for f in QDIR.glob("*.txt"))])
    if getattr(BLOCKS, "_loaded", False):
        names.update(dict.fromkeys(BLOCKS))
    batches = [m for m in members(OUTDIR, dict(load_project(OUTDIR), exclude=[]))
               if m["kind"] == "manual" and _from_wos_helper(m["source"])]
    names.update(dict.fromkeys(m["source"]["block"] for m in batches))
    files = _export_files(RDIR, names, strict=False)
    unmatched = {file for name, file in files.items() if name not in names}
    archived = _archived_files(batches, evidence)
    digests = {}

    def digest(file):
        if file not in digests:
            digests[file] = hashlib.sha256(file.read_bytes()).hexdigest()
        return digests[file]

    print(f"{'Block':6s} {'Hits':>8s}  Search date  RIS file  Ingested  Search ID")
    for name in names:
        for info in evidence.get(name, [{}]):
            expected = info.get("ris_path")
            available = _export_files(expected.parent, {name}, strict=False) if expected else files
            loose = {file for block, file in available.items() if block not in ({name} if expected else names)}
            if expected:
                unmatched.update(loose)
            ris = available.get(name)
            token = info.get("acquisition_id", "")
            candidates = [m for m in batches if m["source"].get("block") == name
                          and m["source"].get("acquisition_id", "") == token]
            key = (name, token)
            matched = {file for file in available.values() if key in archived.get((file, digest(file)), ())}
            unmatched.difference_update(matched)
            if ris:
                owners = archived.get((ris, digest(ris)), set())
                if owners and key not in owners:
                    ris = None
            if ris:
                ingested = ris in matched
            elif matched:
                ris, ingested = next(iter(matched)), True
            else:
                ingested = bool(candidates and token)
            print(f"{name:6s} {str(info.get('reported_hits', '-')):>8s}  "
                  f"{info.get('search_date') or 'unknown':11s}  {'yes' if ris else 'no':8s}  "
                  f"{'yes' if ingested else 'no':8s}  {token or '-'}"
                  f"{' [exploratory]' if info.get('exploratory') else ''}")
    for file in sorted(unmatched):
        print(f"Unmapped RIS file: {file}; current bytes unassigned (use --map-ris FILE BLOCK to ingest)")


def main() -> int:
    global BASE, QDIR, RDIR, BLOCKS, OUTDIR
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="prep", choices=("prep", "walk", "ingest", "status"))
    ap.add_argument("--new-search", action="store_true",
                    help="in walk, record a separate search, including for previously searched blocks")
    ap.add_argument("--exploratory", action="store_true",
                    help="in walk, mark the search and its exports as exploratory")
    ap.add_argument("--search-id", default="",
                    help="ingest files for this saved search ID (see status), then refresh the combined exports")
    ap.add_argument("--map-ris", nargs=2, action="append", default=[], metavar=("FILE", "BLOCK"),
                    help="map a RIS filename relative to manual_wos/ris to an explicit block during ingest")
    ap.add_argument("--editions", nargs="+", default=[], help="Core Collection editions selected for prep or walk")
    ap.add_argument("--queries", default=None, help="query JSON (default: queries.json)")
    add_common_args(ap)
    ap.add_argument("--version", action="version", version=f"scitech-librarian {librarian.VERSION}")
    args = ap.parse_args()
    if args.new_search and args.cmd != "walk":
        ap.error("--new-search applies to walk")
    if args.exploratory and args.cmd != "walk":
        ap.error("--exploratory applies to walk")
    if args.search_id and args.cmd != "ingest":
        ap.error("--search-id applies to ingest")
    if args.editions:
        try:
            validate_editions(args.editions)
        except ValueError as ex:
            ap.error(str(ex))
    if args.editions and args.cmd not in ("prep", "walk"):
        ap.error("--editions applies to prep and walk")
    if args.map_ris and args.cmd != "ingest":
        ap.error("--map-ris applies to ingest")
    outdir = resolve_outdir(args.outdir)
    if args.cmd == "status" and not has_project_evidence(outdir):
        print(f"No research workspace evidence in {outdir}", file=sys.stderr)
        return 2
    BASE = outdir / "manual_wos"
    QDIR, RDIR = BASE / "queries", BASE / "ris"
    log = setup_logging("wos_manual", args, outdir)
    OUTDIR = outdir
    BLOCKS = _LazyBlocks()
    try:
        if args.queries or args.cmd in ("prep", "walk"):
            BLOCKS = _LazyBlocks(load_blocks(args.queries))
            BLOCKS._loaded = True
            if Path(librarian.QUERY_FILE).name == "queries.example.json":
                print(f"Example query definitions: {librarian.query_file_label()}")
                if args.cmd == "walk" and not args.queries and not args.exploratory:
                    raise ValueError("Example search: select --queries explicitly or use --exploratory")
        if args.cmd == "walk":
            walk(args.new_search, args.exploratory, who=args.who, reason=args.reason, editions=args.editions)
        elif args.cmd == "ingest":
            ingest(args.search_id, who=args.who, reason=args.reason, map_ris=args.map_ris)
        elif args.cmd == "prep":
            prep(args.editions)
        else:
            status()
    except (OSError, ValueError) as e:
        log.error("%s", e)
        return 2
    finally:
        close_logging(log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
