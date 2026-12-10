/* form-guide-card.js — the card: one row per runner, its sort, its flags
 * and its six-figure sequence. Split out of form-guide.js on 8 Dec 2026.
 */
import { num } from './api.js';
import { $, DASH, bookingStatus, closedNote, compactDate, drawText, el,
         habitualStyleBadge, isLiveBooking, styleOrdinal, tagLabel, tripTags } from './vocab.js';
import { recentCell } from './recent-form.js';
import { bookClass, stateWord } from './book-origin.js';
import { COLS, FIG_BEST, FIG_WEAK, state } from './form-guide-state.js';
import { ownNote } from './form-guide-horse.js';
import { noteFor } from './form-guide-runs.js';
import { hidePopover, showBlackbookNote } from './form-guide-aside.js';
import { paceMark } from './form-guide-pace.js';
import { focusHorse, render, toggleHorse } from './form-guide.js';
/* ── the card ────────────────────────────────────────────────────────────── */

export function renderHead() {
  $('fg-head').replaceChildren(...COLS.map((c) => {
    const b = el('button', c.cls ?? null);
    b.append(document.createTextNode(c.label));
    if (c.hint) b.title = c.hint;
    if (state.sort === c.key) {
      b.setAttribute('aria-sort', state.sortDir > 0 ? 'ascending' : 'descending');
      b.append(el('span', 'ind', state.sortDir > 0 ? '▲' : '▼'));
    }
    b.addEventListener('click', () => {
      if (state.sort === c.key) {
        // asc → desc → back to race-card order, which is the real default.
        if (state.sortDir > 0) state.sortDir = -1;
        else { state.sort = null; state.sortDir = 1; }
      } else { state.sort = c.key; state.sortDir = 1; }
      render();
    });
    return b;
  }));
}

export function history(runner) {
  return state.guide?.history?.[runner.horse_name] ?? [];
}

/** How this horse RUNS — the habit, over its record.
 *
 *  Not `history(runner)[0].pace_style`, which is where the STYLE column used
 *  to read from. That is one observation, and the six runs on screen cannot
 *  correct it either: a habit is read off the whole record, and six rows are
 *  whatever six rows happen to contain. The server computes it from the same
 *  rule SARR's style term is scored on, so this page, Race Day, the Bets entry
 *  card and the Speed Map all name the same thing.
 */
function runningStyle(runner) {
  return state.guide?.running_styles?.[runner.horse_name] ?? null;
}

function sortValue(r, key) {
  const runs = history(r);
  switch (key) {
    case 'no': return r.horse_no;
    case 'name': return r.horse_name;
    // The HABIT, and through the ordinal this file already imports rather
    // than a second copy of the order beside it. Front of the field to the
    // back; sorting these as strings puts Closer first, which is meaningless.
    case 'style': return styleOrdinal(runningStyle(r)?.style);
    case 'draw': return r.draw ?? 99;
    case 'jockey': return r.jockey ?? '';
    case 'trainer': return r.trainer ?? '';
    case 'wt': return r.actual_weight ?? 0;
    // Best figure first when sorting by form, so ascending means "best".
    case 'odds': return r.win_odds ?? 9e9;
    case 'seq': return -(runs[0]?.et_figure ?? 0);
    case 'recent': return -(state.guide?.recent_form?.[r.horse_name]?.figure ?? 0);
    case 'flags': return -flagsFor(r).length;
    default: return 0;
  }
}

export function sortedRunners() {
  const runners = [...(state.guide?.race?.runners ?? [])];
  if (!state.sort) return runners.sort((a, b) => a.horse_no - b.horse_no);
  return runners.sort((a, b) => {
    const x = sortValue(a, state.sort);
    const y = sortValue(b, state.sort);
    const c = typeof x === 'string' ? x.localeCompare(y) : x - y;
    return c * state.sortDir;
  });
}

/** The row's flags. Each is a fact about THIS horse in THIS race, and each is
 *  earned from data rather than decorative. */
