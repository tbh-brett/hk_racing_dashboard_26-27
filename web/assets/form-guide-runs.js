/* form-guide-runs.js — a horse's runs: one row each, and one run opened up
 * to its sectionals. Split out of form-guide.js on 8 Dec 2026.
 */
import { num } from './api.js';
import { $, DASH, MINUS, classCell, compactDate, conditionLabel, drawText, el,
         eszCell, paceCell, positionsText, replayUrl, styleClass, tripTagChips } from './vocab.js';
import { replayLink } from './replay.js';
import { state } from './form-guide-state.js';
import { history } from './form-guide-card.js';
import { h2hBand, noteLine, noteShown, trialBand } from './form-guide-horse.js';
import { showNote } from './form-guide-aside.js';
import { toggleRun } from './form-guide.js';
/* The run row's own columns.
 *
 * It no longer borrows `--fg-grid` from the runner rows above it. That grid
 * was ten columns wide and this is twelve, and the two were never describing
 * the same things anyway: the runner row's fourth column is today's draw,
 * the run row's is the draw of a race two months ago. Sharing the template
 * bought a vertical alignment between quantities that do not correspond, and
 * cost every column that had nowhere to go — POSITIONS, ESZ and the pace of
 * the race — being crushed into one trailing cell.
 *
 * Order set by the owner, and it reads as a sentence: when and where, how it
 * was ridden, who rode it, what it carried, where it jumped from and how fast
 * it got away, where it sat, where it finished, and what the clock said.
 */
const RUN_HEAD = [
  ['RUN', 'c'], ['DATE · TRK CRS DIST GOING CL', ''], ['STYLE', ''],
  ['JOCKEY', ''], ['TRAINER', ''], ['WT', 'r'], ['DR', 'c'], ['ESZ', 'r'],
  ['POSITIONS', ''], ['FIN', 'r'],
  ['FIGURE · MARGIN · TIME · SP', ''],
  ['PACE · GEAR · TRIP · BB · NOTE · VID', ''],
];

function runKey(horseNo, run) {
  return `${horseNo}:${run.race_date}:${run.race_no}`;
}

function finClass(run) {
  if (run.place === 1) return 'win';
  if (run.place !== null && run.place <= 3) return 'placed';
  return 'unplaced';
}

