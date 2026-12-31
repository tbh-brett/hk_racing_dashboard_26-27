/* form-guide-pace.js — the Form Guide's pace map: where each runner should settle, how fast the
 * field says the race will be run, and what each third of the field has done when a race was run
 * each way. Everything is read from /api/pacemap (query/pace_view); nothing is computed here but
 * which pace the fit is read under.
 *
 * The lens is the reader's, never the page's, and it is chosen race by race:
 *   AS PROJECTED  the three paces weighed by the field's own odds. Those are seldom far from the
 *                 base rates, so this rarely marks anyone -- which is the honest answer. The
 *                 default for a race still to run.
 *   FAST / EVEN / SLOW  presume that pace and see who it has suited.
 *   AS RUN        a race already run, read at the pace it was run at. Its default.
 *
 * The figures are measured AFTER the fact, on every race since 2019 at its final price. They say
 * what happened to each type of horse when a race WAS run that way; the odds say how likely that
 * is. The two are shown side by side and never merged into one number dressed as a forecast.
 *
 * The field is drawn bird's-eye (form-guide-shape.js): settled and at the home turn, by lengths
 * and lane. Where a course has no simulation tables to space it by, the thirds stand in.
 */
import { drawText, el, isLiveBooking, ordinal } from './vocab.js';
import { state } from './form-guide-state.js';
import { renderShape } from './form-guide-shape.js';
import { bookClass, bookWord, stateWord } from './book-origin.js';

const SCENARIOS = ['Fast', 'Even', 'Slow'];
const THIRDS = [['front', 'FRONT THIRD'], ['mid', 'MIDDLE THIRD'], ['back', 'BACK THIRD']];
// A third that placed this far from its price under the lens is marked; inside it, nothing.
const MARK = 0.05;
const OPEN_KEY = 'form-guide-pace-open';
// The pace a reader presumes belongs to ONE race: carried into the next it would mark that field on
// an assumption nobody made about it. Kept per race for the page session, never across races.
const lenses = new Map();
const raceKey = (view) => `${view.race_date}:${view.race_no}`;

const pct = (x) => `${Math.round(x * 100)}%`;
const times = (x) => (x == null ? '–' : `${x.toFixed(2)}×`);
const runs = (n) => (n == null ? '' : `${n.toLocaleString()} runs`);

/** The lens in force for this race: the reader's choice, else AS RUN where the race has been run
 *  (a measured pace is a fact, not a presumption), else AS PROJECTED. */
export function lensOf(view) {
  const ran = Boolean(view?.measured?.scenario);
  const l = lenses.get(raceKey(view)) ?? (ran ? 'run' : 'projected');
  return l === 'run' && !ran ? 'projected' : l;
}

function scenarioOf(view, lens) {
  if (lens === 'run') return view.measured?.scenario ?? null;
  return SCENARIOS.includes(lens) ? lens : null;
}

/** One runner's fit under the lens: {win, place, n, finish} or null. */
export function fitUnder(view, runner, lens) {
  const f = runner?.fit;
  if (!f) return null;
  if (lens === 'projected') return f.projected ? { ...f.projected, n: null, finish: null } : null;
  const s = scenarioOf(view, lens);
  return s && f[s] ? f[s] : null;
}

function markOf(fit) {
  if (!fit || fit.place == null) return null;
  if (fit.place >= 1 + MARK) return 'up';
  if (fit.place <= 1 - MARK) return 'down';
  return null;
}

const FINISH = { quickens: 'usually quickens late', holds: 'usually holds its speed', fades: 'usually fades late' };

