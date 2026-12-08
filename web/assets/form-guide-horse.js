/* form-guide-horse.js — the expanded horse: its trial band, your notes and
 * the head-to-head band. Split out of form-guide.js on 8 Dec 2026.
 */
import { $, DASH, MINUS, compactDate, el, positionsText, trialReplayUrl } from './vocab.js';
import { replayLink } from './replay.js';
import { marginCell, topFour, trialDate } from './trial-finish.js';
import { state } from './form-guide-state.js';
import { showTrialNote } from './form-guide-aside.js';
/* ── expanded horse ──────────────────────────────────────────────────────── */

export function trialBand(runner) {
  const band = el('div', 'trial-band');
  const found = state.trials[runner.horse_name];
  // The band keeps its height when there is nothing to show — the artboard's
  // own empty state. A collapsing band would change the page's rhythm from
  // horse to horse.
  if (!found || !found.length) {
    band.append(el('div', 'empty', 'NO TRIAL BEFORE THIS RACE'));
    return band;
  }
  // The same rating the Trials page shows, from the same function. A second
  // rating written here would drift from that one within a season.
  found.forEach((t) => {
    const shown = noteShown(t.note);
    const row = el('div', `trial-line${shown ? ` has-note${shown.system ? ' sys' : ''}` : ''}`);
    row.append(el('span', `q q-${t.quality_band.toLowerCase()}`, t.quality_mark));
    row.append(trialDate(t, state.date));
    row.append(el('span', 'v', `${t.venue} ${t.surface}`));
    row.append(el('span', 'p',
      t.place === null ? DASH : `${t.place}/${t.field_size}`));
    // Where it was at each call, start to finish — the shape of the trial a
    // finishing place cannot give: led all the way, or came from the back.
    // Written as the run rows below write a race's, by the same function.
    const rp = el('span', 'rp', positionsText(t.running_positions));
    if ((t.running_positions ?? []).length) {
      rp.title = `at each call: ${t.running_positions.join(' → ')}`;
    }
    row.append(rp);
    // m:ss.xx, from the server's own formatter — the same one every race time
    // on the site goes through. A bare 69.53 beside a race written 1:09.53 is
    // the same measurement in two notations on one screen.
    row.append(el('span', 't', t.finish_time_display ?? DASH));
    // A winner says what it won by; 0.0L was its margin behind itself.
    row.append(marginCell(t));

    // WHO SAT ON IT, and whether it is the same person today. A trial ridden
    // by the jockey booked for the race is a stable that has already had its
    // rider feel the horse over the trip; a different one is a work rider on a
    // schooling exercise. Compared case- and space-insensitively because the
    // trials feed writes "K C LEUNG" where the card writes "K C Leung".
    const same = sameRider(t.jockey, runner.jockey);
    const jky = el('span', `j${same ? ' match' : ''}`, t.jockey ?? DASH);
    if (same) {
      jky.append(el('span', 'plus', '+'));
      jky.title = `${t.jockey} trialled it and rides it today`;
    }
    row.append(jky);

    // What it WORE. The reason this is here rather than only on the Trials
    // page: a horse schooled in blinkers is being prepared for blinkers, and
    // the run that matters is the race it turns up in next.
    const worn = el('span', 'g', t.gear || DASH);
    if (t.gear) worn.title = `trialled in ${t.gear}`;
    row.append(worn);
    const txt = el('span', 'c', t.comment ?? '');
    // The reasons, so a mark nobody can check is not a mark anyone acts on.
    txt.title = `${t.quality_band}${t.quality_reasons.length
      ? ` — ${t.quality_reasons.join('; ')}` : ''}`;
    row.append(txt);

    // What YOU wrote about this trial, on the Trials page. HKJC's comment says
    // what happened; the note says why you cared, and the second is the reason
    // the horse is worth a look now that it is in a race.

    // WRITTEN FROM HERE, not only read here. The reason a trial note earns its
    // keep beside a race is the reason it should be writable beside one: the
    // moment you decide the trial meant something is the moment the horse
    // turns up in a field, and until now that meant leaving the form guide,
    // finding the batch on the Trials page and coming back.
    //
    // The same control the run rows below carry, opening the same form from
    // `review.js` — note first, blackbook behind one deliberate click. Only
    // the SUBJECT differs: a trial has a batch number where a race has a race
    // number, which is `trialSubject`'s whole job.
    const marks = el('div', 'marks');
    const note = el('button', `icon${t.note ? ' has' : ''}`, '✎');
    note.title = t.note ? t.note.note : 'note on this trial';
    note.addEventListener('click', (e) => {
      e.stopPropagation();
      showTrialNote(e, runner, t);
    });
    marks.append(note);

    // The footage the mark is a summary of. A ++ nobody can watch is a score
    // taken on trust, which is the opposite of how every other figure here is
    // treated.
    const turl = trialReplayUrl(t.trial_date, t.trial_no, t.venue,
                                { archived: t.archived });
    if (turl) {
      const play = replayLink(turl, '▶', 'icon play',
        `trial replay — ${t.trial_date} batch ${t.trial_no}`);
      play.addEventListener('click', (e) => e.stopPropagation());
      marks.append(play);
    }
    row.append(marks);
    band.append(row);
    // Whom it finished among: the first four home, this horse in bold.
    const top = topFour(t, runner.horse_name);
    if (top) band.append(top);
    // What YOU wrote about this trial, on a line of its own under it, whole:
    // it used to ride at the end of a line that clips, and was the first
    // thing to go (owner, 7 Dec 2026: "highlight ... for me to better read
    // them").
    // The automatic book's note too, since 8 Dec 2026, under its own caption.
    if (shown) band.append(noteLine('trial', `${shown.system ? 'SYSTEM' : 'YOUR TRIAL'} NOTE · ${compactDate(t.trial_date)}`, shown));
  });
  return band;
}

