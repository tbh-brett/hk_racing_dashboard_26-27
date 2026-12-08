/* trials-runner.js — one trial run: its row in a batch and the detail it
 * opens to (the read, the rest of the batch, the book and the note, its
 * form). Split out of trials.js on 8 Dec 2026.
 */
import { api, num } from './api.js';
import { $, DASH, MINUS, classLabel, compactDate, drawText, el, ordinal,
         replayUrl, tripTagChips } from './vocab.js';
import { renderReview, trialSubject } from './review.js';
import { replayLink } from './replay.js';
import { bookClass, bookWord, isSystem } from './book-origin.js';
import { marginSource } from './trial-finish.js';
import { state } from './trials-state.js';
import { chip, nextStart, qMark, render } from './trials.js';
/* ── batches ─────────────────────────────────────────────────────────────── */

export function rowKey(r) {
  return `${r.trial_date}:${r.trial_no}:${r.horse_name}`;
}

/** The horse's recent RACES, under the trial row that prompted the question.
 *
 *  A trial mark is a claim about what a horse can do; its form is the record
 *  of what it has done, and putting them one above the other is the whole
 *  reason to expand a row. The columns are the Form Guide's, because it is the
 *  same fact and it should not read differently here.
 */
function panel(title, extra) {
  const box = el('section', 'd-panel');
  const head = el('div', 'd-head');
  head.append(el('span', 'k', title));
  if (extra) head.append(extra);
  box.append(head);
  return box;
}

/** WHY the mark, factor by factor.
 *
 *  The scoring is `derive/trial_quality`, server side, and this only renders
 *  what it returned — the same engine the Form Guide's inline band reads
 *  through, which is what the page's own footer promises. A second scoring
 *  written here would drift from that one within a season and neither would
 *  be obviously wrong.
 */
function screenRead(r) {
  const box = panel('SCREEN READ · MEASURED AGAINST THE FIELD');
  (r.quality_reads ?? []).forEach((rd) => {
    const line = el('div', 'd-read');
    line.append(el('span', 'k', rd.key));
    const text = el('span', 't', rd.text);
    // A factor shown at zero with no reason reads as one the engine forgot
    // rather than one it weighed and discarded. MARGIN is the case that
    // matters: it is on the row and deliberately not in the score.
    if (rd.note) text.title = rd.note;
    line.append(text);
    const pts = el('span', `p ${rd.points > 0 ? 'up' : rd.points < 0 ? 'down' : 'nil'}`,
      rd.points === 0 ? '0' : `${rd.points > 0 ? '+' : MINUS}${Math.abs(rd.points)}`);
    if (rd.note) pts.title = rd.note;
    line.append(pts);
    box.append(line);
  });

  const band = el('div', 'd-read band');
  band.append(el('span', 'k', 'BAND'));
  const name = el('span', 't');
  name.append(el('span', `q q-${(r.quality_band ?? '').toLowerCase()}`,
    r.quality_mark ?? ''));
  name.append(document.createTextNode(` ${r.quality_band ?? DASH}`));
  band.append(name);
  band.append(el('span', 'p total',
    `${(r.quality_score ?? 0) > 0 ? '+' : ''}${num(r.quality_score ?? 0, 1)}`));
  box.append(band);

  // What this band actually went on to do — recomputed from the archive, not
  // quoted. A calibration figure nobody recomputes is the kind of number this
  // page exists to argue against.
  const hold = state.calibration?.bands?.[r.quality_band]?.hold;
  if (hold) box.append(el('div', 'd-hold', hold));
  return box;
}

/** The rest of the batch, and what they did next.
 *
 *  The check on the mark: a standout out of a batch whose other five all won
 *  next start says more about the batch than about the horse.
 */
function batchRetro(r) {
  const box = panel('THE REST OF THE BATCH · AND WHAT THEY DID NEXT');
  const rest = r.retro ?? [];
  if (!rest.length) {
    box.append(el('div', 'd-empty', 'NOTHING ELSE IN THIS BATCH'));
    return box;
  }
  rest.forEach((o) => {
    const line = el('div', 'd-retro');
    line.append(el('span', 'p', o.place === null ? DASH : String(o.place)));
    line.append(el('span', 'n', o.horse_name));
    line.append(el('span', 'm', o.margin_display ?? DASH));
    line.append(el('span', 'arr', '\u2192'));
    const nxt = o.next_start;
    if (!nxt) {
      line.append(el('span', 'nx none', 'no start since'));
    } else {
      const won = nxt.place === 1;
      line.append(el('span', `nx${won ? ' won' : ''}`,
        `${compactDate(nxt.race_date)} · ${ordinal(nxt.place)}/${nxt.field_size}`));
    }
    box.append(line);
  });
  return box;
}

