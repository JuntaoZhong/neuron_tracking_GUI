# neuron_tracking_GUI

A browser tool for finishing longitudinal neuron tracks, one tetrode at a time.

`gen_neuron_track.ipynb` builds tracks automatically with deliberately strict settings, so its
tracks are rarely wrong but are often broken into pieces. This tool helps a person put the
pieces back together, and fix the few tracks that are wrong. It has two modes:

- **Merge mode.** One *base* track is shown with its 4 most likely merge candidates. You compare
  them and press **Enter** to merge, or **F** ("finish with track") when the base has no more partners.
- **Inspect mode.** Every track on the tetrode is one row with all 8 panels, the ones with the
  most warnings first.
  Open a track to **eject** one wrong unit, **split** it, mark it **finished** or **junk**, or
  **trust** it.

Every click is saved immediately, and every edit can be undone.

You don't need musclebeachtools, the raw `.npy` sorting files, or access to HlabShare. The
session `.pkl` file is all you need.

---

## Install (Mac, Windows or Linux)

You need Python 3.10 or newer. Pick **one** of the two options below.

**Option A: conda**

```bash
git clone https://github.com/JuntaoZhong/neuron_tracking_GUI.git
cd neuron_tracking_GUI
conda env create -f environment.yml
conda activate neurontrack
```

**Option B: plain Python**

```bash
git clone https://github.com/JuntaoZhong/neuron_tracking_GUI.git
cd neuron_tracking_GUI
python -m venv .venv
```

Then activate the environment:

- Windows: `.venv\Scripts\activate`
- Mac / Linux: `source .venv/bin/activate`

Then install:

```bash
pip install -e .
```

To check that it worked, run `neurontrack --help`. It should print the usage text.

---

## Use it

```bash
neurontrack path/to/RCC00042_session_ladder.pkl
```

The first time, this converts the `.pkl` into a folder next to it called
`RCC00042_session_ladder_gui/`. That folder is your **bundle**, and your work lives there. After
the conversion, the browser opens at http://127.0.0.1:8010. Next time, run the same command, or
point it at the bundle folder; you will continue where you left off.

Stop the server with **Ctrl+C**. Nothing is lost, because every edit is already saved.

If `neurontrack` is not found, use `python -m neuron_tracking_gui <path>` instead.

### Suggested workflow for one tetrode

1. Pick a tetrode in the bar at the top, or press `[` / `]` to move between tetrodes.
2. Work in **Merge** mode.
   - The base is the longest track you haven't finished. "Spans blocks 1–20, with a unit in 14
     of them" means 6 blocks in that range have no unit yet. Press `←` / `→` to step to the
     previous / next unreviewed track, for example to come back to one later. To open a finished
     track, pick it in the track list at the top right.
   - Candidate 1 is shown in full on the left; candidates 2–4 are the small previews on the
     right. Press `1`–`4` (or click) to show another one in full. Each is shown already merged
     with the base: blue units are the base's and yellow units are the candidate's. In the
     link-similarity panel, grey is the base's own links and yellow is the candidate's own
     links plus the new links the merge would create.
   - The waveforms should overlay, and firing rate and amplitude should continue smoothly. If
     so, press **Enter** to merge.
   - If you are sure a candidate is a different neuron, press **R** ("reject match"). That pair
     is never suggested again, and the next candidate moves up. This is saved like any edit,
     so **Z** undoes it.
   - If no candidate fits, press **F** ("finish with track"). This marks the base finished
     and moves on to the next one.
   - If the base is not a usable neuron (noise, multi-unit), press **J** (junk). Nothing is
     deleted: the track stays in the export, marked junk, and is no longer suggested.
