/* trial-finish.js — a trial's margins and its first four home, drawn the same
 * way wherever a trial line appears (hkrd/query/trial_finish.py).
 *
 * Asked for on 8 Dec 2026: a winner read 0.0L in the Form Guide, which is the
 * margin behind itself; what anyone wants is what it WON by. And a trial line
 * said where the horse finished but not whom it finished among.
 */
import { el, DASH, compactDate, ordinal } from './vocab.js';

const DAY = 86400000;

/** Whole days from one ISO date to another, or null. */
function daysBetween(from, to) {
  const a = Date.parse(`${from}T00:00:00Z`);
  const b = Date.parse(`${to}T00:00:00Z`);
  return Number.isFinite(a) && Number.isFinite(b) ? Math.round((b - a) / DAY) : null;
}

/** A trial's date as the site speaks one, and how long before the race on
 *  screen it was run: a fresher trial is the one that carries (trial
 *  research, 9 Nov 2026: about a point of beaten share every ten days). */
export function trialDate(t, raceDate) {
  const cell = el('span', 'd', compactDate(t.trial_date));
  const days = raceDate ? daysBetween(t.trial_date, raceDate) : null;
  if (days !== null && days >= 0) {
    cell.append(el('span', 'ago', ` · ${days}d`));
    cell.title = `${days} day${days === 1 ? '' : 's'} before this race`;
  }
  return cell;
}

/** What one of the first four did at its next race, or null if it has not run. */
function nextStart(n) {
  if (!n) return null;
  const won = n.place === 1;
  const res = n.place != null ? `${n.place}/${n.field_size}` : (n.place_code || 'ran');
  const cell = el('span', `nx${won ? ' won' : ''}`, `→ ${res} ${compactDate(n.race_date)}`);
  cell.title = `next race ${n.race_date} race ${n.race_no}: `
    + (n.place != null ? `${ordinal(n.place)} of ${n.field_size}` : res);
  return cell;
}

/** Where a margin came from, for its hover. */
/** The hover on a trial's grade: the reasons it got there, and what it is
 *  worth once the price is known. Measured 10 Dec 2026 over every trial since
 *  2019: at the same price, a horse off a NEUTRAL or NEGATIVE trial placed as
 *  often as one off a STANDOUT or POSITIVE trial (Trials, DOES IT HOLD). */
export function gradeTitle(t) {
  const why = t.quality_reasons?.length ? ` — ${t.quality_reasons.join('; ')}` : '';
  return `${t.quality_band}${why}\nA description of the trial, not a tip: at the same `
    + 'price, horses off a poor trial place as often as horses off a good one.';
}

export function marginSource(source) {
  if (source === 'hkjc') return "HKJC's margin";
  if (source === 'time') return 'from the finishing times (HKJC margin not captured)';
  return '';
}

/** The margin cell of a trial line: what a winner won by, or lengths behind. */
export function marginCell(t, cls = 'm') {
  const won = t.place === 1;
  const text = won
    ? (t.won_by_display ? (t.won_by_display === 'DH' ? 'dead heat' : `won by ${t.won_by_display}`) : 'won')
    : t.margin_display ?? DASH;
  const cell = el('span', `${cls}${won ? ' won' : ''}`, text);
  cell.title = marginSource(won ? t.won_by_source : t.margin_source);
  return cell;
}

/** The first four home, the horse in question marked, under its trial line. */
export function topFour(t, horse) {
  const top = t.top ?? [];
  if (!top.length) return null;
  // No caption (owner, 9 Dec 2026): the places say what the line is. Its
  // hover still explains the arrows.
  const line = el('div', 'trial-top');
  line.title = 'the first four home, each with its next race (→ place/field, date) '
    + 'up to the race on screen';
  top.forEach((o, i) => {
    if (i) line.append(el('span', 'sep', '·'));
    const who = el('span', `tt${o.horse_name === horse ? ' self' : ''}`);
    who.append(el('span', 'pl', String(o.place)), document.createTextNode(` ${o.horse_name}`));
    if (o.margin_display) {
      const m = el('span', 'mg', o.margin_display);
      m.title = marginSource(o.margin_source);
      who.append(m);
    }
    const nx = nextStart(o.next_start);
    if (nx) who.append(nx);
    line.append(who);
  });
  return line;
}