/** Who the runner is, where it should be, and what its type has done under the lens. */
function describe(view, runner, lens) {
  const p = runner.profile ?? {};
  const lines = [`${runner.horse_no} ${runner.horse_name} · gate ${drawText(runner.draw)}`];
  if (runner.settle_rank) {
    lines.push(`expected to settle ${ordinal(runner.settle_rank)} of ${view.field}`
      + (runner.source === 'shape' ? ' (pace model)' : ' (its own habit — the pace model has no score)')
      + (runner.p_lead != null ? ` · leads ${pct(runner.p_lead)} of the time` : ''));
  }
  if (p.early_share != null) {
    lines.push(`usually ${pct(p.early_share)} of the field ahead of it early`
      + (p.front_rate != null ? ` · 1st or 2nd early in ${pct(p.front_rate)} of its last runs` : '')
      + (p.finish ? ` · ${FINISH[p.finish]}` : ''));
  } else {
    lines.push('no run on record to read a profile from');
  }
  const f = runner.fit;
  if (f) {
    lines.push('');
    SCENARIOS.forEach((s) => {
      const c = f[s];
      if (!c) return;
      lines.push(`if run ${s.toLowerCase()}: its third placed ${times(c.place)} its price, won ${times(c.win)}`
        + ` (${runs(c.n)})`
        + (c.finish ? `; ${p.finish === 'quickens' ? 'quickeners' : p.finish === 'holds' ? 'holders' : 'faders'}`
          + ` of its third placed ${times(c.finish.place)}, won ${times(c.finish.win)} (${runs(c.finish.n)})` : ''));
    });
    if (f.projected) {
      lines.push(`weighted by this field's odds: placed ${times(f.projected.place)}, won ${times(f.projected.win)}`);
    }
    lines.push('', 'Measured after the fact on every race since 2019, against the final price.');
  }
  return lines.join('\n');
}

/** The small ▲/▼ in a horse row's STYLE cell: its third under the lens, when it is marked. */
export function paceMark(horseNo) {
  const view = state.paceView;
  if (!view) return null;
  const runner = view.runners.find((r) => r.horse_no === horseNo);
  if (!runner) return null;
  const lens = lensOf(view);
  const m = markOf(fitUnder(view, runner, lens));
  if (!m) return null;
  const mark = el('span', `pace-mark ${m}`, m === 'up' ? '▲' : '▼');
  mark.title = describe(view, runner, lens);
  return mark;
}

function oddsBox(view) {
  const box = el('span', 'pm-odds');
  if (!view.odds) {
    box.append(el('span', 'pm-dim', 'no pace record fitted yet — run jobs.fit_pace_view'));
    return box;
  }
  box.append(el('k', null, 'THE FIELD SAYS'));
  SCENARIOS.forEach((s) => {
    const cell = el('span', `pm-chance ${s.toLowerCase()}${view.call === s ? ' call' : ''}`);
    cell.append(el('b', null, s.toUpperCase()));
    cell.append(document.createTextNode(` ${pct(view.odds[s])}`));
    box.append(cell);
  });
  const rec = view.record;
  if (rec) {
    // Its record beside it, not only on hover: a projection that is right 42% of the time is
    // a different thing from one that is right 80%, and the page must not leave that to a guess.
    box.append(el('span', 'pm-rec', `right ${pct(rec.called_right)} of `
      + `${rec.tested_races.toLocaleString()} races · ${pct(rec.chance)} by chance`));
    box.title = `From the field on paper: how many habitually go forward, how quick they begin, `
      + `the trip, course and going. Tested on ${rec.tested_races.toLocaleString()} races from `
      + `${rec.from_season}-${String((rec.from_season + 1) % 100).padStart(2, '0')}, each by a fit `
      + `on the seasons before it: it named the pace right ${pct(rec.called_right)} of the time, `
      + `against ${pct(rec.chance)} by chance.`
      + (view.call_record
        ? `\nA ${view.call.toLowerCase()} call this strong came true in ${pct(view.call_record.came_true)} `
          + `of ${view.call_record.races.toLocaleString()} races.`
        : '');
  }
  return box;
}

function lensButtons(view, lens, onLens) {
  const box = el('span', 'pm-lens');
  box.append(el('k', null, 'READ AS'));
  const opts = [['projected', 'PROJECTED'], ['Fast', 'FAST'], ['Even', 'EVEN'], ['Slow', 'SLOW']];
  if (view.measured?.scenario) opts.push(['run', 'AS RUN']);
  opts.forEach(([key, label]) => {
    const b = el('button', `pm-btn ${key.toLowerCase()}`, label);
    b.setAttribute('aria-pressed', String(lens === key));
    b.addEventListener('click', () => {
      lenses.set(raceKey(view), key);
      onLens();
    });
    box.append(b);
  });
  return box;
}

function chip(view, runner, lens) {
  const m = markOf(fitUnder(view, runner, lens));
  const c = el('span', `pm-chip${m ? ` ${m}` : ''}${runner.source === 'habit' ? ' habit' : ''}`);
  c.append(el('b', null, String(runner.horse_no)));
  c.append(el('span', 'nm', runner.horse_name));
  if (runner.p_lead != null && runner.p_lead >= 0.1) c.append(el('span', 'ld', `L${Math.round(runner.p_lead * 100)}`));
  if (m) c.append(el('span', 'mk', m === 'up' ? '▲' : '▼'));
  c.title = describe(view, runner, lens);
  return c;
}

