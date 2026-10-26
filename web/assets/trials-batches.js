/* trials-batches.js — the trial mornings as batches, and one horse's every
 * trial when it is searched. Split out of trials.js on 8 Dec 2026.
 */
import { api, num } from './api.js';
import { $, DASH, MINUS, compactDate, el, trialReplayUrl } from './vocab.js';
import { replayLink } from './replay.js';
import { COLS, state } from './trials-state.js';
import { rowKey, runnerDetail, runnerRow } from './trials-runner.js';
import { chip, matches, render, renderChips, renderDayPicker } from './trials.js';
/** Every trial this horse has run, newest first.
 *
 *  The batch list is replaced rather than filtered: the reader asked for one
 *  horse, and leaving nine unrelated batches on screen underneath would make
 *  the answer harder to find, not easier.
 */
export function renderHorse() {
  renderChips();
  renderDayPicker();
  const host = $('batches');
  host.replaceChildren();

  if (state.horseLoading) {
    host.append(el('div', 'no-match', 'LOADING'));
    $('match-count').textContent = '';
    return;
  }
  const rows = state.horseTrials;
  if (!rows.length) {
    host.append(el('div', 'no-match', `${state.horse} HAS NO TRIAL ON RECORD.`));
  } else {
    // One box per trial rather than one box with a date column: every row here
    // is a different morning, and the date belongs in the header where this
    // page already puts it. Reuses runnerRow/runnerDetail exactly, so a trial
    // reads the same whether you got to it by morning or by horse.
    rows.forEach((r) => {
      const box = el('div', 'batch');
      const head = el('div', 'batch-head');
      head.append(el('span', 'd', compactDate(r.trial_date)));
      head.append(el('span', 'no', `T${r.trial_no}`));
      head.append(el('span', null, `${r.venue ?? DASH} ${r.surface ?? ''}`.trim()));
      if (r.going) head.append(el('span', 'going', r.going));
      if (r.field_size) {
        head.append(el('span', 'k', 'RUNNERS'));
        head.append(el('span', null, String(r.field_size)));
      }
      const turl = trialReplayUrl(r.trial_date, r.trial_no, r.venue,
                                  { archived: r.archived });
      if (turl) {
        const play = replayLink(turl, '▶ REPLAY', 'batch-replay',
          `trial replay — ${r.trial_date} batch ${r.trial_no} at ${r.venue}`);
        head.append(play);
      }
      box.append(head);
      const cols = el('div', 'tr-head');
      COLS.forEach(([label, cls]) => cols.append(el('div', cls || null, label)));
      box.append(cols);
      box.append(runnerRow(r));
      if (state.open.has(rowKey(r))) box.append(runnerDetail(r));
      host.append(box);
    });
  }
  $('match-count').textContent = `${rows.length} trial${rows.length === 1 ? '' : 's'}`;
  const active = $('active-filters');
  active.replaceChildren(el('span', 'lab', 'SHOWING'));
  const chip = el('button', 'chip on hs-chip', `${state.horse} ×`);
  chip.title = 'show the recent trial mornings again';
  chip.addEventListener('click', clearHorse);
  active.append(chip);
}

export async function showHorse(name) {
  state.horse = name;
  state.horseTrials = [];
  state.horseLoading = true;
  state.open.clear();
  render();
  try {
    // With the next start, as the batch view has it. Without it every trial
    // in a search read "no start since" -- a claim about the horse that was
    // really a gap in what this request asked for.
    const body = await api.trialsForHorses([name], null, 200, { next: true });
    state.horseTrials = body.trials?.[name] ?? [];
  } catch {
    state.horseTrials = [];
  }
  state.horseLoading = false;
  render();
}

function clearHorse() {
  state.horse = null;
  state.horseTrials = [];
  const input = $('search');
  if (input) { input.value = ''; $('clear-search').hidden = true; }
  state.search = '';
  render();
}

