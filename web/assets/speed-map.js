/* Speed Map — where the field will be at the first call, before the off.
 *
 * A gate ladder: one row per runner, innermost gate at the top, because the
 * gate is the one thing on this page that is not a projection. Everything else
 * is read against it.
 *
 * SETTLES AND LEADS are the pace model's (query/lead), the answer the Form Guide,
 * the Desk, the Briefing and the simulation above all read. Until 31 Dec 2026 this
 * page drew a formula of its own, and the two halves could name different leaders.
 *
 * TWO AXES THAT MUST NOT MERGE, and the page's whole shape follows from it:
 *
 *   the BAR   how quickly this horse habitually gets away — the ESZ trait,
 *             ranked inside this race. Nothing else. It is drawn in the amber
 *             edge hue.
 *   USUALLY   its habitual running style, as a chip in the --style-* hues.
 *   SETTLES   where it is expected to be in THIS field from THIS gate.
 *
 * A horse can be quick away and still settle midfield from gate 14, so a bar
 * that quietly included the draw would make the ladder unreadable — the gate is
 * already the y-axis. Design brief: pace and style are independent axes and
 * must not share a hue family.
 *
 * THE ESZ HERE IS THE TRAIT, NOT THE RUN. `vocab.js:eszCell` renders one run's
 * jump, standardised inside that race, and positive is faster there. This page
 * shows a horse's HABITUAL early speed across its history, where lower is
 * quicker — the race has not been run, so there is no jump to measure.
 * `tests/test_esz.py:test_it_is_not_the_sarr_component` exists to stop the two
 * being conflated, and calling eszCell here would do exactly that.
 */
import { api } from './api.js';
import { el, $, DASH, renderNav, styleBadge, drawText, ordinal } from './vocab.js';
import { context } from './context.js';
import { install as installPalette } from './palette.js';
import { createDayPanel } from './shape-day.js';
import { createShapePanel } from './shape-sim.js';

// The thirds the Form Guide's pace map files the field in.
const THIRD_TITLE = { front: 'the front third', mid: 'the middle third', back: 'the back third' };

const state = { date: null, race: 1, races: [], map: null, error: null };

// The race simulation, under the ladder: how the race may be run, from
// jobs/sim_card's record (shape-sim.js). Re-read only when the race changes.
let shape = null;
let shapeShown = null;
// TODAY'S RACES (shape-day.js): the meeting's finished races, read once per meeting
let dayPanel = null;
let dayShown = null;


/* ── chrome ──────────────────────────────────────────────────────────────── */

function renderStrip() {
  $('race-chips').replaceChildren(...state.races.map((r) => {
    const b = el('button', 'race-chip', `R${r.race_no}`);
    b.setAttribute('aria-pressed', String(r.race_no === state.race));
    b.title = `${r.distance ?? DASH}m · ${r.field_size} runners`;
    b.addEventListener('click', () => context.setRace(r.race_no));
    return b;
  }));
}

/** Who is likeliest to lead, and how far to trust it.
 *
 *  The error is stated in positions, recomputed per race: a 14-runner field and
 *  an 8-runner field are not the same number of positions, and quoting one
 *  number for both would be wrong in the direction that flatters it. */
function renderPrecision(race) {
  const likely = $('likely');
  likely.hidden = !race?.likely?.length;
  if (!race) { $('precision').textContent = ''; return; }
  if (!race.scored) {
    $('precision').textContent = state.date < (state.map.scored_from ?? '')
      ? `THE PACE MODEL SCORED ITS FIRST CARD ON ${state.map.scored_from}, SO THIS ONE HAS `
        + 'NO ANSWER ON WHO WOULD LEAD. THE GATE, THE HABIT AND THE EARLY SPEED ARE BELOW.'
      : 'THE PACE MODEL HAS NOT SCORED THIS RACE YET.';
    return;
  }
  const [first, ...rest] = race.likely;
  const others = rest.filter((r) => r.pct >= 10).map((r) => `#${r.horse_no} ${r.horse_name} ${r.pct}%`);
  likely.replaceChildren(
    el('span', 'k', race.clear ? 'CLEAR LEADER' : 'LIKELIEST TO LEAD'),
    el('span', 'v', `#${first.horse_no} ${first.horse_name} ${first.pct}%`),
    el('span', 'o', others.length ? `then ${others.join(' · ')}` : ''));
  const n = race.field_size ?? 0;
  const rec = state.map.record;
  const said = ['IT SAYS WHO GOES FORWARD, NOT WHO WINS.'];
  if (rec && n > 1) {
    said.push(`THIS SEASON IT HAS BEEN ABOUT ${(rec.off_share * (n - 1)).toFixed(1)} POSITIONS OUT `
      + `A HORSE IN A FIELD OF ${n}`
      + (rec.first_choice_led ? `, AND ITS FIRST CHOICE LED ${Math.round(100 * rec.first_choice_led)}% `
        + `OF ${rec.races} RACES.` : '.'));
  }
  $('precision').textContent = said.join(' ');
}


/* ── the ladder ──────────────────────────────────────────────────────────── */

/** How quickly it gets away, as a bar. `esz_rank` is 0 for the quickest in the
 *  race, so the bar is its complement: a long bar is a fast beginner. */
