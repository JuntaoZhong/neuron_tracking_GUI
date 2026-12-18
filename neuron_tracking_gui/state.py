"""
The whole data model, in one idea: every unit has exactly one track label.

  track  = a list of units (at most one per block), plus
             status : 'unreviewed' | 'finished' | 'junk'   (where a person is with it)
             trusted: True / False                         (= trusted_interior in
                      neuron_track_system: link() keeps the track together when more
                      sessions are joined later; set in inspect mode only)
           Changing a track's units clears `trusted`: re-check it, then trust it again.
  state  = starting assignment (tracks.json)  +  every edit in the journal, replayed in order
           (+ the pairs of tracks a person marked "not a match", so they aren't proposed again)

Edits are small functions registered in OPS (merge / split / eject / set_status /
set_trusted / not_match). To add a
new kind of edit, write one function with the @op decorator; it gets saved, replayed and
undone like the others with no further changes.

Tetrodes are independent (neurons never jump tetrodes), so each tetrode has its own
TetrodeState and its own journal file: journal/tetrode_05.jsonl. Two people can curate different
tetrodes of the same animal at the same time; never let two people open the same tetrode.
"""
from __future__ import annotations

import datetime as _dt
import json
import shutil
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np

STATUSES = ("unreviewed", "finished", "junk")


class OpError(ValueError):
    """An edit that can't be applied (shown to the user; nothing is saved)."""


# Track ids are the session's own integer track_ids (as strings). A track created by an edit
# takes the next free id of the whole session, so the id shown in the GUI is the id it keeps
# in the exported .pkl. The journal records each new id, and a replay reuses it.


def _is_id(x) -> bool:
    return str(x).isdigit()


def _journal_lines(path: Path) -> List[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _rename(x, mapping: Dict[str, str]):
    """Replace every string value (not dict key) that is a key of *mapping*."""
    if isinstance(x, str):
        return mapping.get(x, x)
    if isinstance(x, list):
        return [_rename(v, mapping) for v in x]
    if isinstance(x, dict):
        return {k: _rename(v, mapping) for k, v in x.items()}
    return x


def migrate_ids(path: Path) -> Optional[Path]:
    """Older bundles named tracks "new6" (made by an edit), "orphan_b020_c089" or "7-tetrode3"
    (made at import). Give them integer ids, rewriting tracks.json and the journals; the old
    files are first copied to backup_<time>/. Returns that folder, or None if nothing changed."""
    tj = path / "tracks.json"
    data = json.loads(tj.read_text(encoding="utf-8"))
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    journals = sorted((path / "journal").glob("tetrode_*.jsonl"))
    parsed = {}                                   # journal -> [entry dict, or the raw unreadable line]
    for jp in journals:
        rows = []
        for line in _journal_lines(jp):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    rows.append(line)
        parsed[jp] = rows
    made = lambda e: e.get("result", {}).get("new_tracks", []) if isinstance(e, dict) else []
    old_initial = [t for t in data["tracks"] if not _is_id(t["id"])]
    old_made = any(not _is_id(i) for rows in parsed.values() for e in rows for i in made(e))
    if not old_initial and not old_made:
        return None

    used = [int(t["id"]) for t in data["tracks"] if _is_id(t["id"])]
    used += [int(i) for rows in parsed.values() for e in rows for i in made(e) if _is_id(i)]
    nxt = max(used + [int(meta.get("next_track_id", 0)) - 1, -1]) + 1
    initial_map = {}
    for t in old_initial:
        initial_map[t["id"]] = str(nxt)
        t["was"], t["id"], nxt = t["id"], str(nxt), nxt + 1
    new_rows = {}
    for jp, rows in parsed.items():               # "new1" on tetrode 3 and on tetrode 5 differ
        mapping = dict(initial_map)
        out = []
        for e in rows:
            for i in made(e):
                if not _is_id(i) and i not in mapping:
                    mapping[i], nxt = str(nxt), nxt + 1
            out.append(e if isinstance(e, str) else
                       {**e, **{k: _rename(e[k], mapping) for k in ("args", "result") if k in e}})
        new_rows[jp] = out

    backup = path / f"backup_{_dt.datetime.now():%Y%m%d_%H%M%S}"
    (backup / "journal").mkdir(parents=True)
    shutil.copy2(tj, backup / "tracks.json")
    for jp in journals:
        shutil.copy2(jp, backup / "journal" / jp.name)

    def write(p: Path, text: str):
        part = p.with_name(p.name + ".part")
        part.write_text(text, encoding="utf-8")
        part.replace(p)
    write(tj, json.dumps(data, indent=1))
    for jp, rows in new_rows.items():
        write(jp, "".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows))
    return backup


