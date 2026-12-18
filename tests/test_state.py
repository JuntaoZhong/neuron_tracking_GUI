import json

import pytest

from neuron_tracking_gui.state import Bundle, OpError, TetrodeState


def units_of(st, tid):
    return st.tracks[tid]["units"]


def test_merge_overlap_keeps_both_units(bundle_dir):
    st = TetrodeState(Bundle(bundle_dir), 0)
    r = st.apply("merge", keep="1", other="2")
    assert units_of(st, "1") == ["b000_c001", "b001_c001", "b002_c001", "b003_c001", "b004_c001", "b005_c001"]
    # the losing unit of shared block 3 is a new single-unit track, not lost
    assert r["new_tracks"] == ["10"] and units_of(st, "10") == ["b003_c009"]
    assert "2" not in st.tracks


def test_merge_resolve_other(bundle_dir):
    st = TetrodeState(Bundle(bundle_dir), 0)
    st.apply("merge", keep="1", other="2", resolve={3: "other"})
    assert "b003_c009" in units_of(st, "1") and units_of(st, "10") == ["b003_c001"]


@pytest.mark.parametrize("op,args", [
    ("merge", {"keep": "1", "other": "1"}),
    ("merge", {"keep": "1", "other": "nope"}),
    ("merge", {"keep": "1", "other": "2", "resolve": {0: "other"}}),
    ("merge", {"keep": "1", "other": "2", "resolve": {3: "maybe"}}),
    ("split", {"track": "1", "at_block": 0}),
    ("eject", {"track": "3", "unit": "b000_c002"}),
    ("eject", {"track": "1", "unit": "b005_c001"}),
    ("set_status", {"track": "1", "status": "great"}),
    ("explode", {}),
])
def test_invalid_ops_change_nothing(bundle_dir, op, args):
    b = Bundle(bundle_dir)
    st = TetrodeState(b, 0)
    before = json.dumps(st.tracks)
    with pytest.raises(OpError):
        st.apply(op, **args)
    assert json.dumps(st.tracks) == before
    assert not b.journal_path(0).exists()


def test_split_eject_status(bundle_dir):
    st = TetrodeState(Bundle(bundle_dir), 0)
    r = st.apply("split", track="1", at_block=2)
    assert units_of(st, "1") == ["b000_c001", "b001_c001"] and units_of(st, r["new_tracks"][0]) == ["b002_c001", "b003_c001"]
    r = st.apply("eject", track="2", unit="b003_c009")
    assert units_of(st, "2") == ["b004_c001", "b005_c001"]
    st.apply("set_status", track="2", status="junk")
    assert st.tracks["2"]["status"] == "junk"
    assert st.summary()["junk"] == 1


def test_journal_replay_and_undo(bundle_dir):
    b = Bundle(bundle_dir)
    st = TetrodeState(b, 0)
    st.apply("merge", keep="3", other="4")
    st.apply("merge", keep="3", other="5")
    st.apply("set_status", track="3", status="finished")
    snapshot = json.dumps(st.tracks, sort_keys=True)
    # a fresh process sees the same state (autosave)
    assert json.dumps(TetrodeState(b, 0).tracks, sort_keys=True) == snapshot
    # undo twice: back to one merge
    assert st.undo()["op"] == "set_status"
    assert st.undo()["op"] == "merge"
    assert units_of(st, "3") == ["b000_c002", "b001_c002"] and "5" in st.tracks
    again = TetrodeState(b, 0)
    assert json.dumps(again.tracks, sort_keys=True) == json.dumps(st.tracks, sort_keys=True)
    # new edits after an undo get fresh, deterministic ids
    st.apply("split", track="1", at_block=1)
    assert json.dumps(TetrodeState(b, 0).tracks, sort_keys=True) == json.dumps(st.tracks, sort_keys=True)


def test_half_written_journal_line_is_skipped(bundle_dir):
    b = Bundle(bundle_dir)
    TetrodeState(b, 0).apply("merge", keep="3", other="4")
    with open(b.journal_path(0), "a", encoding="utf-8") as fh:
        fh.write('{"id": 2, "op": "mer')                  # crash mid-write
    st = TetrodeState(b, 0)
    assert units_of(st, "3") == ["b000_c002", "b001_c002"]
    assert st.replay_errors and "unreadable" in st.replay_errors[0]
    st.apply("merge", keep="3", other="5")               # can keep working
    assert units_of(TetrodeState(b, 0), "3") == ["b000_c002", "b001_c002", "b002_c002"]