/** The book and the note, written from here.
 *
 *  Both go through `review.js`, the one form the Form Guide and Results use —
 *  a second copy would give trials their own tag vocabulary and eventually
 *  their own quiet rules about what a promotion means.
 */
function screenForms(r) {
  const box = el('section', 'd-panel forms');
  const host = el('div', 'd-review');
  renderReview(host, {
    horseName: r.horse_name,
    subject: trialSubject(r),
    existingNote: r.note,
    booked: r.blackbook,
    onSaved: (saved) => { r.note = saved; render(); },
    onPromoted: (entry) => { r.blackbook = entry; render(); },
    onClose: () => { state.open.delete(rowKey(r)); render(); },
  });
  if (state.focus) host.classList.add('focus-here');
  box.append(host);
  return box;
}

export function runnerDetail(r) {
  const box = el('div', 'tr-detail');
  const top = el('div', 'd-cols');
  top.append(screenRead(r));
  top.append(batchRetro(r));
  top.append(screenForms(r));
  box.append(top);

  // And the horse's own races. A trial is a claim about what a horse can do;
  // this is the record of what it has done, and the two belong one above the
  // other — the artboard does not carry it, the owner asked for it.
  const form = panel('LAST SIX · AT THE RACES');
  box.append(form);
  const runs = state.form[rowKey(r)];
  if (!runs) {
    form.append(el('div', 'd-empty', 'loading…'));
    loadForm(r, form);
  } else {
    form.append(formTable(runs));
  }
  return box;
}

function formTable(runs) {
  if (!runs.length) return el('div', 'd-empty', 'NO RACES ON RECORD');
  const tbl = el('div', 'd-runs');
  const head = el('div', 'd-run d-run-head');
  ['DATE', 'TRK DIST GOING CL', 'FIN', 'FIGURE', 'SP', 'TRIP']
    .forEach((h, i) => head.append(el('span', i >= 2 ? 'r' : null, h)));
  tbl.append(head);
  runs.forEach((f) => {
    const line = el('div', 'd-run');
    line.append(el('span', null, compactDate(f.race_date)));
    line.append(el('span', 'cond', [
      f.venue, f.distance ? `${f.distance}m` : null, f.going,
      classLabel(f.race_class),
    ].filter(Boolean).join(' ')));
    const fin = el('span', 'r fin', String(f.place ?? f.place_code ?? DASH));
    if (f.place === 1) fin.classList.add('won');
    line.append(fin);
    const fig = el('span', 'r fig', f.et_figure == null ? DASH
      : num(f.et_figure, 0));
    if (f.et_figure != null) {
      fig.classList.add(f.et_figure >= 100 ? 'above' : 'below');
      if (f.figure_display) fig.title = f.figure_display;
    }
    line.append(fig);
    line.append(el('span', 'r', f.win_odds ? num(f.win_odds, 1) : DASH));
    const trip = el('span', 'trip');
    const chips = tripTagChips(f.tags,
      { comment: f.incident_comment || f.running_comment, limit: 3 });
    trip.append(chips ?? el('span', 'dim', DASH));
    line.append(trip);
    // Watch it, from the row that made you ask.
    const url = replayUrl(f.race_date, f.race_no);
    if (url) {
      const play = replayLink(url, '▶', 'd-play',
        `replay — ${f.race_date} race ${f.race_no}`);
      play.addEventListener('click', (e) => e.stopPropagation());
      line.append(play);
    }
    tbl.append(line);
  });
  return tbl;
}

async function loadForm(r, box) {
  try {
    const data = await api.horse(r.horse_name, 6);
    state.form[rowKey(r)] = data.runs;
    // The row may have been collapsed, or another opened, while this was in
    // flight — writing into a detached node would leave the row on screen
    // saying "loading…" for ever.
    if (!box.isConnected) return;
    box.querySelector('.d-empty')?.remove();
    box.append(formTable(data.runs));
  } catch (e) {
    if (!box.isConnected) return;
    box.querySelector('.d-empty')?.replaceChildren(
      document.createTextNode(`unavailable — ${e.message}`));
  }
}