# ════════════════════════════════════════════════════════════════════════════
# Bundle: the read-only data written by importer.py
# ════════════════════════════════════════════════════════════════════════════

class Bundle:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if not (self.path / "tracks.json").exists():
            raise FileNotFoundError(f"{self.path} is not a bundle (no tracks.json). "
                                    f"Run: neurontrack import <session.pkl>")
        self.migrated_backup = migrate_ids(self.path)        # old "new6"-style ids -> integers
        self.meta = json.loads((self.path / "meta.json").read_text(encoding="utf-8"))
        with np.load(self.path / "units.npz") as z:
            self.units = {k: z[k] for k in z.files}
        self.keys: List[str] = [str(k) for k in self.units["key"]]
        self.row: Dict[str, int] = {k: i for i, k in enumerate(self.keys)}
        self.block_of: Dict[str, int] = dict(zip(self.keys, self.units["block"].tolist()))
        self.tetrode_of: Dict[str, int] = dict(zip(self.keys, self.units["tetrode"].tolist()))
        self.initial_tracks = json.loads((self.path / "tracks.json").read_text(encoding="utf-8"))["tracks"]
        (self.path / "journal").mkdir(exist_ok=True)
        # next free track id of the whole session (all tetrodes), for tracks made by edits
        used = [int(t["id"]) for t in self.initial_tracks if _is_id(t["id"])]
        for jp in (self.path / "journal").glob("tetrode_*.jsonl"):
            for line in _journal_lines(jp):
                try:
                    used += [int(i) for i in json.loads(line).get("result", {}).get("new_tracks", [])
                             if _is_id(i)]
                except (json.JSONDecodeError, AttributeError):
                    pass
        self._next_id = max(used + [int(self.meta.get("next_track_id", 0)) - 1, -1]) + 1

    def new_track_id(self) -> str:
        tid, self._next_id = str(self._next_id), self._next_id + 1
        return tid

    @property
    def tetrodes(self) -> List[int]:
        return sorted(set(self.tetrode_of.values()))

    @property
    def block_ids(self) -> List[int]:
        return [b["block_idx"] for b in self.meta["blocks"]]

    def journal_path(self, tetrode: int) -> Path:
        return self.path / "journal" / f"tetrode_{tetrode:02d}.jsonl"


# ════════════════════════════════════════════════════════════════════════════
# Edit operations
# ════════════════════════════════════════════════════════════════════════════

OPS: Dict[str, Callable] = {}


def op(fn: Callable) -> Callable:
    """Register an edit. Signature: fn(state, **args) -> dict (a short result summary)."""
    OPS[fn.__name__.removeprefix("op_")] = fn
    return fn


def combine(kb: Dict[int, str], ob: Dict[int, str], resolve: Dict[int, str]):
    """The pure arithmetic of a merge. kb / ob map block -> unit for the kept and the other
    track. Returns (merged {block: unit}, losers [units that become their own tracks])."""
    merged, losers = dict(kb), []
    for b, u in ob.items():
        if b not in kb:
            merged[b] = u
        elif resolve.get(b, "keep") == "other":
            merged[b] = u
            losers.append(kb[b])
        else:
            losers.append(u)
    return merged, losers


def adds_nothing(kb: Dict[int, str], ob: Dict[int, str], merged: Dict[int, str]) -> bool:
    """True if the merged track is just one of the two inputs again: the other track's
    units all lost their blocks and would only be scattered into single-unit tracks."""
    return set(merged.values()) in (set(kb.values()), set(ob.values()))


@op
def op_merge(st: "TetrodeState", keep: str, other: str, resolve: Optional[dict] = None) -> dict:
    """Move every unit of *other* into *keep*. If both have a unit in the same block, only one
    can stay: resolve={block: 'keep'|'other'} picks which (default 'keep'). The unit that
    loses becomes its own new single-unit track, so no unit is ever lost."""
    st._need(keep), st._need(other)
    if keep == other:
        raise OpError("can't merge a track with itself")
    resolve = {int(b): v for b, v in (resolve or {}).items()}
    if any(v not in ("keep", "other") for v in resolve.values()):
        raise OpError("resolve values must be 'keep' or 'other'")
    kb = {st.block(u): u for u in st.tracks[keep]["units"]}
    ob = {st.block(u): u for u in st.tracks[other]["units"]}
    shared = sorted(set(kb) & set(ob))
    if set(resolve) - set(shared):
        raise OpError(f"resolve names block(s) {sorted(set(resolve) - set(shared))} that the tracks don't share")
    merged, losers = combine(kb, ob, resolve)
    # refuse a merge that would only scatter one of the two tracks into single units
    if adds_nothing(kb, ob, merged):
        small = other if set(merged.values()) == set(kb.values()) else keep
        raise OpError(f"merging {keep} and {other} changes nothing: every unit of track {small} "
                      f"is in a block the other track keeps, so it would only be split off again")
    st.tracks[keep]["units"] = [merged[b] for b in sorted(merged)]
    st.tracks[keep]["trusted"] = False
    del st.tracks[other]
    # "not a match" marks follow the units: what didn't match `other` doesn't match `keep`
    for pair in [p for p in st.not_match if other in p]:
        st.not_match.discard(pair)
        (partner,) = pair - {other}
        if partner != keep:
            st.not_match.add(frozenset((keep, partner)))
    new = [st._new_track([u]) for u in losers]
    return {"track": keep, "removed": other, "new_tracks": new}


