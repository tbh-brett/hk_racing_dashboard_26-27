/* desk-detail.js — what the Desk adds to an opened horse, each part folded.
 *
 * The row itself (picks-row.js) carries the note, the chances and the answer.
 * These are the parts you reach for now and then:
 *
 *   why, in taps      what you saw that the database cannot, scored after the
 *                     race. Saved with your answer, and again when you change it.
 *   the ticket        the engine's Q + QP partners by the pool that pays them,
 *                     what each line returns alone, tap runners to change them.
 *                     Kelvin's book has it open, because a YES there takes it.
 *   your record       your bankers sharing each fact about this horse. Folded
 *                     on purpose: measured on 20 Nov 2026, its marks could not be
 *                     told from noise.
 */
import { el, DASH } from './vocab.js';
import { money, odds, pct } from './picks-format.js';

export const MARK = { stronger: '▲', weaker: '▼', usual: 'AS USUAL', thin: 'THIN', unknown: DASH };
const HIDDEN = ['no_own_evidence', 'not_noted', 'model_below_top'];

const ae = (v) => (v === null || v === undefined ? DASH : Number(v).toFixed(2));

export function lineText(ln) {
  if (!ln) return DASH;
  return `${ae(ln.ae)} · ${ln.placed}/${Number(ln.expected ?? 0).toFixed(1)} · n ${ln.bankers}`;
}

function fold(name, title, h, content) {
  const d = el('details', 'dk-fold');
  d.open = h.isOpen(name);
  d.append(el('summary', null, title));
  if (d.open) d.append(content());
  d.addEventListener('toggle', () => {
    if (d.open && d.children.length === 1) d.append(content());
    h.onFold(name, d.open);
  });
  return d;
}

/** h: {gone, kelvin, reasons, taps, runners, isOpen(name), onFold(name, open),
 *       onTaps(), onReprice(partners|null), onTicket()} */
export function moreEl(t, h) {
  const box = el('div', 'dk-more');
  if (h.kelvin) box.append(ticketEl(t, h));
  if (!h.gone) box.append(fold('why', `Why, in taps${h.taps.size ? ` · ${h.taps.size}` : ''}`, h, () => tapsEl(h)));
  if (!h.kelvin) box.append(fold('ticket', 'Q and QP ticket with partners', h, () => ticketEl(t, h)));
  if (t.brief) box.append(fold('record', 'Your record with horses like it', h, () => recordEl(t)));
  return box;
}

function tapsEl(h) {
  const chips = el('div', 'dk-taps');
  h.reasons.forEach((r) => {
    const c = el('button', h.taps.has(r.key) ? 'on' : null, r.label);
    c.type = 'button';
    c.setAttribute('aria-pressed', String(h.taps.has(r.key)));
    c.addEventListener('click', () => {
      if (h.taps.has(r.key)) h.taps.delete(r.key); else h.taps.add(r.key);
      h.onTaps();
    });
    chips.append(c);
  });
  return chips;
}

function recordEl(t) {
  const b = t.brief;
  const box = el('div', 'dk-brief');
  if (b.usual) {
    const u = el('div', `dk-usual p-${b.usual_paid}`);
    u.append(el('span', 'k', `Your usual ${b.own ? 'with' : 'without'} your evidence`),
      el('span', 'rec', lineText(b.usual)),
      el('span', 'mark', b.usual_paid === 'breakeven' ? 'PAYS'
        : b.usual_paid === 'market' ? 'ABOVE THE PRICE' : 'BELOW THE PRICE'));
    box.append(u);
  }
  b.rows.forEach((r) => {
    const row = el('div', `dk-fact m-${r.mark} p-${r.paid}`);
    row.append(el('span', 'k', r.label), el('span', 'v', r.value ?? 'not known'),
      el('span', 'rec', lineText(r.line)), el('span', 'mark', MARK[r.mark]));
    row.title = r.basis === 'same side'
      ? `Your bankers like this ${b.own ? 'with' : 'without'} your evidence, against your usual (${lineText(r.usual)}).`
      : r.basis === 'all your bankers'
        ? `All your bankers like this (too few on this side), against all of them (${lineText(r.usual)}).`
        : r.basis ? `Against the other side of your evidence (${lineText(r.usual)}).` : '';
    box.append(row);
  });
  return box;
}