/** The note form — the same one the Form Guide and Results use. */
export function runnerRow(r) {
  const row = el('div', 'tr-row');
  const key = rowKey(r);
  if (state.open.has(key)) row.classList.add('open');
  row.addEventListener('click', () => {
    if (state.open.has(key)) state.open.delete(key);
    else state.open.add(key);
    render();
  });
  // Draw first, as the design has it: a trial is barrier practice as much as
  // it is a time, and the gate the horse came out of is the context for the
  // positions three columns along.
  row.append(el('div', 'r', drawText(r.draw)));
  row.append(qMark(r.quality_band, r.quality_mark));
  row.append(el('div', 'r', r.place === null ? DASH : String(r.place)));
  const horse = el('div', 'horse');
  horse.append(document.createTextNode(r.horse_name));
  if (r.blackbook) {
    // The system books every STANDOUT trial (`jobs/auto_book`); those read in
    // its colour, as on every other page, until the owner adopts one.
    const sys = isSystem(r.blackbook);
    const cls = bookClass(r.blackbook);
    const chip = el('span', `bb${cls ? ` ${cls}` : ''}`, bookWord(r.blackbook));
    chip.title = `in the blackbook since ${r.blackbook.added_date}`
      + (sys && r.blackbook.reasoning ? ` — ${r.blackbook.reasoning}` : '');
    horse.append(chip);
    if (cls) horse.classList.add(cls);
  }
  if (r.note) {
    const pen = el('span', 'noted', '✎');
    pen.title = r.note.note;
    horse.append(pen);
  }
  horse.title = `${r.quality_band}${r.quality_reasons.length
    ? ` — ${r.quality_reasons.join('; ')}` : ''}`;
  row.append(horse);
  row.append(el('div', null, r.gear || DASH));
  const jockey = el('div', 'jockey', r.jockey || DASH);
  // Who rode a trial is how you read the intent behind it, and the trainer is
  // the other half of that; the design puts the rider in the column and the
  // stable on the hover rather than spending a column on it.
  if (r.trainer) jockey.title = `trained by ${r.trainer}`;
  row.append(jockey);
  row.append(el('div', null, r.running_positions.join(' ') || DASH));
  // Margin is shown because it is useful context on a row. It does not move
  // the band: measured, it carries no signal once the finish is held constant.
  // The winner reads WON and what it won by — the next horse's margin — rather
  // than 0.0L, which is arithmetic and not the fact anyone looks for.
  const mgn = el('div', r.place === 1 ? 'r won' : 'r',
    r.place === 1 ? (r.won_by_display ? `WON ${r.won_by_display}` : 'WON')
      : r.margin_display ?? DASH);
  mgn.title = marginSource(r.place === 1 ? r.won_by_source : r.margin_source);
  row.append(mgn);
  // m:ss.xx from the server's formatter, the notation of every time on the site.
  row.append(el('div', 'r', r.finish_time_display ?? DASH));
  const comment = el('div', 'comment', r.comment ?? DASH);
  comment.title = r.comment ?? '';
  row.append(comment);
  row.append(nextStart(r.next_start));

  // SCREEN — where a run leaves this page. Both controls say what IS rather
  // than only what could be: a horse already followed reads BB ✓ instead of
  // offering to add it a second time, and a note that exists carries its
  // count. Clicks stop here; the row's own handler is the expander.
  const screen = el('div', 'screen');
  const book = el('button', r.blackbook
    ? `sc-btn booked${bookClass(r.blackbook) ? ` ${bookClass(r.blackbook)}` : ''}` : 'sc-btn',
    r.blackbook ? `${bookWord(r.blackbook)} ✓` : '+ BB');
  book.title = r.blackbook
    ? `in the blackbook since ${r.blackbook.added_date}`
    : 'add this horse to the blackbook, from this trial';
  book.addEventListener('click', (e) => { e.stopPropagation(); openRow(r, 'book'); });
  screen.append(book);

  const note = el('button', r.note ? 'sc-btn has' : 'sc-btn',
    r.note ? 'NOTE 1' : 'NOTE');
  note.title = r.note ? r.note.note : 'write a note on this trial';
  note.addEventListener('click', (e) => { e.stopPropagation(); openRow(r, 'note'); });
  screen.append(note);
  row.append(screen);
  return row;
}

/** Open a row on the panel the control asked for, so a click on + BB lands on
 *  the blackbook form rather than on an expansion the user has to read. */
function openRow(r, focus) {
  state.open.add(rowKey(r));
  state.focus = focus;
  render();
  const box = document.querySelector('.tr-detail .focus-here');
  box?.scrollIntoView({ block: 'nearest' });
  box?.focus();
}