@op
def op_not_match(st: "TetrodeState", a: str, b: str) -> dict:
    """A person decided tracks a and b are different neurons: never propose this pair again.
    Changes no track. If either track is later merged into another, the mark moves with it.
    Pieces split off afterwards start without marks (we don't know which piece was wrong)."""
    st._need(a), st._need(b)
    if a == b:
        raise OpError("a track always matches itself")
    pair = frozenset((a, b))
    if pair in st.not_match:
        raise OpError(f"tracks {a} and {b} are already marked as not a match")
    st.not_match.add(pair)
    return {"pair": [a, b]}


@op
def op_split(st: "TetrodeState", track: str, at_block: int) -> dict:
    """Units in blocks >= at_block move to a new track."""
    st._need(track)
    us = st.tracks[track]["units"]
    before = [u for u in us if st.block(u) < int(at_block)]
    after = [u for u in us if st.block(u) >= int(at_block)]
    if not before or not after:
        raise OpError(f"splitting track {track} at block {at_block} would leave one side empty")
    st.tracks[track]["units"] = before
    st.tracks[track]["trusted"] = False
    return {"track": track, "new_tracks": [st._new_track(after)]}


@op
def op_eject(st: "TetrodeState", track: str, unit: str) -> dict:
    """Take one unit out of a track; it becomes its own single-unit track."""
    st._need(track)
    us = st.tracks[track]["units"]
    if unit not in us:
        raise OpError(f"unit {unit} is not in track {track}")
    if len(us) == 1:
        raise OpError("track has only this unit")
    us.remove(unit)
    st.tracks[track]["trusted"] = False
    return {"track": track, "new_tracks": [st._new_track([unit])]}


@op
def op_set_status(st: "TetrodeState", track: str, status: str) -> dict:
    """Mark a track 'finished' (no more partners), 'junk' (noise / multi-unit) or back to
    'unreviewed'."""
    st._need(track)
    if status not in STATUSES:
        raise OpError(f"status must be one of {STATUSES}")
    st.tracks[track]["status"] = status
    return {"track": track, "status": status}


@op
def op_set_trusted(st: "TetrodeState", track: str, trusted: bool) -> dict:
    """Trust a track (trusted_interior in neuron_track_system), or take the trust away."""
    st._need(track)
    if not isinstance(trusted, bool):
        raise OpError("trusted must be true or false")
    st.tracks[track]["trusted"] = trusted
    return {"track": track, "trusted": trusted}


# ════════════════════════════════════════════════════════════════════════════
# Per-tetrode state + journal
# ════════════════════════════════════════════════════════════════════════════

