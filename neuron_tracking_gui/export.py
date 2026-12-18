"""
Getting curated tracks back out.

  export_bundle(bundle_dir)        -> writes, in bundle/exports/:
                                        <session>_<time>.pkl   the curated TrackingSession
                                        <animal>_tracks_<time>.{json,csv,txt}
  apply_to_session(session, json)  -> rewrites session.tracks of a TrackingSession
                                      (what the .pkl export does; also usable in a notebook)

The CSV has the same layout as the gen_neuron_track.ipynb export: one row per track, one
column per block's source .npy file, cells = clust_idx.
"""
from __future__ import annotations

import csv
import datetime as _dt
import json
from collections import Counter
from pathlib import Path

from .importer import SOURCE_COPY, is_stub_class, read_session, write_session
from .state import Bundle, TetrodeState


def final_tracks(bundle: Bundle) -> tuple[list, list]:
    """All tetrodes' current tracks, plus any replay problems.

    trusted_start / trusted_end are not edited in the GUI: a trusted track whose units are
    exactly as imported keeps the values it had in the session; any other track gets False."""
    initial = {t["id"]: (set(t["units"]), t.get("trusted_ends", [False, False])) for t in bundle.initial_tracks}
    tracks, problems = [], []
    for t in bundle.tetrodes:
        st = TetrodeState(bundle, t)
        problems += [f"tetrode {t}: {m}" for m in st.replay_errors]
        for tid, tr in st.tracks.items():
            same = tid in initial and initial[tid][0] == set(tr["units"])
            ends = initial[tid][1] if (same and tr["trusted"]) else [False, False]
            tracks.append({"id": tid, "tetrode": t, "status": tr["status"], "trusted": tr["trusted"],
                           "trusted_start": bool(ends[0]), "trusted_end": bool(ends[1]),
                           "units": list(tr["units"])})
    return tracks, problems


def validate(bundle: Bundle, tracks: list) -> list:
    """Every unit exactly once, at most one unit per block per track, one tetrode per track."""
    errs = []
    count = Counter(u for t in tracks for u in t["units"])
    missing = set(bundle.keys) - set(count)
    if missing:
        errs.append(f"{len(missing)} units are in no track, e.g. {sorted(missing)[:5]}")
    dup = [u for u, n in count.items() if n > 1]
    if dup:
        errs.append(f"{len(dup)} units are in more than one track, e.g. {dup[:5]}")
    for t in tracks:
        blocks = [bundle.block_of[u] for u in t["units"]]
        if len(blocks) != len(set(blocks)):
            errs.append(f"track {t['id']} has two units in one block")
        if len({bundle.tetrode_of[u] for u in t["units"]}) > 1:
            errs.append(f"track {t['id']} spans several tetrodes")
    return errs