function reading(view, lens) {
  const sum = view.summary;
  if (!sum) return 'The fit figures appear once jobs.fit_pace_view has run.';
  const s = scenarioOf(view, lens);
  if (!s) {
    const dev = Math.max(...view.runners.map((r) => Math.abs((r.fit?.projected?.place ?? 1) - 1)));
    return `AS PROJECTED · the field leans ${view.call?.toLowerCase() ?? '–'}. Weighed by its odds, no `
      + `third moves more than ${Math.round(dev * 100)}% from its place price — the pace is the hardest `
      + `thing on the card to call. Choose FAST, EVEN or SLOW to presume one and see who it suits.`;
  }
  const t = (k) => sum[s][k];
  const head = lens === 'run'
    ? `AS RUN · ${view.measured.band.toUpperCase()} (${view.measured.reading > 0 ? '+' : ''}`
      + `${view.measured.reading.toFixed(2)} s/400 against the day's standard)`
    : `IF RUN ${s.toUpperCase()}`;
  return `${head} · front third placed ${times(t('front').place)} its price, won ${times(t('front').win)}`
    + ` (${runs(t('front').n)}) · middle ${times(t('mid').place)} · back third placed `
    + `${times(t('back').place)}, won ${times(t('back').win)} (${runs(t('back').n)}).`;
}

export function renderPaceMap(host, onLens) {
  const view = state.paceView;
  if (!view || !view.runners?.length) { host.replaceChildren(); host.className = 'pace-map none'; return; }
  const open = localStorage.getItem(OPEN_KEY) !== '0';
  const lens = lensOf(view);
  host.className = `pace-map${open ? '' : ' shut'}`;

  const bar = el('div', 'pm-bar');
  bar.append(el('span', 'pm-title', 'PACE MAP'));
  bar.append(oddsBox(view));
  if (view.measured?.band) {
    bar.append(el('span', `pm-run ${view.measured.scenario.toLowerCase()}`,
      `RUN ${view.measured.band.toUpperCase()}`));
  }
  bar.append(lensButtons(view, lens, onLens));
  const toggle = el('button', 'pm-toggle', open ? 'HIDE ▴' : 'SHOW ▾');
  toggle.addEventListener('click', () => {
    localStorage.setItem(OPEN_KEY, open ? '0' : '1');
    onLens();
  });
  bar.append(toggle);
  if (!open) { host.replaceChildren(bar); return; }

  const body = view.shape
    ? renderShape(view, { lens, scenario: scenarioOf(view, lens),
                          markOf: (r) => markOf(fitUnder(view, r, lens)), describe: (r) => describe(view, r, lens),
                          bookOf })
    : thirds(view, lens);
  const parts = [bar, body, el('div', 'pm-read', reading(view, lens))];
  if (view.unplaced?.length) {
    parts.push(el('div', 'pm-unplaced', `NOT PLACED — no run on record: ${view.unplaced.join(', ')}`));
  }
  host.replaceChildren(...parts);
}

/** A horse booked when this race was run: the classes its name wears in the grid, and its word. */
function bookOf(runner) {
  const bb = state.guide?.blackbook?.[runner.horse_name];
  if (!isLiveBooking(bb)) return null;
  const st = stateWord(bb);
  return { cls: `booked${bookClass(bb) ? ` ${bookClass(bb)}` : ''}`, word: `${bookWord(bb)}${st ? ` ${st}` : ''}` };
}

/** The field in thirds: where a course has no simulation tables to draw its shape by. */
function thirds(view, lens) {
  const cols = el('div', 'pm-cols');
  THIRDS.forEach(([key, label]) => {
    const col = el('div', `pm-col ${key}`);
    const inThird = view.runners.filter((r) => r.third === key)
      .sort((a, b) => a.settle_rank - b.settle_rank);
    const ranks = inThird.map((r) => r.settle_rank);
    col.append(el('div', 'pm-col-hd', ranks.length
      ? `${label} · ${ordinal(Math.min(...ranks))}–${ordinal(Math.max(...ranks))}` : label));
    const chips = el('div', 'pm-chips');
    inThird.forEach((r) => chips.append(chip(view, r, lens)));
    col.append(chips);
    cols.append(col);
  });
  return cols;
}
