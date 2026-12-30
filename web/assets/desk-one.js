/* desk-one.js — today's one, at the top of the desk: the single bet of the day.
 *
 * The rule is the server's (query/day_one, docs/one-a-day.md): of the horses
 * you TAKE before the first race, the likeliest winner among those the model
 * has in its top three. This draws the horse, what a place bet on it returns
 * at your stake, the ones behind it, the stake until the first race fixes it,
 * and how the rule has done since it was written down. Until the first race it
 * lists your horses still to decide that the model has in its top three, each a
 * way into its race.
 *
 * Kelvin's book keeps the multi here instead (desk.js): his tickets are multis.
 */
import { el } from './vocab.js';
import { money, odds, ordinal, pct } from './desk-detail.js';

const share = (p) => pct(p === null || p === undefined ? null : 100 * p);
const label = (r) => `R${r.race_no} #${r.horse_no} ${r.horse_name}`;

function headEl(day) {
  const hd = el('div', 'dk-one-hd');
  hd.append(el('span', 'k', 'TODAY’S ONE'), el('span', 'what', 'ONE HORSE, TO PLACE'));
  hd.append(el('span', 'at', day.closed ? 'CLOSED AT THE FIRST RACE'
    : `OPEN UNTIL THE FIRST RACE${day.first_off ? ` · ${day.first_off}` : ''}`));
  return hd;
}

/** What to say while there is no horse to show. */
function nothing(day) {
  if (day.closed) {
    return day.taken ? 'No horse you took before the first race was in the model’s top three: no bet today.'
      : 'Nothing was taken before the first race: no bet today.';
  }
  return day.taken ? `You have taken ${day.taken}, none of them in the model’s top three: no bet yet.`
    : 'Open your horses and TAKE the ones you would make your main horse. The one the model '
      + 'thinks likeliest to win, if it has it in its top three, becomes the day’s only bet.';
}

function horseEl(day, h) {
  const o = day.one;
  const box = el('div', 'dk-one-horse');
  const name = el('button', null, label(o));
  name.type = 'button';
  name.title = 'open it on the desk';
  name.addEventListener('click', () => h.onGo(o.race_no, o.horse_no));
  box.append(name);
  box.append(el('span', 'm', [o.off_time, `MODEL #${o.model_rank}`, `${share(o.p_win)} TO WIN`,
    o.p_place === null ? null : `${share(o.p_place)} TO PLACE`].filter(Boolean).join(' · ')));
  const amount = day.stake.amount;
  const bet = el('span', 'bet');
  if (o.ran) {
    bet.append(el('b', o.paid ? 'won' : null, o.paid === null ? `RAN ${ordinal(o.place).toUpperCase()} · DIVIDEND TO COME`
      : o.paid ? `RAN ${ordinal(o.place).toUpperCase()} · ${money(amount)} CAME BACK AS ${money(amount * o.paid)}`
        : `RAN ${ordinal(o.place).toUpperCase()} · ${money(amount)} LOST`));
  } else {
    const price = h.placePrice(o.race_no, o.horse_no);
    bet.append(el('b', null, `${money(amount)} TO PLACE`));
    bet.append(el('span', 'n', price ? ` at ${odds(price)} returns ${money(amount * price)}` : ' · no price yet'));
  }
  box.append(bet);
  return box;
}

function nextEl(day) {
  const box = el('div', 'dk-one-next');
  const out = day.next.filter((r) => r.withdrawn);
  const rest = day.next.filter((r) => !r.withdrawn);
  if (out.length) box.append(el('span', 'k', 'WITHDRAWN'), el('span', 'v', out.map(label).join(' · ')));
  if (rest.length) {
    box.append(el('span', 'k', 'NEXT IF IT IS WITHDRAWN'));
    box.append(el('span', 'v', rest.map((r) => `${label(r)} ${share(r.p_win)}`).join(' · ')));
  }
  return box;
}

/** The ones still to decide stay up until the first race: the rule is about
 *  every horse you would make your main horse, not the first one you take. */
