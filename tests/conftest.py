"""Synthetic data for tests: no lab files, no musclebeachtools."""
import json
import pickle
import sys
import types
from dataclasses import dataclass, field

import numpy as np
import pytest

T, C = 75, 4


def wave(seed, amp=50.0):
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 1, T)
    base = -amp * np.exp(-((t - 0.3) / 0.04) ** 2) + 0.4 * amp * np.exp(-((t - 0.45) / 0.08) ** 2)
    gains = rng.uniform(0.2, 1.0, C)
    return (base[:, None] * gains[None, :] + rng.normal(0, 0.5, (T, C))).astype(np.float32)


def make_bundle(path, units, tracks, n_blocks=6):
    """units: list of (block, clust, tetrode, seed); tracks: list of (id, [unit keys], status)."""
    from neuron_tracking_gui.importer import unit_key
    keys = [unit_key(b, c) for b, c, _, _ in units]
    np.savez_compressed(
        path / "units.npz",
        key=np.array(keys),
        block=np.array([u[0] for u in units], np.int32),
        clust=np.array([u[1] for u in units], np.int32),
        peak_channel=np.array([u[2] * 4 for u in units], np.int32),
        tetrode=np.array([u[2] for u in units], np.int32),
        waveform=np.stack([wave(u[3]) for u in units]),
        valid_mask=np.ones((len(units), C), bool),
        isi=np.full((len(units), 25), 0.04, np.float32),
        fr=np.full(len(units), 5.0, np.float32),
    )
    meta = {"format": 1, "animal": "FAKE", "source_pkl": "fake.pkl", "channels_per_tetrode": 4,
            "bad_channels_1indexed": [], "isi_bin_edges_ms": list(np.linspace(0, 50, 26)),
            "blocks": [{"block_idx": b, "file": f"/data/blk{b}.npy"} for b in range(n_blocks)],
            "n_units": len(units), "n_tracks": len(tracks),
            "import_report": {"orphans": [], "multi_tetrode_split": [], "unknown_units_dropped": 0}}
    (path / "meta.json").write_text(json.dumps(meta))
    (path / "tracks.json").write_text(json.dumps(
        {"tracks": [{"id": i, "units": us, "status": s} for i, us, s in tracks]}))
    (path / "journal").mkdir(exist_ok=True)
    return path


@pytest.fixture
def bundle_dir(tmp_path):
    """Tetrode 0: neuron A (seed 1) in blocks 0-5 split as track '1' = blk 0-3 and
    track '2' = blk 3-5 (overlap at block 3, where track 2 holds a foreign unit, seed 9);
    neuron B (seed 2) as singletons. Tetrode 2: one track."""
    units = [(b, 1, 0, 1) for b in range(4)] + [(3, 9, 0, 9), (4, 1, 0, 1), (5, 1, 0, 1)] \
        + [(b, 2, 0, 2) for b in range(3)] + [(b, 3, 2, 3) for b in range(6)]
    tracks = [("1", ["b000_c001", "b001_c001", "b002_c001", "b003_c001"], "unreviewed"),
              ("2", ["b003_c009", "b004_c001", "b005_c001"], "unreviewed"),
              ("3", ["b000_c002"], "unreviewed"), ("4", ["b001_c002"], "unreviewed"),
              ("5", ["b002_c002"], "finished"),
              ("9", [f"b{b:03d}_c003" for b in range(6)], "unreviewed")]
    return make_bundle(tmp_path, units, tracks)


# ---- a fake neuron_track_system module, to pickle sessions the way the lab does -------------

def install_fake_nts():
    m = types.ModuleType("neuron_track_system")

    @dataclass(frozen=True)
    class NeuronID:
        animal_id: str
        block_idx: int
        clust_idx: int
        peak_chan: int

    @dataclass
    class SessionConfig:
        channels_per_tetrode: int = 4
        bad_channels_1indexed: list = field(default_factory=list)

    class NeuronRecord:
        def __init__(self, nid, wf, tet):
            self.neuron_id, self.mean_waveform, self.tetrode_idx = nid, wf, tet
            self.valid_channel_mask = np.ones(C, bool)
            self.isi_histogram = np.full(25, 0.04)
            self.isi_bin_edges = np.linspace(0, 50, 26)
            self.firing_rate_hz = 4.0
            self.neuron = None

    class NeuronBlock:
        def __init__(self, idx, recs):
            self.block_idx, self.records, self.file_path = idx, recs, f"/data/blk{idx}.npy"

    class NeuronTrack:
        def __init__(self, track_id, entries=None, trusted_interior=False,
                     trusted_start=False, trusted_end=False):
            self.track_id, self.entries = track_id, sorted(entries or [], key=lambda e: e[0])
            self.trusted_interior, self.trusted_start, self.trusted_end = \
                trusted_interior, trusted_start, trusted_end

    class TrackingSession:
        pass

    for cls in (NeuronID, SessionConfig, NeuronRecord, NeuronBlock, NeuronTrack, TrackingSession):
        cls.__module__ = "neuron_track_system"
        cls.__qualname__ = cls.__name__
        setattr(m, cls.__name__, cls)
    sys.modules["neuron_track_system"] = m
    return m


@pytest.fixture
def fake_session_pkl(tmp_path):
    """3 blocks; tetrode 0 track 10 (blocks 0-2, trusted), track 11 spanning tetrodes 0 and 1,
    and one orphan unit in no track."""
    m = install_fake_nts()
    s = m.TrackingSession()
    s.animal_id, s.config = "FAKE", m.SessionConfig()
    nids = {}
    blocks = []
    for b in range(3):
        recs = []
        for ci, ch in [(1, 0), (2, 1), (3, 5), (4, 2)]:
            nid = m.NeuronID("FAKE", b, ci, ch)
            nids[(b, ci)] = nid
            recs.append(m.NeuronRecord(nid, wave(ci), ch // 4))
        blocks.append(m.NeuronBlock(b, recs))
    s.blocks = blocks
    s.tracks = {
        10: m.NeuronTrack(10, [(b, nids[(b, 1)]) for b in range(3)], True, True, True),
        11: m.NeuronTrack(11, [(0, nids[(0, 2)]), (1, nids[(1, 2)]), (2, nids[(2, 3)])]),
        12: m.NeuronTrack(12, [(0, nids[(0, 3)]), (1, nids[(1, 3)])]),
        13: m.NeuronTrack(13, [(b, nids[(b, 4)]) for b in range(2)]),   # (2,4) is an orphan
    }
    s._next_track_id = 14
    p = tmp_path / "FAKE_session.pkl"
    with open(p, "wb") as fh:
        pickle.dump(s, fh)
    del sys.modules["neuron_track_system"]          # the importer must not need it
    return p
