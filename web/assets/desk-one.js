/* desk-one.js — the day's strikes, at the top of the desk.
 *
 * The rule is the server's (query/day_one, docs/strikes.md). A strike needs three
 * yeses: a race note of yours, the model's top three, and your TAKE before the
 * first race. The likeliest winners of those are struck, one to a race. Each is
 * part win, part place and part quinella place with the two shortest-priced
 * others; the roll starts off, and turned on it puts part of a winner's profit on
 * the next strike that day, by how sure you were. This draws them in the order
 * they run, what to put on each, what came back, how you are playing the day until
 * the first race fixes it, and how the strikes have done since the rule was
 * written down. Until the first race it also lists your horses that have the
 * first two yeses and wait for the third.
 *
 * Kelvin's book keeps the multi here instead (desk.js): his tickets are multis.
 */
import { el } from './vocab.js';
import { money, odds, ordinal, pct } from './desk-detail.js';

const share = (p) => pct(p === null || p === undefined ? null : 100 * p);
const label = (r) => `R${r.race_no} #${r.horse_no} ${r.horse_name}`;
const gain = (v) => `${v < 0 ? '−' : '+'}${money(Math.abs(v))}`;
const PART = { 0.5: 'half', [1 / 3]: 'a third', 0.25: 'a quarter' };
const part = (s) => PART[s] ?? Object.entries(PART).find(([k]) => Math.abs(k - s) < 0.01)?.[1] ?? share(s);

function headEl(day) {
  const hd = el('div', 'dk-one-hd');
  hd.append(el('span', 'k', 'TODAY’S STRIKES'), el('span', 'what', 'WIN, PLACE AND QUINELLA PLACE'));
  hd.append(el('span', 'at', day.closed ? 'CLOSED AT THE FIRST RACE'
    : `OPEN UNTIL THE FIRST RACE${day.first_off ? ` · ${day.first_off}` : ''}`));
  return hd;
}

/** What to say while there is no horse to show. */
function nothing(day) {
  if (day.closed) {
    return day.taken ? 'No horse you took before the first race had all three yeses: no strikes today.'
      : 'Nothing was taken before the first race: no strikes today.';
  }
  const n = day.plan.strikes;
  return day.taken ? `You have taken ${day.taken}, none with both your race note and the model’s top three: no strike yet.`
    : 'A strike needs three yeses: your race note, the model’s top three, and you. '
      + 'TAKE the horses you would make your main horse. '
      + (n === 1 ? 'Of those with all three, the one likeliest to win is your strike.'
        : `Of those with all three, the ${n === 2 ? 'two' : 'three'} likeliest to win are your strikes.`);
}

/** Where a strike's stake comes from: the base, and any roll from the one before. */
function stakeWords(s, base) {
  if (!s.roll) return `${money(s.staked)}`;
  const from = `${part(s.roll.share)} of race ${s.roll.race_no}’s`;
  if (s.roll.profit === null) return `${money(s.staked)} + ${from} profit, if it makes one`;
  return `${money(s.staked)} = ${money(base)} + ${from} ${money(s.roll.profit)}`;
}

function strikeEl(s, i, day, h) {
  const box = el('div', 'dk-strike');
  const top = el('div', 'dk-strike-top');
  const name = el('button', null, label(s));
  name.type = 'button';
  name.title = 'open it on the desk';
  name.addEventListener('click', () => h.onGo(s.race_no, s.horse_no));
  top.append(el('span', 'i', String(i + 1)), name);
  top.append(el('span', 'm', [s.off_time, `MODEL #${s.model_rank}`, `${share(s.p_win)} TO WIN`,
    s.p_place === null ? null : `${share(s.p_place)} TO PLACE`,
    s.confidence ? s.confidence.toUpperCase() : 'NOT SAID HOW SURE'].filter(Boolean).join(' · ')));
  const end = el('span', 'end');
  if (s.back !== null) {
    end.append(el('b', s.profit > 0 ? 'won' : null,
      `RAN ${ordinal(s.place).toUpperCase()} · ${money(s.back)} BACK · ${gain(s.profit)}`));
  } else if (s.ran) end.append(el('b', null, `RAN ${ordinal(s.place).toUpperCase()} · DIVIDENDS TO COME`));
  else end.append(el('b', null, stakeWords(s, day.plan.stake)));
  top.append(end);
  box.append(top);

  const price = h.prices(s);
  const parts = el('div', 'dk-strike-parts');
  s.parts.forEach((p) => {
    const cell = el('span', 'p');
    const who = p.pool !== 'QPL' ? '' : p.beside ? ` with #${p.beside} ${h.nameOf(s.race_no, p.beside) ?? ''}`
      : ' with one of the two shortest-priced others';
    cell.append(el('span', 'k', p.pool), el('b', null, money(p.amount)), el('span', 'w', who));
    const at = s.ran ? null : p.pool === 'WIN' ? price.win : p.pool === 'PLACE' ? price.place : price.qpl(p.beside);
    if (s.back !== null) cell.append(el('span', 'n', ` ${p.back ? `${money(p.back)} back` : 'lost'}`));
    else if (at) cell.append(el('span', 'n', ` at ${odds(at)} returns ${money(p.amount * at)}`));
    parts.append(cell);
  });
  box.append(parts);
  if (s.back !== null && s.roll?.profit) box.append(el('div', 'dk-strike-note', stakeWords(s, day.plan.stake)));
  return box;
}

function nextEl(day) {
  const box = el('div', 'dk-one-next');
  const out = day.next.filter((r) => r.withdrawn);
  const rest = day.next.filter((r) => !r.withdrawn);
  if (out.length) box.append(el('span', 'k', 'WITHDRAWN'), el('span', 'v', out.map(label).join(' · ')));
  if (rest.length) {
    box.append(el('span', 'k', 'TAKEN, NOT STRUCK · NEXT IF ONE IS WITHDRAWN'));
    box.append(el('span', 'v', rest.map((r) => `${label(r)} ${share(r.p_win)}`).join(' · ')));
  }
  return box;
}