function flagsFor(runner) {
  const out = [];
  // FIRST, and named. A veterinary finding is the one flag that changes
  // whether you back the horse at all, and it was reachable only by expanding
  // the horse and then hovering a run row — two clicks and a guess about which
  // run. It says WHAT and WHEN, because "VET" alone sends you looking again.
  const vet = state.guide?.vet_form?.[runner.horse_name] ?? [];
  if (vet.length) {
    const worst = vet[0];   // newest first, from the server
    out.push({
      kind: 'vet',
      text: `${tagLabel(worst.tag).toUpperCase()} · ${runsAgo(worst.runs_ago)}`,
      title: worst.comment
        || `${tagLabel(worst.tag)} — ${compactDate(worst.race_date)}`,
      more: vet.length > 1 ? vet.length - 1 : 0,
    });
  }
  // A closed entry keeps its chip and loses its colour. The horse IS in the
  // book and that is worth seeing when it turns up; what it is not is a thesis
  // still being followed, and the chip that says both used to say only the
  // second one.
  const bb = state.guide?.blackbook?.[runner.horse_name];
  if (bb) {
    // A live entry whose conditions TODAY MEETS says so on the chip. That is
    // the whole difference between the book reminding you a horse is in it and
    // the book telling you this is the race it was written for.
    const live = isLiveBooking(bb);
    const onDay = live && bb.conditions_text && bb.on_conditions;
    // The chip says what the horse has done since it was booked (its state,
    // query/book_state) and wears that state's colour, as the name does.
    const word = stateWord(bb);
    out.push(live
      ? { kind: `${onDay ? 'bb on-cond' : 'bb'}${bookClass(bb) ? ` ${bookClass(bb)}` : ''}`,
          text: onDay ? bb.conditions_text.toUpperCase() : word ? `BB · ${word}` : 'BLACKBOOK',
          title: onDay
            ? `booked for ${bb.conditions_text}, and today is that race`
            : bb.state?.text ?? null,
          bb }
      : { kind: 'bb closed', text: bookingStatus(bb), bb });
  }
  // The two tiers that ask for something (query/book_tier): the owner's trial
  // note since the last run -- booked or not -- and a STANDOUT trial.
  const tier = state.guide?.tiers?.[runner.horse_name];
  if (tier?.tier === 'NOTE' || tier?.tier === 'STANDOUT') {
    out.push({ kind: `tier-${tier.tier.toLowerCase()}`,
               text: tier.tier === 'NOTE' ? 'TRIAL NOTE' : 'STANDOUT',
               title: tier.note ? `your note, ${tier.note.trial_date}: ${tier.note.note}` : tier.label });
  }

  const runs = history(runner);
  const last = runs[0];
  // Your note on its last start. Every tier carries it (book_tier, 20 Nov)
  // and the row showed it only as a filled pen three clicks down.
  const lastNote = last ? ownNote(noteFor(runner.horse_name, last)) : null;
  if (lastNote) {
    out.push({ kind: 'own-note', text: '✎ RUN NOTE', title: `your note on its last start: ${lastNote.note}` });
  }
  if (last?.tags?.length) {
    // `tripTags` is the rule. Written out here it kept only two of the four
    // routine tags, so this flag fired on a run where the stewards reported
    // nothing at all.
    const trip = tripTags(last.tags);
    if (trip.length) out.push({ kind: 'trip', text: 'TRIP', title: trip.join(' · ') });
  }
  const race = state.guide?.race;
  if (last && race?.distance && last.distance) {
    const step = race.distance - last.distance;
    if (Math.abs(step) >= 200) {
      out.push({ kind: 'cond', text: `DIST ${step > 0 ? '↑' : '↓'}`,
                 title: `${last.distance}m last start, ${race.distance}m today` });
    }
  }
  if (last && race?.going && last.going && race.going !== last.going) {
    out.push({ kind: 'cond', text: 'GOING ↔',
               title: `${last.going} last start, ${race.going} today` });
  }
  // Days since the last run only when it is long enough to matter.
  if (last && race) {
    const days = daysBetween(last.race_date, race.race_date);
    if (days !== null && days >= 84) {
      out.push({ kind: 'lay', text: `${days}d LAY`, title: `last ran ${last.race_date}` });
    }
  }
  return out;
}

/** "LAST START" beats "1 RUN AGO", and after that the count is what reads. */
function runsAgo(n) {
  return n === 1 ? 'LAST START' : `${n} RUNS AGO`;
}

