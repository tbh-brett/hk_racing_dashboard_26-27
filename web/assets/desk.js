/* desk.js — the Desk page: your horses and the bets they make, then every race.
 *
 * Redrawn on 30 Dec 2026, when its owner found it "not too intuitive": a
 * paragraph, another paragraph, twelve loose chips and a settings bar stood
 * between opening the page and seeing a horse, the note a bet rests on was two
 * taps away, and the bets appeared at the top while the deciding went on at the
 * bottom. Now, in the order it is used:
 *
 *   your horses      the ones with your note and the model's top three, each with
 *                    YES and NO on its line and the bets building beside them
 *                    (picks.js, the same section as the top of the Briefing).
 *   race by race     one race at a time, shut until you open one: every horse of
 *                    yours in it, the same row, with what stops it being a bet;
 *                    any other runner; and after the race its result and the
 *                    review of your bankers (review-race.js through `afterRace`).
 *                    Once racing starts the next race opens by itself, and once
 *                    it is over the first one with something left to judge.
 *
 * Kelvin's tickets are multis, so his book has no bets of its own here: it opens
 * on the multi and the races, and a YES takes the Q + QP ticket.
 */
import { el, DASH } from './vocab.js';
import { api } from './api.js';
import { moreEl } from './desk-detail.js';
import { odds, ordinal, pct } from './picks-format.js';
import { Picks } from './picks.js';
import { headRow, keyOf, saidYes } from './picks-row.js';

const S = {
  host: null, date: null, data: null, raw: '', account: 'brett', hooks: {},
  race: undefined,       // the race on screen: undefined is the page's default, null is none
  open: null,            // the horse opened in it
  tickets: new Map(),    // a re-priced, decided or nominated ticket, by key
  nominated: new Map(),  // race -> [horse], runners you chose to look at
  taps: new Map(), folds: new Set(), msg: null,
};
const key = (n, b) => `${n}-${b}`;
const kelvins = () => S.account === 'kelvin';

const picks = new Picks({
  page: 'desk', redraw: () => draw(), read,
  body(x, kind) {
    const t = ticketFor(keyOf(x));
    const out = { account: S.account, reasons: [...tapsFor(x)] };
    if (kelvins() && kind === 'accept') {
      out.bet = 'ticket';
      if (t?.edited) out.partners = t.partners.map((p) => p.horse_no);
    }
    return out;
  },
  onDecided: (out, x) => S.tickets.set(keyOf(x), out.ticket),
  onSee: (race, horse) => see(race, horse),
  links: (x) => [linkEl(`form-guide.html?date=${S.date}&race=${x.race_no}`, 'Form Guide'),
    linkEl(`raceday.html?date=${S.date}&race=${x.race_no}`, 'Race Day card')],
  more: (x) => {
    const t = ticketFor(keyOf(x));
    return t && moreEl(t, detailHooks(t, x));
  },
});

function linkEl(href, text) {
  const a = el('a', null, text);
  a.href = href;
  return a;
}

export function renderDesk(host, date, { account, afterRace, chipNote, firstRace } = {}) {
  S.host = host;
  S.account = account || 'brett';
  S.hooks = { afterRace, chipNote, firstRace };
  if (date !== S.date) {
    S.date = date;
    Object.assign(S, { data: null, raw: '', race: undefined, open: null, msg: null });
    [S.tickets, S.nominated, S.taps, S.folds].forEach((m) => m.clear());
    picks.load(date);
  }
  draw();
}

/** The whole card, asked for by the picks' own clock, so a race that has gone
 *  or run changes everywhere on the page at once. */
async function read(date) {
  const got = await api.desk(date);
  if (date === S.date) {
    const raw = JSON.stringify(got);
    got.changed = raw !== S.raw;
    S.raw = raw;
    S.data = got;
    // What was held for these horses is now in the answer, bar a ticket whose
    // partners you have changed and not taken.
    S.tickets.forEach((t, k) => {
      if ((!t.edited || t.decision) && got.races.some((r) => r.candidates.some((c) => key(r.race_no, c.banker.horse_no) === k))) S.tickets.delete(k);
    });
  }
  return { day: got.day, score: got.score, picks: got.picks, changed: got.changed };
}

