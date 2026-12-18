"""
Turn a TrackingSession pickle (made by neuron_track_system.py) into a plain "bundle"
folder the GUI reads. After this one step the GUI never unpickles code again, so later
edits to neuron_track_system.py can't break a curation in progress.

bundle/
  meta.json     animal, blocks (block_idx -> source .npy path), bad channels, import report
  units.npz     one row per sorted unit: block, clust, tetrode, mean waveform, ISI, FR ...
  tracks.json   the starting assignment: every unit belongs to exactly one track
  journal/      one append-only edit log per tetrode (written by the GUI)

Reading the pickle does NOT need neuron_track_system.py or musclebeachtools: classes from
those modules are rebuilt as plain attribute holders (see _StubUnpickler). Only cached
features are used; the raw Neuron objects are not in the pickle anyway. Each stub remembers
the real class it stands for (module, name), so a session read this way can be written back
as a normal TrackingSession pickle (see write_session / export.write_session_pkl).

The source pickle is copied into the bundle (source_session.pkl), so a bundle copied to
another computer can still export a curated .pkl.
"""
from __future__ import annotations

import datetime as _dt
import importlib
import json
import pickle
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

BUNDLE_FORMAT = 1
SOURCE_COPY = "source_session.pkl"     # copy of the imported pickle, used to export a curated .pkl

# Modules whose classes we rebuild as stubs instead of importing.
_STUB_MODULES = {"neuron_track_system", "musclebeachtools", "musclebeachtools_hlab"}
# Class names that may have been pickled from a notebook's __main__.
_KNOWN_CLASSES = {"TrackingSession", "NeuronBlock", "NeuronRecord", "NeuronID", "NeuronTrack",
                  "SessionConfig", "PairwiseScore", "TrimmedNeuron"}


class _Stub:
    """Plain attribute holder standing in for any class from neuron_track_system."""

    def __setstate__(self, state):
        if isinstance(state, tuple) and len(state) == 2:      # (dict_state, slot_state)
            for part in state:
                if isinstance(part, dict):
                    self.__dict__.update(part)
        elif isinstance(state, dict):
            self.__dict__.update(state)

    def __repr__(self):
        return f"<{type(self).__name__} stub>"


_stub_classes: dict[tuple, type] = {}


def _stub_class(module: str, name: str) -> type:
    """One stub class per real (module, name); it remembers where the real one lives."""
    if (module, name) not in _stub_classes:
        _stub_classes[(module, name)] = type(name, (_Stub,), {"_stub_origin": (module, name)})
    return _stub_classes[(module, name)]


def is_stub_class(cls) -> bool:
    return isinstance(cls, type) and "_stub_origin" in cls.__dict__


class _StubUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        root = module.split(".")[0]
        if root in _STUB_MODULES or (module == "__main__" and name in _KNOWN_CLASSES):
            return _stub_class(module, name)
        return super().find_class(module, name)


def read_session(pkl_path: str | Path):
    """Unpickle a TrackingSession without importing neuron_track_system."""
    with open(pkl_path, "rb") as fh:
        return _StubUnpickler(fh).load()


class _Module:
    """Pickles as importlib.import_module(name): stdlib only, so any Python can load it."""

    def __init__(self, name):
        self.name = name

    def __reduce__(self):
        return importlib.import_module, (self.name,)


class _StubPickler(pickle.Pickler):
    """Writes every stub class as a reference to the real class it stands for: loading the
    result gives getattr(import_module('neuron_track_system'), 'NeuronTrack') etc., exactly
    what the original pickle referred to. Instances keep their attribute dicts unchanged."""

    def reducer_override(self, obj):
        if is_stub_class(obj):
            module, name = obj._stub_origin
            return getattr, (_Module(module), name)
        return NotImplemented


def write_session(session, pkl_path: str | Path) -> Path:
    """Pickle a session read with read_session() back to disk as a normal TrackingSession."""
    pkl_path = Path(pkl_path)
    tmp = pkl_path.with_name(pkl_path.name + ".part")
    with open(tmp, "wb") as fh:
        _StubPickler(fh, protocol=pickle.DEFAULT_PROTOCOL).dump(session)
    tmp.replace(pkl_path)                     # never leave a half-written .pkl behind
    return pkl_path


def unit_key(block_idx: int, clust_idx: int) -> str:
    """Stable, human-readable unit id: block 12, cluster 34 -> 'b012_c034'."""
    return f"b{int(block_idx):03d}_c{int(clust_idx):03d}"