class TetrodeState:
    def __init__(self, bundle: Bundle, tetrode: int):
        self.bundle, self.tetrode = bundle, int(tetrode)
        self.journal_path = bundle.journal_path(self.tetrode)
        self.entries: List[dict] = []
        self.replay_errors: List[str] = []
        if self.journal_path.exists():
            for line in self.journal_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    self.entries.append(json.loads(line))
                except json.JSONDecodeError:            # a half-written last line after a crash
                    self.replay_errors.append(f"skipped unreadable journal line: {line[:80]}")
        self._rebuild()

    # ---- helpers used by ops ---------------------------------------------------------------
    def block(self, unit: str) -> int:
        return self.bundle.block_of[unit]

    def _need(self, track: str) -> None:
        if track not in self.tracks:
            raise OpError(f"no track {track!r} on tetrode {self.tetrode}")

    def _new_track(self, units: List[str]) -> str:
        self._n_new += 1
        # replaying the journal: reuse the id this edit got when it was made
        tid = self._replay_ids.pop(0) if self._replay_ids else self.bundle.new_track_id()
        if tid in self.tracks:
            raise OpError(f"track id {tid} is already used on tetrode {self.tetrode}")
        self.tracks[tid] = {"units": sorted(units, key=self.block), "status": "unreviewed", "trusted": False}
        return tid

    # ---- state reconstruction --------------------------------------------------------------
    def _initial(self) -> None:
        self.tracks: Dict[str, dict] = {}
        for t in self.bundle.initial_tracks:
            us = [u for u in t["units"] if self.bundle.tetrode_of.get(u) == self.tetrode]
            if us:
                self.tracks[t["id"]] = {"units": sorted(us, key=self.block), "status": t["status"],
                                        "trusted": bool(t.get("trusted", False))}
        self._n_new = 0
        self._replay_ids: List[str] = []
        self.not_match: set = set()          # frozenset({track_a, track_b}) pairs

    def live_entries(self) -> List[dict]:
        undone = {e["target"] for e in self.entries if e["op"] == "undo"}
        return [e for e in self.entries if e["op"] != "undo" and e["id"] not in undone]

    def _rebuild(self) -> None:
        self._initial()
        self.replay_errors = [m for m in self.replay_errors if m.startswith("skipped")]
        for e in self.live_entries():
            self._replay_ids = list(e.get("result", {}).get("new_tracks", []))
            try:
                OPS[e["op"]](self, **e["args"])
            except (OpError, KeyError) as exc:
                self.replay_errors.append(f"edit #{e['id']} ({e['op']}) could not be replayed: {exc}")
        self._replay_ids = []
        self.check()

    def check(self) -> None:
        """Invariants: every unit of this tetrode in exactly one track, one unit per block."""
        seen = {}
        for tid, t in self.tracks.items():
            blocks = [self.block(u) for u in t["units"]]
            if len(blocks) != len(set(blocks)):
                raise AssertionError(f"track {tid} has two units in one block")
            for u in t["units"]:
                if u in seen:
                    raise AssertionError(f"unit {u} is in tracks {seen[u]} and {tid}")
                seen[u] = tid
        expected = {k for k, tt in self.bundle.tetrode_of.items() if tt == self.tetrode}
        if set(seen) != expected:
            raise AssertionError(f"tetrode {self.tetrode}: {len(expected - set(seen))} units in no track")

    # ---- public API -------------------------------------------------------------------------
    def apply(self, op_name: str, **args) -> dict:
        """Validate and apply one edit, then append it to the journal (autosave)."""
        if op_name not in OPS:
            raise OpError(f"unknown edit {op_name!r}")
        snapshot = json.dumps(self.tracks), self._n_new, set(self.not_match)
        try:
            result = OPS[op_name](self, **args)
            self.check()
        except Exception:
            self.tracks, self._n_new, self.not_match = json.loads(snapshot[0]), snapshot[1], snapshot[2]
            raise
        self._append({"op": op_name, "args": args, "result": result})
        return result

    def undo(self) -> Optional[dict]:
        """Undo the most recent edit that is still in effect. Returns it, or None."""
        live = self.live_entries()
        if not live:
            return None
        last = live[-1]
        self._append({"op": "undo", "target": last["id"]})
        self._rebuild()
        return last

    def _append(self, entry: dict) -> None:
        entry = {"id": (self.entries[-1]["id"] + 1) if self.entries else 1,
                 "ts": _dt.datetime.now().isoformat(timespec="seconds"), **entry}
        self.entries.append(entry)
        # after a crash the file may end mid-line; start on a fresh line so this edit survives
        needs_newline = False
        if self.journal_path.exists() and self.journal_path.stat().st_size > 0:
            with open(self.journal_path, "rb") as fh:
                fh.seek(-1, 2)
                needs_newline = fh.read(1) != b"\n"
        with open(self.journal_path, "a", encoding="utf-8") as fh:
            fh.write(("\n" if needs_newline else "") + json.dumps(entry) + "\n")
            fh.flush()

    def track_of(self, unit: str) -> Optional[str]:
        for tid, t in self.tracks.items():
            if unit in t["units"]:
                return tid
        return None

    def summary(self) -> dict:
        n = {s: 0 for s in STATUSES}
        for t in self.tracks.values():
            n[t["status"]] += 1
        multi = sum(1 for t in self.tracks.values() if len(t["units"]) > 1 and t["status"] != "junk")
        n_trusted = sum(1 for t in self.tracks.values() if t["trusted"])
        return {"tetrode": self.tetrode, "n_tracks": len(self.tracks), "n_multi": multi, "trusted": n_trusted,
                "n_units": sum(len(t["units"]) for t in self.tracks.values()), **n,
                "n_edits": len(self.live_entries())}