function runRow(runner, run, index) {
  const key = runKey(runner.horse_no, run);
  const open = state.openRuns.has(key);
  const noted = noteShown(noteFor(runner.horse_name, run));
  const row = el('div', `run-row${open ? ' open' : ''}`
    + `${noted ? ` has-note${noted.system ? ' sys' : ''}` : ''}`);
  row.addEventListener('click', (e) => {
    if (e.target.closest('.marks')) return;   // icons own their clicks
    toggleRun(key, runner, run);
  });

  row.append(el('div', 'n', String(index + 1)));

  // ── when and where ──────────────────────────────────────────────────────
  const when = el('div', 'when');
  when.append(el('span', 'caret', open ? '▼' : '▶'));
  // One date format, defined once — brief 08 §1. An ISO date on screen is
  // a storage format that escaped.
  when.append(el('span', null, compactDate(run.race_date)));
  // Track, course, distance and going as text; the class as its own chip, so
  // it can be read at a glance and so "0" and "Griffin Race" stop rendering
  // as "C0" and "CGriffin Race". `conditionLabel` still builds the whole
  // string for tooltips and popover titles, where a chip cannot go.
  const where = [run.venue, run.course, run.distance ? `${run.distance}m` : null,
                 run.going].filter(Boolean).join(' ');
  if (where) when.append(el('span', 'cond', where));
  const cl = classCell(run.race_class);
  if (cl) when.append(cl);
  // The whole condition in words, for the reader whose window is narrow
  // enough that the cell has clipped it.
  when.title = conditionLabel(run);
  row.append(when);

  // ── how it was ridden ───────────────────────────────────────────────────
  // Once. It used to appear here as a badge and again in the trailing cell as
  // a bare initial, which read as two facts and was one.
  const st = el('div', 'st');
  st.append(el('span', styleClass(run.pace_style), run.pace_style ?? 'UNKNOWN'));
  row.append(st);

  // Clips at the tail rather than widening the row — with the whole name on
  // the tooltip, because "R Kingsc…" and "R Kingston" are different people.
  const jk = el('div', 'jockey', run.jockey ?? DASH);
  if (run.jockey) jk.title = run.jockey;
  row.append(jk);

  const runs = history(runner);
  const prev = runs[index + 1];
  const changed = prev?.trainer && run.trainer && prev.trainer !== run.trainer;
  const tr = el('div', `trainer${changed ? ' changed' : ''}`, run.trainer ?? DASH);
  if (changed) tr.title = `was ${prev.trainer} the run before`;
  else if (run.trainer) tr.title = run.trainer;
  row.append(tr);

  row.append(el('div', 'wt', String(run.actual_weight ?? DASH)));
  row.append(el('div', 'dr', drawText(run.draw)));

  // ── how fast away, and where it sat ─────────────────────────────────────
  // The draw says where it started; ESZ says what it did with it. A wide gate
  // and a fast beginning is a different run from a wide gate and a slow one,
  // and the positions that follow are unreadable without it.
  const esz = state.guide?.esz?.[`${run.race_date}:${run.race_no}:${run.horse_no}`];
  const eszCol = el('div', 'esz-col');
  eszCol.append(eszCell(esz));
  row.append(eszCol);

  // Four calls fit; the five-call route line ellipsises, so the sequence is
  // repeated whole on the tooltip.
  const pos = el('div', 'pos', positionsText(run.running_positions));
  if ((run.running_positions ?? []).length) {
    pos.title = `at each call: ${run.running_positions.join(' → ')}`;
  }
  row.append(pos);

  // A non-finisher shows its code, not a blank: WV and PU mean different things.
  row.append(el('div', `fin ${finClass(run)}`,
    run.place !== null && run.place !== undefined
      ? `${run.place}${run.dead_heat ? '=' : ''}` : (run.place_code ?? DASH)));

  const fg = el('div', 'fig-group');
  const above = run.et_figure !== null && run.et_figure >= 100;
  const figCls = run.et_figure === null || run.et_figure === undefined
    ? '' : above ? 'above' : 'below';
  fg.append(el('span', `fig ${figCls}`, run.et_figure === null
    || run.et_figure === undefined ? DASH : run.et_figure.toFixed(0)));
  // MARGIN, from whichever side the horse was on. A winner has no
  // lengths-behind — it is not behind anything — so this was blank on exactly
  // the runs worth reading it on, and "won" said nothing about whether it was
  // a nose or six lengths. A win now shows what it won BY, marked with a +
  // so it can never be misread as a beaten margin, and a dead heat says DH
  // because a margin of zero is a different fact from a narrow win.
  const beaten = run.lengths_behind;
  const won = run.win_margin;
  if (won !== null && won !== undefined) {
    const cell = el('span', `len won ${figCls}`,
      won === 0 ? 'DH' : `+${won.toFixed(2)}L`);
    cell.title = won === 0
      ? 'dead heat — no margin between the winners'
      : `won by ${won.toFixed(2)} lengths from the runner-up`;
    fg.append(cell);
  } else {
    fg.append(el('span', `len ${figCls}`,
      beaten === null || beaten === undefined ? DASH : `${beaten.toFixed(2)}L`));
  }
  fg.append(el('span', 't', run.finish_time_display ?? DASH));
  // THE PRICE IT WENT OFF AT, which is the number that says how the market
  // read the horse that day. It replaced the place dividend here: a dividend
  // is what a ticket paid and only exists on a placed run, so the column was
  // empty on most rows and told you about a bet nobody necessarily had on.
  // The starting price is on every run and is the same fact for all of them.
  if (run.win_odds !== null && run.win_odds !== undefined) {
    const sp = el('span', 'sp', num(run.win_odds, 1));
    sp.title = `starting price — ${run.race_date} race ${run.race_no}`;
    fg.append(sp);
  }
  row.append(fg);

  // ── the trailing cell ───────────────────────────────────────────────────
  const trail = el('div', 'trail');

  // How fast the RACE was run, which the running style alone cannot tell you:
  // led in a crawl and led in a sprint are opposite facts. Measured pace only
  // — the server sends nothing where it could not measure it, and a dash is
  // the honest reading of that.
  const pace = state.guide?.pace?.[`${run.race_date}:${run.race_no}`];
  const paced = paceCell(pace);
  paced.title = pace
    ? `the race was run ${pace.band.toLowerCase()}: ${pace.note}`
    : 'no sectionals for this race, so its pace was never measured';
  trail.append(paced);

  trail.append(gearCell(run, prev));

  // The stewards' prose as the tags derived from it. The full sentence stays
  // on the tooltip and in the expanded run — but a row that has to be READ is
  // a row that gets skipped, and the tag is the part that is comparable
  // between runs. A veterinary finding sorts to the front.
  const comment = run.incident_comment || run.running_comment || null;
  // Two, as on every other page. Three fit only by ellipsis, and "bum…",
  // "raced k…", "shifte…" is less readable than two whole tags and a count —
  // the tooltip carries the full list either way.
  const chips = tripTagChips(run.tags, { comment, limit: 2 });
  if (chips) {
    trail.append(chips);
  } else if (!(run.tags ?? []).length
             && (comment || (run.lane_notes ?? []).length)) {
    // Prose only when the vocabulary saw NOTHING. Tags that exist but are all
    // routine mean the stewards reported a clean run, and printing the
    // sentence they wrote — "No report." — puts a note in the trip column of
    // a horse that had no trip to report.
    const trip = el('span', 'trip', comment || run.lane_notes.join(' · '));
    trip.title = trip.textContent;
    trail.append(trip);
  }

  const marks = el('div', 'marks');
  const bb = state.guide?.blackbook?.[runner.horse_name];
  if (bb && bb.source_date === run.race_date && bb.source_race_no === run.race_no) {
    const dot = el('span', 'bb-src');
    dot.title = 'source run for a blackbook entry';
    marks.append(dot);
  }
  const note = noteFor(runner.horse_name, run);
  const pen = el('button', `icon${note ? ' has' : ''}`, '✎');
  pen.title = note ? note.note : 'note on this run';
  pen.addEventListener('click', (e) => { e.stopPropagation(); showNote(e, runner, run); });
  marks.append(pen);

  // Watch the run. Design note 04 §4 asks for a play control per run and gives
  // the URL pattern; it earns its keep most on the rows a trip tag flags,
  // because that is the moment you want to see what actually happened.
  const url = replayUrl(run.race_date, run.race_no);
  if (url) {
    const play = replayLink(url, '▶', 'icon play',
      `replay — ${run.race_date} race ${run.race_no}`);
    play.addEventListener('click', (e) => e.stopPropagation());
    marks.append(play);
  }
  trail.append(marks);

  row.append(trail);
  return row;
}


