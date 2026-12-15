/* form-guide-shape.js — the race shape drawn bird's-eye on the Form Guide's pace map, from the
 * `shape` block of /api/pacemap (query/pace_view, model/race_shape).
 *
 * Two frames: SETTLED (the mark 800 m from home, HKJC's first aerial view) and the HOME TURN (the
 * mark 400 m from home). Across: lengths behind the leader, the leader on the right -- running to
 * the right, as the side camera sees it. Up: rail, one off, wide (three wide or wider).
 *
 * Each runner sits where the shape model expects it: its predicted settle order, spaced by real
 * races of the course and trip under the pace the lens reads, in its expected lane rounded to a
 * row -- the method that matched HKJC's stated lanes best (53% in the right row, 1% two rows out).
 * Before the off the turn frame keeps the settled order (in the archive it carries, and neither a
 * horse's habitual move nor the pace improved on it) and re-spaces it. Its lanes change for the
 * back half: a horse the simulation sends round is drawn wide, one it sends through on the rail
 * (`turn_row`, model/race_shape) -- 55.5% of stated turn lanes right against 50.1% carried.
 *
 * AS RUN draws the race at its own gaps (each runner's sectional times, query/pace_view), the
 * official call where a time is missing, with a faint ring where the horse was expected and a
 * line between; the lane is HKJC's where its comments state one, dashed where not.
 *
 * Each horse is drawn at its OWN most likely spot, so the picture is not one formation: when the
 * horses expected in front come from middle and wide draws, each is expected one off and the rail
 * beside them is empty. Filling the rail (a horse drops in when nobody is level inside it) draws
 * a race that could happen and is wrong more often -- 48% of HKJC's stated lanes in the right row
 * against 53%, and 10% two rows out against 1%, mostly horses really caught wide drawn on the
 * rail; on Brett's two drawn races the two tie, 9 of 24. So the empty rail is marked OPEN instead:
 * one of the leaders has to cross, or a horse drawn low holds it.
 *
 * A booked horse's chip is filled in its book's colour -- the owner's teal and its states, the
 * system's, both -- the same classes its name wears in the grid (book-origin.bookClass), so the
 * colour means one thing on the page. The pace marks stay on the outline: the two never compete.
 *
 * SIZE (11 Dec 2026, Brett: "very big and takes up a lot of the space"). Each frame is drawn at the
 * pixel width of its own cell, never scaled -- a fixed canvas stretched to a 1,900 px page doubled
 * every chip and line of text -- and the two frames sit side by side on a wide page. A
 * ResizeObserver redraws a frame when its cell changes width.
 */
import { el } from './vocab.js';

const NS = 'http://www.w3.org/2000/svg';
const LEFT = 50;             // room for the row names, px
const RIGHT = 12;
const TOP = 13;              // room for the lengths along the top
const ROW_H = 16;
const CHIP = 20;
const GAP = 2;
const MIN_W = 160;           // a cell narrower than this (detached, hidden) is not drawn
const OPEN_L = 1.5;          // lengths: the rail beside the leading horse is open if nobody is this close on it
const ROWS = [[1, 'rail'], [2, 'one off'], [3, '3 wide'], [4, '4 wide'], [5, '5+ wide']];
const PACES = ['Fast', 'Even', 'Slow'];
const FRAME_NAME = { settle: 'SETTLED', turn: 'HOME TURN' };
const ROW_WORD = { 1: 'on the rail', 2: 'one off', 3: 'three wide', 4: 'four wide', 5: 'five wide or wider' };

const node = (tag, attrs = {}, text = null) => {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text != null) n.textContent = text;
  return n;
};

/** Lengths behind the leader at rank share s (0 the leader, 1 the last) from a curve of 21 points. */
function at(curve, s) {
  const m = curve.length;
  const x = Math.min(Math.max(s, 0), 1) * (m - 1);
  const i = Math.floor(x);
  return i >= m - 1 ? curve[m - 1] : curve[i] + (curve[i + 1] - curve[i]) * (x - i);
}

