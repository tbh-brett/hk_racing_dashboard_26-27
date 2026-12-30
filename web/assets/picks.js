/* picks.js — your horses, your yes or no, and the bets they make.
 *
 * One section, in two places: the top of the Briefing, where you go through
 * the horses as soon as the model has rated the card, and the top of the Desk.
 * Both draw the same rows (picks-row.js) and the same bets (picks-bets.js) from
 * the same answer (GET /api/tickets/{date}/day, query/day_picks and day_one),
 * so a yes on one is a yes on the other.
 *
 * It follows the day. Before the first race: the list, the likeliest winner
 * first, with the bets building beside it. After it: the bets on top and the
 * list folded, because nothing on it can change. While a bet is still to settle
 * on race day it asks again every 45 seconds, which is how a result or a new
 * QP partner reaches the page.
 *
 * YOUR PICKS ARE PRIVATE. They sit behind the Bets password (api/auth.py) and
 * the Briefing does not, so on a browser without it the Briefing shows one line
 * with a way in, and nothing of what is on the list.
 */
import { api } from './api.js';
import { el } from './vocab.js';
import { betsEl } from './picks-bets.js';
import { isToday, longDay, money, until } from './picks-format.js';
import { headRow, keyOf, rowEl, saidNo, saidYes, whyNot } from './picks-row.js';

const FIRST = 6;                 // rows on the Briefing before SHOW MORE
const LIVE_MS = 45e3;            // race day, a bet still to settle or the card not yet rated
const QUIET_MS = 10 * 60e3;
const FOLD = 'hkrd.picks.folded';

export class Picks {
  /** opts: {page: 'briefing'|'desk', redraw(), read(date), onDecided(out, x),
   *         body(x, kind), links(x), more(x), onSee(race, horse)}. `read` is how a
   *  page that wants more than this section asks for it: it answers the same
   *  three parts, and `changed` when anything beside them did. */
  constructor(opts) {
    this.o = opts;
    this.reset(null);
  }

  reset(date) {
    clearTimeout(this.timer);
    this.date = date;
    this.got = null;
    this.error = null;
    this.locked = false;
    this.all = this.o.page === 'desk';
    this.after = false;                       // the list shown again once race 1 has gone
    this.settings = false;
    this.planMsg = null;
    this.planBusy = false;
    this.unfold = null;                       // what you chose for this meeting, over the default
    this.open = null;
    this.busy = new Set();
    this.msg = new Map();
    this.touched = new Set();                 // answered on this page: kept full height, so
  }                                           // the next row never jumps under a finger

  async load(date) {
    if (date !== this.date) this.reset(date);
    if (!date) return;
    try {
      const { changed, ...got } = await (this.o.read ?? api.deskDay)(date);
      if (date !== this.date) return;
      const same = !changed && !this.error && this.got && JSON.stringify(got) === JSON.stringify(this.got);
      this.got = got;
      this.error = null;
      this.locked = false;
      this.schedule();
      if (same) return;
    } catch (err) {
      if (date !== this.date) return;
      this.locked = /^401 /.test(err.message);
      // A failed re-read keeps the last honest answer on screen.
      if (!this.locked) this.error = err.message;
      if (this.locked) this.got = null;
    }
    this.o.redraw();
  }

  schedule() {
    clearTimeout(this.timer);
    const g = this.got;
    if (!g) return;
    const live = isToday(this.date) && g.day.strikes.some((s) => s.back === null);
    this.timer = setTimeout(() => this.again(), live || !g.picks.rated_at ? LIVE_MS : QUIET_MS);
  }

