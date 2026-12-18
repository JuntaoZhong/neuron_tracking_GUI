import json
import pickle
import sys
from pathlib import Path

import pytest

from conftest import install_fake_nts

from neuron_tracking_gui.export import apply_to_session, export_bundle
from neuron_tracking_gui.importer import import_session
from neuron_tracking_gui.state import OpError, Bundle, TetrodeState


def test_import_without_neuron_track_system(fake_session_pkl, tmp_path):
    assert "neuron_track_system" not in sys.modules
    out = import_session(fake_session_pkl, tmp_path / "b")
    b = Bundle(out)
    tracks = {t["id"]: t for t in b.initial_tracks}
    # the linker's trust is carried over, but every track starts unreviewed
    assert tracks["10"]["status"] == "unreviewed" and tracks["10"]["trusted"] is True
    assert tracks["10"]["trusted_ends"] == [True, True] and tracks["12"]["trusted"] is False
    assert tracks["10"]["units"] == ["b000_c001", "b001_c001", "b002_c001"]
    # track 11 had 2 units on tetrode 0 and 1 on tetrode 1: split into two tracks
    assert tracks["11"]["units"] == ["b000_c002", "b001_c002"]
    # ... the piece gets the session's next free id (_next_track_id = 14), as do untracked units
    assert tracks["14"]["units"] == ["b002_c003"] and tracks["14"]["was"] == "11-tetrode1"
    assert tracks["15"]["units"] == ["b002_c002"] and tracks["16"]["was"] == "orphan_b002_c004"
    assert all(t["id"].isdigit() for t in b.initial_tracks) and b.meta["next_track_id"] == 17
    rep = b.meta["import_report"]
    assert rep["orphans"] == ["b002_c002", "b002_c004"] and rep["multi_tetrode_split"][0]["moved"] == "14"
    for t in b.tetrodes:
        TetrodeState(b, t).check()                        # every unit exactly once


def test_export_and_apply_back(fake_session_pkl, tmp_path):
    b = Bundle(import_session(fake_session_pkl, tmp_path / "b"))
    st = TetrodeState(b, 0)
    with pytest.raises(OpError):                       # block 2 clash, orphan loses: a no-op
        st.apply("merge", keep="10", other="16")
    # the orphan wins block 2 instead: a real swap, and 10's old unit gets a new track id
    made = st.apply("merge", keep="10", other="16", resolve={2: "other"})["new_tracks"]
    assert made == ["17"]                                # meta next_track_id: the id the .pkl keeps
    st.apply("set_status", track="13", status="junk")
    st.apply("set_status", track="11", status="finished")
    assert st.tracks["10"]["trusted"] is False           # its units changed: trust it again
    r = export_bundle(b.path)
    assert r["ok"], r["problems"]
    data = json.loads(open(r["json"], encoding="utf-8").read())
    assert sum(len(t["units"]) for t in data["tracks"]) == len(b.keys)
    csv_head = open(r["csv"], encoding="utf-8").readline()
    assert csv_head.startswith("track_id,tetrode,status,trusted,length,/data/blk0.npy")

    m = install_fake_nts()
    try:
        with open(fake_session_pkl, "rb") as fh:
            session = pickle.load(fh)
        apply_to_session(session, r["json"])
        assert session.tracks[10].trusted_interior is False
        assert session.junk_track_ids == [13] and session.finished_track_ids == [11]
        # every id is the one the GUI showed: imported pieces / orphans (14-16) and new tracks (17)
        assert sorted(session.tracks) == [10, 11, 12, 13, 14, 15, 17] and session._next_track_id == 18
        assert [(b, n.clust_idx) for b, n in session.tracks[17].entries] == [(2, 1)]
        all_entries = [nid for t in session.tracks.values() for _, nid in t.entries]
        assert len(all_entries) == len(set(all_entries)) == 12
        assert all(session._neuron_to_track[n] in session.tracks for n in all_entries)
    finally:
        del sys.modules["neuron_track_system"]


def test_untouched_trusted_track_keeps_all_flags(fake_session_pkl, tmp_path):
    """No edits: the trust flags written back are exactly the session's."""
    b = Bundle(import_session(fake_session_pkl, tmp_path / "b"))
    r = export_bundle(b.path)
    m = install_fake_nts()
    try:
        with open(fake_session_pkl, "rb") as fh:
            session = pickle.load(fh)
        apply_to_session(session, r["json"])
        t10 = session.tracks[10]
        assert (t10.trusted_interior, t10.trusted_start, t10.trusted_end) == (True, True, True)
        assert not session.tracks[12].trusted_interior
        assert session.finished_track_ids == [] and session.junk_track_ids == []
    finally:
        del sys.modules["neuron_track_system"]


def test_export_writes_a_session_pkl(fake_session_pkl, tmp_path):
    """export writes <session>_<time>.pkl without neuron_track_system; loading it with the
    (here: fake) neuron_track_system gives a normal TrackingSession with the curated tracks."""
    b = Bundle(import_session(fake_session_pkl, tmp_path / "b"))
    assert (b.path / "source_session.pkl").exists()           # the bundle carries its pickle
    st = TetrodeState(b, 0)
    st.apply("set_status", track="13", status="junk")
    TetrodeState(b, 1).apply("set_trusted", track="12", trusted=True)   # track 12 is on tetrode 1
    assert "neuron_track_system" not in sys.modules
    r = export_bundle(b.path)
    assert r["ok"] and r["pkl"] and Path(r["pkl"]).name.startswith("FAKE_session_")
    assert Path(r["pkl"]).parent == Path(fake_session_pkl).parent      # saved next to the original
    assert "neuron_track_system" not in sys.modules            # written without it
    m = install_fake_nts()
    try:
        with open(r["pkl"], "rb") as fh:
            s = pickle.load(fh)
        assert type(s) is m.TrackingSession and all(type(t) is m.NeuronTrack for t in s.tracks.values())
        assert type(s.blocks[0].records[0].neuron_id) is m.NeuronID
        assert s.junk_track_ids == [13] and s.tracks[12].trusted_interior is True
        assert (s.tracks[10].trusted_interior, s.tracks[10].trusted_start, s.tracks[10].trusted_end) == (True, True, True)
        entries = [nid for t in s.tracks.values() for _, nid in t.entries]
        assert len(entries) == len(set(entries)) == 12          # every unit exactly once
        assert s._neuron_to_track[s.tracks[12].entries[0][1]] == 12
    finally:
        del sys.modules["neuron_track_system"]


def test_export_without_the_source_pickle_still_writes_tracks(fake_session_pkl, tmp_path):
    b = Bundle(import_session(fake_session_pkl, tmp_path / "b"))
    (b.path / "source_session.pkl").unlink()
    Path(fake_session_pkl).unlink()
    r = export_bundle(b.path)
    assert r["ok"] and r["pkl"] is None and "not found" in r["pkl_note"] and Path(r["csv"]).exists()
