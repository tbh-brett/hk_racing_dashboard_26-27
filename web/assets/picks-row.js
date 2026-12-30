/* picks-row.js — one of your horses, on one line, with YES and NO on it.
 *
 * The same row in the Briefing's top segment, the Desk's list and the Desk's
 * race-by-race view (query/desk_line has what it holds). Your own words lead,
 * because they are what the bets rest on; the model's chances and the price
 * follow; the answer is on the row, so deciding never means going anywhere.
 * Tapping the row opens it: the note in full, any others, a line for what has to
 * happen, and whatever the page adds.
 */
import { drawText, el } from './vocab.js';
import { stateClass, isBoth, isSystem } from './book-origin.js';
import { odds, ordinal, pct, shortDay } from './picks-format.js';

export const keyOf = (x) => `${x.race_no}-${x.horse_no}`;
/** Said yes, before the race went. */
export const saidYes = (x) => Boolean(x.decision && !x.decision.late && x.decision.decision !== 'rejected');
export const saidNo = (x) => x.decision?.decision === 'rejected';

const SURE = [['strong', 'Strong'], ['fair', 'Fair'], ['weak', 'Weak']];

/** Where a note came from: "race 9, 11 Oct", "trial, 13 Oct". */
function from(n) {
  if (n.kind === 'run') return `your run note, ${shortDay(n.date)}`;
  if (n.kind === 'trial') return `your trial note, ${shortDay(n.date)}`;
  const at = n.of === 'race' ? `race ${n.race_no}, ${shortDay(n.date)}`
    : n.of === 'trial' ? `trial, ${shortDay(n.date)}` : shortDay(n.date);
  return n.mine ? at : `the system’s words · ${at}`;
}

/** What stops a horse from being a bet, in words. */
export function whyNot(x) {
  const has = (k) => x.why_not.includes(k);
  const out = [];
  if (has('not_noted')) {
    out.push(x.notes.some((n) => n.mine) ? 'only a trial note, and not in your blackbook'
      : x.notes.length ? 'only the system booked it' : 'not in your blackbook, and no run note');
  }
  if (has('model_lower')) out.push(`the model has it ${ordinal(x.model_rank)}`);
  if (has('not_rated')) out.push('the model has not rated it');
  return out.join(', and ');
}

function nameEl(x, h) {
  const booked = x.booking && (isBoth(x.booking) ? 'both' : isSystem(x.booking) ? 'sys'
    : `own ${stateClass({ state: x.state })}`);
  const b = el('button', `pk-name${booked ? ` ${booked}` : ''}`, `${x.horse_no} ${x.horse_name}`);
  b.type = 'button';
  b.setAttribute('aria-expanded', String(Boolean(h.open)));
  b.addEventListener('click', (e) => { e.stopPropagation(); h.onOpen(); });
  return b;
}

function answerEl(x, h) {
  const box = el('div', 'pk-you');
  if (x.gone || h.locked) {
    if (x.gone) box.append(el('b', x.finish && x.finish <= 3 ? 'placed' : null, x.finish ? ordinal(x.finish) : 'gone'));
    box.append(el('span', 'sub', saidNo(x) ? 'you said no'
      : x.decision ? `you said yes${x.decision.confidence ? `, ${x.decision.confidence}` : ''}` : 'no answer'));
    return box;
  }
  const pair = el('div', 'pk-yn');
  [['accept', 'YES', saidYes(x)], ['reject', 'NO', saidNo(x)]].forEach(([kind, text, on]) => {
    const b = el('button', `pk-ans ${kind}${on ? ' on' : ''}`, text);
    b.type = 'button';
    b.disabled = h.busy;
    b.setAttribute('aria-pressed', String(on));
    b.setAttribute('aria-label', `${text} to ${x.horse_name}`);
    b.addEventListener('click', () => h.onDecide(kind));
    pair.append(b);
  });
  box.append(pair);
  if (saidYes(x)) {
    const sure = el('div', 'pk-sure');
    SURE.forEach(([k, label]) => {
      const on = x.decision.confidence === k;
      const b = el('button', on ? 'on' : null, label);
      b.type = 'button';
      b.disabled = h.busy;
      b.setAttribute('aria-pressed', String(on));
      b.title = `how sure you are: ${k}`;
      b.addEventListener('click', () => h.onDecide('accept', { confidence: on ? null : k }));
      sure.append(b);
    });
    box.append(sure);
  }
  return box;
}