/** The spacing the lens reads: a presumed pace's own, the measured pace's once run, else the
 *  three paces weighed by the field's odds (Even where there are no odds). */
export function curveFor(view, frame, scenario) {
  const L = view.shape.lengths[frame];
  if (scenario && L[scenario]) return L[scenario];
  if (!view.odds) return L.Even;
  return L.Even.map((_, i) => PACES.reduce((a, p) => a + view.odds[p] * L[p][i], 0));
}

// Horses run in rows, not single file (Brett, 14 Dec: on 9 Dec race 6 Kingdom led on the rail with
// Happy Brethren alongside one out, 0.42 lengths back, then Navas G and Cloud Nine). Spaced by rank
// alone, twelve horses took twelve places along the track. On HKJC's 780 m stills a horse in the
// same lane as the one ahead is a median 1.3 lengths behind it; a lane in or out, 0.65, and within
// half a length 41% of the time. Front to back in the expected order, a horse joins the row of the
// horse ahead when its lane is free there and starts the next row when it is not; the field is then
// stretched to the course and trip's spread under the pace read. Rows of horses within a length of
// their front horse run a median 0.41 lengths apart in the row and 1.59 lengths row to row; drawn at
// 0.30, horses alongside read as alongside (a chip is a quarter of a length here, an aerial disc most
// of one). On the stills' own order and lanes it places a horse 0.38 lengths from where it was at
// Happy Valley (0.40 spaced by rank) and 0.51 at Sha Tin (0.67). claude/tools/aerial-lab/rows_*.py.
const IN_ROW = [0, 0.30, 0.60, 0.90];   // lengths behind its row's front horse, by place in the row
const ROW_STEP = 1.59;                  // lengths between the fronts of two rows

/** Each predicted horse's lengths behind the leader: rows of horses in different lanes, the field
 *  stretched to `total` (the course's spread for the last horse). entries: {r, share, row}. */
function rowLengths(entries, total) {
  const order = [...entries].sort((a, b) => a.share - b.share || a.r.horse_no - b.r.horse_no);
  const raw = new Map();
  let front = 0;
  let taken = new Set();
  order.forEach((e, i) => {
    if (i > 0 && taken.has(e.row)) {
      front += ROW_STEP;
      taken = new Set();
    }
    const k = taken.size;
    raw.set(e.r, front + (IN_ROW[k] ?? IN_ROW[IN_ROW.length - 1] + 0.3 * (k - IN_ROW.length + 1)));
    taken.add(e.row);
  });
  const last = Math.max(0, ...raw.values());
  const out = new Map();
  for (const [r, v] of raw) out.set(r, last > 0 ? (v * total) / last : 0);
  return out;
}

/** Inside a row, a chip that would sit on the one ahead of it stands just behind it. */
function spread(items) {
  for (const [row] of ROWS) {
    const r = items.filter((p) => p.row === row).sort((a, b) => b.x - a.x);
    for (let i = 1; i < r.length; i++) {
      if (r[i - 1].x - r[i].x < CHIP + GAP) r[i].x = r[i - 1].x - CHIP - GAP;
    }
  }
}

