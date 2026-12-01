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
   unsupported there). Editions: SCI-EXPANDED + ESCI on, CPCI-S off.
3. `python wos_manual.py walk` -- for each block it puts the query on your
   clipboard. Ctrl-V into WoS, run it, type the hit count back into the script,
   then Export -> RIS -> save into lit/manual_wos/ris/<BLOCK>.ris
4. `python wos_manual.py ingest`

Stdlib only.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import uuid
import subprocess
import sys
from pathlib import Path

try:
    import librarian
except ImportError:                       # drop-in installs may keep the old name
    import litscan as librarian           # type: ignore
OUTDIR, load_blocks, q_wos, q_wos_bare, write_csv = (
    librarian.OUTDIR, librarian.load_blocks, librarian.q_wos, librarian.q_wos_bare, librarian.write_csv)
from project import (close_logging, file_lock, ingest as project_ingest, load_project, member_records,
                     members, merge, read_json, resolve_outdir, setup_logging, write_json, _is_date)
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


def prep() -> None:
    QDIR.mkdir(parents=True, exist_ok=True)
    RDIR.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Web of Science — manual run checklist", "",
        f"Advanced search: <{UI_URL}>", "",
        "Settings that MUST be right, or the queries silently misbehave:", "",
        "- Database: **Web of Science Core Collection** (not *All Databases* — `NEAR/n` is unsupported there)",
        "- Search mode: **Advanced** (not Basic — `TS=` tags only work there)",
        "- Editions: SCI-EXPANDED ✅, ESCI ✅, CPCI-S ❌, BKCI ❌, SSCI ❌, A&HCI ❌",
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
    (BASE / "CHECKLIST.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {len(BLOCKS)} query files -> {QDIR}")
    print(f"Checklist -> {BASE / 'CHECKLIST.md'}")
    print("\nNOTE: the generated queries drop proximity operators (NEAR/n). If you "
          "maintain\nhand-tuned proximity queries for the paper, keep those authoritative.")


