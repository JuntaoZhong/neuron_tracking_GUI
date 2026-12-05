// Small canvas plotting helpers. No libraries, no build step.
// trackPanels() draws the same 8 panels as plot_panels() in gen_neuron_track.ipynb;
// snippetPanels() draws a 4-panel summary of the same thing.

export const COL = {
  anchor: '#5aabff', cand: '#ffee00', bad: '#ff6a84', good: '#4ee3a3', warn: '#ffd06b',
  axis: '#98a1b0', grid: '#2b313b', text: '#c2c9d6', sel: '#ffffff', link: '#9aa5b5',
  newlink: '#ffee00',   // links a merge would create: same bright yellow as the candidate
};

// viridis, 9 stops (purple = early block, yellow = late block — same as the notebook)
const VIR = [[68, 1, 84], [71, 44, 122], [59, 81, 139], [44, 113, 142], [33, 144, 141],
  [39, 173, 129], [92, 200, 99], [170, 220, 50], [253, 231, 37]];
export function viridis(t) {
  t = Math.min(1, Math.max(0, isFinite(t) ? t : 0)) * (VIR.length - 1);
  const i = Math.min(VIR.length - 2, Math.floor(t)), f = t - i;
  const c = VIR[i].map((v, k) => Math.round(v + f * (VIR[i + 1][k] - v)));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

// ---------------------------------------------------------------- canvas + axes
export function canvasCtx(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 200, h = canvas.clientHeight || 120;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

function niceTicks(lo, hi, n = 4) {
  if (!isFinite(lo) || !isFinite(hi) || hi <= lo) return [lo];
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

// frame(canvas, {xmin,xmax,ymin,ymax,title,noXTicks}, draw(ctx, sx, sy, box))
export function frame(canvas, o, draw) {
  const { ctx, w, h } = canvasCtx(canvas);
  const k = o.compact;
  const m = k ? { l: 28, r: 4, t: o.title ? 13 : 4, b: o.noXTicks ? 5 : 14 }
    : { l: 38, r: 6, t: o.title ? 16 : 6, b: o.noXTicks ? 8 : 20 };
  const box = { x0: m.l, y0: m.t, pw: Math.max(10, w - m.l - m.r), ph: Math.max(10, h - m.t - m.b) };
  let { xmin, xmax, ymin, ymax } = o;
  if (!(ymax > ymin)) { ymin = (ymin || 0) - 1; ymax = (ymax || 0) + 1; }
  if (!(xmax > xmin)) { xmin -= 1; xmax += 1; }
  const sx = (x) => box.x0 + ((x - xmin) / (xmax - xmin)) * box.pw;
  const sy = (y) => box.y0 + box.ph - ((y - ymin) / (ymax - ymin)) * box.ph;
  ctx.font = `${k ? 9 : 10}px ui-monospace, Menlo, monospace`;
  ctx.strokeStyle = COL.grid; ctx.lineWidth = 1;
  ctx.strokeRect(box.x0 + 0.5, box.y0 + 0.5, box.pw, box.ph);
  ctx.fillStyle = COL.axis; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (const v of niceTicks(ymin, ymax, k ? 2 : 3)) {
    const y = sy(v);
    ctx.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : +v.toPrecision(3), box.x0 - 3, y);
    ctx.beginPath(); ctx.moveTo(box.x0, y + 0.5); ctx.lineTo(box.x0 + box.pw, y + 0.5);
    ctx.strokeStyle = 'rgba(43,49,59,.6)'; ctx.stroke();
  }
  if (!o.noXTicks) {
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    for (const v of niceTicks(xmin, xmax, k ? 3 : 5)) ctx.fillText(+v.toPrecision(3), sx(v), box.y0 + box.ph + 2);
  }
  if (o.title) {
    ctx.fillStyle = COL.text; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.font = `${k ? 10 : 11}px ui-sans-serif, system-ui, sans-serif`;
    ctx.fillText(o.title, box.x0, 2);
  }
  ctx.save();
  ctx.beginPath(); ctx.rect(box.x0, box.y0, box.pw, box.ph); ctx.clip();
  draw(ctx, sx, sy, box);
  ctx.restore();
}

export function polyline(ctx, xs, ys, sx, sy, color, width = 1, alpha = 1, dash = null) {
  ctx.beginPath();
  let pen = false;
  for (let i = 0; i < xs.length; i++) {
    if (ys[i] == null || !isFinite(ys[i])) { pen = false; continue; }
    const X = sx(xs[i]), Y = sy(ys[i]);
    pen ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); pen = true;
  }
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.globalAlpha = alpha;
  ctx.setLineDash(dash || []); ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
}

export function dots(ctx, xs, ys, sx, sy, color, r = 2.5) {
  ctx.fillStyle = color;
  for (let i = 0; i < xs.length; i++) {
    if (ys[i] == null || !isFinite(ys[i])) continue;
    ctx.beginPath(); ctx.arc(sx(xs[i]), sy(ys[i]), r, 0, 2 * Math.PI); ctx.fill();
  }
}

// hollow dots
export function rings(ctx, xs, ys, sx, sy, color, r = 2.8) {
  ctx.strokeStyle = color; ctx.lineWidth = 1.3;
  for (let i = 0; i < xs.length; i++) {
    if (ys[i] == null || !isFinite(ys[i])) continue;
    ctx.beginPath(); ctx.arc(sx(xs[i]), sy(ys[i]), r, 0, 2 * Math.PI); ctx.fillStyle = '#14171d'; ctx.fill(); ctx.stroke();
  }
}

// ---------------------------------------------------------------- unit maths
const norm = (a) => Math.sqrt(a.reduce((s, v) => s + v * v, 0));
// same formula as neuron_track_system.WaveformSimilarity (worst valid channel)
export function linkSimilarity(a, b) {
  let worst = Infinity;
  a.wf.forEach((ch, c) => {
    if (!a.mask[c] || !b.mask[c]) return;
    const v = b.wf[c], sc = Math.max(norm(ch), norm(v));
    const s = sc < 1e-12 ? 1 : 1 - Math.min(norm(ch.map((x, i) => x - v[i])) / sc, 1);
    worst = Math.min(worst, s);
  });
  return worst === Infinity ? 0 : worst;
}

// ---------------------------------------------------------------- panels
// units: [{key, block, wf, isi, fr, mask, color, src}]
// series: [{color, keys:[...]}] lines for the per-block panels
// o: {nBlocks, isiEdges, hilite (unit key drawn on top in white), compact (small panels)}

function canvases(el, n, cls = 'panel') {
  if (+el.dataset.built !== n) {
    el.innerHTML = [...Array(n).keys()].map(() => `<div class="${cls}"><canvas></canvas></div>`).join('');
    el.dataset.built = n;
  }
  return [...el.querySelectorAll('canvas')];
}

const isSel = (o) => (u) => u.key === o.hilite;
const drawOrder = (units, o) => [...units.filter((u) => !isSel(o)(u)), ...units.filter(isSel(o))];

function waveRange(units) {           // one y-range for every channel, so heights compare
  let lo = Infinity, hi = -Infinity;
  for (const u of units) u.wf.forEach((ch, c) => { if (u.mask[c]) for (const v of ch) { if (v < lo) lo = v; if (v > hi) hi = v; } });
  if (!isFinite(lo)) { lo = -1; hi = 1; }
  const pad = 0.08 * (hi - lo || 1);
  return [lo - pad, hi + pad];
}

function wavePanel(cv, units, c, o, range, title) {
  const T = units.length ? units[0].wf[0].length : 75, xs = [...Array(T).keys()];
  const dead = units.length && !units[0].mask[c], sel = isSel(o);
  frame(cv, { xmin: 0, xmax: T - 1, ymin: range[0], ymax: range[1], noXTicks: true, compact: o.compact,
    title: title + (dead ? '  (bad channel)' : '') }, (ctx, sx, sy) => {
    for (const u of drawOrder(units, o)) {
      polyline(ctx, xs, u.wf[c], sx, sy, sel(u) ? COL.sel : u.color, sel(u) ? 2.6 : (o.compact ? 0.8 : 0.9), sel(u) ? 1 : (dead ? 0.25 : 0.7));
    }
  });
}

function isiPanel(cv, units, o, title = 'ISI histogram (ms)') {
  const e = o.isiEdges, ctr = e.slice(0, -1).map((v, i) => (v + e[i + 1]) / 2), sel = isSel(o);
  const isiMax = Math.max(1e-6, ...units.map((u) => Math.max(...u.isi)));
  frame(cv, { xmin: e[0], xmax: e[e.length - 1], ymin: 0, ymax: isiMax * 1.1, title, compact: o.compact }, (ctx, sx, sy) => {
    for (const u of drawOrder(units, o)) polyline(ctx, ctr, u.isi, sx, sy, sel(u) ? COL.sel : u.color, sel(u) ? 2.2 : 0.9, 0.75);
  });
}

// links between consecutive units of a chain, plotted at the later unit's block
function chainLinks(units) {
  const c = [...units].sort((p, q) => p.block - q.block), out = [];
  for (let i = 1; i < c.length; i++) {
    if (c[i].block === c[i - 1].block) continue;
    out.push({ x: c[i].block, y: linkSimilarity(c[i - 1], c[i]), key: `${c[i - 1].key}>${c[i].key}` });
  }
  return out;
}

// Link similarity. One track (inspect mode): its chain in grey.
// A merge preview (o.chains = the base and the candidate as they are now): each original
// track's own links (base grey, candidate yellow), and in yellow the links the merge would
// create, drawn as a detour off the original line. An original link the merge would replace
// (e.g. 30→34 when the candidate adds a unit at 31) is a hollow dot on a dashed line.
function linkPanel(cv, units, o, title = 'link waveform similarity') {
  const nb = Math.max(1, o.nBlocks - 1), r = o.compact ? 0.7 : 1;
  const merged = chainLinks(units);
  const originals = (o.chains || []).map((ch) => ({ color: ch.color, links: chainLinks(ch.units) }));
  const known = new Set(originals.flatMap((ch) => ch.links.map((l) => l.key)));
  const kept = new Set(merged.map((l) => l.key));
  const byKey = Object.fromEntries(units.map((u) => [u.key, u]));
  const xy = (ls) => [ls.map((l) => l.x), ls.map((l) => l.y)];
  frame(cv, { xmin: -0.5, xmax: nb + 0.5, ymin: 0, ymax: 1.02, title, compact: o.compact }, (ctx, sx, sy) => {
    ctx.strokeStyle = COL.bad; ctx.setLineDash([4, 3]); ctx.beginPath();
    ctx.moveTo(sx(-0.5), sy(0.7)); ctx.lineTo(sx(nb + 0.5), sy(0.7)); ctx.stroke(); ctx.setLineDash([]);
    if (!o.chains) {
      polyline(ctx, ...xy(merged), sx, sy, '#5d6675', 1);
      dots(ctx, ...xy(merged), sx, sy, COL.link, 2.6 * r);
    } else {
      for (const ch of originals) {
        const ls = ch.links;
        for (let j = 1; j < ls.length; j++) {         // dashed where a replaced link is involved
          const gone = !kept.has(ls[j - 1].key) || !kept.has(ls[j].key);
          polyline(ctx, ...xy([ls[j - 1], ls[j]]), sx, sy, ch.color, 1, 0.7, gone ? [3, 3] : null);
        }
        dots(ctx, ...xy(ls.filter((l) => kept.has(l.key))), sx, sy, ch.color, 2.6 * r);
        rings(ctx, ...xy(ls.filter((l) => !kept.has(l.key))), sx, sy, ch.color, 2.8 * r);
      }
      merged.forEach((l, j) => {
        if (known.has(l.key)) return;
        const seg = [merged[j - 1], l, merged[j + 1]].filter(Boolean);
        polyline(ctx, ...xy(seg), sx, sy, COL.newlink, 1.4, 0.9);
      });
      const fresh = merged.filter((l) => !known.has(l.key));
      dots(ctx, ...xy(fresh), sx, sy, COL.newlink, 4 * r);
    }
    hiliteBlock(ctx, sx, byKey[o.hilite]);
  });
}

// The 8 panels of plot_panels() in gen_neuron_track.ipynb.
export function trackPanels(el, units, series, o) {
  const cv = canvases(el, 8);
  const nb = Math.max(1, o.nBlocks - 1);
  const range = waveRange(units);
  for (let c = 0; c < 4; c++) wavePanel(cv[c], units, c, o, range, `channel ${c}`);
  isiPanel(cv[4], units, o);
  const byKey = Object.fromEntries(units.map((u) => [u.key, u]));
  const perBlock = (f) => series.map((s) => {
    const us = s.keys.map((k) => byKey[k]).filter(Boolean).sort((a, b) => a.block - b.block);
    return { ...s, xs: us.map((u) => u.block), ys: us.map(f) };
  });
  const fr = perBlock((u) => u.fr);
  frame(cv[5], { xmin: -0.5, xmax: nb + 0.5, ymin: 0, ymax: Math.max(1, ...fr.flatMap((s) => s.ys)) * 1.15, title: 'firing rate (Hz) vs block' }, (ctx, sx, sy) => {
    for (const s of fr) { polyline(ctx, s.xs, s.ys, sx, sy, s.color, 1.3, 0.8); dots(ctx, s.xs, s.ys, sx, sy, s.color); }
    hiliteBlock(ctx, sx, byKey[o.hilite]);
  });
  const mx = (u) => Math.max(...u.wf.filter((_, c) => u.mask[c]).flat());
  const mn = (u) => Math.min(...u.wf.filter((_, c) => u.mask[c]).flat());
  const amax = perBlock(mx), amin = perBlock(mn);
  const aLo = Math.min(0, ...amin.flatMap((s) => s.ys)), aHi = Math.max(1, ...amax.flatMap((s) => s.ys));
  frame(cv[6], { xmin: -0.5, xmax: nb + 0.5, ymin: aLo * 1.1, ymax: aHi * 1.2, title: 'amplitude max / min (µV)' }, (ctx, sx, sy) => {
    amax.forEach((s, i) => {
      polyline(ctx, s.xs, s.ys, sx, sy, s.color, 1.3, 0.8); dots(ctx, s.xs, s.ys, sx, sy, s.color);
      polyline(ctx, amin[i].xs, amin[i].ys, sx, sy, s.color, 1.3, 0.8, [4, 3]); dots(ctx, amin[i].xs, amin[i].ys, sx, sy, s.color);
    });
    hiliteBlock(ctx, sx, byKey[o.hilite]);
  });
  linkPanel(cv[7], units, o);
}

// The n channels with the largest spikes (mean peak-to-peak over the units), in channel order.
export function topChannels(units, n = 2) {
  const C = units.length ? units[0].wf.length : 4;
  const p2p = [...Array(C).keys()].map((c) => {
    const us = units.filter((u) => u.mask[c]);
    if (!us.length) return [-1, c];
    return [us.reduce((s, u) => s + Math.max(...u.wf[c]) - Math.min(...u.wf[c]), 0) / us.length, c];
  });
  return p2p.sort((a, b) => b[0] - a[0]).slice(0, n).map(([, c]) => c).sort((a, b) => a - b);
}

// A small 4-panel summary: the 2 biggest channels, ISI, link similarity.
export function snippetPanels(el, units, o) {
  const cv = canvases(el, 4, 'panel mini');
  const so = { ...o, compact: true };
  const range = waveRange(units);
  topChannels(units).forEach((c, i) => wavePanel(cv[i], units, c, so, range, `channel ${c}`));
  isiPanel(cv[2], units, so, 'ISI (ms)');
  linkPanel(cv[3], units, so, 'link similarity');
}

function hiliteBlock(ctx, sx, u) {
  if (!u) return;
  const x = sx(u.block);
  ctx.strokeStyle = 'rgba(255,255,255,.55)'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 4000); ctx.stroke();
}

