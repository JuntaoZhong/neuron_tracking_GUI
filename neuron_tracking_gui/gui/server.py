"""
Local web server: FastAPI on 127.0.0.1, one browser page (static/), no build step.

Endpoints (all JSON):
  GET  /api/meta                          animal, blocks, per-tetrode progress
  GET  /api/find?q=2330,446               find tracks (or unit keys) on any tetrode
  GET  /api/tetrode/{t}/units             per-unit data for drawing (static; cache it)
  GET  /api/tetrode/{t}/tracks            current tracks on the tetrode
  GET  /api/tetrode/{t}/flags             inspect-mode warnings for every track
  GET  /api/tetrode/{t}/proposals?anchor= ranked merge candidates (+ overlap suggestions)
  POST /api/tetrode/{t}/op                {"op": "merge"|"split"|"eject"|"set_status"|"set_trusted"|"not_match", "args": {...}}
  POST /api/tetrode/{t}/undo
  POST /api/export
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter
import webbrowser
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..export import export_bundle
from ..scoring import propose_merges, track_flags
from ..state import Bundle, OpError, TetrodeState

STATIC = Path(__file__).parent / "static"


def jsonsafe(x):
    """NaN/inf -> None everywhere (one NaN in a JSON reply breaks the whole page)."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {str(k): jsonsafe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonsafe(v) for v in x]
    if hasattr(x, "item"):                       # numpy scalar
        return jsonsafe(x.item())
    return x