function candidates(race) {
  const list = race.candidates.map((c) => S.tickets.get(key(race.race_no, c.banker.horse_no)) ?? c);
  (S.nominated.get(race.race_no) ?? []).forEach((b) => {
    const t = S.tickets.get(key(race.race_no, b));
    if (t && !list.some((c) => c.banker.horse_no === b)) list.push(t);
  });
  // What can be a bet first, then the likeliest winner; the server's order
  // (your evidence, then its kind) breaks a tie.
  return list.sort((a, b) => a.line.why_not.length - b.line.why_not.length
    || (b.line.win_pct ?? -1) - (a.line.win_pct ?? -1));
}

function ticketFor(k) {
  const race = S.data?.races.find((r) => r.race_no === Number(k.split('-')[0]));
  return race && candidates(race).find((t) => key(race.race_no, t.banker.horse_no) === k);
}

function tapsFor(x) {
  const k = keyOf(x);
  if (!S.taps.has(k)) S.taps.set(k, new Set(x.decision?.reasons ?? []));
  return S.taps.get(k);
}

/** The race on screen: yours if you chose one, else none until racing starts. */
function shownRace() {
  if (S.race !== undefined) return S.race;
  const { races, day } = S.data;
  if (!day.closed && !kelvins()) return null;
  const next = races.find((r) => !r.gone && r.candidates.length) ?? races.find((r) => !r.gone);
  return next?.race_no ?? S.hooks?.firstRace?.(races) ?? races[0]?.race_no ?? null;
}

