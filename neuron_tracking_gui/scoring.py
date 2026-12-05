"""
Similarity scores used by the GUI.

  propose_merges(state, anchor)  -> ranked candidate tracks for MERGE mode
  suggest_resolve(...)           -> which unit to keep when two tracks share a block
  track_flags(state, track)      -> warnings shown in INSPECT mode (+ a per-unit 'fit')

Validated on the RCC00040 / RCC00052 ground truth (see neuron_tracking_GUI_design.md in the
neuron_tracking repo): track-template ranking put the true partner in the top 4 for ~96%
of fragmented tracks (top-1 ~75%). To try a different score, write a function with the
same signature as template_similarity and pass it as `scorer=` to propose_merges.
"""
from __future__ import annotations

from typing import Callable, Dict, List

import numpy as np

from .state import adds_nothing, combine

TEMPLATE_UNITS = 3          # units from each track, nearest in time to the other track
OVERLAP_PENALTY = 0.10      # per shared block; measured: same accuracy as excluding them
MAX_SHARED_BLOCKS = 2       # more shared blocks than this = two neurons recorded at the same
                            # time, never proposed (1-2 can be a single wrong pick by the linker)
MAX_SHIFT = 2               # samples of waveform alignment jitter allowed

# inspect-mode thresholds (warnings only; nothing is changed automatically)
EDGE_SIM_WARN = 0.70        # = the 'waveform' gate used by gen_neuron_track.ipynb
UNIT_FIT_WARN = 0.60        # a unit this unlike its neighbours is a likely intruder
AMP_JUMP_WARN = 0.50        # |log amplitude ratio| between consecutive units
FR_JUMP_WARN = 1.20         # |log firing-rate ratio| between consecutive units
PEAK_DOMINANCE = 0.15       # loudest channel must beat the 2nd by this much to count


# ════════════════════════════════════════════════════════════════════════════
# Waveform primitives (on bundle rows)
# ════════════════════════════════════════════════════════════════════════════

def shift_similarity(U: np.ndarray, V: np.ndarray, mask: np.ndarray, max_shift: int = MAX_SHIFT) -> float:
    """1 - |U-V| / max(|U|,|V|) on the valid channels, best over small time shifts. 1 = identical."""
    U, V = U[:, mask], V[:, mask]
    if U.size == 0:
        return 0.0
    T, best = U.shape[0], 0.0
    for s in range(-max_shift, max_shift + 1):
        u = U[max(0, s): T + min(0, s)]
        v = V[max(0, -s): T + min(0, -s)]
        scale = max(np.linalg.norm(u), np.linalg.norm(v))
        if scale > 1e-12:
            best = max(best, 1.0 - min(float(np.linalg.norm(u - v) / scale), 1.0))
    return best


def min_channel_similarity(U: np.ndarray, V: np.ndarray, mask: np.ndarray) -> float:
    """Same formula as neuron_track_system.WaveformSimilarity (worst channel), for the
    'link waveform similarity' panel the lab is used to reading."""
    sims = []
    for ch in np.flatnonzero(mask):
        u, v = U[:, ch], V[:, ch]
        scale = max(np.linalg.norm(u), np.linalg.norm(v))
        sims.append(1.0 if scale < 1e-12 else 1.0 - min(float(np.linalg.norm(u - v) / scale), 1.0))
    return float(min(sims)) if sims else 0.0


def _amplitude(W: np.ndarray, mask: np.ndarray) -> float:
    p2p = W.max(axis=0) - W.min(axis=0)
    return float(p2p[mask].max()) if mask.any() else float(p2p.max())


def _dominant_channel(W: np.ndarray, mask: np.ndarray) -> int:
    p2p = np.where(mask, W.max(axis=0) - W.min(axis=0), -1.0)
    order = np.argsort(p2p)[::-1]
    top, second = p2p[order[0]], max(p2p[order[1]], 0.0)
    return int(order[0]) if top > 0 and (top - second) / top >= PEAK_DOMINANCE else -1