function daysBetween(a, b) {
  const x = Date.parse(a);
  const y = Date.parse(b);
  return Number.isNaN(x) || Number.isNaN(y)
    ? null : Math.round((y - x) / 86400000);
}

/** The six-figure sequence, newest left. Each figure says on hover what it
 *  was measured against, so a number never stands alone. */
function sequenceCell(runner) {
  const cell = el('div');
  const runs = history(runner).slice(0, 6);
  const box = el('div', 'seq');
  runs.forEach((r) => {
    const f = r.et_figure;
    if (f === null || f === undefined) { box.append(el('span', 'none', DASH)); return; }
    // Shaded on the number as SHOWN, so a 101.8 printed as 102 is not drawn
    // lighter than the 102 beside it.
    const shown = Math.round(f);
    const cls = shown >= FIG_BEST ? 'best' : shown >= FIG_WEAK ? 'mid' : 'weak';
    const s = el('span', cls, String(shown));
    if (r.figure_display) s.title = r.figure_display;
    box.append(s);
  });
  for (let i = runs.length; i < 6; i += 1) box.append(el('span', 'none', DASH));
  cell.append(box);
  return cell;
}

export function horseRow(runner) {
  const runs = history(runner);
  const last = runs[0];
  const bb = state.guide?.blackbook?.[runner.horse_name];
  const live = isLiveBooking(bb);
  const open = state.open.has(runner.horse_no);

  const who = live ? bookClass(bb) : '';
  const row = el('div', `fg-row${open ? ' open' : ''}${live ? ' booked' : ''}${who ? ` ${who}` : ''}`);
  row.setAttribute('role', 'row');
  // A mouse names the runner the fit panel shows by passing over the row. A
  // finger never passes over anything, so on a touch screen the tap that opens
  // the row names it; Safari's imitation hover on a tap is left unheard.
  row.addEventListener('click', () => {
    toggleHorse(runner.horse_no);
    focusHorse(runner);
  });
  row.addEventListener('pointerenter', (e) => {
    if (e.pointerType !== 'touch') focusHorse(runner);
  });

  row.append(el('div', 'no', String(runner.horse_no ?? DASH)));

  const nameCell = el('div', 'name-cell');
  nameCell.append(el('span', 'caret', open ? '▼' : '▶'));
  const nm = el('span', `nm${live ? ' booked' : ''}${who ? ` ${who}` : ''}`, runner.horse_name);
  if (bb && !live) nm.title = closedNote(bb) ?? '';
  nameCell.append(nm);
  row.append(nameCell);

  const st = el('div');
  st.append(habitualStyleBadge(runningStyle(runner)));
  // The pace map's mark for this horse under the pace being read (form-guide-pace.js).
  const paceMk = paceMark(runner.horse_no);
  if (paceMk) st.append(paceMk);
  row.append(st);

  row.append(el('div', 'dr', drawText(runner.draw)));
  row.append(el('div', 'jockey', runner.jockey ?? DASH));

  const changed = last?.trainer && runner.trainer && last.trainer !== runner.trainer;
  const tr = el('div', `trainer${changed ? ' changed' : ''}`, runner.trainer ?? DASH);
  if (changed) tr.title = `was ${last.trainer} last start`;
  row.append(tr);

  row.append(el('div', 'wt', String(runner.actual_weight ?? DASH)));
  row.append(el('div', 'odds', runner.win_odds ? num(runner.win_odds, 1) : DASH));
  row.append(sequenceCell(runner));
  row.append(recentCell(state.guide?.recent_form?.[runner.horse_name]));

  const flags = el('div', 'flags');
  flagsFor(runner).forEach((f) => {
    const chip = el('span', `flag ${f.kind}`, f.text);
    if (f.title) chip.title = f.title;
    // A second finding is a different fact from one. Counted rather than
    // listed, because the row has one line and the first is the newest.
    if (f.more) {
      const more = el('span', 'more', `+${f.more}`);
      more.title = `${f.more} earlier veterinary finding`
        + `${f.more === 1 ? '' : 's'} in the runs shown`;
      chip.append(more);
    }
    if (f.bb) {
      chip.addEventListener('mouseenter', (e) => showBlackbookNote(e, f.bb));
      chip.addEventListener('mouseleave', hidePopover);
    }
    flags.append(chip);
  });
  row.append(flags);
  return row;
}
