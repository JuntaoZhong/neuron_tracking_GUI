// neuron tracking GUI — one tetrode at a time, two modes:
//   MERGE   : a base track (S.anchor in the code) + its 4 most likely merge candidates;
//             Enter merges the one shown in full
//   INSPECT : every track as a tile, worst-looking first; open one to split / eject / finish /
//             trust it. A track has a status (unreviewed | finished | junk) and, separately,
//             a trusted flag (trusted_interior in neuron_track_system), set in inspect mode only.
// Every edit is a POST to /api/tetrode/{t}/op and is saved on the server immediately.
import { COL, viridis, trackPanels, snippetPanels, presence } from './plots.js';

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const S = {
  meta: null, tet: null, units: {}, tracks: [], byId: {}, summaries: {}, canUndo: false,
  mode: localStorage.getItem('nt.mode') || 'merge',
  anchor: null, cands: [], sel: 0, choices: {}, colorByBlock: false,
  flags: null, focus: null, order: null, selUnit: null, busy: false,
  found: [], pinned: new Set(),          // search results; tracks shown in Inspect even if filtered out
};

// ───────────────────────────────────────────────────────────── server calls
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `${r.status} ${r.statusText}`);
  return j;
}
const post = (p, body) => api(p, { method: 'POST', body: JSON.stringify(body || {}) });

function status(msg, kind = '') { const el = $('#status'); el.textContent = msg; el.className = kind; }

async function guarded(fn) {             // one request at a time; errors go to the status bar
  if (S.busy) return;
  S.busy = true; document.body.style.cursor = 'progress';
  try { await fn(); } catch (e) { status(e.message, 'err'); console.error(e); }
  finally { S.busy = false; document.body.style.cursor = ''; }
}

async function edit(op, args, message) {
  const r = await post(`/api/tetrode/${S.tet}/op`, { op, args });
  setTracks(r);
  status(message || `${op} done`, 'ok');
  return r.result;
}

// ───────────────────────────────────────────────────────────── data helpers
const nBlocks = () => S.meta.blocks.length;
const unit = (k, extra = {}) => ({ key: k, ...S.units[S.tet][k], ...extra });
const tr = (id) => S.byId[id];
const span = (t) => `blk ${t.blocks[0]}–${t.blocks[t.blocks.length - 1]}`;
const chip = (st) => `<span class="chip ${st}">${st}</span>`;
const trustChip = (t) => (t && t.trusted ? '<span class="chip trusted" title="trusted_interior: kept together when more sessions are linked">trusted</span>' : '');

function setTracks(p) {
  S.tracks = p.tracks;
  S.byId = Object.fromEntries(p.tracks.map((t) => [t.id, t]));
  S.summaries[p.tetrode] = p.summary;
  S.canUndo = p.can_undo;
  if (p.replay_errors && p.replay_errors.length) status(`journal warning: ${p.replay_errors[0]}`, 'err');
  renderRail(); renderProgress();
}

