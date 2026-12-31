/* Form Guide — ported from web/design-source/Form Guide.dc.html.
 *
 * The artboard's central idea is ONE grid template, shared by the card header,
 * every horse row and every run row inside an expanded horse. A run lines up
 * column-for-column under the horse it belongs to, so the eye tracks straight
 * down instead of re-finding the columns at each level. It is in formguide.css
 * as --fg-grid and nothing here overrides it.
 *
 * Three levels of detail, each a click deeper: the card, a horse's six runs,
 * one run's sectionals and the quality of the race it came from.
 */
import { api, signed } from './api.js';
import { $, DASH, classLabel, el, ordinal, renderNav } from './vocab.js';
import { context } from './context.js';
import { install as installPalette } from './palette.js';
import { loadTags } from './review.js';
import { sidePanel } from './side-panel.js';
import { COLS, state } from './form-guide-state.js';
import { horseRow, renderHead, sortedRunners } from './form-guide-card.js';
import { detailBlock } from './form-guide-runs.js';
import { hidePopover, renderAside } from './form-guide-aside.js';
import { renderPaceMap } from './form-guide-pace.js';
/* ── chrome ──────────────────────────────────────────────────────────────── */

function renderStrip() {
  $('race-chips').replaceChildren(...state.races.map((r) => {
    const b = el('button', 'race-chip', `R${r.race_no}`);
    b.setAttribute('aria-pressed', String(r.race_no === state.race));
    b.title = `${r.distance ?? DASH}m · ${r.field_size} runners`;
    b.addEventListener('click', () => selectRace(r.race_no));
    return b;
  }));

  const sortBox = $('sort-state');
  if (state.sort) {
    const chip = el('button', 'sort-chip');
    const col = COLS.find((c) => c.key === state.sort);
    chip.append(document.createTextNode(
      `SORTED ${col?.label ?? state.sort} ${state.sortDir > 0 ? '▲' : '▼'} `));
    chip.append(el('span', 'clear', '× NUMBER'));
    chip.addEventListener('click', () => { state.sort = null; render(); });
    sortBox.replaceChildren(chip);
  } else {
    sortBox.replaceChildren();
  }
  $('open-count').textContent = `${state.open.size} EXPANDED`;
}

/* Design note 03 §7: one value for the whole race, five steps, blue to red,
   and a different axis from a horse's running style. Measured from sectionals
   where the race has been run; projected from the field's styles where it has
   not, and said to be a projection either way it goes. */
const PACE_STEPS = ['Very Slow', 'Slow', 'Neutral', 'Fast', 'Very Fast'];

