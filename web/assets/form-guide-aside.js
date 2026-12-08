/* form-guide-aside.js — the condition-fit aside and the popovers (place,
 * blackbook, run and trial notes). Split out of form-guide.js on 8 Dec 2026.
 */
import { num } from './api.js';
import { $, DASH, classLabel, closedNote, el, isLiveBooking } from './vocab.js';
import { renderReview, trialSubject } from './review.js';
import { bookClass } from './book-origin.js';
import { state } from './form-guide-state.js';
import { noteFor } from './form-guide-runs.js';
import { render } from './form-guide.js';
/* ── condition-fit aside ─────────────────────────────────────────────────── */

export function renderAside() {
  const host = $('fit-body');
  const runner = state.focus;
  if (!runner) {
    host.replaceChildren(el('div', 'fit-sub',
      window.matchMedia('(hover: hover)').matches ? 'HOVER A RUNNER' : 'TAP A RUNNER'));
    return;
  }
  const bb = state.guide?.blackbook?.[runner.horse_name];
  const hd = el('div', 'fit-hd');
  hd.append(el('span', 'no', String(runner.horse_no)));
  hd.append(el('span', `nm${isLiveBooking(bb) ? ' booked' : ''}`
                + `${isLiveBooking(bb) && bookClass(bb) ? ` ${bookClass(bb)}` : ''}`, runner.horse_name));
  hd.append(el('span', 'odds', runner.win_odds ? num(runner.win_odds, 1) : DASH));

  const race = state.guide.race;
  const sub = el('div', 'fit-sub');
  sub.append(el('div', 'cap', 'HOW THIS HORSE FITS TODAY'));
  sub.append(el('div', 'cond',
    [race.venue, race.distance ? `${race.distance}m` : null,
     classLabel(race.race_class), race.going,
     race.course ? `COURSE ${race.course}` : null,
     runner.draw == null ? null : `DRAW ${runner.draw}`]
      .filter(Boolean).join(' · ')));

  const parts = [hd, sub];
  const cells = state.fitFor === runner.horse_name ? state.fit : null;
  if (!cells) {
    parts.push(el('div', 'fit-sub', 'LOADING'));
  } else if (!cells.length) {
    parts.push(el('div', 'fit-sub', 'NO CONDITION SLICES FOR TODAY'));
  } else {
    cells.forEach((c) => {
      const cell = el('div', `fit-cell${c.is_thin ? ' thin' : ''}`);
      const line = el('div', 'line');
      line.append(el('span', 'label', c.label));
      line.append(el('span', 'n', `n=${c.starts}`));
      line.append(el('span', 'w', `${c.wins}W`));
      line.append(el('span', 'p', `${c.places}P`));
      const figCls = c.avg_figure === null ? ''
        : c.avg_figure >= 100 ? 'above' : 'below';
      line.append(el('span', `fig ${figCls}`,
        c.avg_figure === null ? DASH : c.avg_figure.toFixed(1)));
      cell.append(line);

      // Wilson interval on the win rate. A wide bar IS the message on a small
      // sample — the point is that the cell cannot support a conclusion.
      const [lo, hi] = wilson(c.wins, c.starts);
      const meter = el('div', 'meter');
      const track = el('div', 'track');
      const ci = el('div', 'ci');
      ci.style.left = `${lo * 100}%`;
      ci.style.width = `${Math.max(1, (hi - lo) * 100)}%`;
      track.append(ci);
      const mark = el('div', 'mark');
      mark.style.left = `${(c.starts ? c.wins / c.starts : 0) * 100}%`;
      track.append(mark);
      meter.append(track);
      meter.append(el('span', 'note', c.starts
        ? `${(100 * c.wins / c.starts).toFixed(0)}% ±${(100 * (hi - lo) / 2).toFixed(0)}`
        : 'no starts'));
      cell.append(meter);
      parts.push(cell);
    });
  }

  parts.push(el('div', 'fit-foot',
    'WINS ARE THE HEADLINE; PLACE RATE SITS QUIETER FOR CONTEXT. THIN CELLS ARE '
    + 'DIMMED AND CARRY A WIDE INTERVAL. ACROSS 153 CONDITION CELLS, 8 CLEARED '
    + 'SIGNIFICANCE WHERE 7.0 WERE EXPECTED BY CHANCE — READ THIS PANEL AS FIT, '
    + 'NOT AS AN EDGE.'));
  host.replaceChildren(...parts);
}

/** Wilson score interval — it does not collapse to a point at 0/n the way the
 *  normal approximation does, which is exactly the case this panel is full of. */
