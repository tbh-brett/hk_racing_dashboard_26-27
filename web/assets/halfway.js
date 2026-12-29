/* The halfway check: is my view on point, or far off, before the late money?
 *
 * MODEL% and WIN% averaged, and where the price is likely to finish. Until the
 * last ten minutes neither number is the better forecast and the average beats
 * both (hkrd/model/halfway.py has the rule and what it was measured on).
 *
 * NEVER COLOURED. A horse the model likes more than the price is not a bet, and
 * settlement is at the final dividend whatever the board says now. The check is
 * something to hold a view against, so it reads as quietly as MODEL% does.
 *
 * The server decides everything here, the weight included, from the moment the
 * PRICE was captured. Nothing on this side reads a clock.
 */
import { num } from './api.js';
import { compactDate, el, DASH } from './vocab.js';

const clock = (at) => String(at ?? '').slice(11, 16);
const pct = (v) => (v === null || v === undefined ? DASH : `${num(v, 1)}%`);
/** A tote price as the board writes it: a tenth below 10, whole above. */
const price = (v) => (v === null || v === undefined ? DASH : num(v, v < 10 ? 1 : 0));
const thinPool = (check) => `Thin pool: $${Math.round(check.pool / 1000)}k, less than any race `
  + 'this was measured on. Its prices are rougher than usual.';

/** Why there is no check, in the race bar -- where there is room for it, since
 *  the usual reason is that nothing has been priced yet. Null when there is one,
 *  and for a race already run, where there is nothing left to do about it. */
export function halfwayBox(check) {
  if (!check?.note || check.stage === 'done') return null;
  const box = el('div', 'half-box');
  box.append(el('span', 'k', 'HALFWAY'), el('span', 'why', check.short ?? check.note));
  box.title = check.note;
  return box;
}

/** The column heading: which price this is, when it is not the ordinary case. */
export function halfwayHead(th, key, check) {
  const at = clock(check?.captured_at);
  const ready = check && !check.note;
  const mix = !ready ? 'MODEL% and WIN% averaged, and under it the place chance.'
    : check.stage === 'late'
      ? `The last ten minutes: a third MODEL%, two thirds the price at ${at}.`
      : check.stage === 'done'
        ? `As it stood at ${at}, before the late money. Once the off has passed, read the price alone.`
        : `MODEL% and the price at ${at}, averaged. Under it the place chance: the model's, and `
          + 'the place pool and the win price taken together.';
  const thin = ready && check.thin
    ? `\n${thinPool(check)}` : '';
  if (key === 'half') {
    th.title = mix + thin;
    const tag = !ready ? null : check.stage === 'late' ? '⅓ MODEL' : check.stage === 'done' ? at
      : check.thin ? 'THIN' : null;
    if (tag) th.append(el('span', 'half-tag', tag));
  } else {
    th.title = 'Where the price tends to finish, and under it the range eight in ten end inside.'
      + thin;
  }
}

function cell(r, check, top, below, title) {
  const td = el('td', `c-right half-cell${check?.stage === 'done' ? ' was' : ''}`);
  if (!r.halfway) {
    td.append(el('span', 'mv-none', DASH));
    td.title = check?.note ?? '';
    return td;
  }
  td.append(el('div', 'top', top), el('div', 'below', below));
  td.title = title;
  return td;
}

/** HALFWAY -- the win chance, and the place chance under it. */
export function halfwayCell(r, check) {
  const h = r.halfway;
  const td = cell(r, check, pct(h?.win_pct), pct(h?.place_pct),
    h ? `win: price ${pct(h.price_pct)}, model ${pct(h.v2_pct)}\n`
      + `place: place pool ${pct(h.pool_place_pct)}, win price ${pct(h.win_place_pct)}, `
      + `model ${pct(h.v2_place_pct)}`
      + [h.place_note, h.note].filter(Boolean).map((x) => `\n\n${x}`).join('') : '');
  if (h?.note) td.firstChild.append(el('span', 'mark', 'AWT WIN'));
  return td;
}

/** LIKELY -- where the price tends to finish, and the range under it. */
export function likelyCell(r, check) {
  const h = r.halfway;
  return cell(r, check, price(h?.likely), h ? `${price(h.low)}–${price(h.high)}` : '',
    h ? `${price(h.price)} at ${clock(check.captured_at)}; likely to finish near `
      + `${price(h.likely)}, and eight in ten like it end between ${price(h.low)} `
      + `and ${price(h.high)}` : '');
}

/** The detail panel's working, for the runner selected. */
export function halfwaySection(host, r, check) {
  if (!check) return;
  const sec = el('section', 'half-sec');
  const h = r.halfway;
  sec.append(el('h6', null, `HALFWAY CHECK${h ? ` · ${pct(h.win_pct)}` : ''}`));
  host.append(sec);
  if (!h) {
    sec.append(el('div', 'empty', check.note ?? 'not available for this runner'));
    return;
  }
  const grid = el('div', 'half-grid');
  const line = (cls, ...cells) => cells.forEach((c, i) => grid.append(
    el('span', i ? cls : 'k', c)));
  line('h', '', 'PRICE', 'MODEL', check.stage === 'late' ? '⅔ : ⅓' : 'HALFWAY');
  line('v', 'WIN', pct(h.price_pct), pct(h.v2_pct), pct(h.win_pct));
  line('v', 'PLACE', pct(h.price_place_pct), pct(h.v2_place_pct), pct(h.place_pct));
  sec.append(grid);

  const say = (text, cls = 'grp-note') => sec.append(el('div', cls, text));
  say(`${price(h.price)} at ${clock(check.captured_at)} → likely to finish near `
    + `${price(h.likely)}, usually ${price(h.low)} to ${price(h.high)}`, 'half-likely');
  if (check.stage === 'done' && r.win_odds) {
    const inside = r.win_odds >= h.low && r.win_odds <= h.high;
    say(`it ended at ${price(r.win_odds)}, ${inside ? 'inside' : 'outside'} that range`);
  } else {
    say('Your own price for it is far off only if it is outside that range.');
  }
  if (h.place_note) say(h.place_note);
  if (check.thin) say(thinPool(check));
  if (h.note) say(h.note);
}

/** The footer's standing facts: what the two columns are, and their record. */
export function halfwayFoot(check) {
  const m = check?.measured;
  if (!m || check.note) return [];
  const what = {
    early: 'MODEL% AND WIN% AVERAGED',
    late: 'A THIRD MODEL%, TWO THIRDS WIN%, FOR THE LAST TEN MINUTES',
    done: `MODEL% AND THE PRICE AT ${clock(check.captured_at)} AVERAGED, AS IT STOOD THEN`,
  }[check.stage];
  return [`HALFWAY IS ${what}, THE PLACE CHANCE UNDER IT · LIKELY IS WHERE THE PRICE TENDS TO `
    + `FINISH, ${m.in_range_pct}% INSIDE THE RANGE · OVER ${m.races} RACES TO `
    + `${compactDate(m.through).toUpperCase()} THE LIKELY PRICE MISSED THE FINAL BY `
    + `${m.miss_pct}%, THE PRICE ON THE BOARD BY ${m.board_miss_pct}%`];
}