def test_tetrodes_are_independent(bundle_dir):
    b = Bundle(bundle_dir)
    t0, t2 = TetrodeState(b, 0), TetrodeState(b, 2)
    assert set(t2.tracks) == {"9"} and "9" not in t0.tracks
    t2.apply("split", track="9", at_block=3)
    assert TetrodeState(b, 0).entries == []


def test_merge_that_adds_nothing_is_refused(bundle_dir):
    """The loop seen on RCC00042: a single unit that lost its block was proposed again,
    merged again, lost again, and came back under a new id every time."""
    st = TetrodeState(Bundle(bundle_dir), 0)
    st.apply("merge", keep="1", other="2")                  # b003_c009 -> 10
    before = json.dumps(st.tracks)
    with pytest.raises(OpError, match="changes nothing"):
        st.apply("merge", keep="1", other="10")
    with pytest.raises(OpError, match="changes nothing"):  # same thing, other direction
        st.apply("merge", keep="10", other="1", resolve={3: "other"})
    assert json.dumps(st.tracks) == before and len(st.live_entries()) == 1
    # choosing the single unit instead is a real swap and is allowed
    r = st.apply("merge", keep="1", other="10", resolve={3: "other"})
    assert "b003_c009" in units_of(st, "1") and units_of(st, r["new_tracks"][0]) == ["b003_c001"]


def test_proposals_skip_merges_that_add_nothing(bundle_dir):
    from neuron_tracking_gui.scoring import propose_merges
    st = TetrodeState(Bundle(bundle_dir), 0)
    st.apply("merge", keep="1", other="2")                  # b003_c009 -> 10
    assert "10" not in [c["track"] for c in propose_merges(st, "1", n=10)]
    # and from the single unit's side: track 1 already fills block 3 with a better unit
    assert "1" not in [c["track"] for c in propose_merges(st, "10", n=10)]
    # a track that does add blocks still comes with its suggested resolution
    st2 = TetrodeState(Bundle(bundle_dir), 0)
    st2.undo()
    c = {c["track"]: c for c in propose_merges(st2, "1", n=10)}["2"]
    assert c["shared_blocks"] == [3] and c["resolve"][3]["choice"] == "keep"


def test_not_match_hides_the_pair_and_follows_merges(bundle_dir):
    from neuron_tracking_gui.scoring import propose_merges
    st = TetrodeState(Bundle(bundle_dir), 0)
    cands = lambda a: [c["track"] for c in propose_merges(st, a, n=10)]
    assert "2" in cands("1")
    st.apply("not_match", a="1", b="2")
    assert "2" not in cands("1") and "1" not in cands("2")       # both directions
    assert units_of(st, "1") == ["b000_c001", "b001_c001", "b002_c001", "b003_c001"]  # no track changed
    with pytest.raises(OpError):
        st.apply("not_match", a="2", b="1")                      # already marked
    with pytest.raises(OpError):
        st.apply("not_match", a="1", b="1")
    # 2 is merged into 5: the mark moves to 5, because 5 now holds 2's units
    st.apply("merge", keep="5", other="2")
    assert st.not_match == {frozenset(("1", "5"))}
    assert "5" not in cands("1")
    # it survives a reload (replay from the journal) and is undone like any edit
    st = TetrodeState(Bundle(bundle_dir), 0)
    assert st.not_match == {frozenset(("1", "5"))}
    st.undo(); st.undo()
    assert st.not_match == set() and "2" in [c["track"] for c in propose_merges(st, "1", n=10)]


def test_trusted_is_separate_and_cleared_by_unit_changes(bundle_dir):
    st = TetrodeState(Bundle(bundle_dir), 0)
    assert st.tracks["1"]["trusted"] is False
    st.apply("set_trusted", track="1", trusted=True)
    st.apply("set_status", track="1", status="finished")
    assert st.tracks["1"] == {**st.tracks["1"], "trusted": True, "status": "finished"}
    assert st.summary()["trusted"] == 1 and st.summary()["finished"] == 2   # 1 and the fixture's 5
    with pytest.raises(OpError):
        st.apply("set_trusted", track="1", trusted="yes")
    # every edit that changes a track's units takes the trust away
    st.apply("eject", track="1", unit="b000_c001")
    assert st.tracks["1"]["trusted"] is False and st.tracks["1"]["status"] == "finished"
    st.apply("set_trusted", track="1", trusted=True)
    st.apply("split", track="1", at_block=2)
    assert st.tracks["1"]["trusted"] is False
    st.apply("set_trusted", track="2", trusted=True)
    st.apply("merge", keep="2", other="4")
    assert st.tracks["2"]["trusted"] is False
    # and undo brings it back
    st.undo()
    assert st.tracks["2"]["trusted"] is True