function renderRaceHeader() {
  const race = state.guide?.race;
  const host = $('race-hdr');
  if (!race) { host.replaceChildren(); return; }

  const box = el('div', 'no-box');
  box.append(el('span', 'no', `R${race.race_no}`));
  box.append(el('span', 'off', race.off_time ?? DASH));

  const facts = el('div', 'facts');
  const fact = (k, v) => {
    const d = el('div');
    d.append(el('k', null, `${k} `));
    d.append(document.createTextNode(v ?? DASH));
    return d;
  };
  facts.append(fact('DIST', race.distance ? `${race.distance}m` : null));
  // The same words the run rows use. Printed raw this said "CLASS 0" for a
  // Group race and "CLASS Griffin Race" for a Griffin, so the header and the
  // rows beneath it named the same race two different ways.
  facts.append(fact('CLASS', classLabel(race.race_class)));
  facts.append(fact('GOING', race.going));
  facts.append(fact('COURSE', race.course));
  facts.append(fact('FIELD', String(race.field_size)));

  const p = state.pace;
  // An unrun race reads its projection from the pace map: the field's odds of each pace. The
  // leader count it replaces named the band no better than chance (27.7% against 25.7%).
  const pv = !p?.measured && state.paceView?.odds ? state.paceView : null;
  const band = pv ? { Fast: 'Fast', Even: 'Neutral', Slow: 'Slow' }[pv.call] : p?.band;
  const pace = el('div', `pace${p && !p.confident && !pv ? ' unsure' : ''}`);
  pace.append(el('k', null, 'RACE PACE'));
  const step = band ? PACE_STEPS.indexOf(band) : -1;
  const scale = el('div', 'pace-scale');
  PACE_STEPS.forEach((_, i) => {
    const cell = el('i', `p${i + 1}${i === step ? ' on' : ''}`);
    cell.title = PACE_STEPS[i];
    scale.append(cell);
  });
  pace.append(scale);
  pace.append(el('span', `pace-name${step >= 0 ? ` p${step + 1}` : ''}`,
    pv ? `${pv.call} ${Math.round(pv.odds[pv.call] * 100)}%` : (p?.band ?? 'no read')));
  // Measured and projected are different claims and the header says which.
  if (band) pace.append(el('span', 'qual', p?.measured ? 'measured' : 'projected'));
  if (pv) {
    pace.title = `projected from the field on paper: fast ${Math.round(pv.odds.Fast * 100)}% · `
      + `even ${Math.round(pv.odds.Even * 100)}% · slow ${Math.round(pv.odds.Slow * 100)}% — `
      + 'the pace map below says who each pace has suited';
  } else if (p) {
    pace.title = !p.band
      ? 'no runner in this race has an established running style'
      : p.measured
        ? `measured: ${p.note}`
        : `projected from ${p.field_size - p.unknown} of ${p.field_size} classified `
          + `runners · pressure ${p.pressure} · usually lead: ${p.leaders.join(', ') || 'none'}`
          + (p.confident ? '' : ' · too few classified to read confidently');
  }
  facts.append(pace);

  host.replaceChildren(box, facts, el('div', 'note',
    'FIGURE 100 = MID-FIELD · +1 = A LENGTH AHEAD OF IT · SIX RUNS, NEWEST LEFT'));
}

/* ── render ──────────────────────────────────────────────────────────────── */

function renderFoot() {
  const foot = $('fg-foot');
  foot.replaceChildren();
  const add = (text, cls) => foot.append(el('span', cls ?? null, text));
  add('CLICK A COLUMN TO SORT · CLICK A HORSE FOR ITS SIX RUNS · CLICK A RUN FOR SECTIONALS');
  add('■ BLACKBOOK', 'book');
  add('TRIP TROUBLE', 'trip');
  add('■ TRAINER CHANGE', 'violet');
  add('WEIGHT SWING', 'swing');
  add('✎ NOTE — RUN OR TRIAL', 'book');
  add('TIMES m:ss.xx · SPLITS ss.xx');
  add('FIGURE 100 = MID-FIELD · 1 POINT = 1 LENGTH', 'right');
}

export function render() {
  renderStrip();
  renderRaceHeader();
  renderPaceMap($('pace-map'), render);
  renderHead();

  const host = $('runners');
  if (!state.guide) {
    host.replaceChildren(el('div', 'fit-sub', 'LOADING'));
    renderAside();
    return;
  }
  const rows = [];
  sortedRunners().forEach((r) => {
    const row = horseRow(r);
    // Tagged so the ?horse= arrival can find it without re-deriving the sort.
    row.dataset.horse = r.horse_name;
    rows.push(row);
    if (state.open.has(r.horse_no)) rows.push(detailBlock(r));
  });
  host.replaceChildren(...(rows.length ? rows : [el('div', 'fit-sub', 'NO RUNNERS')]));
  renderAside();
  renderFoot();
}

/** Open and show the horse the search sent us to.
 *
 * The palette has always put `?horse=NAME` on the URL and this page has never
 * read it, so arriving from a search meant landing on a card and hunting for
 * the name by eye. It now opens that horse the way a click would and scrolls
 * it into view.
 *
 * Runs once per arrival, not on every render: re-opening a horse the reader
 * has since collapsed would make the row impossible to close.
 */