function wilson(wins, n, z = 1.96) {
  if (!n) return [0, 1];
  const p = wins / n;
  const d = 1 + z * z / n;
  const centre = p + z * z / (2 * n);
  const spread = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n));
  return [Math.max(0, (centre - spread) / d), Math.min(1, (centre + spread) / d)];
}

/* ── popovers ────────────────────────────────────────────────────────────── */

function placePopover(event) {
  const pop = $('popover');
  pop.hidden = false;
  const r = event.currentTarget.getBoundingClientRect();
  const w = 344;
  pop.style.left = `${Math.min(r.left, window.innerWidth - w - 12)}px`;
  pop.style.top = `${Math.min(r.bottom + 4, window.innerHeight - 200)}px`;
}

export function hidePopover() {
  $('popover').hidden = true;
  state.popover = null;
}

export function showBlackbookNote(event, bb) {
  const pop = $('popover');
  const hd = el('div', 'hd');
  hd.append(document.createTextNode('HORSE NOTE · WHY BLACKBOOKED'));
  hd.append(el('span', 'meta', `ADDED ${bb.added_date}`));
  pop.replaceChildren(hd);
  pop.append(el('div', 'body', bb.reasoning || 'no reason recorded'));
  // The circumstances the thesis depends on, and whether today is one of them.
  // The reason for a booking without the conditions on it is the half of the
  // claim that cannot be checked.
  if (bb.conditions_text) {
    const cond = el('div', `body cond${bb.on_conditions ? ' met' : ''}`,
      bb.on_conditions
        ? `TODAY MEETS THIS — ${bb.conditions_text}`
        : `BOOKED FOR ${bb.conditions_text} — NOT TODAY`);
    pop.append(cond);
  }

  // Why it was CLOSED, when it was. Without it the popover shows the reason a
  // horse was booked and nothing about the decision to stop following it,
  // which is the more recent and usually the more useful of the two.
  const closed = closedNote(bb);
  if (closed) pop.append(el('div', 'body closed', closed));
  pop.append(el('div', 'trace', [
    bb.source_race ? `TRIGGERED BY ${bb.source_race}` : null,
    (bb.tags ?? []).join(' · ').toUpperCase() || null,
    `${bb.status.toUpperCase()} · ${bb.confidence?.toUpperCase() ?? ''}`,
  ].filter(Boolean).join(' — ')));
  placePopover(event);
}

export function showNote(event, runner, run) {
  // One form, one module — the Results page calls the same one. Its artboard
  // asks for exactly that: "same form as the Form Guide — reviewing and
  // booking is one action". See review.js.
  renderReview($('popover'), {
    horseName: runner.horse_name,
    run,
    existingNote: noteFor(runner.horse_name, run),
    booked: state.guide?.blackbook?.[runner.horse_name],
    onSaved: (saved) => {
      const list = (state.notes[runner.horse_name] ?? []).filter(
        (n) => !(n.race_date === run.race_date && n.race_no === run.race_no));
      state.notes[runner.horse_name] = [saved, ...list];
      hidePopover();
      render();
    },
    onPromoted: (entry) => {
      state.guide.blackbook[runner.horse_name] = entry;
      hidePopover();
      render();
    },
    onClose: hidePopover,
  });
  placePopover(event);
}

/** The same form, opened on a TRIAL rather than a run.
 *
 *  One module and one form — `review.js` — so a note written here and a note
 *  written on the Trials page cannot end up with different tag vocabularies or
 *  different rules about what a promotion means. What changes is the subject:
 *  a trial is addressed by its batch number, is stored in `trial_notes` rather
 *  than `run_notes`, and promotes with `source_trial_no` so the book links
 *  back to a trial instead of naming a race that was never run.
 */
export function showTrialNote(event, runner, trial) {
  renderReview($('popover'), {
    horseName: runner.horse_name,
    subject: trialSubject(trial),
    existingNote: trial.note,
    booked: state.guide?.blackbook?.[runner.horse_name],
    // The band is rendered from `state.trials`, and the saved note is written
    // back onto the same object the row was drawn from — re-fetching the whole
    // card's trials to learn one sentence we already have would blank the band
    // and redraw it for no new information.
    onSaved: (saved) => {
      trial.note = saved;
      hidePopover();
      render();
    },
    onPromoted: (entry) => {
      state.guide.blackbook[runner.horse_name] = entry;
      hidePopover();
      render();
    },
    onClose: hidePopover,
  });
  placePopover(event);
}