// presence strip: one cell per block. cells: {block: color}; marks: {block: outline color}
export function presence(canvas, nBlocks, cells, marks = {}) {
  const { ctx, w, h } = canvasCtx(canvas);
  const cw = w / Math.max(1, nBlocks);
  ctx.fillStyle = '#1c2028'; ctx.fillRect(0, 0, w, h);
  for (const [b, col] of Object.entries(cells)) {
    ctx.fillStyle = col; ctx.fillRect(+b * cw + 0.5, 1, Math.max(1, cw - 1), h - 2);
  }
  for (const [b, col] of Object.entries(marks)) {
    ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.strokeRect(+b * cw + 1, 1, Math.max(1, cw - 2), h - 2);
  }
  return cw;
}

// mini overlay of one channel: [{wf: [...], color, width, alpha}]
export function miniWave(canvas, lines) {
  const all = lines.flatMap((l) => l.wf);
  const lo = Math.min(...all), hi = Math.max(...all), pad = 0.08 * (hi - lo || 1);
  const T = lines.length ? lines[0].wf.length : 75;
  frame(canvas, { xmin: 0, xmax: T - 1, ymin: lo - pad, ymax: hi + pad, noXTicks: true }, (ctx, sx, sy) => {
    for (const l of lines) polyline(ctx, [...Array(T).keys()], l.wf, sx, sy, l.color, l.width || 1.4, l.alpha ?? 1);
  });
}
