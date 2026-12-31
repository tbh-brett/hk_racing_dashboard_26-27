/* picks-bets.js — the bets your yeses make, beside the list that makes them.
 *
 * The rule is the server's (query/day_one, docs/strikes.md): of the horses you
 * say yes to before the first race, the likeliest winners, one to a race. This
 * says what to put on each and at what price, what came back, how the day is
 * being played until the first race fixes it, and how the bets have done.
 */
import { el } from './vocab.js';
import { gain, isToday, minutesTo, money, odds, ordinal, shortDay, until } from './picks-format.js';

const PART = { 0.5: 'half', 0.25: 'a quarter' };
const share = (s) => PART[s] ?? 'a third';
const NUMBER = ['no', 'one', 'two', 'three'];

function partsEl(s) {
  const list = el('ul', 'pk-parts');
  const add = (amount, what, end) => {
    const li = el('li');
    li.append(el('b', null, money(amount)), el('span', null, what));
    if (end) li.append(el('i', null, end));
    list.append(li);
  };
  const end = (p) => (s.back !== null ? (p.back ? `${money(p.back)} back` : 'lost')
    : p.odds ? `${odds(p.odds)} pays ${money(p.amount * p.odds)}` : null);
  s.parts.filter((p) => p.pool !== 'QPL').forEach((p) => add(p.amount, p.pool === 'WIN' ? 'to win' : 'to place', end(p)));
  const pairs = s.parts.filter((p) => p.pool === 'QPL');
  if (pairs.length && !pairs[0].beside) {
    add(pairs[0].amount, `on each of ${pairs.length} QPs, with the two shortest-priced others once prices open`);
  } else pairs.forEach((p) => add(p.amount, `QP with ${p.beside} ${p.name ?? ''}`, end(p)));
  return list;
}

function betEl(s, day, h, next) {
  const li = el('li', `pk-bet${next ? ' next' : ''}${s.back !== null ? ' done' : ''}`);
  const hd = el('div', 'pk-bet-hd');
  const name = el('button', 'pk-name', `${s.horse_no} ${s.horse_name}`);
  name.type = 'button';
  name.addEventListener('click', () => h.onSee(s));
  const m = isToday(day.race_date) ? minutesTo(day.race_date, s.off_time) : null;
  hd.append(el('b', 'no', `R${s.race_no}`),
    el('span', `off${m !== null && m > 0 && m <= 15 ? ' soon' : ''}`,
      s.ran || s.gone ? s.off_time : [s.off_time, m !== null && m > 0 ? until(day.race_date, s.off_time) : null].filter(Boolean).join(' · ')), name);
  hd.append(el('span', 'end', s.back !== null ? '' : s.ran ? `ran ${ordinal(s.place)}` : s.gone ? 'running' : money(s.staked)));
  li.append(hd);
  if (s.refunded) {
    li.append(el('div', 'pk-result', `Race ${s.refunded}. ${money(s.back)} given back.`));
  } else if (s.back !== null) {
    const r = el('div', `pk-result${s.profit > 0 ? ' won' : ''}`);
    r.append(el('span', null, `Ran ${ordinal(s.place)}. ${money(s.back)} back from ${money(s.staked)}`), el('b', null, gain(s.profit)));
    li.append(r);
  } else if (s.ran) li.append(el('div', 'pk-result', 'Dividends to come.'));
  if (s.roll) {
    li.append(el('div', 'sub', s.roll.profit === null
      ? `Plus ${share(s.roll.share)} of race ${s.roll.race_no}’s profit, if it makes one.`
      : `Includes ${share(s.roll.share)} of race ${s.roll.race_no}’s ${money(s.roll.profit)} profit.`));
  }
  li.append(partsEl(s));
  return li;
}

function planWords(p) {
  return `${money(p.stake)} each · up to ${NUMBER[p.strikes]} a day · ${p.roll ? 'winners roll' : 'no roll'}`;
}