/** The columns' names once, over the rows; a phone names them on each row. */
export function headRow(lead) {
  const hd = el('div', 'pk-head');
  hd.append(el('p', null, lead), ...['Win', 'Place', 'Price'].map((t) => el('span', t === 'Price' ? 'px' : null, t)), el('span', 'you', 'Your answer'));
  return hd;
}

/** h: {open, busy, msg, tag, showWhy, slim, locked, links(x), more(x), onOpen(), onDecide(kind, extra)} */
export function rowEl(x, h) {
  const wrap = el('div', `pk-item${h.open ? ' open' : ''}`);
  const row = el('div', `pk-row${saidYes(x) ? ' yes' : saidNo(x) ? ' no' : ''}${h.tag === 'BET' ? ' bet' : ''}${h.slim && !h.open ? ' slim' : ''}`);
  row.addEventListener('click', (e) => { if (!e.target.closest('.pk-you')) h.onOpen(); });
  const when = el('div', 'pk-when');
  when.append(el('b', null, `R${x.race_no}`), el('span', null, x.off_time ?? ''));
  const horse = el('div', 'pk-horse');
  horse.append(nameEl(x, h));
  if (h.tag) horse.append(el('span', 'pk-tag', h.tag));
  horse.append(el('span', 'sub', [`dr ${drawText(x.draw)}`, x.jockey].filter(Boolean).join(' · ')));
  const note = el('div', 'pk-note');
  const first = x.notes[0];
  note.append(el('q', first ? null : 'none', first ? first.text : 'Nothing of yours on this horse.'));
  if (first) note.append(el('span', 'sub', [from(first), x.since].filter(Boolean).join(' · ')));
  if (h.showWhy && x.why_not.length) note.append(el('span', 'pk-why', `Can’t be a bet: ${whyNot(x)}.`));
  const num = (cls, value, label) => {
    const c = el('div', `pk-num ${cls}`);
    c.append(el('b', null, value), el('span', null, label));
    return c;
  };
  const nums = el('div', 'pk-nums');
  nums.append(num('win', pct(x.win_pct), 'to win'), num('plc', pct(x.place_pct), 'to place'),
    num('px', odds(x.win_odds), x.place_odds ? `place ${odds(x.place_odds)}` : 'price'));
  row.append(when, horse, note, nums, answerEl(x, h));
  wrap.append(row);
  if (h.msg) wrap.append(el('div', 'pk-msg', h.msg));
  if (h.open) wrap.append(openEl(x, h));
  return wrap;
}

function openEl(x, h) {
  const box = el('div', 'pk-open');
  // The first note is on the row, unfolded in full while it is open.
  x.notes.slice(1).forEach((n) => {
    const p = el('p', 'pk-also');
    p.append(el('q', null, n.text), el('span', 'sub', from(n)));
    box.append(p);
  });
  if (saidYes(x) && !x.gone && !h.locked) {
    const lab = el('label', 'pk-claim');
    lab.append(el('span', null, 'What has to happen for it to place?'));
    const input = el('input');
    input.type = 'text';
    input.value = x.decision.reason ?? '';
    input.placeholder = 'one line, graded after the race';
    input.addEventListener('change', () => h.onDecide('accept', { reason: input.value.trim() || null }));
    lab.append(input);
    box.append(lab);
  } else if (x.decision?.reason) box.append(el('p', 'since', `You said: “${x.decision.reason}”`));
  const links = h.links?.(x) ?? [];
  if (links.length) {
    const l = el('div', 'pk-links');
    l.append(...links);
    box.append(l);
  }
  const more = h.more?.(x);
  if (more) box.append(more);
  return box;
}