function awayBar(runner) {
  const wrap = el('div', 'away');
  if (runner.esz_rank === null || runner.esz_rank === undefined) {
    wrap.append(el('span', 'away-none', runner.away_reason ?? 'no early speed'));
    return wrap;
  }
  const share = 1 - runner.esz_rank;
  const track = el('div', 'away-track');
  // Four steps by rank inside this race. `esz_rank` is 0 for the quickest, so
  // the top quarter of the field is `fast` and the bottom quarter `slow`.
  const band = share >= 0.75 ? 'fast'
    : share >= 0.5 ? 'quick'
      : share >= 0.25 ? 'steady' : 'slow';
  const fill = el('div', `away-fill ${band}`);
  fill.style.width = `${(share * 100).toFixed(1)}%`;
  track.append(fill);
  wrap.append(track);
  const pct = el('span', 'away-rank', `${Math.round(share * 100)}`);
  pct.title = `quicker away than ${Math.round(share * 100)}% of this field, `
            + 'across its own recent form';
  wrap.dataset.away = band;
  wrap.append(pct);
  return wrap;
}

function settleCell(runner, field) {
  if (runner.settle_rank === null) return el('span', 'band band-none', DASH);
  const cell = el('span', `band band-${runner.third}`, ordinal(runner.settle_rank));
  cell.title = `expected to settle ${ordinal(runner.settle_rank)} of ${field}: ${THIRD_TITLE[runner.third]}`;
  return cell;
}

function leadCell(runner, likely) {
  if (runner.lead_pct === null) return el('span', 'lead-pct none', DASH);
  const cell = el('span', `lead-pct${runner.horse_no === likely?.horse_no ? ' first' : ''}`,
                  `${runner.lead_pct}%`);
  cell.title = 'its chance of being in front at the first call';
  return cell;
}

function ladderRow(runner, race) {
  const row = el('div', 'rung');
  if (runner.reason) row.classList.add('rung-unprojected');

  row.append(el('div', 'gate', drawText(runner.draw)));

  const who = el('div', 'who');
  who.append(el('span', 'no', String(runner.horse_no)));
  who.append(el('span', 'name', runner.horse_name));
  row.append(who);

  row.append(el('div', 'jockey', runner.jockey ?? DASH));

  const profile = el('div', 'profile');
  profile.append(styleBadge(runner.style));
  row.append(profile);

  row.append(awayBar(runner));
  const proj = el('div', 'proj');
  proj.append(settleCell(runner, race.projected));
  const leads = el('div', 'leads');
  leads.append(leadCell(runner, race.likely[0]));
  row.append(proj, leads);
  return row;
}

function renderLadder(race) {
  const host = $('ladder');
  if (!race || !race.runners.length) {
    host.replaceChildren(el('p', 'empty', state.error
      ? `Could not load the speed map: ${state.error}`
      : 'Nothing stored for this card yet — '
        + 'jobs.project_card --pending writes it.'));
    return;
  }
  const head = el('div', 'rung rung-head');
  for (const [cls, label] of [['gate', 'GATE'], ['who', 'HORSE'],
                              ['jockey', 'JOCKEY'], ['profile', 'USUALLY'],
                              ['away', 'AWAY'], ['proj', 'SETTLES'], ['leads', 'LEADS']]) {
    head.append(el('div', cls, label));
  }
  host.replaceChildren(head, ...race.runners.map((r) => ladderRow(r, race)));
}

/** The runners the model will not place, with the reason for each.
 *
 *  `query/model.py:_unscored` is the pattern: name them, do not count them. A
 *  season opener is full of first-starters, and a page that silently showed 108
 *  of 114 would be reporting a complete card. */
function renderUnprojected(race) {
  const host = $('unprojected');
  const rows = race?.unprojected ?? [];
  host.hidden = rows.length === 0;
  if (!rows.length) return;
  const head = el('div', 'unproj-head',
    `${rows.length} RUNNER${rows.length === 1 ? '' : 'S'} WITHOUT AN ANSWER`);
  host.replaceChildren(head, ...rows.map((r) => {
    const line = el('div', 'unproj-row');
    line.append(el('span', 'gate', drawText(r.draw)));
    line.append(el('span', 'name', r.horse_name));
    line.append(el('span', 'why', r.reason));
    return line;
  }));
}


/* ── loading ─────────────────────────────────────────────────────────────── */

async function load() {
  if (!state.date) return;
  state.error = null;
  try {
    const out = await api.speedMap(state.date);
    state.map = out;
  } catch (e) {
    // Say what went wrong. A silently empty ladder is indistinguishable from a
    // card nobody has projected yet, and those need different fixes.
    state.map = null;
    state.error = e.message;
  }
  render();
}

function render() {
  renderStrip();
  const race = state.map?.races?.find((r) => r.race_no === state.race) ?? null;
  renderPrecision(race);
  renderLadder(race);
  renderUnprojected(race);
  $('strip-note').textContent = state.map?.pace_model
    ? `PACE MODEL ${state.map.pace_model.toUpperCase()}` : '';
  const key = `${state.date}/${state.race}`;
  if (shape && key !== shapeShown) {
    shapeShown = key;
    shape.show(state.date, state.race);
  }
  if (dayPanel && state.date && state.date !== dayShown) {
    dayShown = state.date;
    dayPanel.show(state.date);
  }
}

async function onContext(ctx, what) {
  state.date = ctx.date;
  state.race = ctx.race;
  state.races = ctx.races ?? [];
  if (what === 'meeting' || !state.map || state.map.race_date !== state.date) {
    await load();
  } else {
    render();
  }
}

function onKey(e) {
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
  if (!/^[1-9]$/.test(e.key)) return;
  context.setRace(Number(e.key));
}

async function init() {
  renderNav($('nav'), 'speed-map.html');
  installPalette();
  shape = createShapePanel($('shape-body'));
  dayPanel = createDayPanel($('shape-day'), { onApply: (v) => shape.setScenario(v) });
  document.addEventListener('keydown', onKey);
  context.onChange(onContext);
  await context.init();
  await onContext(context, 'meeting');
}

init();