function focusSearchedHorse() {
  if (state.focusedFromUrl) return;
  const wanted = new URLSearchParams(window.location.search).get('horse');
  if (!wanted || !state.guide) return;
  const runner = (state.guide.race?.runners ?? []).find(
    (r) => r.horse_name?.toUpperCase() === wanted.toUpperCase());
  if (!runner) return;                 // not in this race; leave the card alone
  state.focusedFromUrl = true;
  state.open.add(runner.horse_no);
  loadH2H(runner);
  render();
  const row = $('runners').querySelector(
    `[data-horse="${CSS.escape(runner.horse_name)}"]`);
  if (row) {
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    row.classList.add('row-found');
    setTimeout(() => row.classList.remove('row-found'), 2200);
  }
}

/* ── interaction ─────────────────────────────────────────────────────────── */

export function toggleHorse(no) {
  if (state.open.has(no)) state.open.delete(no);
  else {
    state.open.add(no);
    const runner = state.guide.race.runners.find((r) => r.horse_no === no);
    if (runner) loadH2H(runner);
  }
  render();
}

export async function toggleRun(key, runner, run) {
  if (state.openRuns.has(key)) {
    state.openRuns.delete(key);
    render();
    return;
  }
  state.openRuns.add(key);
  render();
  const qk = `${run.race_date}:${run.race_no}`;
  if (state.quality[qk] === undefined) {
    try {
      const body = await api.raceQuality(run.race_date, run.race_no);
      state.quality[qk] = body.finishers;
    } catch { state.quality[qk] = []; }
    render();
  }
}

let fitToken = 0;

export async function focusHorse(runner) {
  if (state.focus?.horse_name === runner.horse_name) return;
  state.focus = runner;
  renderAside();
  const race = state.guide.race;
  const token = ++fitToken;
  try {
    const q = [
      race.distance ? `distance=${race.distance}` : null,
      race.course ? `course=${encodeURIComponent(race.course)}` : null,
      race.going ? `going=${encodeURIComponent(race.going)}` : null,
      race.surface ? `surface=${encodeURIComponent(race.surface)}` : null,
      `before=${race.race_date}`,
    ].filter(Boolean).join('&');
    const body = await api.conditionFit(runner.horse_name, `?${q}`);
    // A slower earlier hover must not overwrite the panel the user is on now.
    if (token !== fitToken) return;
    state.fit = body.cells;
    state.fitFor = runner.horse_name;
  } catch {
    if (token !== fitToken) return;
    state.fit = [];
    state.fitFor = runner.horse_name;
  }
  renderAside();
}

/** Head to head against the rest of TODAY's field. One call per opponent, so
 *  it runs only when a horse is actually expanded. */
async function loadH2H(runner) {
  if (state.h2h[runner.horse_name]) return;
  const race = state.guide.race;
  const others = race.runners.filter((r) => r.horse_name !== runner.horse_name);
  const found = [];
  await Promise.all(others.map(async (other) => {
    try {
      const body = await api.headToHead(runner.horse_name, other.horse_name,
                                        race.race_date);
      if (!body.meetings.length) return;
      const last = body.meetings[0];
      // The swing is the gap BETWEEN the pair, not each horse's own weight --
      // both going up 5lb have not changed relative to one another.
      const gapNow = (runner.actual_weight !== null && other.actual_weight !== null)
        ? runner.actual_weight - other.actual_weight : null;
      const gapThen = body.last_weight_gap;
      // WHO the change favours. The gap is THIS horse minus the other, so a
      // fall means this horse carries less relative to it than last time and
      // is the one better off. Working that out from two signed numbers is
      // the step that was going wrong.
      const move = (gapThen === null || gapNow === null)
        ? null : gapNow - gapThen;
      found.push({
        other_no: other.horse_no,
        other: `${other.horse_no} ${other.horse_name}`,
        record: `${body.record.a}-${body.record.b}`,
        meetings: body.meetings.length,
        last_date: last.race_date,
        last_cond: `${last.distance ?? DASH}m ${last.going ?? ''}`.trim(),
        last_line: `${ordinal(last.pa)}${last.wa ? ` (${last.wa})` : ''}`
          + ` · ${ordinal(last.pb)}${last.wb ? ` (${last.wb})` : ''}`,
        gap_then: gapThen === null ? null : signed(gapThen, 0),
        gap_now: gapNow === null ? null : signed(gapNow, 0),
        swing: move === null ? null : Math.abs(move),
        // `mine` when this horse came down relative to the other.
        favours: move === null || move === 0 ? null
          : (move < 0 ? 'mine' : 'theirs'),
        favours_name: move === null || move === 0 ? null
          : (move < 0 ? runner.horse_name : other.horse_name),
        favours_lb: move === null ? null : Math.abs(move),
        gate_then: last.da, gate_now: runner.draw,
        other_gate_then: last.db, other_gate_now: other.draw,
      });
    } catch { /* a pair with no shared history is the norm, not an error */ }
  }));
  state.h2h[runner.horse_name] = found.sort(
    (a, b) => (b.last_date ?? '').localeCompare(a.last_date ?? ''));
  render();
}