// ───────────────────────────────────────────────────────────── chrome
function renderRail() {
  $('#rail').innerHTML = S.meta.tetrodes.map((x) => {
    const s = S.summaries[x.tetrode] || x;
    const open = s.n_tracks - s.junk;
    return `<button class="tet ${x.tetrode === S.tet ? 'on' : ''}" data-t="${x.tetrode}"
      title="tetrode ${x.tetrode}: ${s.finished} of ${open} tracks finished">
      <b>tetrode ${x.tetrode}</b>
      <div class="cnt"><span>${s.finished}/${open}</span><i class="${s.finished >= open ? 'done' : ''}"></i></div></button>`;
  }).join('');
  const on = $('#rail .tet.on');
  if (on) on.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

function renderProgress() {
  const s = S.summaries[S.tet];
  if (!s) return;
  $('#progress').innerHTML = `
    <div class="stat good"><b>${s.finished}</b><span>finished</span></div>
    <div class="stat hot"><b>${s.unreviewed}</b><span>unreviewed</span></div>
    <div class="stat urgent"><b>${s.junk}</b><span>junk</span></div>
    <div class="stat trust"><b>${s.trusted}</b><span>trusted</span></div>
    <div class="stat"><b>${s.n_edits}</b><span>edits</span></div>`;
  $('#undoBtn').disabled = !S.canUndo;
}

function renderHints() {
  $('#hints').innerHTML = S.mode === 'merge'
    ? '<kbd>1</kbd>–<kbd>4</kbd> show candidate in full · <kbd>←</kbd><kbd>→</kbd> previous / next unreviewed base · <kbd>Enter</kbd> merge · <kbd>R</kbd> reject match · <kbd>F</kbd> finish with track · <kbd>J</kbd> junk · <kbd>B</kbd> colour · <kbd>Z</kbd> undo · <kbd>[</kbd><kbd>]</kbd> tetrode · <kbd>/</kbd> find track'
    : '<kbd>↑</kbd><kbd>↓</kbd> track · <kbd>←</kbd><kbd>→</kbd> unit · <kbd>F</kbd> finish · <kbd>J</kbd> junk · <kbd>T</kbd> trust (press again to undo) · <kbd>M</kbd> find merges · <kbd>E</kbd> eject · <kbd>X</kbd> split · <kbd>Z</kbd> undo · <kbd>[</kbd><kbd>]</kbd> tetrode · <kbd>/</kbd> find track';
}

function setMode(m) {
  S.mode = m; localStorage.setItem('nt.mode', m);
  document.querySelectorAll('.mode').forEach((b) => b.classList.toggle('on', b.dataset.mode === m));
  $('#mergeView').hidden = m !== 'merge';
  $('#inspectView').hidden = m !== 'inspect';
  renderHints();
  return refreshView();
}

async function selectTetrode(t) {
  S.tet = t; localStorage.setItem(`nt.tet.${S.meta.bundle}`, t);
  S.anchor = null; S.flags = null; S.focus = null; S.order = null; S.selUnit = null;
  if (!S.units[t]) S.units[t] = await api(`/api/tetrode/${t}/units`);
  setTracks(await api(`/api/tetrode/${t}/tracks`));
  status(`tetrode ${t}: ${S.tracks.length} tracks`);
  await refreshView();
}

async function refreshView(keepOrder = false) {
  if (S.tet == null) return;
  if (S.mode === 'merge') await loadProposals();
  else { S.flags = await api(`/api/tetrode/${S.tet}/flags`); renderInspect(!keepOrder); }
}

// ═══════════════════════════════════════════════════════════ MERGE MODE
function pickAnchor() {
  const a = S.anchor && tr(S.anchor);
  if (a && a.status !== 'junk') return;
  const next = S.tracks.find((t) => t.status === 'unreviewed');
  S.anchor = next ? next.id : null;
}

async function loadProposals() {
  pickAnchor();
  if (!S.anchor) { S.cands = []; renderMerge(); return; }
  const p = await api(`/api/tetrode/${S.tet}/proposals?anchor=${encodeURIComponent(S.anchor)}`);
  S.cands = p.candidates; S.sel = 0; S.choices = {};
  for (const c of S.cands) {                // default overlap choices = server's suggestion
    S.choices[c.track] = {};
    for (const [b, r] of Object.entries(c.resolve || {})) S.choices[c.track][b] = r.choice === 'other' ? 'cand' : 'anchor';
  }
  renderMerge();
}

// the units that merging candidate i would produce, tagged with where they come from
function previewUnits(i = S.sel) {
  const a = tr(S.anchor), c = S.cands[i] && tr(S.cands[i].track);
  const keys = [];
  const aBlocks = new Map(a.units.map((k, i) => [a.blocks[i], k]));
  if (!c) return a.units.map((k) => ({ k, src: 'a' }));
  const cBlocks = new Map(c.units.map((k, i) => [c.blocks[i], k]));
  const ch = S.choices[c.id] || {};
  for (const [b, k] of aBlocks) if (!cBlocks.has(b) || ch[b] !== 'cand') keys.push({ k, src: 'a' });
  for (const [b, k] of cBlocks) if (!aBlocks.has(b) || ch[b] === 'cand') keys.push({ k, src: 'c' });
  return keys;
}

function renderMerge() {
  const a = S.anchor && tr(S.anchor);
  $('#mergeEmpty').hidden = !!a;
  $('#candBlock').hidden = !a;
  $('#othersCol').hidden = !a;
  for (const id of ['#doneBtn', '#junkBtn']) $(id).disabled = !a;
  const left = S.tracks.filter((t) => t.status === 'unreviewed').length;
  renderAnchorPick();
  if (!a) {
    $('#anchorTitle').innerHTML = '<span class="lbl">Base:</span> —';
    $('#anchorSub').innerHTML = '';
    $('#mergeEmpty').innerHTML = 'Every track on this tetrode is finished or junk. Check it in <b>Inspect</b> mode (I), then move on with <kbd>]</kbd>.';
    return;
  }
  const first = a.blocks[0], last = a.blocks[a.blocks.length - 1];
  $('#anchorTitle').innerHTML = `<span class="lbl">Base:</span> Track ${esc(a.id)} ${chip(a.status)} ${trustChip(a)}`;
  $('#anchorSub').innerHTML = `<span>spans blocks ${first}–${last}, with a unit in ${a.units.length} of them</span>
    <span class="mono">${left} unreviewed left on tetrode ${S.tet}</span>`;

  // preview of the merged track
  const c = S.cands[S.sel];
  $('#previewTitle').innerHTML = c ? candTitle(S.sel) : `Track ${esc(a.id)} <span class="dim">(no candidates left on this tetrode)</span>`;
  $('#previewMeta').innerHTML = c ? candMeta(c) : '';
  candPresence($('#mainPres'), c);
  $('#mergeBtn').disabled = !c;
  $('#notMatchBtn').disabled = !c;
  renderConflict(a, c);
  const { units, series, chains } = mergedUnits(S.sel);
  trackPanels($('#mergePanels'), units, series, { nBlocks: nBlocks(), isiEdges: S.meta.isi_bin_edges_ms, chains });
  renderOthers();
}

// units of a merge preview, coloured base blue / candidate orange (or by block),
// plus the two tracks as they are now (chains), for the link-similarity panel
function mergedUnits(i) {
  const pu = previewUnits(i);
  const units = pu.map(({ k, src }) => {
    const u = unit(k, { src });
    u.color = S.colorByBlock ? viridis(u.block / Math.max(1, nBlocks() - 1)) : (src === 'a' ? COL.anchor : COL.cand);
    return u;
  });
  const series = [{ color: COL.anchor, keys: pu.filter((x) => x.src === 'a').map((x) => x.k) },
    { color: COL.cand, keys: pu.filter((x) => x.src === 'c').map((x) => x.k) }];
  const c = S.cands[i] && tr(S.cands[i].track);
  const chains = [{ units: tr(S.anchor).units.map((k) => unit(k)), color: COL.link }];
  if (c) chains.push({ units: c.units.map((k) => unit(k)), color: COL.cand });
  return { units, series, chains };
}

// "[1] candidate 1 (sim 0.78): Track 46 + 454"; [1] is the key that shows it in full.
// sim = waveform similarity of the two tracks. Candidates are ranked by sim − 0.1 per shared
// block, so one with shared blocks can sit below a candidate with a lower sim.
function candTitle(i) {
  const c = S.cands[i];
  return `<span><kbd>${i + 1}</kbd> candidate ${i + 1}
    <span class="score" title="waveform similarity of the two tracks (1 = identical). Candidates are ranked by sim − 0.1 per shared block. Not a probability.">(sim ${c.similarity.toFixed(2)})</span>:
    Track ${esc(S.anchor)} + ${esc(c.track)}</span>${c.status !== 'unreviewed' ? ' ' + chip(c.status) : ''} ${trustChip(tr(c.track))}`;
}

function candMeta(c) {
  const shared = c.shared_blocks.length ? ` · <span class="warnc">${c.shared_blocks.length} shared blk</span>` : '';
  return `track ${esc(c.track)}: ${c.length} unit${c.length > 1 ? 's' : ''} · gap ${c.gap}${shared}`;
}

// one cell per block: blue = anchor, orange = candidate, red = both have a unit there
function candPresence(canvas, c) {
  const a = tr(S.anchor), ct = c && tr(c.track), cells = {}, marks = {};
  a.blocks.forEach((b) => { cells[b] = COL.anchor; });
  if (ct) ct.blocks.forEach((b) => { cells[b] = cells[b] ? COL.bad : COL.cand; if (a.blocks.includes(b)) marks[b] = COL.bad; });
  presence(canvas, nBlocks(), cells, marks);
}

// the candidates not shown on the left, as 4-panel snippets (2 biggest channels, ISI, link similarity)
function renderOthers() {
  const idx = [0, 1, 2, 3].filter((i) => i !== S.sel && S.cands[i]);
  $('#others').innerHTML = idx.length ? idx.map((i) => `<div class="snip ${S.cands[i].score < 0.6 ? 'weak' : ''}" data-i="${i}">
      <div class="snip-head">${candTitle(i)}</div>
      <div class="snip-meta mono dim">${candMeta(S.cands[i])}</div>
      <canvas class="pres"></canvas>
      <div class="snip-panels"></div></div>`).join('') : '<div class="dim">no other candidates</div>';
  document.querySelectorAll('.snip').forEach((el) => {
    const i = +el.dataset.i;
    candPresence(el.querySelector('canvas.pres'), S.cands[i]);
    const m = mergedUnits(i);
    snippetPanels(el.querySelector('.snip-panels'), m.units, { nBlocks: nBlocks(), isiEdges: S.meta.isi_bin_edges_ms, chains: m.chains });
    el.onclick = () => { S.sel = i; renderMerge(); };
  });
}

function renderConflict(a, c) {
  if (!c || !c.shared_blocks.length) { $('#conflict').innerHTML = ''; return; }
  const rows = c.shared_blocks.map((b) => {
    const r = c.resolve[b], pick = S.choices[c.track][b];
    const opt = (side, unitKey, fit, label) => `<label><input type="radio" name="r${b}" value="${side}" ${pick === side ? 'checked' : ''}>
      ${label} <span class="mono">${esc(unitKey)}</span> <span class="dim">fit ${fit == null ? '—' : fit.toFixed(2)}</span></label>`;
    return `<tr><th>block ${b}</th><td>${opt('anchor', r.keep_unit, r.keep_fit, 'keep base\'s')}</td>
      <td>${opt('cand', r.other_unit, r.other_fit, 'take candidate\'s')}</td></tr>`;
  }).join('');
  $('#conflict').innerHTML = `<div class="eyebrow">both tracks have a unit in these blocks — only one can stay; the other becomes its own track (pre-selected: better fit to neighbouring blocks)</div><table>${rows}</table>`;
  $('#conflict').querySelectorAll('input').forEach((el) => {
    el.onchange = () => { S.choices[c.track][el.name.slice(1)] = el.value; renderMerge(); };
  });
}

function renderAnchorPick() {
  const opts = S.tracks.filter((t) => t.status !== 'junk').map((t) =>
    `<option value="${esc(t.id)}" ${t.id === S.anchor ? 'selected' : ''}>${t.status === 'finished' ? '✓ ' : ''}${esc(t.id)} · ${t.units.length} units</option>`);
  $('#anchorPick').innerHTML = '<option value="">jump to track…</option>' + opts.join('');
}

async function doMerge() {
  const a = tr(S.anchor), c = S.cands[S.sel] && tr(S.cands[S.sel].track);
  if (!a || !c) return;
  // the surviving id: a finished track beats an unreviewed one, then a trusted one, then the longer
  const rank = (t) => [t.status === 'finished' ? 1 : 0, t.trusted ? 1 : 0, t.units.length];
  const ra = rank(a), rc = rank(c);
  const keepCand = rc[0] !== ra[0] ? rc[0] > ra[0] : rc[1] !== ra[1] ? rc[1] > ra[1] : rc[2] > ra[2];
  const keep = keepCand ? c : a, other = keepCand ? a : c;
  const lostTrust = keep.trusted || other.trusted;
  const resolve = {};
  for (const [b, side] of Object.entries(S.choices[c.id] || {})) {
    resolve[b] = (side === 'anchor') === (keep === a) ? 'keep' : 'other';
  }
  const r = await edit('merge', { keep: keep.id, other: other.id, resolve },
    `merged track ${other.id} into ${keep.id}`);
  let msg = `merged track ${other.id} into ${keep.id}`;
  if (r.new_tracks.length) msg += `; ${r.new_tracks.length} unit(s) from shared blocks moved to new track(s) ${r.new_tracks.join(', ')}`;
  if (lostTrust) msg += `; track ${keep.id} is no longer trusted (its units changed): trust it again in Inspect mode`;
  status(msg, 'ok');
  S.anchor = keep.id;
  await loadProposals();
}

async function notMatch() {
  const c = S.cands[S.sel];
  if (!S.anchor || !c) return;
  await edit('not_match', { a: S.anchor, b: c.track },
    `rejected track ${c.track} as a match for ${S.anchor}; it won't be suggested again (Z to undo)`);
  await loadProposals();
}

// ← / →: previous / next *unreviewed* base track, longest first (the order of the track list
// at the top right). Finished and junk tracks are only reachable through that list.
async function stepBase(d) {
  const list = S.tracks.filter((t) => t.status === 'unreviewed' || t.id === S.anchor);
  const i = list.findIndex((t) => t.id === S.anchor);
  const next = list[i + d];
  if (!next) { status(d > 0 ? 'no more unreviewed tracks after this one' : 'no unreviewed tracks before this one'); return; }
  S.anchor = next.id;
  await loadProposals();
}

async function anchorStatus(st, msg) {
  if (!S.anchor) return;
  const id = S.anchor;
  await edit('set_status', { track: id, status: st }, `track ${id}: ${msg}`);
  S.anchor = null;
  await loadProposals();
}

// ═══════════════════════════════════════════════════════════ INSPECT MODE
// One row per track: a header (title, chips, every action as one line of buttons), its
// warnings, the 8 panels side by side, and a unit strip to pick a unit for eject / split.
// One row is focused (blue outline): the keys act on it, ↑/↓ move the focus.
// Panels are drawn only when a row scrolls near the screen (a tetrode can have 100+ tracks).
// The row order is fixed when you open the tetrode (most warnings first, junk last) and is
// kept while you edit, so rows don't jump around; pieces split off appear under their source.

const ACTIONS = [
  // finish / junk / trust are toggles: press again to undo that choice (status back to unreviewed)
  ['finished', 'finish', 'finish with track', 'F', 'this track is done: no more partners. Press again to make it unreviewed'],
  ['junk', 'danger', 'junk', 'J', 'not a usable neuron (noise / multi-unit). Nothing is deleted. Press again to make it unreviewed'],
  ['trust', 'trust', 'trust', 'T', 'trusted_interior: link() keeps this track together when you join more sessions'],
  ['merges', 'blue', 'find merges', 'M', 'open this track in merge mode'],
  ['eject', 'reject', 'eject unit', 'E', 'take the selected unit out; it becomes its own track'],
  ['split', 'reject', 'split before unit', 'X', 'the selected unit and everything after it become a new track'],
];

let rowObserver = null;

function inspectOrder(resort) {
  const showS = $('#showSingles').checked, hideF = $('#hideFinished').checked;
  const warnN = (t) => (S.flags[t.id] ? S.flags[t.id].warnings.length : 0);
  const byUnits = $('#sortBy').value === 'units';
  if (resort || !S.order) {
    S.order = S.tracks
      .filter((t) => S.pinned.has(t.id) || ((showS || t.units.length > 1) && !(hideF && t.status === 'finished')))
      // junk always last; then by the chosen key (most warnings, or most units), the other as tie-break
      .sort((x, y) => (x.status === 'junk') - (y.status === 'junk') || (byUnits
        ? y.units.length - x.units.length || warnN(y) - warnN(x)
        : warnN(y) - warnN(x) || y.units.length - x.units.length))
      .map((t) => t.id);
  } else {
    S.order = S.order.filter((id) => S.byId[id]);          // keep the order; drop tracks that are gone
    for (const id of S.pinned) if (S.byId[id] && !S.order.includes(id)) S.order.unshift(id);
  }
}

function renderInspect(resort = false) {
  inspectOrder(resort);
  if (S.focus && !S.byId[S.focus]) S.focus = null;
  if (!S.focus && S.order.length) S.focus = S.order[0];
  $('#inspectCount').textContent = `${S.order.length} of ${S.tracks.length} tracks · ${$('#sortBy').value === 'units' ? 'most units' : 'most warnings'} first, junk last`;
  $('#rows').innerHTML = S.order.map(rowHtml).join('') || '<div class="empty">no tracks to show</div>';
  if (rowObserver) rowObserver.disconnect();
  rowObserver = new IntersectionObserver((entries) => {
    for (const en of entries) if (en.isIntersecting) { drawRow(en.target.dataset.id); rowObserver.unobserve(en.target); }
  }, { root: $('#main'), rootMargin: '600px 0px' });
  document.querySelectorAll('#rows .irow').forEach((el) => rowObserver.observe(el));
  renderHints();
}

function rowHtml(id) {
  const t = tr(id), f = S.flags[id];
  const w = (f?.warnings || []).map((x) => {
    const blocks = x.blocks || (x.units || []).map((u) => S.units[S.tet][u].block);
    const cls = x.kind === 'outlier_units' ? 'outlier' : 'warn';
    return `<span class="chip ${cls}">${esc(x.text)}${blocks.length ? ` · blk ${blocks.slice(0, 8).join(', ')}` : ''}</span>`;
  }).join('')
    || '<span class="chip finished">no warnings</span>';
  const btns = ACTIONS.map(([act, cls, label, key, tip]) => {
    const on = act === t.status || (act === 'trust' && t.trusted);
    const text = !on ? label : { trust: 'trusted ✓', finished: 'finished ✓', junk: 'junk ✓' }[act] || label;
    return `<button class="tbtn ${cls} ${on ? 'on' : ''}" data-act="${act}" title="${tip} (${key})">${text} <kbd>${key}</kbd></button>`;
  }).join('');
  return `<div class="irow ${t.status} ${id === S.focus ? 'focus' : ''}" data-id="${esc(id)}">
    <div class="rowhead">
      <div class="rowtitle">Track ${esc(id)} ${chip(t.status)} ${trustChip(t)}
        <span class="dim mono">${t.units.length} unit${t.units.length > 1 ? 's' : ''} · ${span(t)}</span></div>
      <div class="rowbtns">${btns}</div>
    </div>
    <div class="panels panels8" data-built="8">${'<div class="panel"><canvas></canvas></div>'.repeat(8)}</div>
    <div class="warns">${w}<span class="uinfo mono"></span></div>
    <div class="unitline">
      <span class="eyebrow" title="one cell per block; colour = how well the unit fits its neighbours (green ≥ 0.8, yellow ≥ 0.6, orange below = unlike its neighbours)">units</span>
      <canvas class="ustrip"></canvas>
    </div>
  </div>`;
}

const rowEl = (id) => document.querySelector(`#rows .irow[data-id="${CSS.escape(id)}"]`);

function drawRow(id) {
  const el = rowEl(id), t = tr(id);
  if (!el || !t) return;
  if (id === S.focus && S.selUnit && !t.units.includes(S.selUnit)) S.selUnit = null;   // e.g. just ejected
  const sel = id === S.focus ? S.selUnit : null;
  const nb = Math.max(1, nBlocks() - 1);
  const units = t.units.map((k) => { const u = unit(k, { src: 'a' }); u.color = viridis(u.block / nb); return u; });
  trackPanels(el.querySelector('.panels8'), units, [{ color: '#9aa5b5', keys: t.units }],
    { nBlocks: nBlocks(), isiEdges: S.meta.isi_bin_edges_ms, hilite: sel });
  const [cells, marks] = fitCells(t);
  if (sel) marks[S.units[S.tet][sel].block] = COL.anchor;
  presence(el.querySelector('.ustrip'), nBlocks(), cells, marks);
  const i = t.units.indexOf(sel), f = S.flags[id];
  el.querySelector('.uinfo').textContent = sel
    ? `${sel} · block ${t.blocks[i]} · clust ${S.units[S.tet][sel].clust} · FR ${S.units[S.tet][sel].fr.toFixed(2)} Hz · fit ${f ? f.unit_fit[i].toFixed(2) : '—'}`
    : (id === S.focus ? 'click a block, or ← →, to pick a unit' : '');
  el.querySelector('[data-act="eject"]').disabled = !sel || t.units.length < 2;
  el.querySelector('[data-act="split"]').disabled = !sel || i <= 0;
}

// unit strip colours: green = fits its neighbours, yellow = so-so, bright orange = poor fit
// (the same orange as the "unlike their neighbours" warning; red is kept for junk / conflicts)
const OUTLIER = '#ff8c1a';
function fitColor(f) { return f == null ? '#7f8a9b' : f >= 0.8 ? COL.good : f >= 0.6 ? COL.warn : OUTLIER; }

function fitCells(t) {
  const f = S.flags[t.id], cells = {}, marks = {};
  t.units.forEach((k, i) => { cells[t.blocks[i]] = fitColor(f ? f.unit_fit[i] : null); });
  return [cells, marks];
}

function setFocus(id, scroll = true) {
  if (!id || !S.byId[id]) return;
  const prev = S.focus;
  if (prev !== id) {
    S.focus = id;
    const outl = (S.flags[id]?.warnings.find((w) => w.kind === 'outlier_units') || {}).units || [];
    S.selUnit = outl[0] || null;                       // start on the most suspicious unit
  }
  for (const x of [prev, id]) {
    const el = x && rowEl(x);
    if (el) { el.classList.toggle('focus', x === id); drawRow(x); }
  }
  if (scroll) rowEl(id)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function moveFocus(d) {
  const i = S.order.indexOf(S.focus);
  const next = S.order[Math.min(S.order.length - 1, Math.max(0, i + d))];
  if (next) setFocus(next);
}

function moveSel(d) {
  const t = tr(S.focus);
  if (!t) return;
  let i = t.units.indexOf(S.selUnit);
  i = i < 0 ? (d > 0 ? 0 : t.units.length - 1) : Math.min(t.units.length - 1, Math.max(0, i + d));
  S.selUnit = t.units[i]; drawRow(S.focus);
}

// run an edit on a row, keep the order, put new pieces right under their source track
async function rowEdit(id, op, args, msg, advance = false) {
  const r = await edit(op, args, msg);
  S.flags = await api(`/api/tetrode/${S.tet}/flags`);
  const pos = S.order.indexOf(id);
  if (r && r.new_tracks && r.new_tracks.length) S.order.splice(pos + 1, 0, ...r.new_tracks);
  if (advance) { const next = S.order[pos + 1]; if (next) { S.focus = next; S.selUnit = null; } }
  const top = $('#main').scrollTop;
  renderInspect();
  $('#main').scrollTop = top;
  if (advance) setFocus(S.focus);
}

async function rowAction(id, act) {
  const t = tr(id);
  if (!t) return;
  if (id !== S.focus) setFocus(id, false);
  if (act === 'finished' || act === 'junk') {
    // toggle: a second press takes the track back to unreviewed (and stays on this row)
    const st = t.status === act ? 'unreviewed' : act;
    return rowEdit(id, 'set_status', { track: id, status: st }, `track ${id}: ${st}`, st !== 'unreviewed');
  }
  if (act === 'trust') {
    return rowEdit(id, 'set_trusted', { track: id, trusted: !t.trusted },
      t.trusted ? `track ${id} is no longer trusted` : `track ${id} is trusted`);
  }
  if (act === 'merges') { S.anchor = id; return setMode('merge'); }
  const u = S.selUnit, i = t.units.indexOf(u);
  if (act === 'eject' && u && t.units.length > 1) return rowEdit(id, 'eject', { track: id, unit: u }, `ejected ${u} from track ${id}`);
  if (act === 'split' && i > 0) return rowEdit(id, 'split', { track: id, at_block: t.blocks[i] }, `split track ${id} before block ${t.blocks[i]}`);
}

function wireInspect() {
  $('#rows').addEventListener('click', (e) => {
    const row = e.target.closest('.irow');
    if (!row) return;
    const id = row.dataset.id, btn = e.target.closest('[data-act]');
    if (btn) { if (!btn.disabled) guarded(() => rowAction(id, btn.dataset.act)); return; }
    if (e.target.classList.contains('ustrip')) {
      const t = tr(id), r = e.target.getBoundingClientRect();
      const i = t.blocks.indexOf(Math.floor(((e.clientX - r.left) / r.width) * nBlocks()));
      if (id !== S.focus) setFocus(id, false);
      if (i >= 0) { S.selUnit = t.units[i]; drawRow(id); }
      return;
    }
    if (id !== S.focus) setFocus(id, false);
  });
  for (const id of ['#showSingles', '#hideFinished']) $(id).onchange = () => renderInspect(true);
  $('#sortBy').value = localStorage.getItem('nt.sortBy') || 'warnings';
  $('#sortBy').onchange = () => { localStorage.setItem('nt.sortBy', $('#sortBy').value); $('#sortBy').blur(); renderInspect(true); };   // blur: arrow keys go back to the rows
}

function inspectKey(e, k) {
  if (k === 'ArrowDown') { e.preventDefault(); return moveFocus(1); }
  if (k === 'ArrowUp') { e.preventDefault(); return moveFocus(-1); }
  if (k === 'ArrowLeft') { e.preventDefault(); return moveSel(-1); }
  if (k === 'ArrowRight') { e.preventDefault(); return moveSel(1); }
  if (k === 'Escape') { S.selUnit = null; return drawRow(S.focus); }
  const act = { f: 'finished', j: 'junk', t: 'trust', m: 'merges', e: 'eject', x: 'split' }[k.toLowerCase()];
  if (act && S.focus) return guarded(() => rowAction(S.focus, act));
}

// ═══════════════════════════════════════════════════════════ SEARCH
// type one or more track ids (or unit keys); a single hit jumps straight to it, several give a list
async function find(q) {
  if (!q.trim()) return closeFind();
  const r = await api(`/api/find?q=${encodeURIComponent(q)}`);
  S.found = r.results;
  const hits = r.results.flatMap((x) => x.hits);
  if (r.results.length === 1 && hits.length === 1) { closeFind(); return jumpTo(hits[0]); }
  renderFind();
  const miss = r.results.filter((x) => !x.hits.length).map((x) => x.query);
  status(`found ${hits.length} track${hits.length === 1 ? '' : 's'}${miss.length ? ` · not found: ${miss.join(', ')}` : ''}`, miss.length ? 'err' : 'ok');
}

function renderFind(active = null) {
  $('#findRes').innerHTML = S.found.map((x) => (x.hits.length ? x.hits.map((h) => `
    <button class="fhit ${h.id === active ? 'on' : ''}" data-id="${esc(h.id)}" data-t="${h.tetrode}">
      <b>Track ${esc(h.id)}</b><span class="dim">tetrode ${h.tetrode} · ${h.n_units} unit${h.n_units === 1 ? '' : 's'}</span>
      ${chip(h.status)}${trustChip(h)}
      ${h.how ? `<em>${esc(h.how)}</em>` : ''}</button>`).join('')
    : `<div class="fmiss"><b>${esc(x.query)}</b> not found in this session</div>`)).join('')
    + '<div class="fnote dim">click a track to inspect it · <kbd>Esc</kbd> close</div>';
  $('#findRes').hidden = false;
}

function closeFind() { $('#findRes').hidden = true; }

async function jumpTo(h) {
  S.pinned.add(h.id);
  if (S.tet !== h.tetrode) await selectTetrode(h.tetrode);
  if (S.mode !== 'inspect') await setMode('inspect');
  else renderInspect();
  setFocus(h.id, false);
  const el = rowEl(h.id);
  if (el) {
    el.scrollIntoView({ block: 'start', behavior: 'smooth' });
    el.classList.remove('found'); void el.offsetWidth; el.classList.add('found');   // restart the flash
  }
  if (!$('#findRes').hidden) renderFind(h.id);
  status(`Track ${h.id} · tetrode ${h.tetrode}${h.how ? ` (${h.how})` : ''}`, 'ok');
}

function wireFind() {
  const inp = $('#findInput');
  inp.onkeydown = (e) => {
    if (e.key === 'Enter') { e.preventDefault(); guarded(() => find(inp.value)); }
    if (e.key === 'Escape') { closeFind(); inp.blur(); }
  };
  $('#findRes').onclick = (e) => {
    const b = e.target.closest('.fhit');
    if (b) guarded(() => jumpTo(S.found.flatMap((x) => x.hits).find((h) => h.id === b.dataset.id)));
  };
  document.addEventListener('mousedown', (e) => { if (!e.target.closest('.search')) closeFind(); });
}

// ═══════════════════════════════════════════════════════════ wiring
function wire() {
  document.querySelectorAll('.mode').forEach((b) => { b.onclick = () => guarded(() => setMode(b.dataset.mode)); });
  $('#rail').onclick = (e) => { const b = e.target.closest('.tet'); if (b) guarded(() => selectTetrode(+b.dataset.t)); };
  $('#undoBtn').onclick = () => guarded(undo);
  $('#exportBtn').onclick = () => guarded(async () => {
    const r = await post('/api/export');
    if (!r.ok) return status(`exported with problems: ${r.problems[0]}`, 'err');
    status(r.pkl ? `saved ${r.pkl}  (tracks also as .json / .csv in the bundle's exports folder)` : `exported ${r.csv}; ${r.pkl_note}`, r.pkl ? 'ok' : 'err');
  });
  $('#doneBtn').onclick = () => guarded(() => anchorStatus('finished', 'finished'));
  $('#junkBtn').onclick = () => guarded(() => anchorStatus('junk', 'marked junk'));
  $('#mergeBtn').onclick = () => guarded(doMerge);
  $('#notMatchBtn').onclick = () => guarded(notMatch);
  $('#anchorPick').onchange = (e) => guarded(async () => { if (e.target.value) { S.anchor = e.target.value; await loadProposals(); } });
  $('#colorByBlock').onchange = (e) => { S.colorByBlock = e.target.checked; renderMerge(); };
  wireInspect();
  wireFind();
  window.addEventListener('resize', () => { if (S.mode === 'merge') renderMerge(); else renderInspect(); });
  document.addEventListener('keydown', onKey);
}

async function undo() {
  const r = await post(`/api/tetrode/${S.tet}/undo`);
  setTracks(r);
  status(r.undone ? `undid: ${r.undone.op} ${JSON.stringify(r.undone.args)}` : 'nothing to undo', r.undone ? 'ok' : '');
  await refreshView(true);
}

function onKey(e) {
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT' && e.target.type === 'text') return;
  const k = e.key;
  if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') { e.preventDefault(); guarded(undo); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (k === '/') { e.preventDefault(); const i = $('#findInput'); i.focus(); i.select(); if (S.found.length) renderFind(); return; }
  if (k === 'Escape' && !$('#findRes').hidden) return closeFind();
  const tets = S.meta.tetrodes.map((x) => x.tetrode), ti = tets.indexOf(S.tet);
  if (k === '[' && ti > 0) return guarded(() => selectTetrode(tets[ti - 1]));
  if (k === ']' && ti < tets.length - 1) return guarded(() => selectTetrode(tets[ti + 1]));
  if (k === 'z' || k === 'Z') return guarded(undo);
  if (k === 'i' || k === 'I') return guarded(() => setMode('inspect'));
  if (S.mode === 'inspect') return inspectKey(e, k);
  if (k === 'm' || k === 'M') return guarded(() => setMode('merge'));
  if (S.mode !== 'merge') return;
  if (k >= '1' && k <= '4' && S.cands[+k - 1]) { S.sel = +k - 1; return renderMerge(); }
  if (k === 'ArrowLeft' || k === 'ArrowRight') { e.preventDefault(); return guarded(() => stepBase(k === 'ArrowRight' ? 1 : -1)); }
  if (k === 'Enter') { e.preventDefault(); return guarded(doMerge); }
  if (k === 'r' || k === 'R') return guarded(notMatch);
  if (k === 'f' || k === 'F') return guarded(() => anchorStatus('finished', 'finished'));
  if (k === 'j' || k === 'J') return guarded(() => anchorStatus('junk', 'marked junk'));
  if (k === 'b' || k === 'B') { S.colorByBlock = !S.colorByBlock; $('#colorByBlock').checked = S.colorByBlock; return renderMerge(); }
}

// ═══════════════════════════════════════════════════════════ start
(async function init() {
  wire();
  try {
    S.meta = await api('/api/meta');
  } catch (e) { status(`could not reach the server: ${e.message}`, 'err'); return; }
  $('#animal').textContent = `${S.meta.animal} · ${S.meta.blocks.length} blocks`;
  $('#bundle').textContent = S.meta.bundle; $('#bundle').title = S.meta.bundle;
  for (const x of S.meta.tetrodes) S.summaries[x.tetrode] = x;
  const saved = +localStorage.getItem(`nt.tet.${S.meta.bundle}`);
  const tets = S.meta.tetrodes.map((x) => x.tetrode);
  const first = tets.includes(saved) ? saved : (S.meta.tetrodes.find((x) => x.unreviewed > 0) || S.meta.tetrodes[0]).tetrode;
  await guarded(async () => { await selectTetrode(first); await setMode(S.mode); });
})();