function planEl(day, h) {
  const { plan } = day;
  const box = el('div', 'pk-plan');
  const line = el('div', 'pk-plan-line');
  line.append(el('span', null, planWords(plan)));
  box.append(line);
  if (day.closed) return box;
  const open = el('button', 'pk-link', h.settings ? 'Done' : 'Change');
  open.type = 'button';
  open.setAttribute('aria-expanded', String(Boolean(h.settings)));
  open.addEventListener('click', h.onSettings);
  line.append(open);
  if (!h.settings) return box;
  const row = (label, ...nodes) => {
    const r = el('div', 'pk-set');
    r.append(el('span', null, label), ...nodes);
    box.append(r);
  };
  const seg = (items) => {
    const s = el('div', 'pk-seg');
    items.forEach(([text, on, change]) => {
      const b = el('button', on ? 'on' : null, text);
      b.type = 'button';
      b.disabled = h.busy;
      b.setAttribute('aria-pressed', String(on));
      b.addEventListener('click', () => h.onPlan(change));
      s.append(b);
    });
    return s;
  };
  const input = el('input');
  input.type = 'number';
  input.min = '40';
  input.step = '10';
  input.value = String(plan.stake);
  input.setAttribute('aria-label', 'Dollars on each bet');
  input.addEventListener('change', () => h.onPlan({ stake: Number(input.value) }));
  row('Dollars on each bet', input);
  row('Most bets a day', seg(Array.from({ length: day.most }, (_, i) => [String(i + 1), plan.strikes === i + 1, { strikes: i + 1 }])));
  row('Roll a winner onto the next', seg([['Off', !plan.roll, { roll: false }], ['On', plan.roll, { roll: true }]]));
  if (plan.roll) {
    box.append(el('p', 'sub', 'Half of the profit goes on the next bet if you’re strong on it, a third if fair, '
      + 'a quarter if weak or not said. Looking back, every roll came out a little behind none.'));
  }
  return box;
}

/** How the bets have done since the rule was written down. */
export function recordEl(score) {
  const o = score.strikes;
  const f = score.found;
  const box = el('div', 'pk-record');
  box.append(el('b', null, `Since ${shortDay(score.since)}`));
  box.append(el('span', null, o.n
    ? `${o.placed} of ${o.n} placed${o.expected === null ? '' : ` (prices expected ${o.expected.toFixed(1)})`} · `
      + `$1 came back as $${o.per_dollar.toFixed(2)} · ${gain(o.rolled)}${o.thin ? ' · too few to judge' : ''}`
    : 'no bets settled yet'));
  box.append(el('p', 'sub', `Looking back from April to December, $1 came back as $${f.per_dollar.toFixed(2)} over `
    + `${f.strikes} bets, but $${f.first.per_dollar.toFixed(2)} on the first ${f.first.strikes}. Plan for about break-even.`));
  return box;
}

/** h: {settings, busy, msg, others, record, onSee(strike), onSettings(), onPlan(change)} */
export function betsEl(day, h) {
  const box = el('aside', 'pk-bets');
  box.setAttribute('aria-label', 'Your bets');
  const hd = el('div', 'pk-bets-hd');
  const done = day.strikes.filter((s) => s.back !== null);
  const total = done.length ? done.reduce((a, s) => a + s.profit, 0) : null;
  hd.append(el('h2', null, day.strikes.length === 1 ? 'Your bet' : 'Your bets'));
  if (total !== null) hd.append(el('b', total > 0 ? 'won' : null, `${done.length < day.strikes.length ? 'so far ' : ''}${gain(total)}`));
  else if (day.strikes.length) hd.append(el('b', null, money(day.strikes.reduce((a, s) => a + s.staked, 0))));
  box.append(hd);
  if (day.strikes.length) {
    const list = el('ol', 'pk-betlist');
    const next = day.strikes.find((s) => !s.ran && !s.gone);
    day.strikes.forEach((s) => list.append(betEl(s, day, h, s === next && isToday(day.race_date))));
    box.append(list);
    if (next) {
      box.append(el('p', 'sub', 'Place these with HKJC yourself. QP partners follow the latest prices, so look again just before the race.'));
    }
  } else {
    const n = day.plan.strikes;
    box.append(el('p', 'pk-none', day.closed ? 'No bets today.'
      : `Say yes to the horses you’d make your main horse. ${n === 1 ? 'The likeliest to win becomes your bet.'
        : `The ${NUMBER[n]} likeliest to win, one to a race, become your bets.`}`));
  }
  const spare = day.next.filter((r) => !r.withdrawn);
  if (spare.length && !day.closed) {
    box.append(el('p', 'sub', `Next in line if one is withdrawn: ${spare.map((r) => `R${r.race_no} ${r.horse_name}`).join(', ')}.`));
  }
  const out = day.next.filter((r) => r.withdrawn);
  if (out.length) box.append(el('p', 'sub', `Withdrawn: ${out.map((r) => `R${r.race_no} ${r.horse_name}`).join(', ')}.`));
  if (h.others.length) box.append(el('p', 'sub', h.others));
  box.append(planEl(day, h));
  if (h.msg) box.append(el('div', 'pk-msg', h.msg));
  if (h.record) box.append(recordEl(h.record));
  return box;
}