/** Gear, and what changed about it since the run before.
 *
 * Design note 03 §3: flag any run where gear differs from the previous run,
 * and mark FIRST-TIME gear distinctly — it is "one of the more reliable public
 * signals bettors watch for". Comparing against the immediately preceding run
 * is what makes it a signal; against some earlier run it is noise.
 */
function gearCell(run, prev) {
  const cell = el('span', 'gear');
  const now = (run.gear || '').trim();
  cell.append(document.createTextNode(now || DASH));

  // No previous run on record is not the same as no gear before — a horse's
  // first appearance in the archive cannot support a first-time claim.
  if (!prev) return cell;

  const before = new Set((prev.gear || '').split('/').map((g) => g.trim()).filter(Boolean));
  const after = new Set(now.split('/').map((g) => g.trim()).filter(Boolean));
  const added = [...after].filter((g) => !before.has(g));
  const removed = [...before].filter((g) => !after.has(g));

  const firstHere = state.guide?.gear_first?.[run.horse_name]
    ?.[`${run.race_date}:${run.race_no}`] ?? [];
  added.forEach((g) => {
    // First-time over the whole record, not just the six runs on screen.
    const firstEver = firstHere.includes(g);
    const chip = el('span', `gear-flag${firstEver ? ' first' : ''}`,
      `${g}${firstEver ? ' 1ST' : ''}`);
    chip.title = firstEver
      ? `${g} applied for the first time on record`
      : `${g} back on, off last start`;
    cell.append(chip);
  });
  removed.forEach((g) => {
    const chip = el('span', 'gear-flag off', g);
    chip.title = `${g} removed since last start`;
    cell.append(chip);
  });
  return cell;
}

