from fastapi.testclient import TestClient

from neuron_tracking_gui.gui.server import create_app


def test_full_flow(bundle_dir):
    c = TestClient(create_app(bundle_dir))
    assert c.get("/").status_code == 200
    meta = c.get("/api/meta").json()
    assert [t["tetrode"] for t in meta["tetrodes"]] == [0, 2]
    units = c.get("/api/tetrode/0/units").json()
    assert len(units) == 10 and len(units["b000_c001"]["wf"]) == 4

    # the true partner of track 1 (same neuron, overlapping at block 3) ranks first
    p = c.get("/api/tetrode/0/proposals", params={"anchor": "1"}).json()
    top = p["candidates"][0]
    assert top["track"] == "2" and top["shared_blocks"] == [3]
    # ... and the overlap suggestion keeps track 1's unit (track 2's is a foreign neuron)
    assert top["resolve"]["3"]["choice"] == "keep"

    r = c.post("/api/tetrode/0/op", json={"op": "merge", "args": {"keep": "1", "other": "2",
                                                                  "resolve": {"3": "keep"}}}).json()
    assert r["result"]["new_tracks"] == ["10"] and r["can_undo"]
    bad = c.post("/api/tetrode/0/op", json={"op": "merge", "args": {"keep": "1", "other": "1"}})
    assert bad.status_code == 400 and "itself" in bad.json()["detail"]

    flags = c.get("/api/tetrode/0/flags").json()
    assert flags["1"]["warnings"] == []                    # clean after the merge
    assert len(flags["1"]["unit_fit"]) == 6

    u = c.post("/api/tetrode/0/undo").json()
    assert u["undone"]["op"] == "merge" and not u["can_undo"]
    assert c.get("/api/tetrode/5/tracks").status_code == 404

    ex = c.post("/api/export").json()
    assert ex["ok"]


def test_outlier_unit_is_flagged(bundle_dir):
    c = TestClient(create_app(bundle_dir))
    # track 2 = foreign unit (block 3) + neuron A: merge it into track 1 the WRONG way
    c.post("/api/tetrode/0/op", json={"op": "merge", "args": {"keep": "1", "other": "2",
                                                              "resolve": {"3": "other"}}})
    w = c.get("/api/tetrode/0/flags").json()["1"]["warnings"]
    outl = [x for x in w if x["kind"] == "outlier_units"]
    assert outl and outl[0]["units"] == ["b003_c009"]


def test_find_tracks(bundle_dir):
    c = TestClient(create_app(bundle_dir))
    find = lambda q: {x["query"]: x["hits"] for x in c.get("/api/find", params={"q": q}).json()["results"]}

    r = find("1, 2  999 B000_C001")                    # commas or spaces; unit keys in any case
    assert [h["id"] for h in r["1"]] == ["1"] and r["1"][0]["tetrode"] == 0 and r["1"][0]["how"] == ""
    assert [h["id"] for h in r["2"]] == ["2"]
    assert r["999"] == []
    assert r["B000_C001"][0]["id"] == "1" and "b000_c001" in r["B000_C001"][0]["how"]

    # a track merged away is found through the units it was imported with
    c.post("/api/tetrode/0/op", json={"op": "merge", "args": {"keep": "1", "other": "2",
                                                              "resolve": {"3": "keep"}}})
    hits = find("2")["2"]
    assert hits and hits[0]["id"] == "1" and "imported as track 2" in hits[0]["how"]