function see(raceNo, horseNo) {
  S.race = raceNo;
  S.open = key(raceNo, horseNo);
  draw();
  S.host.querySelector('.dk-race')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

/* ── the page ───────────────────────────────────────────────────────────── */

function draw() {
  const { host } = S;
  if (!host) return;
  // The page is drawn whole; where you were typing or tapping is kept.
  const at = document.activeElement;
  const focus = host.contains(at) && at.getAttribute('aria-label');
  host.replaceChildren();
  if (!S.data) {
    host.append(el('p', 'dk-quiet', picks.locked ? 'The Desk is behind the Bets password.'
      : /^404 /.test(picks.error ?? '') ? 'No card is stored for this meeting.'
        : picks.error ? `The desk could not be read: ${picks.error}` : 'Reading the card…'));
    return;
  }
  if (!kelvins()) {
    const top = picks.el();
    if (top) host.append(top);
  }
  const box = el('section', 'dk-races');
  const hd = el('header', 'dk-hd');
  hd.append(el('h2', null, 'Race by race'), el('span', null, kelvins()
    ? 'Your horses in each race, the ticket around each, and what decided it afterwards.'
    : 'Every horse of yours, any other runner, and what decided each race afterwards.'));
  box.append(hd, chipsEl());
  // The multi is a question asked before racing; once every race has run, the
  // review under each race has taken its place.
  if (kelvins() && S.data.races.some((r) => !r.gone)) box.append(multiEl());
  const race = S.data.races.find((r) => r.race_no === shownRace());
  if (race) box.append(raceEl(race));
  host.append(box);
  if (focus) [...host.querySelectorAll('[aria-label]')].find((n) => n.getAttribute('aria-label') === focus)?.focus({ preventScroll: true });
}

function chipsEl() {
  const box = el('div', 'race-chips dk-chips');
  const now = shownRace();
  S.data.races.forEach((r) => {
    const list = candidates(r);
    const yours = list.filter((c) => c.evidence?.own).length;
    const b = el('button', `race-chip${r.gone ? ' gone' : ''}`, `R${r.race_no}`);
    b.type = 'button';
    b.setAttribute('aria-pressed', String(r.race_no === now));
    if (yours) b.append(el('span', 'bb', String(yours)));
    // Once the race has run, the chip says what is left to judge instead.
    const note = r.gone ? S.hooks?.chipNote?.(r) : null;
    const bet = !kelvins() && S.data.day.strikes.some((s) => s.race_no === r.race_no);
    if (bet) b.append(el('span', 'one', 'BET'));
    else if (!note && list.some((c) => saidYes(c.line))) b.append(el('span', 'ok', '✓'));
    if (note) b.append(el('span', note.cls, note.text));
    b.title = `${r.off_time ?? ''} · ${yours} of your horses${r.gone ? ' · gone' : ''}`
      + `${bet ? ' · one of your bets' : ''}${note?.title ? ` · ${note.title}` : ''}`;
    b.addEventListener('click', () => { S.race = r.race_no === now ? null : r.race_no; S.open = null; draw(); });
    box.append(b);
  });
  return box;
}

/* ── Kelvin's multi ─────────────────────────────────────────────────────── */

function multiEl() {
  const box = el('div', 'dk-multi');
  box.append(el('span', 'k', 'YOUR MULTI'));
  const legs = S.data.races.map((r) => ({ race: r, t: candidates(r).find((t) => saidYes(t.line)) })).filter((x) => x.t);
  if (legs.length < 2) {
    box.append(el('span', 'v', 'Say yes to a banker in two or more races and this shows how often they '
      + 'would all place. One miss loses a multi; it does not lose a single.'));
    return box;
  }
  const chance = (list) => (list.every((p) => p !== null && p !== undefined)
    ? list.reduce((a, p) => a * (p / 100), 1) : null);
  const mine = legs.map(({ race, t }) => ({ race, b: t.banker }));
  const best = legs.map(({ race }) => {
    const own = candidates(race).filter((c) => c.evidence?.own && c.banker.place_pct !== null);
    const top = own.sort((a, b) => b.banker.place_pct - a.banker.place_pct)[0];
    return { race, b: top ? top.banker : null };
  });
  const line = (label, list) => {
    const row = el('div', 'dk-multi-row');
    row.append(el('span', 'l', label));
    list.forEach(({ race, b }) => row.append(el('span', 'leg',
      b ? `R${race.race_no} #${b.horse_no} ${b.horse_name} ${pct(b.place_pct)}` : `R${race.race_no} ${DASH}`)));
    const all = chance(list.map(({ b }) => (b ? b.place_pct : null)));
    row.append(el('b', null, all === null ? 'no price yet'
      : `all ${list.length} place: ${(all * 100).toFixed(1)}%`));
    return row;
  };
  box.append(line('your bankers', mine));
  if (best.some((x, i) => x.b && x.b.horse_no !== mine[i].b.horse_no)) {
    box.append(line('likeliest of your horses', best));
  }
  box.title = 'Each banker’s chance of placing from the place pool, multiplied: how often every leg’s '
    + 'banker would be in the frame. Partners have to land as well, so the ticket pays less often.';
  return box;
}

/* ── one race ───────────────────────────────────────────────────────────── */

function raceEl(race) {
  const box = el('article', 'dk-race');
  const hd = el('div', 'dk-race-hd');
  hd.append(el('b', null, `Race ${race.race_no}`));
  hd.append(el('span', null, [race.off_time, race.distance ? `${race.distance}m` : null,
    race.race_class ? `Class ${race.race_class}` : null, `${race.field_size} runners`].filter(Boolean).join(' · ')));
  hd.append(el('span', 'at', race.gone ? 'gone'
    : race.captured_at ? `prices at ${race.captured_at.slice(11, 16)}` : 'no prices yet'));
  box.append(hd);
  if (race.result) box.append(resultEl(race.result));
  const after = race.gone ? S.hooks?.afterRace?.(race) : null;
  if (after) box.append(after);
  const leaders = race.runners.filter((r) => r.lead_pct !== null && r.lead_pct !== undefined)
    .sort((a, b) => b.lead_pct - a.lead_pct).slice(0, 3);
  if (leaders.length && !race.gone) {
    box.append(el('p', 'dk-line', `Likeliest to lead: ${leaders.map((r) => `${r.horse_no} ${r.horse_name} ${pct(r.lead_pct)}`).join(' · ')}`));
  }
  const list = candidates(race);
  if (!list.length) box.append(el('p', 'dk-quiet', 'None of your horses in this race.'));
  const rows = el('div', `pk-list inrace${list.every((t) => t.line.win_odds === null) ? ' unpriced' : ''}`);
  rows.append(headRow('Your horses in this race'));
  list.forEach((t) => {
    const k = key(race.race_no, t.banker.horse_no);
    rows.append(picks.row(t.line, { open: S.open === k, showWhy: !kelvins() && !race.gone,
      ...(kelvins() ? { tag: null } : {}),
      onOpen: () => { S.open = S.open === k ? null : k; draw(); } }));
  });
  if (list.length) box.append(rows);
  if (list.length && !race.gone && !kelvins() && S.data.day.closed) {
    box.append(el('p', 'dk-line', 'Race 1 has gone, so today’s bets are set. An answer here is for your own record.'));
  }
  if (S.msg) box.append(el('div', 'pk-msg', S.msg));
  if (!race.gone) box.append(nominateEl(race, list));
  return box;
}

function resultEl(res) {
  const order = res.order.slice(0, 3).map((x) => `${ordinal(x.place)} ${x.horse_no} ${x.horse_name} ${odds(x.win_odds)}`);
  const div = (pool, label) => (res.dividends[pool] ?? []).map((d) =>
    `${label} ${d.combination.replace(',', '-')} $${Number(d.dividend).toFixed(2)}`);
  const pays = [...div('QIN', 'Q'), ...div('QPL', 'QP')];
  return el('p', 'dk-line dk-result', order.join(' · ') + (pays.length ? ` · ${pays.join(' · ')} per $10` : ''));
}

function detailHooks(t, x) {
  const k = keyOf(x);
  return {
    gone: x.gone, kelvin: kelvins(), reasons: S.data.reasons, taps: tapsFor(x),
    runners: S.data.races.find((r) => r.race_no === x.race_no)?.runners ?? [],
    isOpen: (name) => S.folds.has(`${k}:${name}`),
    onFold: (name, open) => { if (open) S.folds.add(`${k}:${name}`); else S.folds.delete(`${k}:${name}`); },
    onTaps: () => { if (x.decision) picks.decide(x, saidYes(x) ? 'accept' : 'reject'); else draw(); },
    onReprice: async (partners) => {
      try {
        S.tickets.set(k, await api.deskTicket(S.date, x.race_no, x.horse_no, partners));
        S.msg = null;
      } catch (err) { S.msg = err.message; }
      draw();
    },
    onTicket: () => picks.decide(x, 'accept', { bet: 'ticket',
      partners: t.edited ? t.partners.map((p) => p.horse_no) : undefined }),
  };
}

function nominateEl(race, list) {
  const have = new Set(list.map((c) => c.banker.horse_no));
  const rest = race.runners.filter((r) => !have.has(r.horse_no));
  const box = el('div', 'dk-nominate');
  if (!rest.length) return box;
  const sel = el('select');
  sel.setAttribute('aria-label', 'Look at another runner');
  sel.append(el('option', null, 'Look at another runner…'));
  rest.forEach((r) => {
    const o = el('option', null, `${r.horse_no} ${r.horse_name ?? ''}${r.win_odds ? ` · ${odds(r.win_odds)}` : ''}`);
    o.value = String(r.horse_no);
    sel.append(o);
  });
  sel.addEventListener('change', async () => {
    const b = Number(sel.value);
    if (!b) return;
    try {
      S.tickets.set(key(race.race_no, b), await api.deskTicket(S.date, race.race_no, b));
      S.nominated.set(race.race_no, [...(S.nominated.get(race.race_no) ?? []), b]);
      S.open = key(race.race_no, b);
      S.msg = null;
    } catch (err) { S.msg = err.message; }
    draw();
  });
  box.append(sel);
  return box;
}