3. When every track is done, switch to **Inspect** mode (`I`).
   - Each track is one row: its buttons, its warnings, the 8 panels, and a unit strip.
     Tracks with warnings come first (or, with **sort by: most units**, the longest tracks);
     junk tracks always come last, in red. The order stays put while
     you work; a piece you split off appears right under the track it came from.
   - The row with the blue outline is the one the keys act on. Move with `↑`/`↓`, or click a
     row. Pick a unit with `←`/`→` or by clicking its block in the unit strip.
   - To remove a single wrong unit, press **E** (eject).
   - If the track is two neurons joined together, press **X** to split it before the selected
     block. The second half becomes its own track, which you can then merge elsewhere in
     Merge mode (press `M` on it).
   - **F** marks the track finished, **J** marks it junk; both then move on to the next row.
     The current choice is filled in ("finished ✓", "junk ✓"). Press it again to take the track
     back to unreviewed.
   - **T** trusts the track, or takes the trust away (see below). Only Inspect mode can do this.
4. Press **Z** to undo the last edit on this tetrode. You can undo as many times as you like.

**Finding a track by id.** To check tracks your analysis flagged, type their ids in the
**find track** box at the top (press `/` to jump there) and press Enter: `2330, 446, 221`.
Commas or spaces both work, and a unit key such as `b008_c003` finds the track that holds that
unit, and an import-time name such as `orphan_b020_c089` finds the track it became. One hit opens straight away; several give a list with each track's tetrode. Click one to
open its tetrode in Inspect mode with that row on top, outlined. A track you searched for stays
shown even if a filter (single-unit, hide finished) would hide it. If an id was merged or split
away in the GUI, the list shows the tracks that now hold its units.

The ids are the session's own `track_id`s, so they match an analysis only if it read the same
`.pkl` the bundle was imported from (or an export of this bundle).

**Status and trust.** Every track has two separate things:

| | values | meaning |
|---|---|---|
| status | unreviewed · finished · junk | Where a person is with the track. *Finished* = no more partners to merge. Every track starts unreviewed. |
| trusted | yes / no | `trusted_interior` in `neuron_track_system`: when you later link more sessions (baseline, prey capture), `link()` keeps a trusted track together instead of re-linking it. Imported from the session; set or cleared in Inspect mode with **T**. |

Any edit that changes a track's units (merge, split, eject) clears its trust, because the track
you trusted no longer exists: check it in Inspect mode and trust it again.

**Shared blocks.** Sometimes both tracks being merged have a unit in the same block. A track
can only hold one unit per block, so the GUI asks which unit to keep and pre-selects the one
that fits the neighbouring blocks better. The other unit becomes its own track, so nothing is
ever lost. Tracks that share **more than 2** blocks with the base are never proposed: they are
two neurons recorded at the same time.

### What the numbers mean

| shown | meaning |
|---|---|
| candidate sim | Waveform similarity of the two tracks, not a probability: use it to order candidates, then judge the plots. Each track's 3 units closest in time to the other track are averaged and compared; 1 = identical. Candidates are ranked by sim minus 0.1 per shared block, so a candidate with shared blocks can sit below one with a lower sim. On ground-truth animals the right partner was in the top 4 about 96% of the time and ranked first about 75% of the time. |
| link waveform similarity | Similarity of each pair of neighbouring units in the track, computed the same way as `WaveformSimilarity` in `neuron_track_system.py`. The red line is 0.7, the threshold used by the notebook. |
| unit fit (inspect strip) | How much a unit looks like its neighbours in the track (its waveform vs. the mean of up to 3 units on each side). Green ≥ 0.8, yellow ≥ 0.6, bright orange below: the same orange as the "unit(s) unlike their neighbours" warning. A blue outline marks the selected unit. |

### Splitting the work between several people

Each tetrode has its own save file, `bundle/journal/tetrode_05.jsonl`, so several people can work on
different tetrodes at the same time.

1. Give everyone a copy of the bundle folder.
2. Agree who does which tetrodes. **Never have two people work on the same tetrode.**
3. When everyone is done, copy each person's `journal/tetrode_xx.jsonl` files back into the main
   bundle's `journal/` folder.

### Getting the tracks out

Use the **export** button, or run:

```bash
neurontrack export path/to/RCC00042_session_ladder_gui
```

This writes four files:

- **`RCC00042_session_ladder_<time>.pkl`**, saved **next to the `RCC00042_session_ladder.pkl` you
  imported** (in the bundle's `exports/` folder if that folder doesn't exist on this computer):
  the curated session. It is a normal
  `TrackingSession`, so your analysis scripts load it as before:

  ```python
  session = TrackingSession.load_session("RCC00042_session_ladder_<time>.pkl")
  ```

  Only the tracks are new. Blocks, records, the pairwise cache and the config are written back
  exactly as they were in the original pickle, so you can keep adding things to the session
  (e.g. spike times) later. The original `.pkl` is never changed.
- in the bundle's `exports/` folder:
  - a `.csv`: one row per track and one column per block's `.npy` file, with `clust_idx`
    values in the cells. This is the same layout the notebook exports.
  - a `.json` with the same tracks.
  - a `.txt` validation report. It checks that every unit is in exactly one track, that no
    track has two units in one block, and that no track spans two tetrodes.

Writing the `.pkl` does not need `neuron_track_system.py`: the GUI keeps a copy of the
imported pickle in the bundle (`source_session.pkl`) and only replaces its tracks. So the
export also works on a bundle copied to an undergrad's laptop.

In the curated session:

- `trusted_interior` is the GUI's *trusted* flag. `trusted_start` / `trusted_end` are not edited
  in the GUI: a trusted track whose units are exactly as imported keeps the values it had, and
  every other track gets False.
- `session.finished_track_ids` and `session.junk_track_ids` list the finished and junk tracks.
  Junk tracks are kept, so every unit is still in exactly one track.
- Every track keeps the id the GUI shows. A track made by an edit (split, eject, or the unit
  left over when a merge shares a block) gets the next free id of the whole session right away,
  e.g. Track 2377, so you can note it down and find it in your analysis later. Bundles made
  before this change had names like `new6`; opening one renames them once (your old
  `tracks.json` and journals are copied to a `backup_<time>/` folder in the bundle first).

Tested by loading the exported `.pkl` with the real `neuron_track_system` on RCC00042 and
RCC00052: with no edits, every record, every cached pair and every track is identical to the
original (except a track that spans two tetrodes, which is split by design; see the import
report), and after edits `check_integrity()` is clean.

If you already have a session open in a notebook, `apply_to_session(session, "<export>.json")`
from `neuron_tracking_gui.export` does the same replacement in memory.

---

## For developers

The whole data model fits in one sentence: **every unit has exactly one track label.** The
current state is the starting tracks plus every edit in the journal, replayed in order.

| file | what it does |
|---|---|
| `importer.py` | Converts `.pkl` to a bundle. It reads the pickle without importing `neuron_track_system`, so later changes to that file can't break an old session. Units in no track and tracks that span two tetrodes are fixed here (the new tracks get the session's next free ids) and listed in `meta.json`. |
| `state.py` | `Bundle` (read-only data) and `TetrodeState` (tracks, journal, undo). The edits (`merge`, `split`, `eject`, `set_status`, `not_match`) are small functions registered with `@op`. |
| `scoring.py` | Merge proposals (`propose_merges`), the shared-block suggestion (`suggest_resolve`), and the inspect-mode warnings (`track_flags`). |
| `export.py` | JSON, CSV and validation report, plus `apply_to_session`. |
| `gui/server.py` | FastAPI app; all endpoints are listed in its docstring. |
| `gui/static/` | `app.js` (UI logic), `plots.js` (canvas plots, including the 8 `plot_panels` panels), `index.html`, `style.css`. No build step. |

To extend it:

- **A new edit:** write `@op def op_<name>(st, ...)` in `state.py`. Saving, replay and undo work
  automatically. Then add a button that calls `edit('<name>', {...})` in `app.js`.
- **A new merge score:** write a function with the signature of `template_similarity` and pass
  it as `scorer=` to `propose_merges`.
- **A new warning:** add a few lines to `track_flags` in `scoring.py`. It shows up as a chip
  automatically.
- **A new panel:** add a canvas in `trackPanels` (`plots.js`). Per-unit data comes from
  `/api/tetrode/{t}/units`.

To run the tests:

```bash
pip install -e ".[dev]"
pytest
```

The tests use synthetic data only, so no lab files are needed.