def _count(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        return int(value.strip())
    raise ValueError(f"invalid reported hit count {value!r}")


def _search_evidence(block, value, path):
    if not isinstance(value, dict):
        value = {"reported_hits": value}
    try:
        hits = _count(value["reported_hits"])
        day = value.get("search_date", "")
        if day != "" and not _is_date(day):
            raise ValueError(f"invalid search date {day!r}")
        token, query = value.get("search_id", ""), value.get("query", "")
        if not isinstance(token, str) or not isinstance(query, str):
            raise ValueError("expected text for the search ID and query")
    except (ValueError, KeyError) as e:
        raise ValueError(f"{path}: {block}: {e}") from e
    info = dict(reported_hits=hits, search_date=day, acquisition_id=token, search_query=query)
    if value.get("separate_export_dir"):
        if not re.fullmatch(r"[a-zA-Z0-9-]+", token):
            raise ValueError(f"{path}: invalid export directory for {block}")
        info["ris_path"] = RDIR / token / (block + ".ris")
    return info


def _evidence():
    """Return dated sessions in recording order, including historical scalar counts."""
    path = BASE / "counts.json"
    result = {}
    for block, value in read_json(path, {}).items():
        if not block or Path(block).name != block or "\\" in block or block in (".", ".."):
            raise ValueError(f"{path}: invalid block ID {block!r}")
        earlier = value.get("previous_searches", []) if isinstance(value, dict) else []
        if not isinstance(earlier, list):
            raise ValueError(f"{path}: invalid previous searches for {block}")
        result[block] = [_search_evidence(block, session, path) for session in [*earlier, value]]
    return result


def walk(new_search=False) -> None:
    prep()
    cfile = BASE / "counts.json"
    counts = read_json(cfile, {})
    evidence = _evidence()
    print(f"\nOpen {UI_URL}\n(Core Collection + Advanced search + SCI-EXPANDED/ESCI)\n")
    print("Enter = copy next query.  s = skip.  q = quit (progress is saved).\n")
    for name, blk in BLOCKS.items():
        if name in counts and not new_search:
            print(f"  {name:4s} already recorded: {evidence[name][-1]['reported_hits']} hits — skipping")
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
        n = input("    hits (Enter to skip): ").strip()
        if n:
            hits = _count(n)
            day = input("    actual search date YYYY-MM-DD (Enter if unknown): ").strip()
            if day and not _is_date(day):
                raise ValueError(f"invalid search date {day!r}")
            token = str(uuid.uuid4())
            record = {"reported_hits": hits, "search_date": day, "search_id": token, "query": q}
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


def _archive(block, file, info, previous):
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
            if src.get("block") != block or src.get("origin") != _ORIGIN or src.get("note") != _NOTE:
                continue
            inputs = src.get("inputs", [])
            same_bytes = (not file and not inputs) or any(item.get("sha256") == digest for item in inputs)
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
                prior = src.get("import_id") or m["id"]
                if (same_bytes and "reported_hits" in src
                        and src["reported_hits"] == info["reported_hits"]
                        and src.get("search_date", "") == info["search_date"]
                        and src.get("search_query", "") == info["search_query"]):
                    print(f"  {block}: export already archived as {prior}")
                    return m
        src = project_ingest(OUTDIR, [snapshot] if snapshot else [], f"wos-{block}", block=block,
                             kind="ris", origin=_ORIGIN, method="database", note=_NOTE,
                             same_search_as=prior, **info)
        return {"id": src["import_id"], "kind": "manual", "date": src["ingested"], "source": src,
                "path": OUTDIR / "manual" / src["import_id"]}


def _export_files(directory, known_blocks):
    files = {}
    for file in sorted(directory.glob("*")):
        if file.suffix.casefold() != ".ris" or not file.is_file():
            continue
        block = file.stem
        if block not in known_blocks:
            matches = [name for name in known_blocks if name.casefold() == block.casefold()]
            if len(matches) > 1:
                raise ValueError(f"{file}: ambiguous block, use the exact case of the block ID")
            block = matches[0] if matches else block
        if block in files:
            raise ValueError(f"{file}: multiple exports named for block {block}")
        files[block] = file
    return files


def ingest(search_id="") -> None:
    evidence = _evidence()
    if not RDIR.exists() and not evidence:
        if search_id:
            raise ValueError(f"unknown search ID: {search_id}")
        print(f"No {RDIR} — run `prep` first, then export RIS files there.")
        return
    known_blocks = set(evidence) | {f.stem for f in QDIR.glob("*.txt")}
    if getattr(BLOCKS, "_loaded", False):
        known_blocks.update(BLOCKS)
    files = _export_files(RDIR, known_blocks)
    for block in files.keys() - evidence.keys():
        evidence[block] = [dict(reported_hits=None, search_date="", acquisition_id="", search_query="")]
    sessions = [(block, info) for block, history in evidence.items() for info in history
                if not search_id or info["acquisition_id"] == search_id]
    if not sessions:
        if search_id:
            raise ValueError(f"unknown search ID: {search_id}")
        print(f"No .ris files in {RDIR}. Export from WoS as RIS, named <BLOCK>.ris")
        return
    with file_lock(BASE / "ingest.json"):
        previous = [m for m in members(OUTDIR, dict(load_project(OUTDIR), exclude=[])) if m["kind"] == "manual"]
        by_block = {}
        for block, session in sessions:
            info = dict(session)
            expected = info.pop("ris_path", None)
            file = _export_files(expected.parent, {block}).get(block) if expected else files.get(block)
            if file is None and info["reported_hits"] != 0:
                print(f"  {block} {info['acquisition_id']}: {info['reported_hits']} reported hits, RIS export pending")
                continue
            member = _archive(block, file, info, previous)
            previous.append(member)
            recs = member_records(member)
            for r in recs:
                r.update(block=block, backend="wos_manual")
            by_block.setdefault(block, []).extend(recs)
            print(f"  {block}: reported hits {info['reported_hits'] if info['reported_hits'] is not None else 'unknown'}, "
                  f"retrieved {len(recs)}")
        if not search_id and by_block:
            for block, recs in by_block.items():
                write_json(BASE / f"{block}_wos.json", recs, indent=1)
            allrecs = [r for recs in by_block.values() for r in recs]
            unique = merge(allrecs)
            write_json(BASE / "all_wos.json", unique, indent=1)
            write_csv(unique, BASE / "all_wos.csv")
            print(f"{len(allrecs)} retrieved records, {len(unique)} unique -> {BASE / 'all_wos.json'}")


def status() -> None:
    evidence = _evidence()
    names = dict.fromkeys([*BLOCKS, *evidence])
    files = _export_files(RDIR, names)
    print(f"{'Block':6s} {'Hits':>8s}  Search date  RIS  Search ID")
    for name in names:
        for info in evidence.get(name, [{}]):
            expected = info.get("ris_path")
            ris = _export_files(expected.parent, {name}).get(name) if expected else files.get(name)
            print(f"{name:6s} {str(info.get('reported_hits', '-')):>8s}  "
                  f"{info.get('search_date') or 'unknown':11s}  {'yes' if ris else 'no'}  "
                  f"{info.get('acquisition_id') or '-'}")


def main() -> int:
    global BASE, QDIR, RDIR, BLOCKS, OUTDIR
    import argparse
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="prep", choices=("prep", "walk", "ingest", "status"))
    ap.add_argument("--new-search", action="store_true",
                    help="in walk, record a separate search, including for previously searched blocks")
    ap.add_argument("--search-id", default="", help="ingest only this saved search ID (see status)")
    ap.add_argument("--queries", default=None, help="query JSON (default: queries.json)")
    ap.add_argument("--outdir", default=None, help="research directory (default: ./lit)")
    ap.add_argument("--verbose", "-v", action="store_true")
    ap.add_argument("--quiet", "-q", action="store_true")
    ap.add_argument("--log-dir", default=None)
    ap.add_argument("--version", action="version", version=f"scitech-librarian {librarian.VERSION}")
    args = ap.parse_args()
    if args.new_search and args.cmd != "walk":
        ap.error("--new-search applies to walk")
    if args.search_id and args.cmd != "ingest":
        ap.error("--search-id applies to ingest")
    outdir = resolve_outdir(args.outdir)
    BASE = outdir / "manual_wos"
    QDIR, RDIR = BASE / "queries", BASE / "ris"
    if args.queries:
        BLOCKS = _LazyBlocks(load_blocks(args.queries))
        BLOCKS._loaded = True
    log = setup_logging("wos_manual", args, outdir)
    OUTDIR = outdir
    try:
        if args.cmd == "walk":
            walk(args.new_search)
        elif args.cmd == "ingest":
            ingest(args.search_id)
        else:
            {"prep": prep, "status": status}[args.cmd]()
    except (OSError, ValueError) as e:
        log.error("%s", e)
        return 2
    finally:
        close_logging(log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