/** The note when it is the owner's, null when there is none or the automatic
 *  book wrote it ("System: ..." -- jobs/auto_book): those are not your eye,
 *  and query/book_tier never counts them either. */
export function ownNote(n) {
  return n && !String(n.note ?? '').startsWith('System:') ? n : null;
}

/** A note to draw under its run or trial: yours, or the automatic book's,
 *  marked `system` with its "System:" prefix taken off because the caption
 *  says whose it is. The 23 Sep note on SUPERB KING ("3rd of 12, beaten 1¼L
 *  at 2.6 ...") sat behind a lit pen with no highlight and no line, because
 *  the highlight was built for the owner's notes alone (owner, 8 Dec 2026). */
export function noteShown(n) {
  if (!n || !String(n.note ?? '').trim()) return null;
  const system = String(n.note).startsWith('System:');
  return { ...n, system, note: system ? String(n.note).replace(/^System:\s*/, '') : n.note };
}

/** A note written out whole under the run or trial it is about. */
export function noteLine(kind, cap, note) {
  const line = el('div', `note-line ${kind}${note.system ? ' sys' : ''}`);
  line.append(el('span', 'cap', `✎ ${cap}`), document.createTextNode(note.note));
  const taps = [note.asked === 1 ? 'asked' : note.asked === 0 ? 'not asked' : null,
                note.response ? `response ${note.response}` : null].filter(Boolean);
  if (taps.length) line.append(el('span', 'taps', ` · ${taps.join(' · ')}`));
  return line;
}

/** Two rider names for the same person, written by two different feeds.
 *
 *  The trials scrape writes "K C LEUNG" and the racecard writes "K C Leung";
 *  compared raw, a jockey who trialled the horse and rides it today reads as
 *  two different people, which is the one comparison this cell exists to make.
 */
function sameRider(a, b) {
  const norm = (v) => String(v ?? '').toUpperCase().replace(/[^A-Z]/g, '');
  const x = norm(a);
  return Boolean(x) && x === norm(b);
}

function swingTier(lb) {
  if (lb === null || lb === undefined) return '';
  const v = Math.abs(lb);
  return v >= 8 ? 't3' : v >= 6 ? 't2' : v >= 4 ? 't1' : '';
}

export function h2hBand(runner) {
  const pairs = state.h2h[runner.horse_name];
  if (!pairs || !pairs.length) return null;
  const band = el('div', 'h2h-band');
  const lab = el('span', 'lab');
  lab.append(document.createTextNode('HEAD TO HEAD'));
  lab.append(el('b', null, ` ${pairs.length}`));
  band.append(lab);
  // A scrolling rail, like Race Day's. A horse that has met six of today's
  // field has six cards, and squeezing them into the width made every one
  // unreadable rather than showing fewer honestly.
  const rail = el('span', 'pair-rail');
  pairs.forEach((p) => {
    const box = el('span', 'pair');

    const top = el('span', 'pl');
    top.append(el('span', 'who', `v ${p.other}`));
    top.append(el('span', 'rec',
      `${p.record}${p.meetings ? ` · ${p.meetings}` : ''}`));
    box.append(top);

    const mid = el('span', 'pl');
    mid.append(el('span', 'last',
      `${compactDate(p.last_date)} ${p.last_cond} · ${p.last_line}`));
    box.append(mid);

    // The verdict before the arithmetic.
    const ver = el('span', 'pl');
    if (p.favours) {
      ver.append(el('span', `won-wt ${p.favours}`,
        p.favours === 'mine' ? 'THIS HORSE' : p.favours_name));
      ver.append(el('span', 'by', `${p.favours_lb}lb better off`));
    } else {
      ver.append(el('span', 'level',
        p.swing === null ? 'NO WT DATA' : 'SAME WEIGHTS'));
    }
    ver.append(el('span', `swing ${swingTier(p.swing)}`,
      p.swing === null || p.swing === undefined ? '' : `${p.swing}LB`));
    box.append(ver);

    const gates = el('span', 'pl gates');
    gates.append(el('span', 'k', 'GATE'));
    gates.append(el('span', 'g', gateMove(p.gate_then, p.gate_now)));
    gates.append(el('span', 'k', `v ${p.other_no}`));
    gates.append(el('span', 'g', gateMove(p.other_gate_then, p.other_gate_now)));
    box.append(gates);

    rail.append(box);
  });
  band.append(rail);
  return band;
}

/** Where a horse jumps from today against where it jumped from last time.
 *  Wider or inside NAMED, because a signed number leaves the reader working
 *  out which direction is which on a track they may not have in mind. */
function gateMove(then, now) {
  if (then == null || now == null) return String(now ?? then ?? DASH);
  const d = now - then;
  if (d === 0) return `${then}→${now} =`;
  return `${then}→${now} ${d > 0 ? `+${d} W` : `${MINUS}${-d} IN`}`;
}