def export_bundle(bundle_dir: str | Path, out_dir: str | Path | None = None) -> dict:
    """Write the exports. Default places: the .pkl next to the session pickle it was imported
    from (e.g. RCC00042_session_ladder_<time>.pkl beside RCC00042_session_ladder.pkl), or the
    bundle's exports/ folder if that folder doesn't exist here; JSON / CSV / report always in
    exports/. With out_dir, everything goes there."""
    bundle = Bundle(bundle_dir)
    tracks, problems = final_tracks(bundle)
    errs = validate(bundle, tracks)
    pkl_dir = Path(out_dir) if out_dir else Path(bundle.meta["source_pkl"]).parent
    out_dir = Path(out_dir) if out_dir else bundle.path / "exports"
    if not pkl_dir.is_dir():
        pkl_dir = out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = out_dir / f"{bundle.meta['animal']}_tracks_{stamp}"
    clust = dict(zip(bundle.keys, bundle.units["clust"].tolist()))

    tracks.sort(key=lambda t: (-len(t["units"]), t["tetrode"], t["id"]))
    payload = {"animal": bundle.meta["animal"], "source_pkl": bundle.meta["source_pkl"],
               "exported_at": stamp, "blocks": bundle.meta["blocks"],
               "tracks": [{**t, "entries": [[bundle.block_of[u], clust[u]] for u in t["units"]]}
                          for t in tracks]}
    Path(f"{base}.json").write_text(json.dumps(payload), encoding="utf-8")

    blocks = bundle.meta["blocks"]
    with open(f"{base}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["track_id", "tetrode", "status", "trusted", "length"] + [b["file"] for b in blocks])
        for t in tracks:
            by_block = {bundle.block_of[u]: clust[u] for u in t["units"]}
            w.writerow([t["id"], t["tetrode"], t["status"], int(t["trusted"]), len(t["units"])]
                       + [by_block.get(b["block_idx"], "") for b in blocks])

    n = Counter(t["status"] for t in tracks)
    lines = [f"export of {bundle.path} at {stamp}",
             f"tracks: {len(tracks)}  (finished {n['finished']}, unreviewed {n['unreviewed']}, junk {n['junk']}; "
             f"trusted {sum(t['trusted'] for t in tracks)})",
             f"units: {sum(len(t['units']) for t in tracks)} / {len(bundle.keys)}",
             "validation: " + ("OK" if not errs else "PROBLEMS")] + [f"  - {e}" for e in errs + problems]
    # the curated session itself, for analysis scripts that read the .pkl
    pkl, pkl_note = None, ""
    src = source_pkl(bundle)
    if errs:
        pkl_note = "no .pkl written: fix the validation problems first"
    elif src is None:
        pkl_note = (f"no .pkl written: the original session pickle was not found "
                    f"({bundle.path / SOURCE_COPY} or {bundle.meta['source_pkl']})")
    else:
        pkl = pkl_dir / f"{Path(bundle.meta['source_pkl']).stem}_{stamp}.pkl"
        write_session_pkl(src, payload, pkl)
    lines.insert(4, f"session pickle: {pkl.name if pkl else pkl_note}")

    Path(f"{base}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": f"{base}.json", "csv": f"{base}.csv", "report": f"{base}.txt",
            "pkl": str(pkl) if pkl else None, "pkl_note": pkl_note,
            "ok": not errs and not problems, "problems": errs + problems}


def source_pkl(bundle: Bundle) -> Path | None:
    """The session pickle this bundle was imported from: the bundle's own copy, else the
    original path."""
    for p in (bundle.path / SOURCE_COPY, Path(bundle.meta["source_pkl"])):
        if p.exists():
            return p
    return None


def write_session_pkl(src_pkl: str | Path, export: dict, out_pkl: str | Path) -> Path:
    """Read the original session (no neuron_track_system needed), put the curated tracks in,
    and pickle it again. Everything except the tracks is written back unchanged."""
    session = read_session(src_pkl)
    apply_to_session(session, export)
    return write_session(session, out_pkl)


def apply_to_session(session, tracks_json: str | Path | dict, drop_junk: bool = False):
    """
    Replace session.tracks with the curated tracks from an export JSON. Use in a notebook:

        from neuron_tracking_gui.export import apply_to_session
        session = TrackingSession.load_session('RCC00042_session_ladder.pkl')
        apply_to_session(session, 'RCC00042_session_ladder_gui/exports/RCC00042_tracks_....json')
        session.save('RCC00042_session_ladder_curated.pkl')

    trusted_interior = the GUI's "trusted" flag. trusted_start / trusted_end are kept from the
    original session for trusted tracks whose units didn't change, else False.
    session.finished_track_ids and session.junk_track_ids list the tracks by status (junk can
    instead be dropped with drop_junk=True; their units then become untracked).
    Numeric track ids (all of them, in current bundles) are kept; any other id gets a fresh int.
    """
    data = tracks_json if isinstance(tracks_json, dict) else \
        json.loads(Path(tracks_json).read_text(encoding="utf-8"))
    NeuronTrack = type(next(iter(session.tracks.values()))) if session.tracks else None
    if NeuronTrack is None:
        raise ValueError("session has no tracks to take the NeuronTrack class from")

    def make_track(tid, entries, ti, ts, te):
        if not is_stub_class(NeuronTrack):          # the real class, e.g. in a notebook
            return NeuronTrack(tid, entries=entries, trusted_interior=ti, trusted_start=ts, trusted_end=te)
        t = NeuronTrack.__new__(NeuronTrack)        # a stub: set what NeuronTrack.__init__ sets
        t.__dict__.update(track_id=tid, entries=sorted(entries, key=lambda e: e[0]),
                          trusted_interior=ti, trusted_start=ts, trusted_end=te)
        return t
    nid_of = {(r.neuron_id.block_idx, r.neuron_id.clust_idx): r.neuron_id
              for b in session.blocks for r in b.records}
    numeric = [int(t["id"]) for t in data["tracks"] if str(t["id"]).isdigit()]
    next_id = max(numeric + [getattr(session, "_next_track_id", 0) - 1, -1]) + 1
    new_tracks, junk, finished, missing = {}, [], [], 0
    for t in data["tracks"]:
        if t["status"] == "junk" and drop_junk:
            continue
        if str(t["id"]).isdigit() and int(t["id"]) not in new_tracks:
            tid = int(t["id"])
        else:
            tid, next_id = next_id, next_id + 1
        entries = []
        for blk, cl in t["entries"]:
            nid = nid_of.get((blk, cl))
            if nid is None:
                missing += 1
                continue
            entries.append((blk, nid))
        if not entries:
            continue
        trusted = bool(t.get("trusted", False))
        new_tracks[tid] = make_track(tid, entries, trusted,
                                     trusted and bool(t.get("trusted_start", False)),
                                     trusted and bool(t.get("trusted_end", False)))
        if t["status"] == "junk":
            junk.append(tid)
        elif t["status"] == "finished":
            finished.append(tid)
    session.tracks = new_tracks
    session._neuron_to_track = {nid: tid for tid, tr in new_tracks.items() for _, nid in tr.entries}
    session._next_track_id = max(new_tracks, default=-1) + 1
    session.junk_track_ids = junk
    session.finished_track_ids = finished
    if missing:
        print(f"apply_to_session: {missing} units in the export were not found in this session")
    return session