/** The ones with your race note and the model's top three, waiting for you. They
 *  stay up until the first race: the rule is about every horse you would make your
 *  main horse, not the first ones you take. */
function shortlistEl(day, h) {
  const box = el('div', 'dk-one-short');
  if (!h.shortlist.length) {
    box.append(el('span', 'k', `NONE OF YOUR ${day.taken ? 'OTHER ' : ''}HORSES HAS BOTH YOUR RACE NOTE AND THE MODEL’S TOP THREE`));
    return box;
  }
  box.append(el('span', 'k', `${day.taken ? 'STILL TO DECIDE' : 'WAITING FOR YOUR YES'} · YOUR RACE NOTE AND THE `
    + `MODEL’S TOP THREE · ${h.shortlist.length} · CHANCE OF WINNING`));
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

const SOURCE = { today: 'set for today', last: 'as last time', usual: 'to start with' };

function playEl(day, h) {
  const { plan } = day;
  const box = el('div', 'dk-one-stake');
  if (day.closed) {
    box.append(el('span', 'k', 'EACH STRIKE'), el('b', null, money(plan.stake)),
      el('span', 'n', `${plan.strikes} a day · ${plan.roll ? 'winners roll' : 'no roll'} · fixed until the next meeting`));
    return box;
  }
  box.append(el('span', 'k', 'EACH STRIKE'));
  const field = el('input');
  field.type = 'number';
  field.min = '40';
  field.step = '10';
  field.value = h.draft ?? String(plan.stake);
  field.setAttribute('aria-label', 'Stake on each strike before any roll, in dollars');
  field.addEventListener('input', () => h.onDraft(field.value));
  field.addEventListener('keydown', (e) => { if (e.key === 'Enter') h.onPlan({ stake: Number(field.value) }); });
  const button = (text, on, body) => {
    const b = el('button', `act${on ? ' on' : ''}`, text);
    b.type = 'button';
    b.disabled = h.busy;
    if (on !== null) b.setAttribute('aria-pressed', String(Boolean(on)));
    b.addEventListener('click', () => h.onPlan(body()));
    return b;
  };
  box.append(el('span', 'dollar', '$'), field, button('SET', null, () => ({ stake: Number(field.value) })));
  box.append(el('span', 'k gap', 'A DAY'));
  for (let n = 1; n <= day.most; n += 1) box.append(button(String(n), plan.strikes === n, () => ({ strikes: n })));
  box.append(el('span', 'k gap', 'ROLL WINNERS'), button('ON', plan.roll, () => ({ roll: true })),
    button('OFF', !plan.roll, () => ({ roll: false })));
  box.append(el('span', 'n', `${SOURCE[plan.source]} · all fixed once the first race goes`));
  if (h.msg) box.append(el('span', 'no-match', h.msg));
  if (plan.roll) {
    box.append(el('span', 'rule', 'Part of a strike’s profit goes on the next one that day: half if you called the '
      + 'next one STRONG, a third if FAIR, a quarter if WEAK or not said. A loser rolls nothing.'));
  }
  return box;
}

/** h: {shortlist, prices(strike), nameOf(race, horse), onGo(race, horse), draft,
 *      onDraft, onPlan({stake|strikes|roll}), busy, msg} */
export function strikesEl(day, h) {
  const box = el('section', 'dk-one');
  box.append(headEl(day));
  if (day.strikes.length) day.strikes.forEach((s, i) => box.append(strikeEl(s, i, day, h)));
  else box.append(el('div', 'dk-one-none', nothing(day)));
  if (day.next.length) box.append(nextEl(day));
  if (!day.closed) box.append(shortlistEl(day, h));
  box.append(playEl(day, h));
  return box;
}

const DAY = (iso) => new Date(`${iso}T12:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });

/** How the strikes have done since the rule was written down, and strong beside fair. */
export function scoreEl(score) {
  const box = el('div', 'dk-score');
  const o = score.strikes;
  const line = (k, v, title) => {
    const s = el('span', 'g');
    s.append(el('span', 'k', k), el('span', 'v', v));
    if (title) s.title = title;
    box.append(s);
  };
  box.append(el('span', 'since', `SINCE ${DAY(score.since).toUpperCase()}`));
  line('STRIKES', o.n
    ? `${o.placed} placed of ${o.n}${o.expected === null ? '' : `, the price expected ${o.expected.toFixed(1)}`} · `
      + `$1 returned $${o.per_dollar.toFixed(2)} · ${o.rolled === o.flat ? gain(o.flat)
        : `${gain(o.flat)} flat, ${gain(o.rolled)} rolled`}`
      + `${o.thin ? ' · too few to judge' : ''}`
    : 'none settled yet',
  o.ae === null ? '' : `placed against expected ${o.ae} [${o.ae_lo}, ${o.ae_hi}]`);
  score.sure.forEach((s) => line(s.label.toUpperCase(), s.priced
    ? `${s.placed} of ${s.priced} v ${Number(s.expected ?? 0).toFixed(1)}` : '0',
  `Horses you called ${s.confidence} before the off: placed, of how many, against what the price expected`));
  const f = score.found;
  box.append(el('span', 'found', `Looking back, two strikes a day like these returned $${f.per_dollar.toFixed(2)} on the `
    + `dollar over ${f.strikes} strikes from ${DAY(f.from)} to ${DAY(f.to)}, and only $${f.first.per_dollar.toFixed(2)} on the `
    + `${f.first.strikes} before August. Those are not counted here.`));
  return box;
}