def test_tracks_sharing_many_blocks_are_not_proposed(tmp_path):
    """3+ shared blocks = two neurons recorded at the same time, never a merge."""
    from conftest import make_bundle
    from neuron_tracking_gui.scoring import MAX_SHARED_BLOCKS, propose_merges
    units = [(b, 1, 0, 1) for b in range(4)] + [(b, 2, 0, 1) for b in range(1, 6)] + [(b, 3, 0, 1) for b in range(3, 6)]
    tracks = [("1", [f"b{b:03d}_c001" for b in range(4)], "unreviewed"),
              ("3", [f"b{b:03d}_c002" for b in range(1, 6)], "unreviewed"),     # shares blocks 1, 2, 3
              ("4", [f"b{b:03d}_c003" for b in range(3, 6)], "unreviewed")]     # shares block 3
    st = TetrodeState(Bundle(make_bundle(tmp_path, units, tracks)), 0)
    assert MAX_SHARED_BLOCKS == 2
    assert [c["track"] for c in propose_merges(st, "1", n=10)] == ["4"]


def test_new_track_ids_are_session_wide_and_stable(bundle_dir):
    """A track made by an edit gets the next free integer id of the whole session (the id it
    keeps in the exported .pkl), on any tetrode, and keeps it through restarts and undo."""
    b = Bundle(bundle_dir)
    t0, t2 = TetrodeState(b, 0), TetrodeState(b, 2)
    assert t0.apply("split", track="1", at_block=2)["new_tracks"] == ["10"]
    assert t2.apply("split", track="9", at_block=3)["new_tracks"] == ["11"]    # not 10 again
    assert t0.apply("eject", track="10", unit="b003_c001")["new_tracks"] == ["12"]
    t0.undo()                                                # 12 is gone; ids are never reused
    assert t0.apply("eject", track="10", unit="b003_c001")["new_tracks"] == ["13"]

    b2 = Bundle(bundle_dir)                                  # restart: same ids, new ones go on
    r0, r2 = TetrodeState(b2, 0), TetrodeState(b2, 2)
    assert r0.tracks == t0.tracks and r2.tracks == t2.tracks
    assert r2.apply("eject", track="9", unit="b000_c003")["new_tracks"] == ["14"]


def test_old_style_ids_are_migrated(bundle_dir):
    """Bundles from before: edits made "new1", the importer made "orphan_..." / "7-tetrode3".
    Opening one renames them to integers (journal + tracks.json), with a backup."""
    tj = bundle_dir / "tracks.json"
    data = json.loads(tj.read_text())
    for t in data["tracks"]:
        if t["id"] == "3":
            t["id"] = "orphan_b000_c002"
    tj.write_text(json.dumps(data))
    rows = [{"id": 1, "op": "merge", "args": {"keep": "1", "other": "2"}, "result": {"track": "1", "removed": "2", "new_tracks": ["new1"]}},
            {"id": 2, "op": "merge", "args": {"keep": "orphan_b000_c002", "other": "new1"}, "result": {"track": "orphan_b000_c002", "removed": "new1", "new_tracks": []}},
            {"id": 3, "op": "set_status", "args": {"track": "orphan_b000_c002", "status": "finished"}, "result": {}}]
    (bundle_dir / "journal" / "tetrode_00.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (bundle_dir / "journal" / "tetrode_02.jsonl").write_text(json.dumps(
        {"id": 1, "op": "split", "args": {"track": "9", "at_block": 3}, "result": {"track": "9", "new_tracks": ["new1"]}}) + "\n")

    b = Bundle(bundle_dir)
    assert b.migrated_backup and (b.migrated_backup / "journal" / "tetrode_00.jsonl").exists()
    assert {t.get("was"): t["id"] for t in b.initial_tracks if t.get("was")} == {"orphan_b000_c002": "10"}
    t0, t2 = TetrodeState(b, 0), TetrodeState(b, 2)
    assert not t0.replay_errors and not t2.replay_errors
    assert t0.tracks["10"]["status"] == "finished" and "b003_c009" in t0.tracks["10"]["units"]
    assert "11" not in t0.tracks and t2.tracks["12"]["units"] == ["b003_c003", "b004_c003", "b005_c003"]
    assert all(tid.isdigit() for tid in [*t0.tracks, *t2.tracks])
    assert t2.apply("eject", track="9", unit="b000_c003")["new_tracks"] == ["13"]
    assert Bundle(bundle_dir).migrated_backup is None        # only once