# ════════════════════════════════════════════════════════════════════════════
# MERGE mode
# ════════════════════════════════════════════════════════════════════════════

def _nearest_units(units: List[str], other_blocks: List[int], block_of, k: int) -> List[str]:
    dist = [min(abs(block_of[u] - b) for b in other_blocks) for u in units]
    order = np.argsort(dist, kind="stable")[:k]
    return [units[i] for i in order]


def template_similarity(bundle, units_a: List[str], units_b: List[str]) -> float:
    """Mean waveform of each track's TEMPLATE_UNITS units nearest in time to the other
    track, compared with shift_similarity. Averaging a few blocks smooths sorting noise."""
    W, M, row, blk = bundle.units["waveform"], bundle.units["valid_mask"], bundle.row, bundle.block_of
    na = _nearest_units(units_a, [blk[u] for u in units_b], blk, TEMPLATE_UNITS)
    nb = _nearest_units(units_b, [blk[u] for u in units_a], blk, TEMPLATE_UNITS)
    ta = W[[row[u] for u in na]].mean(axis=0)
    tb = W[[row[u] for u in nb]].mean(axis=0)
    mask = M[row[na[0]]] & M[row[nb[0]]]
    return shift_similarity(ta, tb, mask)


def propose_merges(state, anchor: str, n: int = 4,
                   scorer: Callable = template_similarity) -> List[dict]:
    """Rank every other non-junk track on the tetrode as a merge partner for *anchor*.

    A candidate is left out when merging it (with the suggested choice for shared blocks)
    would add nothing: e.g. a single unit in a block the anchor already fills with a better
    unit. Merging that would only split the same unit off again as a new track.
    Pairs a person marked "not a match" (op_not_match) are left out too, and so are tracks
    sharing more than MAX_SHARED_BLOCKS blocks with the anchor.
    Candidates that share blocks carry 'resolve' (see suggest_resolve)."""
    b = state.bundle
    a_units = state.tracks[anchor]["units"]
    a_map = {b.block_of[u]: u for u in a_units}
    a_blocks = set(a_map)
    out = []
    for tid, t in state.tracks.items():
        if tid == anchor or t["status"] == "junk" or frozenset((anchor, tid)) in state.not_match:
            continue
        c_map = {b.block_of[u]: u for u in t["units"]}
        c_blocks = set(c_map)
        shared = sorted(a_blocks & c_blocks)
        if len(shared) > MAX_SHARED_BLOCKS:
            continue
        resolve = suggest_resolve(state, anchor, tid) if shared else {}
        if c_blocks <= a_blocks or a_blocks <= c_blocks:     # only then can a merge add nothing
            merged, _ = combine(a_map, c_map, {blk: r["choice"] for blk, r in resolve.items()})
            if adds_nothing(a_map, c_map, merged):
                continue
        sim = scorer(b, a_units, t["units"])
        gap = min(abs(x - y) for x in a_blocks for y in c_blocks)
        out.append({"track": tid, "similarity": round(sim, 4),
                    "score": round(sim - OVERLAP_PENALTY * len(shared), 4),
                    "shared_blocks": shared, "gap": int(gap), "length": len(t["units"]),
                    "status": t["status"], **({"resolve": resolve} if resolve else {})})
    out.sort(key=lambda d: -d["score"])
    return out[:n]