function ticketEl(t, h) {
  const box = el('div', 'dk-ticket');
  box.append(el('p', 'dk-ticket-hd', `${t.pools.map((p) => (p === 'QIN' ? 'Q' : 'QP')).join(' + ')} · ${t.lines} lines · ${money(t.cost)} · `
    + (t.partner_source ? `partners by the ${t.partner_source.replace('QPL', 'QP').replace('QIN', 'Q')}` : 'no price to rank partners yet')));
  if (t.partners.length) {
    const wrap = el('div', 'table-scroll');
    const tab = el('table', 'grid dk-lines');
    const tr0 = el('tr');
    ['', 'Partner', 'Win', 'QP', 'Q', 'That line alone pays'].forEach((x, i) => tr0.append(el('th', i >= 2 ? 'num' : null, x)));
    const thead = el('thead');
    thead.append(tr0);
    const tbody = el('tbody');
    t.partners.forEach((p) => {
      const tr = el('tr');
      tr.append(el('td', 'num', String(p.rank)), el('td', 'name', `${p.horse_no} ${p.horse_name ?? ''}`
        + (p.engine_rank && p.engine_rank !== p.rank ? ` (engine’s ${p.engine_rank})` : '')));
      [p.win_odds, p.qpl_odds, p.qin_odds].forEach((v) => tr.append(el('td', 'num', odds(v))));
      const pays = el('td', 'num');
      [['QPL', 'QP'], ['QIN', 'Q']].forEach(([pool, label]) => {
        const v = p.line_returns[pool];
        if (v !== null && v !== undefined) pays.append(el('span', p.covers_cost[pool] === false ? 'dk-under' : null, `${label} ${money(v)} `));
      });
      tr.append(pays);
      tbody.append(tr);
    });
    tab.append(thead, tbody);
    wrap.append(tab);
    box.append(wrap);
  }
  t.flags.filter((f) => !HIDDEN.includes(f.code)).forEach((f) => {
    const row = el('p', 'dk-flag', `${f.detail[0].toUpperCase()}${f.detail.slice(1)}.`);
    row.title = f.basis;
    box.append(row);
  });
  if (h.gone) return box;
  const pick = el('div', 'dk-taps dk-pick');
  pick.append(el('span', null, 'Partners'));
  const mine = new Set(t.partners.map((p) => p.horse_no));
  h.runners.filter((r) => r.horse_no !== t.banker.horse_no).forEach((r) => {
    const c = el('button', mine.has(r.horse_no) ? 'on' : null, String(r.horse_no));
    c.type = 'button';
    c.setAttribute('aria-pressed', String(mine.has(r.horse_no)));
    c.title = `${r.horse_name ?? ''} · ${r.win_odds ? `${odds(r.win_odds)}, ${pct(r.model_win_pct)} by the model` : 'no price'}`;
    c.addEventListener('click', () => {
      const next = new Set(mine);
      if (next.has(r.horse_no)) next.delete(r.horse_no); else next.add(r.horse_no);
      if (next.size) h.onReprice([...next].sort((a, b) => a - b));
    });
    pick.append(c);
  });
  box.append(pick);
  const acts = el('div', 'dk-acts');
  const button = (text, on) => {
    const b = el('button', 'pk-link', text);
    b.type = 'button';
    b.addEventListener('click', on);
    acts.append(b);
  };
  if (t.edited) button('Back to the engine’s partners', () => h.onReprice(null));
  if (!h.kelvin && t.partners.length) button('Say yes with this ticket', h.onTicket);
  box.append(acts);
  return box;
}