  /** Never while something is being typed: the section is drawn whole, and that
   *  would take the cursor with it. */
  again() {
    const a = document.activeElement;
    if (document.hidden || this.busy.size || (a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName))) {
      this.schedule();
      return;
    }
    this.load(this.date);
  }

  find(key) {
    const p = this.got?.picks;
    return p && (p.horses.find((x) => keyOf(x) === key) ?? p.others.find((x) => keyOf(x) === key));
  }

  isBet(x) {
    return Boolean(this.got?.day.strikes.some((s) => s.race_no === x.race_no && s.horse_no === x.horse_no));
  }

  async decide(x, kind, extra = {}) {
    const key = keyOf(x);
    const keep = saidYes(x) && kind === 'accept' ? x.decision : {};
    const body = { decision: kind, bet: kind === 'accept' ? 'place' : undefined, account: 'brett',
                   confidence: keep.confidence ?? null, reason: keep.reason ?? null,
                   reasons: keep.reasons ?? [], ...this.o.body?.(x, kind), ...extra };
    this.busy.add(key);
    this.msg.delete(key);
    this.o.redraw();
    try {
      const out = await api.deskDecide(this.date, x.race_no, x.horse_no, body);
      this.touched.add(key);
      this.take(out);
      this.o.onDecided?.(out, x);
    } catch (err) {
      this.msg.set(key, err.message);
    }
    this.busy.delete(key);
    this.o.redraw();
  }

  /** A decision's answer, put where the list and the bets read it. */
  take(out) {
    // Kelvin's answer is filed on the same horse and is not one of yours.
    const theirs = out.decision.account?.toLowerCase() === 'kelvin';
    const line = theirs ? { ...out.ticket.line, decision: null } : out.ticket.line;
    const p = this.got.picks;
    const key = keyOf(line);
    this.got.day = out.day;
    const at = p.horses.findIndex((x) => keyOf(x) === key);
    if (at >= 0) p.horses[at] = line;
    else p.others = [...p.others.filter((x) => keyOf(x) !== key), ...(saidYes(line) ? [line] : [])];
    this.schedule();
  }

  async plan(change) {
    this.planBusy = true;
    this.planMsg = null;
    this.o.redraw();
    try { this.got.day = await api.deskPlan(this.date, change); } catch (err) { this.planMsg = err.message; }
    this.planBusy = false;
    this.o.redraw();
  }

  row(x, extra = {}) {
    const key = keyOf(x);
    const spare = this.got?.day.next.some((s) => !s.withdrawn && s.race_no === x.race_no && s.horse_no === x.horse_no);
    return rowEl(x, { busy: this.busy.has(key), msg: this.msg.get(key),
      tag: this.isBet(x) ? 'BET' : spare && saidYes(x) ? 'NEXT IN LINE' : null,
      onDecide: (kind, more) => this.decide(x, kind, more),
      links: this.o.links, more: this.o.more, ...extra });
  }

  /** Draws the section into a host of its own, keeping the button or box you
   *  were on: a tap redraws it whole. */
  draw(host) {
    const at = document.activeElement;
    const label = host.contains(at) && (at.getAttribute('aria-label') ?? at.textContent);
    const section = this.el();
    host.replaceChildren(...(section ? [section] : []));
    if (label) {
      [...host.querySelectorAll('button, input')].find((n) => (n.getAttribute('aria-label') ?? n.textContent) === label)
        ?.focus({ preventScroll: true });
    }
  }

  /* ── the section ────────────────────────────────────────────────────── */

  el() {
    if (this.locked) return this.lockedEl();
    const g = this.got;
    if (!g) return this.error ? el('div', 'pk-line', `Your horses could not be read: ${this.error}`) : null;
    const { day, picks } = g;
    if (!day.first_off) return null;
    const settled = day.closed && day.strikes.every((s) => s.back !== null);
    const briefing = this.o.page === 'briefing';
    // A meeting long gone with no bets on it has nothing to say here.
    if (briefing && settled && !day.strikes.length) return null;
    const folded = briefing && (this.unfold === null ? settled || localStorage.getItem(FOLD) === '1' : !this.unfold);
    const box = el('section', `pk${folded ? ' folded' : ''}${day.closed ? ' closed' : ''}`);
    box.setAttribute('aria-label', 'Your horses');
    box.append(this.headEl(folded));
    if (folded) return box;
    const body = el('div', 'pk-body');
    const bets = betsEl(day, { settings: this.settings, busy: this.planBusy, msg: this.planMsg,
      others: this.othersText(), record: briefing ? null : g.score,
      onSee: (s) => this.o.onSee?.(s.race_no, s.horse_no),
      onSettings: () => { this.settings = !this.settings; this.o.redraw(); }, onPlan: (c) => this.plan(c) });
    body.append(this.listEl(), bets);
    box.append(body);
    if (this.error) box.append(el('div', 'pk-line', `Last read failed, so this may be old: ${this.error}`));
    return box;
  }

  lockedEl() {
    const box = el('div', 'pk-line');
    const a = el('a', null, 'Unlock');
    a.href = `/login?scope=bets&next=${encodeURIComponent(window.location.pathname)}`;
    box.append(el('span', null, 'Your horses and bets are behind the Bets password.'), a);
    return box;
  }

  headEl(folded) {
    const { day, picks } = this.got;
    const { horses } = picks;
    const left = horses.filter((x) => !x.decision).length;
    const hd = el('header', 'pk-hd');
    hd.append(el('h1', null, 'Your horses'), el('span', 'day', longDay(this.date)));
    const bets = day.strikes.length;
    const says = [];
    if (!picks.rated_at) says.push('waiting for the model');
    else if (!day.closed) says.push(!horses.length ? 'none to go through' : left === horses.length ? `${left} to go through` : left ? `${left} of ${horses.length} left` : 'all gone through');
    if (bets && (folded || day.closed)) says.push(`${bets} bet${bets === 1 ? '' : 's'}${day.closed ? '' : `, ${money(day.strikes.reduce((a, s) => a + s.staked, 0))}`}`);
    hd.append(el('span', 'n', says.join(' · ')));
    const lock = until(this.date, day.first_off);
    hd.append(el('span', 'lock', day.closed ? 'Locked: race 1 has gone'
      : `Locks when race 1 goes${lock ? `, ${lock}` : ''}`));
    if (this.o.page === 'briefing') {
      const b = el('button', 'pk-link', folded ? 'Show' : 'Hide');
      b.type = 'button';
      b.setAttribute('aria-expanded', String(!folded));
      b.addEventListener('click', () => {
        this.unfold = folded;
        try { localStorage.setItem(FOLD, folded ? '0' : '1'); } catch { /* private window: this visit only */ }
        this.o.redraw();
      });
      hd.append(b);
    }
    return hd;
  }

  listEl() {
    const { day, picks } = this.got;
    const { horses } = picks;
    const box = el('div', 'pk-list');
    if (!picks.rated_at) {
      box.append(el('p', 'pk-none', 'The model hasn’t rated this card yet. It does within ten minutes of the card arriving, and your horses appear here by themselves.'));
      return box;
    }
    if (!horses.length) {
      box.append(el('p', 'pk-none', picks.noted
        ? `${picks.noted} of your noted horses run, and the model has none of them in its top three. No bets to make.`
        : 'None of your noted horses runs at this meeting.'));
      return box;
    }
    // Nothing on it can change once the first race has gone, so it folds.
    if (day.closed && !this.after) {
      const yes = horses.filter(saidYes).length;
      const no = horses.filter(saidNo).length;
      box.append(this.moreEl(`You said yes to ${yes} and no to ${no} of the ${horses.length}. Show them`, () => { this.after = true; }));
      return box;
    }
    box.append(headRow('In your blackbook or with your run note, and in the model’s top three. Likeliest winner first.'));
    const shown = this.all || day.closed ? horses : horses.slice(0, FIRST);
    if (horses.every((x) => x.win_odds === null)) box.classList.add('unpriced');
    shown.forEach((x) => {
      const key = keyOf(x);
      box.append(this.row(x, { open: this.open === key,
        slim: saidNo(x) && !this.touched.has(key), locked: day.closed,
        onOpen: () => { this.open = this.open === key ? null : key; this.o.redraw(); } }));
    });
    if (shown.length < horses.length) box.append(this.moreEl(`Show the other ${horses.length - shown.length}`, () => { this.all = true; }));
    return box;
  }

  moreEl(text, act) {
    const b = el('button', 'pk-more', text);
    b.type = 'button';
    b.addEventListener('click', () => { act(); this.o.redraw(); });
    return b;
  }

  /** A yes that is not on the day's list, and why. One already a bet, or next in
   *  line, stays what it was when it was answered though the model has since rated
   *  the card again. */
  othersText() {
    const { day, picks } = this.got;
    const listed = new Set([...day.strikes, ...day.next].map(keyOf));
    return picks.others.filter((x) => !listed.has(keyOf(x))).map((x) => `You also said yes to R${x.race_no} ${x.horse_name}, which can’t be a bet: ${whyNot(x)}.`).join(' ');
  }
}