def import_session(pkl_path: str | Path, out_dir: str | Path | None = None,
                   overwrite: bool = False) -> Path:
    """Convert *pkl_path* into a bundle folder (default: '<pkl stem>_gui' next to the pkl)."""
    pkl_path = Path(pkl_path).resolve()
    out_dir = Path(out_dir) if out_dir else pkl_path.with_name(pkl_path.stem + "_gui")
    if (out_dir / "tracks.json").exists() and not overwrite:
        raise FileExistsError(f"{out_dir} already holds a bundle; pass overwrite=True to replace it "
                              f"(this discards nothing in journal/, but the starting tracks change)")
    session = read_session(pkl_path)
    cfg = session.config
    cpt = int(getattr(cfg, "channels_per_tetrode", 4))

    # ---- units -------------------------------------------------------------------------
    recs = [r for b in sorted(session.blocks, key=lambda b: b.block_idx) for r in b.records]
    keys = [unit_key(r.neuron_id.block_idx, r.neuron_id.clust_idx) for r in recs]
    if len(set(keys)) != len(keys):
        dup = [k for k, n in Counter(keys).items() if n > 1][:5]
        raise ValueError(f"duplicate (block, clust_idx) units in the session, e.g. {dup}")
    T = max(r.mean_waveform.shape[0] for r in recs)
    C = cpt

    def pad_wf(w):
        out = np.zeros((T, C), np.float32)
        w = np.asarray(w, np.float32)
        out[: w.shape[0], : min(C, w.shape[1])] = w[:, :C]
        return out

    def pad_mask(m):
        out = np.zeros(C, bool)
        m = np.asarray(m, bool)
        out[: min(C, len(m))] = m[:C]
        return out

    units = dict(
        key=np.array(keys),
        block=np.array([r.neuron_id.block_idx for r in recs], np.int32),
        clust=np.array([r.neuron_id.clust_idx for r in recs], np.int64),  # some sorts give ids > 2**31
        peak_channel=np.array([r.neuron_id.peak_chan for r in recs], np.int32),
        tetrode=np.array([r.tetrode_idx for r in recs], np.int32),
        waveform=np.stack([pad_wf(r.mean_waveform) for r in recs]),
        valid_mask=np.stack([pad_mask(r.valid_channel_mask) for r in recs]),
        isi=np.stack([np.asarray(r.isi_histogram, np.float32) for r in recs]),
        fr=np.array([r.firing_rate_hz for r in recs], np.float32),
    )
    isi_edges = np.asarray(recs[0].isi_bin_edges, float).tolist()

    # ---- tracks: every unit in exactly one single-tetrode track -------------------------
    key_of = {id(r.neuron_id): k for r, k in zip(recs, keys)}
    key_by_ids = {(r.neuron_id.block_idx, r.neuron_id.clust_idx): k for r, k in zip(recs, keys)}
    tet_of = dict(zip(keys, units["tetrode"].tolist()))
    report = {"orphans": [], "multi_tetrode_split": [], "unknown_units_dropped": 0}
    tracks, seen = [], set()
    # tracks the importer has to create get the session's next free ids, as an export will keep
    # them (the old-style name stays in "was": "7-tetrode3" = the part of track 7 on tetrode 3)
    numeric = [int(x) for x in session.tracks if str(x).isdigit()]
    next_id = max(numeric + [int(getattr(session, "_next_track_id", 0)) - 1, -1]) + 1
    for tid, t in sorted(session.tracks.items(), key=lambda kv: kv[0]):
        members = []
        for _, nid in t.entries:
            k = key_of.get(id(nid)) or key_by_ids.get((nid.block_idx, nid.clust_idx))
            if k is None:
                report["unknown_units_dropped"] += 1
                continue
            if k in seen:
                continue                      # duplicate entry: first track wins
            seen.add(k)
            members.append(k)
        if not members:
            continue
        trusted = bool(getattr(t, "trusted_interior", False))
        ends = [bool(getattr(t, "trusted_start", False)), bool(getattr(t, "trusted_end", False))]
        by_tet: dict[int, list] = {}
        for k in members:
            by_tet.setdefault(tet_of[k], []).append(k)
        main_tet = max(by_tet, key=lambda tt: len(by_tet[tt]))
        for tet, ks in by_tet.items():
            main = tet == main_tet
            extra = {}
            if main:
                new_id = str(tid)
            else:
                new_id, next_id = str(next_id), next_id + 1
                extra = {"was": f"{tid}-tetrode{tet}"}
                report["multi_tetrode_split"].append({"track": str(tid), "moved": new_id,
                                                      "was": extra["was"], "n_units": len(ks)})
            # every track starts unreviewed: the linker's trust is kept, but a person still looks
            tracks.append({"id": new_id, "units": ks, "status": "unreviewed", "trusted": trusted and main,
                           "trusted_ends": ends if main else [False, False], **extra})
    for k in keys:
        if k not in seen:
            report["orphans"].append(k)
            tracks.append({"id": str(next_id), "units": [k], "status": "unreviewed", "trusted": False,
                           "trusted_ends": [False, False], "was": f"orphan_{k}"})
            next_id += 1

    # ---- write ----------------------------------------------------------------------------
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "journal").mkdir(exist_ok=True)
    np.savez_compressed(out_dir / "units.npz", **units)
    blocks = [{"block_idx": int(b.block_idx), "file": str(b.file_path)}
              for b in sorted(session.blocks, key=lambda b: b.block_idx)]
    meta = {
        "format": BUNDLE_FORMAT,
        "animal": str(session.animal_id),
        "source_pkl": str(pkl_path),
        "imported_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "channels_per_tetrode": cpt,
        "bad_channels_1indexed": [int(c) for c in getattr(cfg, "bad_channels_1indexed", [])],
        "isi_bin_edges_ms": isi_edges,
        "blocks": blocks,
        "n_units": len(keys),
        "n_tracks": len(tracks),
        "next_track_id": next_id,             # new tracks made in the GUI are numbered from here
        "import_report": report,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    shutil.copy2(pkl_path, out_dir / SOURCE_COPY)
    (out_dir / "tracks.json").write_text(json.dumps({"tracks": tracks}), encoding="utf-8")
    return out_dir