export function noteFor(horseName, run) {
  return (state.notes[horseName] ?? []).find(
    (n) => n.race_date === run.race_date && n.race_no === run.race_no) ?? null;
}

/* ── one run, expanded ───────────────────────────────────────────────────── */

const SEGMENT_LABELS = ['1st 400', '2nd 400', '3rd 400', '4th 400', 'FINAL 400'];

function runDetail(runner, run) {
  const box = el('div', 'run-detail');

  const left = el('div', 'left');
  left.append(el('div', 'cap', 'SECTIONALS · POSITION AT EACH'));
  const splits = el('div', 'splits');
  const times = run.section_times ?? [];
  const positions = run.running_positions ?? [];
  if (!times.length) {
    splits.append(el('div', 'cap', 'NO SECTIONAL TIMES RECORDED FOR THIS RUN'));
  } else {
    const fastest = Math.min(...times);
    const slowest = Math.max(...times);
    times.forEach((t, i) => {
      const cell = el('div', 'split-box');
      // The final split is the one that names itself; the rest count forward.
      const label = i === times.length - 1 ? 'FINAL 400'
        : SEGMENT_LABELS[i] ?? `SEG ${i + 1}`;
      cell.append(el('div', 'seg', label));
      const val = el('div', 'val');
      const cls = t === fastest ? 'fast' : t === slowest ? 'slow' : 'even';
      val.append(el('span', `t ${cls}`, t.toFixed(2)));
      val.append(el('span', 'p', positions[i] ? `P${positions[i]}` : DASH));
      cell.append(val);
      const bar = el('div', 'bar');
      const fill = el('i', cls);
      // Longer bar = faster split, so the eye reads "more" as "better".
      const span = slowest - fastest || 1;
      fill.style.width = `${20 + 80 * (slowest - t) / span}%`;
      bar.append(fill);
      cell.append(bar);
      splits.append(cell);
    });
  }
  left.append(splits);

  const facts = el('div', 'run-facts');
  const fact = (k, v, cls) => {
    const d = el('div');
    d.append(el('k', null, `${k} `));
    d.append(el('span', cls ?? 'v', v ?? DASH));
    return d;
  };
  const first = positions[0];
  // JUMP is where it was at the first call; ESZ is how fast it got there,
  // standardised inside this race. The position alone cannot tell a slow
  // beginner from one that was simply drawn wide in a fast-run race.
  const esz = state.guide?.esz?.[`${run.race_date}:${run.race_no}:${run.horse_no}`];
  facts.append(fact('JUMP', first ? `P${first}` : null));
  const eszFact = fact('ESZ', esz == null ? null
    : `${esz > 0 ? '+' : MINUS}${Math.abs(esz).toFixed(2)}`);
  if (esz != null) {
    eszFact.classList.add(esz >= 0 ? 'esz-fast' : 'esz-slow');
    eszFact.title = esz >= 0
      ? 'faster away than this race\u2019s field, in standard deviations'
      : 'slower away than this race\u2019s field, in standard deviations';
  }
  facts.append(eszFact);
  facts.append(fact('LANE', (run.lane_notes ?? []).join(' · ') || null));
  facts.append(fact('GEAR', run.gear || null));
  facts.append(fact('SARR', run.sarr === null || run.sarr === undefined
    ? null : `${run.sarr.toFixed(3)} (rank ${run.sarr_rank ?? DASH})`));
  facts.append(fact('FIGURE', run.figure_display));
  left.append(facts);
  box.append(left);

  const q = el('div', 'quality');
  const capRow = el('div', 'cap-row');
  capRow.append(el('span', 'cap', 'RACE QUALITY · TOP 5 AND WHAT THEY DID NEXT'));
  const finishers = state.quality[`${run.race_date}:${run.race_no}`];
  if (finishers === undefined) {
    capRow.append(el('span', 'badge', 'LOADING'));
    q.append(capRow);
  } else {
    // "Won a race" becomes "won a race whose form held up". A horse that has
    // not run since is not a poor next run and must not count as one.
    const ran = finishers.filter((f) => f.next_place !== null);
    const good = ran.filter((f) => f.next_place <= 3).length;
    const verdict = !ran.length ? 'NOT YET TESTED'
      : good / ran.length >= 0.4 ? 'FORM HELD' : 'MODEST';
    const badge = el('span',
      `badge ${verdict === 'FORM HELD' ? 'held' : verdict === 'MODEST' ? 'modest' : ''}`,
      verdict);
    badge.title = `${good} of ${ran.length} top-five finishers placed next start`
      + (ran.length < finishers.length
        ? ` · ${finishers.length - ran.length} have not run since` : '');
    capRow.append(badge);
    q.append(capRow);

    finishers.forEach((f) => {
      const line = el('div', 'fin');
      line.append(el('span', 'p', String(f.place)));
      line.append(el('span', 'nm', f.horse_name));
      line.append(el('span', 'arrow', '→'));
      const unrun = f.next_place === null;
      const cls = unrun ? 'unrun' : f.next_place <= 3 ? 'good' : 'poor';
      line.append(el('span', `next ${cls}`,
        unrun ? DASH : String(f.next_place ?? f.next_place_code ?? DASH)));
      line.append(el('span', 'when', unrun ? 'not run' : f.next_date.slice(5)));
      const bar = el('div', 'bar');
      const fill = el('i', unrun ? '' : cls);
      fill.style.width = unrun ? '0%'
        : `${Math.max(10, 100 - (f.next_place - 1) * 12)}%`;
      bar.append(fill);
      line.append(bar);
      q.append(line);
    });
  }
  box.append(q);
  return box;
}

export function detailBlock(runner) {
  const box = el('div', 'horse-detail');
  box.append(trialBand(runner));
  const h2h = h2hBand(runner);
  if (h2h) box.append(h2h);

  const head = el('div', 'run-head');
  // Two of these labels are longer than the column beneath them can be
  // without taking width from something that must not lose it. They clip, and
  // carry themselves whole on the tooltip.
  RUN_HEAD.forEach(([label, cls]) => {
    const cell = el('div', cls || null, label);
    cell.title = label;
    head.append(cell);
  });
  box.append(head);

  const runs = history(runner);
  if (!runs.length) {
    box.append(el('div', 'trial-band', '').appendChild(
      el('div', 'empty', 'NO PRIOR RUNS ON RECORD')).parentElement);
    return box;
  }
  runs.forEach((run, i) => {
    box.append(runRow(runner, run, i));
    const note = noteShown(noteFor(runner.horse_name, run));
    if (note) {
      box.append(noteLine('run', `${note.system ? 'SYSTEM' : 'YOUR RUN'} NOTE · `
        + `${compactDate(run.race_date)}`, note));
    }
    if (state.openRuns.has(runKey(runner.horse_no, run))) {
      box.append(runDetail(runner, run));
    }
  });
  return box;
}