def create_app(bundle_dir: str | Path) -> FastAPI:
    bundle = Bundle(bundle_dir)
    states: dict[int, TetrodeState] = {}
    lock = threading.Lock()                       # edits are applied one at a time
    app = FastAPI(title="neuron_tracking_gui")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def st(t: int) -> TetrodeState:
        if t not in bundle.tetrodes:
            raise HTTPException(404, f"no units on tetrode {t}")
        if t not in states:
            states[t] = TetrodeState(bundle, t)
        return states[t]

    def tracks_payload(s: TetrodeState) -> dict:
        tracks = [{"id": tid, "status": tr["status"], "trusted": tr["trusted"], "units": tr["units"],
                   "blocks": [bundle.block_of[u] for u in tr["units"]]}
                  for tid, tr in s.tracks.items()]
        tracks.sort(key=lambda d: -len(d["units"]))
        return {"tetrode": s.tetrode, "summary": s.summary(), "tracks": tracks,
                "can_undo": bool(s.live_entries()), "replay_errors": s.replay_errors}

    def reply(x) -> JSONResponse:
        return JSONResponse(jsonsafe(x))

    @app.get("/", response_class=HTMLResponse)
    def index():
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for name in ("app.js", "plots.js", "style.css"):          # cache-busting
            v = int((STATIC / name).stat().st_mtime)
            html = html.replace(f"/static/{name}", f"/static/{name}?v={v}")
        return html

    @app.get("/api/meta")
    def meta():
        m = bundle.meta
        return reply({"version": __version__, "bundle": str(bundle.path), "animal": m["animal"],
                      "source_pkl": m["source_pkl"], "blocks": bundle.block_ids,
                      "channels_per_tetrode": m["channels_per_tetrode"],
                      "isi_bin_edges_ms": m["isi_bin_edges_ms"],
                      "import_report": {k: (len(v) if isinstance(v, list) else v)
                                        for k, v in m["import_report"].items()},
                      "tetrodes": [st(t).summary() for t in bundle.tetrodes]})

    @app.get("/api/find")
    def find(q: str):
        """Find tracks on any tetrode. *q* holds one or more ids ('2330, 446 27'): a track id,
        or a unit key (b008_c003). A track id that no longer exists (merged or split in the GUI)
        points to the tracks that now hold the units it was imported with."""
        where, track_of_unit = {}, {}
        for t in bundle.tetrodes:
            s = st(t)
            for tid, trk in s.tracks.items():
                where[tid] = (t, trk)
                for u in trk["units"]:
                    track_of_unit[u] = tid
        imported = {str(x["id"]): x["units"] for x in bundle.initial_tracks}

        def hit(tid, how=""):
            t, trk = where[tid]
            return {"id": tid, "tetrode": t, "status": trk["status"], "trusted": trk["trusted"],
                    "n_units": len(trk["units"]), "how": how}

        results = []
        for tok in dict.fromkeys(x for x in re.split(r"[\s,;]+", q.strip()) if x):
            hits = [hit(tok)] if tok in where else []
            # tracks the importer made: "27-tetrode3" (part of track 27 on another tetrode), orphan_b020_c089
            hits += [hit(x["id"], f"was {x['was']} at import") for x in bundle.initial_tracks
                     if x.get("was") and (x["was"] == tok or x["was"].startswith(tok + "-tetrode"))
                     and x["id"] in where]
            if tok.lower() in track_of_unit:
                hits.append(hit(track_of_unit[tok.lower()], f"holds unit {tok.lower()}"))
            if not hits and tok in imported:            # merged / split away since import
                now = Counter(track_of_unit[u] for u in imported[tok] if u in track_of_unit)
                hits = [hit(tid, f"holds {n} of the {len(imported[tok])} units imported as track {tok}")
                        for tid, n in now.most_common()]
            results.append({"query": tok, "hits": hits})
        return reply({"results": results})

    @app.get("/api/tetrode/{t}/units")
    def units(t: int):
        st(t)
        U = bundle.units
        out = {}
        for k in bundle.keys:
            if bundle.tetrode_of[k] != t:
                continue
            i = bundle.row[k]
            out[k] = {"block": int(U["block"][i]), "clust": int(U["clust"][i]),
                      "peak_channel": int(U["peak_channel"][i]), "fr": round(float(U["fr"][i]), 3),
                      # waveform as [channel][time], rounded to keep the payload small
                      "wf": [[round(float(v), 2) for v in U["waveform"][i][:, c]]
                             for c in range(U["waveform"].shape[2])],
                      "mask": [bool(v) for v in U["valid_mask"][i]],
                      "isi": [round(float(v), 5) for v in U["isi"][i]]}
        return reply(out)

    @app.get("/api/tetrode/{t}/tracks")
    def tracks(t: int):
        return reply(tracks_payload(st(t)))

    @app.get("/api/tetrode/{t}/flags")
    def flags(t: int):
        s = st(t)
        return reply({tid: track_flags(s, tid) for tid in s.tracks})

    @app.get("/api/tetrode/{t}/proposals")
    def proposals(t: int, anchor: str, n: int = 4):
        s = st(t)
        if anchor not in s.tracks:
            raise HTTPException(404, f"no track {anchor}")
        cands = propose_merges(s, anchor, n=n)      # includes 'resolve' for shared blocks
        return reply({"anchor": anchor, "candidates": cands})

    @app.post("/api/tetrode/{t}/op")
    def apply_op(t: int, body: dict = Body(...)):
        s = st(t)
        with lock:
            try:
                result = s.apply(body["op"], **body.get("args", {}))
            except (OpError, KeyError, TypeError) as e:
                raise HTTPException(400, str(e))
        return reply({"result": result, **tracks_payload(s)})

    @app.post("/api/tetrode/{t}/undo")
    def undo(t: int):
        s = st(t)
        with lock:
            undone = s.undo()
        return reply({"undone": undone, **tracks_payload(s)})

    @app.post("/api/export")
    def export():
        return reply(export_bundle(bundle.path))

    return app


def serve(bundle_dir, host: str = "127.0.0.1", port: int = 8010, open_browser: bool = True) -> None:
    import uvicorn
    app = create_app(bundle_dir)
    url = f"http://{host}:{port}"
    print(f"neuron_tracking_gui {__version__}: {url}   (Ctrl+C to stop; every edit is already saved)")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