function laneLine(runner, frame, run) {
  const sh = runner.shape;
  const r = frame === 'turn' ? sh.turn_row : sh.row;
  const probs = sh.lanes?.[`${frame}_probs`];
  const way = frame === 'turn' && sh.way && !probs
    ? ` · the simulation sends it round ${Math.round((sh.way.round ?? 0) * 100)}%, through ${Math.round((sh.way.through ?? 0) * 100)}%`
    : '';
  // the chance of every lane, so a horse that will either stay in or swing wide says so. Settled,
  // the row is the field drawn as a field and the chances are the horse's own; at the turn both
  // follow from where it was drawn settled.
  const split = probs
    ? ` · ${frame === 'turn' && sh.row != null ? `if it settles ${ROW_WORD[sh.row]}: ` : 'on its own: '}`
      + `${probs.map((p, i) => `${ROWS[i][1]} ${Math.round(p * 100)}%`).join(', ')} (HKJC's aerial view)`
    : '';
  const drawn = probs && frame === 'settle' ? `drawn ${ROW_WORD[r]}, the field drawn front to back` : `most likely ${ROW_WORD[r]}`;
  const exp = (r == null ? 'no lane expected (no shape score)'
    : `${drawn}${!probs && frame === 'settle' ? ` (lane ${sh.exp_lane.toFixed(1)})` : ''}`) + split + way;
  if (!run) return exp;
  const a = sh.run?.[frame];
  if (!a) return `${exp} · no call recorded`;
  const src = a.lane_from === 'aerial' ? ' (HKJC aerial view)' : a.lane_from === 'comment' ? ' (HKJC comment)' : '';
  return `${exp} · as run: ${a.row == null ? 'lane not known yet' : ROW_WORD[a.row]}${src}`;
}

function frameSvg(view, fr, opts, maxL, W) {
  const run = opts.lens === 'run';
  const curve = curveFor(view, fr.name, opts.scenario);
  const H = TOP + ROW_H * ROWS.length + 4;
  const px = (W - LEFT - RIGHT - CHIP) / maxL;
  const X = (len) => W - RIGHT - CHIP / 2 - len * px;
  const Y = (row) => TOP + ROW_H * (ROWS.length - row) + ROW_H / 2;
  const svg = node('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: 'rs-frame', role: 'img',
    'aria-label': `${FRAME_NAME[fr.name]}, ${fr.label}` });

  ROWS.forEach(([row, word]) => {
    svg.append(node('text', { x: LEFT - 6, y: Y(row) + 3, class: 'rs-row', 'text-anchor': 'end' }, word));
  });
  for (let l = 0; l <= maxL + 0.01; l += 2) {
    svg.append(node('line', { x1: X(l), x2: X(l), y1: TOP, y2: TOP + ROW_H * ROWS.length, class: 'rs-tick' }));
    svg.append(node('text', { x: X(l), y: TOP - 3, class: 'rs-len', 'text-anchor': 'middle' }, l ? `${l} L` : 'leader'));
  }
  svg.append(node('line', { x1: LEFT, x2: W - RIGHT, y1: TOP + ROW_H * ROWS.length + 1,
    y2: TOP + ROW_H * ROWS.length + 1, class: 'rs-rail' }));

  const items = [];
  const rowOf = (r) => (fr.name === 'turn' ? r.shape.turn_row : r.shape.row) ?? 2;
  const lens = rowLengths(view.runners.filter((r) => r.shape && r.shape.share != null)
    .map((r) => ({ r, share: r.shape.share, row: rowOf(r) })), at(curve, 1));
  for (const r of view.runners) {
    const sh = r.shape;
    if (!sh || sh.share == null) continue;
    const r0 = fr.name === 'turn' ? sh.turn_row : sh.row;
    const pred = { x: X(lens.get(r) ?? at(curve, sh.share)), row: r0 ?? 2, known: r0 != null };
    const a = run ? sh.run?.[fr.name] : null;
    items.push(a ? { r, x: X(a.lengths ?? at(curve, a.share)), row: a.row ?? pred.row, known: a.row != null, ghost: { ...pred } }
      : { r, ...pred });
  }
  spread(items);
  // the rail at the front of a predicted field with nobody on it: say so rather than leave a gap
  const front = [...items].sort((a, b) => b.x - a.x)[0];
  if (!run && front && front.row > 1 && !items.some((p) => p.row === 1 && front.x - p.x < OPEN_L * px)) {
    const og = node('g', { class: 'rs-open' });
    og.append(node('rect', { x: front.x - CHIP, y: Y(1) - ROW_H / 2 + 2, width: CHIP * 2, height: ROW_H - 4, rx: 2 }));
    og.append(node('text', { x: front.x, y: Y(1) + 3, 'text-anchor': 'middle' }, 'open'));
    og.append(node('title', {}, 'Nobody is expected on the rail at the front: the horses expected to lead come from wider '
      + 'draws, so one of them has to cross to it, or a horse drawn low holds it. Each horse is drawn at its own '
      + 'most likely lane, not as one formation.'));
    svg.append(og);
  }
  spread(items.filter((p) => p.ghost).map((p) => p.ghost));
  for (const p of items) {
    if (!p.ghost) continue;
    const gy = Y(p.ghost.row);
    svg.append(node('line', { x1: p.ghost.x, y1: gy, x2: p.x, y2: Y(p.row), class: 'rs-move' }));
    svg.append(node('circle', { cx: p.ghost.x, cy: gy, r: CHIP / 2 - 2, class: 'rs-ghost' }));
  }
  for (const p of items) {
    const m = opts.markOf(p.r);
    const book = opts.bookOf ? opts.bookOf(p.r) : null;
    const g = node('g', { class: `rs-chip${m ? ` ${m}` : ''}${p.known ? '' : ' unknown'}`
      + `${p.r.source === 'habit' ? ' habit' : ''}${book ? ` ${book.cls}` : ''}` });
    g.append(node('rect', { x: p.x - CHIP / 2, y: Y(p.row) - ROW_H / 2 + 1.5, width: CHIP, height: ROW_H - 3, rx: 2 }));
    g.append(node('text', { x: p.x, y: Y(p.row) + 4, 'text-anchor': 'middle' }, String(p.r.horse_no)));
    g.append(node('title', {}, `${book ? `${book.word} · ` : ''}${opts.describe(p.r)}\n${laneLine(p.r, fr.name, run)}`));
    svg.append(g);
  }
  return svg;
}