function shortlistEl(day, h) {
  const box = el('div', 'dk-one-short');
  if (!h.shortlist.length) {
    box.append(el('span', 'k', day.taken ? 'NONE OF YOUR OTHER HORSES IS IN THE MODEL’S TOP THREE'
      : 'NONE OF YOUR HORSES IS IN THE MODEL’S TOP THREE'));
    return box;
  }
  box.append(el('span', 'k', `${day.taken ? 'STILL TO DECIDE' : 'YOUR HORSES'} IN THE MODEL’S TOP THREE · `
    + `${h.shortlist.length} · CHANCE OF WINNING`));
  const chips = el('div', 'chips');
  h.shortlist.forEach((r) => {
    const c = el('button', 'chip', `${label(r)} ${pct(r.model_win_pct)}`);
    c.type = 'button';
    c.addEventListener('click', () => h.onGo(r.race_no, r.horse_no));
    chips.append(c);
  });
  box.append(chips);
  return box;
}

const SOURCE = { today: 'set for today', last: 'as last time', usual: 'your usual race' };

function stakeEl(day, h) {
  const box = el('div', 'dk-one-stake');
  box.append(el('span', 'k', 'STAKE'));
  if (day.closed) {
    box.append(el('b', null, money(day.stake.amount)), el('span', 'n', 'fixed until the next meeting'));
    return box;
  }
  const field = el('input');
  field.type = 'number';
  field.min = '10';
  field.step = '10';
  field.value = h.stakeDraft ?? String(day.stake.amount);
  field.setAttribute('aria-label', 'Stake on today’s one, in dollars');
  field.addEventListener('input', () => h.onStakeDraft(field.value));
  field.addEventListener('keydown', (e) => { if (e.key === 'Enter') h.onStake(field.value); });
  const set = el('button', 'act', 'SET');
  set.type = 'button';
  set.disabled = h.stakeBusy;
  set.addEventListener('click', () => h.onStake(field.value));
  box.append(el('span', 'dollar', '$'), field, set);
  box.append(el('span', 'n', `${SOURCE[day.stake.source]} · fixed once the first race goes`));
  if (h.stakeMsg) box.append(el('span', 'no-match', h.stakeMsg));
  return box;
}

/** h: {shortlist, placePrice(race, horse), onGo(race, horse), stakeDraft,
 *      onStakeDraft, onStake, stakeBusy, stakeMsg} */
export function oneEl(day, h) {
  const box = el('section', 'dk-one');
  box.append(headEl(day));
  box.append(day.one ? horseEl(day, h) : el('div', 'dk-one-none', nothing(day)));
  if (day.next.length) box.append(nextEl(day));
  if (!day.closed) box.append(shortlistEl(day, h));
  box.append(stakeEl(day, h));
  return box;
}

const DAY = (iso) => new Date(`${iso}T12:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });

/** How the rule has done since it was written down, and strong beside fair. */
export function scoreEl(score) {
  const box = el('div', 'dk-score');
  const o = score.one;
  const line = (k, v, title) => {
    const s = el('span', 'g');
    s.append(el('span', 'k', k), el('span', 'v', v));
    if (title) s.title = title;
    box.append(s);
  };
  box.append(el('span', 'since', `SINCE ${DAY(score.since).toUpperCase()}`));
  line('ONE A DAY', o.days
    ? `${o.placed} placed of ${o.days}, the price expected ${Number(o.expected ?? 0).toFixed(1)} · `
      + `$1 to place returned $${o.per_dollar.toFixed(2)}${o.thin ? ' · too few to judge' : ''}`
    : 'no day settled yet',
  o.ae === null ? '' : `placed against expected ${o.ae} [${o.ae_lo}, ${o.ae_hi}]`);
  score.sure.forEach((s) => line(s.label.toUpperCase(), s.priced
    ? `${s.placed} of ${s.priced} v ${Number(s.expected ?? 0).toFixed(1)}` : '0',
  `Horses you called ${s.confidence} before the off: placed, of how many, against what the price expected`));
  const f = score.found;
  box.append(el('span', 'found', `The rule was found on ${f.days} days, ${DAY(f.from)} to ${DAY(f.to)}: ${f.placed} `
    + `placed where the price expected ${f.expected}. Those days are not counted here.`));
  return box;
}