function selectRace(no) {
  context.setRace(no);
}

async function loadRace() {
  state.open.clear();
  state.openRuns.clear();
  state.h2h = {};
  state.trials = {};
  state.focus = null;
  state.fit = null;
  state.fitFor = null;
  hidePopover();
  try {
    const [guide, pace, paceView] = await Promise.all([
      api.formGuide(state.date, state.race, 6),
      api.racePace(state.date, state.race).catch(() => null),
      // The pace map is beside the form, never in its way: a failure leaves it out.
      api.paceMap(state.date, state.race).catch(() => null),
    ]);
    state.guide = guide;
    state.pace = pace;
    state.paceView = paceView;
  } catch (e) {
    state.guide = null;
    $('runners').replaceChildren(el('div', 'fit-sub', `failed to load: ${e.message}`));
    return;
  }
  render();

  // Blackbook and notes are per-card and load after the grid is on screen, so
  // a slow lookup never delays the form itself.
  const names = state.guide.race.runners.map((r) => r.horse_name);
  const [book, notes, trials] = await Promise.all([
    api.meetingBlackbook(state.date).catch(() => null),
    api.notes(names).catch(() => ({ notes: {} })),
    // `before` the race being reviewed: a trial run after it was not available
    // when it was run, and showing it would let hindsight into a form guide.
    api.trialsForHorses(names, state.date).catch(() => ({ trials: {} })),
  ]);
  state.guide.blackbook = {};
  state.guide.tiers = {};
  (book?.entries ?? [])
    .filter((e) => e.race_no === state.race)
    .forEach((e) => {
      if (e.book_tier) state.guide.tiers[e.horse_name] = e.book_tier;
      // A noted horse outside the book rides in the same list for Race Day's
      // band; here it must not read as booked, or the note form would refuse
      // to book it ("already in the blackbook").
      if (e.origin !== 'note') state.guide.blackbook[e.horse_name] = e;
    });
  state.notes = notes.notes ?? {};
  state.trials = trials.trials ?? {};
  render();
  focusSearchedHorse();
}

/* Layer 1 owns the meeting; the page reacts to it. */
async function onContext(_ctx, what) {
  state.date = context.date;
  state.races = context.races;
  state.race = context.race;
  if (what === 'date') {
    state.guide = null;
    render();
    return;
  }
  await loadRace();
}

function onKey(e) {
  if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA'
      || e.target.tagName === 'SELECT') return;
  if (e.key === 'Escape') { hidePopover(); return; }
  if (!/^[1-9]$/.test(e.key)) return;
  const no = Number(e.key);
  if (state.races.some((r) => r.race_no === no)) selectRace(no);
}

async function init() {
  renderNav($('nav'), 'form-guide.html');
  installPalette();
  $('expand-all').addEventListener('click', () => {
    (state.guide?.race?.runners ?? []).forEach((r) => {
      state.open.add(r.horse_no);
      loadH2H(r);
    });
    render();
  });
  $('collapse-all').addEventListener('click', () => {
    state.open.clear();
    state.openRuns.clear();
    render();
  });
  document.addEventListener('keydown', onKey);
  sidePanel({ panel: $('fit-panel'), toggle: $('fit-toggle'), key: 'form-guide-fit' });

  await loadTags();
  context.onChange(onContext);
  await context.init();
  await onContext(context, 'meeting');
}

init();
