/* trials-flagged.js — the FLAGGED feed and DOES IT HOLD, the bands'
 * calibration. Split out of trials.js on 8 Dec 2026.
 */
import { $, el } from './vocab.js';
import { COLS, state } from './trials-state.js';
import { rowKey, runnerDetail, runnerRow } from './trials-runner.js';
import { countShown, matches, pct, renderChips, renderDayPicker } from './trials.js';
/* ── standouts ───────────────────────────────────────────────────────────── */

/** Everything above neutral, across the batches on screen.
 *
 *  Not a separate feed and not a curated list — the same runs, filtered by the
 *  same mark, which is what makes "18 FLAGGED" in the header checkable by
 *  clicking it.
 */
function flaggedRuns() {
  const out = [];
  state.batches.forEach((b) => b.runners.forEach((r) => {
    if (matches(r) && ['STANDOUT', 'POSITIVE'].includes(r.quality_band)) {
      out.push(r);
    }
  }));
  return out;
}

export function renderFlagged() {
  renderChips();
  renderDayPicker();
  const host = $('standouts');
  host.replaceChildren();
  const rows = flaggedRuns();
  if (!rows.length) {
    host.replaceChildren(el('div', 'no-match',
      'NOTHING ABOVE NEUTRAL IN THIS SLICE.'));
    $('match-count').textContent = `0 of ${countShown().total}`;
    return;
  }
  const box = el('div', 'batch');
  const cols = el('div', 'tr-head');
  COLS.forEach(([label, cls]) => cols.append(el('div', cls || null, label)));
  box.append(cols);
  rows.forEach((r) => {
    box.append(runnerRow(r));
    if (state.open.has(rowKey(r))) box.append(runnerDetail(r));
  });
  host.append(box);
  $('match-count').textContent = `${rows.length} flagged`;
}

/** A/E against the closing tote, with its interval on the hover. */
function aeCell(a, what) {
  const td = el('td', 'r', a?.ae == null ? '—' : `${a.ae.toFixed(2)}×`);
  if (a?.ae != null) {
    td.title = `${what} against the tote's expectation over ${a.ae_runs.toLocaleString()} `
      + `next starts with a price: 95% interval ${a.ae_lo.toFixed(2)}–${a.ae_hi.toFixed(2)}`;
  }
  return td;
}

export function renderCalibration() {
  const c = state.calibration;
  const host = $('calibration');
  if (!c) { host.replaceChildren(el('div', 'empty-line', 'LOADING')); return; }
  host.replaceChildren();

  const head = el('div', 'section-head');
  head.append(el('span', 'title', 'DOES THE RATING HOLD'));
  head.append(el('span', 'sub',
    'WHAT EACH BAND WENT ON TO DO AT THE RACES, AND AGAINST ITS PRICE · RECOMPUTED, NOT QUOTED'));
  host.append(head);

  const base = c.overall.next_win_rate ?? 0;
  const top = Math.max(base, ...Object.values(c.bands)
    .map((v) => v.next_win_rate ?? 0)) || 1;

  const table = el('table', 'cal-tab');
  const hr = el('tr');
  [['BAND', ''], ['TRIALS', 'r'], ['WITH A NEXT START', 'r'],
   ['NEXT-START WIN %', 'r'], ['', ''], ['NEXT-START PLACE %', 'r'],
   ['WINS v PRICE', 'r'], ['PLACES v PRICE', 'r']]
    .forEach(([label, cls]) => hr.append(el('th', cls || null, label)));
  const thead = el('thead');
  thead.append(hr);
  table.append(thead);

  const body = el('tbody');
  const row = (label, v, cls) => {
    const tr = el('tr', cls ?? null);
    tr.append(el('td', 'label', label));
    tr.append(el('td', 'r', v.trials.toLocaleString()));
    tr.append(el('td', 'r', v.with_next.toLocaleString()));
    const win = el('td', 'r', pct(v.next_win_rate));
    if (v.next_win_ci && v.next_win_ci.length === 2) {
      win.title = `95% CI [${pct(v.next_win_ci[0])}, ${pct(v.next_win_ci[1])}]`
        + (v.clears_baseline ? ' — excludes the baseline'
          : ' — contains the baseline');
    }
    tr.append(win);
    const bar = el('td');
    const track = el('span', 'bar');
    // Colour is earned by an interval that excludes the baseline, not by
    // landing on one side of it: NEUTRAL at 7.9% against a baseline of 8.2%
    // is the same number.
    const fill = el('i', !v.clears_baseline ? 'flat'
      : v.next_win_rate > base ? 'up' : 'down');
    fill.style.width = `${((v.next_win_rate ?? 0) / top) * 100}%`;
    track.append(fill);
    bar.append(track);
    tr.append(bar);
    tr.append(el('td', 'r', pct(v.next_place_rate)));
    tr.append(aeCell(v.ae_win, 'wins'));
    tr.append(aeCell(v.ae_place, 'placings'));
    return tr;
  };
  c.order.forEach((band) => body.append(row(band, c.bands[band])));
  body.append(row('ALL TRIALS · BASELINE', c.overall, 'baseline'));
  table.append(body);
  const box = el('div', 'table-box');
  box.append(table);
  host.append(box);

  host.append(el('div', 'caveat',
    'v PRICE is what those same horses did against what the closing tote '
    + 'expected of them: 1.00 is the price. The strike rates separate because '
    + 'the price moves with the band (a STANDOUT starts around 8.0, a NEGATIVE '
    + 'around 37); against the price no band beats the ALL TRIALS row by more '
    + 'than its interval, and STANDOUT and NEGATIVE both sit under it for a '
    + 'place. Read the band '
    + 'as a description of the trial, not as a tip. Long-priced horses as a '
    + 'whole return a little under 1.00, so compare a band with the ALL TRIALS '
    + 'row rather than with 1.00 itself.'));
  host.append(el('div', 'caveat',
    'The rating is only worth showing if the bands separate, so this is here '
    + 'rather than a claim that they do. UNTESTED landing on the baseline is '
    + 'the intent, not a shortcoming: a trial the horse was not asked to win '
    + 'says nothing about it either way, and every phrase in that family was '
    + 'measured on the baseline before being treated as one.'));
  host.append(el('div', 'caveat',
    'Margin is shown on every row and is not in the score. Holding the finish '
    + 'constant, mid-pack finishers go 7.2% next-start wins within two lengths '
    + 'of the winner and 5.7% at fourteen or more — a trial winner is often '
    + 'not extended, so the field’s margin measures how hard the winner '
    + 'was ridden more than how well the rest went.'));
}