export function renderBatches() {
  renderChips();
  renderDayPicker();
  const host = $('batches');
  host.replaceChildren();
  let shown = 0;
  let total = 0;
  state.batches.forEach((b) => {
    const runners = b.runners.filter(matches);
    total += b.runners.length;
    if (!runners.length) return;
    shown += runners.length;
    const box = el('div', 'batch');
    const head = el('div', 'batch-head');
    // The date as it is spoken, through the shared formatter. An ISO date on
    // screen is a storage format that escaped — brief 08 §1, and this page was
    // the one still printing one.
    head.append(el('span', 'd', compactDate(b.trial_date)));
    head.append(el('span', 'no', `T${b.trial_no}`));
    head.append(el('span', null, `${b.venue} ${b.surface}`));
    // Going was stored on every trial row and never read. A trial time means
    // nothing without the surface it was run on.
    if (b.going) head.append(el('span', 'going', b.going));
    head.append(el('span', 'k', 'RUNNERS'));
    head.append(el('span', null, String(b.field_size)));
    head.append(el('span', 'k', 'WIN TIME'));
    head.append(el('span', null, b.winning_time_display ?? DASH));
    if (b.won_by_display) {
      head.append(el('span', 'k', 'WON BY'));
      head.append(el('span', null, b.won_by_display));
    }
    // The win time against the morning's other batches over this venue,
    // surface and trip: the going is shared, so the clock is comparable.
    if (b.vs_morning !== undefined && b.vs_morning !== null) {
      const v = b.vs_morning;
      head.append(el('span', 'k', 'VS MORNING'));
      const cell = el('span', v < 0 ? 'quick' : null,
        `${v < 0 ? MINUS : '+'}${Math.abs(v).toFixed(2)}s`);
      cell.title = `win time ${Math.abs(v).toFixed(2)}s ${v < 0 ? 'faster' : 'slower'} than `
        + `the average winning time of ${b.morning_batches} other ${b.distance}m `
        + `${b.surface} batch${b.morning_batches === 1 ? '' : 'es'} at ${b.venue} this morning`;
      head.append(cell);
      head.append(el('span', 'k', `n=${b.morning_batches}`));
    }
    if (b.section_times.length) {
      head.append(el('span', 'k', 'SPLITS'));
      // One set of sectionals per trial, repeated on every row by HKJC. Shown
      // once, on the batch, rather than four times as if measured per runner.
      head.append(el('span', 'splits',
        b.section_times.map((t) => num(t, 1)).join(' · ')));
    }
    // The distance IS published, in the batch header — the legacy import
    // dropped it, which is why this line used to say there wasn't one. A
    // missing distance now means this batch's header was not captured, not
    // that HKJC withheld it, so it says which.
    if (b.distance) {
      head.append(el('span', 'dist', `${b.distance}m`));
      head.append(el('span', 'right'));
    } else {
      head.append(el('span', 'right', 'no distance captured for this batch'));
    }
    // The footage of the batch itself. A trial video is addressed differently
    // from a race replay — different type, and it needs the racecourse, since
    // trials run at three of them and the date does not say which.
    const turl = trialReplayUrl(b.trial_date, b.trial_no, b.venue,
                                { archived: b.archived });
    if (turl) {
      const play = replayLink(turl, '▶ REPLAY', 'batch-replay',
        `trial replay — ${b.trial_date} batch ${b.trial_no} at ${b.venue}`);
      head.append(play);
    }
    box.append(head);

    const cols = el('div', 'tr-head');
    COLS.forEach(([label, cls]) => cols.append(el('div', cls || null, label)));
    box.append(cols);
    runners.forEach((r) => {
      box.append(runnerRow(r));
      if (state.open.has(rowKey(r))) box.append(runnerDetail(r));
    });
    host.append(box);
  });
  if (!shown) {
    host.replaceChildren(el('div', 'no-match',
      state.search ? `No trial run matches "${state.search}".`
        : 'NO TRIAL CLEARS THIS QUALITY FILTER IN THE CURRENT SLICE.'));
  }
  $('match-count').textContent = `${shown} of ${total}`;
  const active = $('active-filters');
  active.replaceChildren(el('span', 'lab', 'SHOWING'));
  active.append(el('span', 'none',
    `${state.batches.length} most recent batches`
    + (state.venue === 'all' ? '' : ` at ${state.venue}`)));
}