def suggest_resolve(state, keep: str, other: str) -> Dict[int, dict]:
    """For each block both tracks share: which unit fits the merged track's neighbouring
    blocks better? Returns {block: {'choice': 'keep'|'other', 'keep_fit', 'other_fit',
    'keep_unit', 'other_unit'}}."""
    b = state.bundle
    W, M, row = b.units["waveform"], b.units["valid_mask"], b.row
    kb = {b.block_of[u]: u for u in state.tracks[keep]["units"]}
    ob = {b.block_of[u]: u for u in state.tracks[other]["units"]}
    shared = sorted(set(kb) & set(ob))
    rest = [u for blk, u in {**ob, **kb}.items() if blk not in shared]
    out = {}
    for blk in shared:
        neigh = sorted(rest, key=lambda u: abs(b.block_of[u] - blk))[:2 * TEMPLATE_UNITS]
        fits = {}
        for side, u in (("keep", kb[blk]), ("other", ob[blk])):
            if not neigh:
                fits[side] = float("nan")
                continue
            tmpl = W[[row[x] for x in neigh]].mean(axis=0)
            fits[side] = shift_similarity(W[row[u]], tmpl, M[row[u]])
        choice = "other" if fits["other"] > fits["keep"] else "keep"
        out[blk] = {"choice": choice, "keep_unit": kb[blk], "other_unit": ob[blk],
                    "keep_fit": round(fits["keep"], 3), "other_fit": round(fits["other"], 3)}
    return out


# ════════════════════════════════════════════════════════════════════════════
# INSPECT mode
# ════════════════════════════════════════════════════════════════════════════

def track_flags(state, track: str) -> dict:
    """Per-unit fit, per-link similarity and a list of human-readable warnings."""
    b = state.bundle
    W, M, row, fr = b.units["waveform"], b.units["valid_mask"], b.row, b.units["fr"]
    us = state.tracks[track]["units"]
    rows = [row[u] for u in us]
    mask = M[rows[0]]
    n = len(us)
    # link similarity between consecutive units (the familiar plot_panels panel 8)
    link = [min_channel_similarity(W[rows[i]], W[rows[i + 1]], mask) for i in range(n - 1)]
    # unit fit: similarity to the mean of up to 3 neighbours on each side (itself excluded)
    fit = []
    for i in range(n):
        neigh = [rows[j] for j in range(max(0, i - 3), min(n, i + 4)) if j != i]
        fit.append(shift_similarity(W[rows[i]], W[neigh].mean(axis=0), mask) if neigh else 1.0)
    amp = [_amplitude(W[r], mask) for r in rows]
    dom = [_dominant_channel(W[r], mask) for r in rows]
    warnings = []
    if n > 1:
        med = float(np.median(fit))
        outliers = [us[i] for i in range(n) if fit[i] < UNIT_FIT_WARN and med - fit[i] > 0.15]
        if outliers:
            warnings.append({"kind": "outlier_units", "units": outliers,
                             "text": f"{len(outliers)} unit(s) unlike their neighbours"})
        dips = [b.block_of[us[i + 1]] for i in range(n - 1) if link[i] < EDGE_SIM_WARN]
        if dips:
            warnings.append({"kind": "waveform_dip", "blocks": dips,
                             "text": f"waveform similarity < {EDGE_SIM_WARN} at {len(dips)} link(s)"})
        jumps = [b.block_of[us[i + 1]] for i in range(n - 1)
                 if abs(np.log((amp[i] + 1e-9) / (amp[i + 1] + 1e-9))) > AMP_JUMP_WARN]
        if jumps:
            warnings.append({"kind": "amplitude_jump", "blocks": jumps,
                             "text": f"amplitude jump at {len(jumps)} link(s)"})
        frj = [b.block_of[us[i + 1]] for i in range(n - 1)
               if abs(np.log((fr[rows[i]] + 1e-3) / (fr[rows[i + 1]] + 1e-3))) > FR_JUMP_WARN]
        if frj:
            warnings.append({"kind": "fr_jump", "blocks": frj,
                             "text": f"firing-rate jump at {len(frj)} link(s)"})
        known = [d for d in dom if d >= 0]
        if len(set(known)) > 1:
            sw = [b.block_of[us[i + 1]] for i in range(n - 1)
                  if dom[i] >= 0 and dom[i + 1] >= 0 and dom[i] != dom[i + 1]]
            warnings.append({"kind": "peak_channel_switch", "blocks": sw,
                             "text": f"loudest channel changes ({sorted(set(known))})"})
    return {"track": track, "link_similarity": [round(x, 3) for x in link],
            "unit_fit": [round(x, 3) for x in fit], "warnings": warnings}