/** The race shape: both frames on one scale, and a line saying how to read them. */
export function renderShape(view, opts) {
  const frames = view.shape.frames;
  const real = opts.lens === 'run'
    ? view.runners.flatMap((r) => frames.map((f) => r.shape?.run?.[f.name]?.lengths ?? 0)) : [];
  const maxL = Math.max(6, ...real.map((l) => Math.ceil(l + 0.5)),
                        ...frames.map((f) => Math.ceil(Math.max(...curveFor(view, f.name, opts.scenario)) + 0.5)));
  const box = el('div', 'rs');
  const grid = el('div', `rs-frames${frames.length === 1 ? ' one' : ''}`);
  frames.forEach((f) => {
    const cell = el('div', 'rs-cell');
    const hd = el('div', 'rs-hd');
    hd.append(el('b', null, FRAME_NAME[f.name]), ` · ${f.label}`);
    const holder = el('div', 'rs-draw');
    cell.append(hd, holder);
    grid.append(cell);
    // drawn at the cell's own width once it is on the page, and again when that width changes
    let drawn = 0;
    new ResizeObserver(([entry]) => {
      const w = Math.floor(entry.contentRect.width);
      if (w < MIN_W || Math.abs(w - drawn) < 2) return;
      drawn = w;
      holder.replaceChildren(frameSvg(view, f, opts, maxL, w));
    }).observe(holder);
  });
  box.append(grid);
  const races = view.shape.races;
  const key = opts.lens === 'run'
    ? 'AS RUN · the race at its own gaps (sectional times) at both marks; lanes from HKJC\'s aerial view where it covers the mark, else its comments; a faint ring is where each horse was expected · dashed: lane not known yet'
    : `Leader on the right · ${view.shape.lane_model ? 'the field drawn front to back from HKJC\'s aerial view: a horse takes the rail when it is free beside it; at the turn from where it settled' : 'lanes as the shape model expects them'} · in rows, horses alongside each other as the aerial view runs them, the field as long as `
      + `${opts.scenario ? `${opts.scenario.toLowerCase()}-run` : 'all'} races of the course and trip `
      + `(${(opts.scenario ? races[opts.scenario] : races.Fast + races.Even + races.Slow).toLocaleString()}) · `
      + 'at the turn the order usually holds';
  box.append(el('div', 'rs-key', key));
  return box;
}
