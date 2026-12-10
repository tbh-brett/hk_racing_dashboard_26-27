/* Trials — ported from web/design-source/Trials.dc.html.
 *
 * Three views: the batches as screened, everything they flagged, and whether
 * the flagging holds up at the races.
 *
 * The artboard states the design twice, and the second time as the reason the
 * page is worth having:
 *
 *     "One engine, two surfaces: the same finish + margin + comment rating
 *      used inline on a horse's own trial line, aggregated here as a live feed
 *      — not a separately curated list."
 *
 * So nothing here rates a trial. The mark comes from the API, which calls
 * derive/trial_quality — the same function the Form Guide's inline band reads
 * through. A second rating written in this file would drift from that one
 * within a season, and the two surfaces would quietly disagree about the same
 * horse.
 *
 * The CALIBRATION view exists because a rating nobody can check is a rating
 * nobody should act on. It recomputes, live, what each band went on to do at
 * the races: STANDOUT 21.0% next-start wins against a baseline of 8.2%,
 * NEGATIVE 3.2%, and UNTESTED on the baseline at 7.7% — which is the intent,
 * not a shortcoming, because a trial the horse was not asked to win says
 * nothing about it either way.
 */
import { api } from './api.js';
import { $, DASH, compactDate, el, ordinal, renderNav, replayUrl, tripTagChips } from './vocab.js';
import { context } from './context.js';
import { loadTags } from './review.js';
import { install as installPalette } from './palette.js';
import { attachHorseSearch } from './horse-search.js';
import { card, cardStats, loadCard, renderCard } from './trials-card.js';
import { replayLink } from './replay.js';
import { BANDS, VENUES, VIEWS, state } from './trials-state.js';
import { renderBatches, renderHorse, showHorse } from './trials-batches.js';
import { renderCalibration, renderFlagged } from './trials-flagged.js';
/* ── chrome ──────────────────────────────────────────────────────────────── */

function renderViewToggle() {
  const n = countShown();
  const counts = { batches: state.batches.length, flagged: n.flagged,
                   declared: card.data?.counts?.to_watch };
  $('view-toggle').replaceChildren(...VIEWS.map(([key, label]) => {
    const b = el('button', null, label);
    if (counts[key] !== undefined) b.append(el('span', 'n', ` ${counts[key]}`));
    b.setAttribute('aria-pressed', String(state.view === key));
    if (key === 'declared') b.title = 'the meeting in the header, by race: number is trials to watch';
    b.addEventListener('click', () => { state.view = key; showView(); });
    return b;
  }));
}

export function pct(v, digits = 1) {
  return v === null || v === undefined ? DASH : `${(v * 100).toFixed(digits)}%`;
}

export function qMark(band, mark) {
  return el('span', `q q-${band.toLowerCase()}`, mark);
}

/** What the horse did at the RACES after this trial. Never another trial. */
export function nextStart(nxt) {
  const box = el('div', 'next');
  if (!nxt) {
    box.append(el('span', 'none', 'no start since'));
    return box;
  }
  const placed = nxt.place <= (nxt.field_size >= 7 ? 3 : 2);
  const cls = nxt.place === 1 ? 'won' : placed ? 'plc' : null;
  // No padding spaces: the cell is a flex row and would collapse them, which
  // ran the date into the finishing position. The gap is the stylesheet's.
  // The date and the ordinal both come from vocab.js — the design reads
  // "28 May · 5th/11", and every other page already spells them that way.
  box.append(el('span', null, compactDate(nxt.race_date)));
  box.append(el('span', cls, `${ordinal(nxt.place)}/${nxt.field_size}`));
  box.append(el('span', null,
    `${nxt.venue} ${nxt.distance ?? ''}m${nxt.race_class ? ` Cl${nxt.race_class}` : ''}`));
  box.title = `${nxt.race_date} R${nxt.race_no} — finished ${nxt.place} of `
    + `${nxt.field_size}${nxt.win_odds ? ` at ${nxt.win_odds}` : ''}`;

  // "It trialled well and then ran 7th" is a different fact from "it trialled
  // well, ran 7th, and was checked at the 800m". The second is what keeps a
  // horse worth following, so the tags travel with the result rather than
  // being a click away on another page.
  // The tags are the part that gives way when the column is narrow, which is
  // why they live in their own shrinking box. Losing "wide no cover" to an
  // ellipsis costs a detail the hover still carries; losing the play control
  // costs the thing the column is for.
  const tags = tripTagChips(nxt.tags, { comment: nxt.comment });
  if (tags) box.append(tags);

  // And the footage of it, because a trial mark is a claim about what the
  // horse can do and the next start is where that claim gets tested. It is
  // pinned to the end of the row rather than queued behind the tags: a
  // replay that scrolls out of the cell is a replay nobody watches.
  const url = replayUrl(nxt.race_date, nxt.race_no);
  if (url) {
    const play = replayLink(url, '▶', 'ns-play',
      `replay — ${nxt.race_date} race ${nxt.race_no}`);
    play.addEventListener('click', (e) => e.stopPropagation());
    box.append(play);
  }
  return box;
}

/* ── filters ─────────────────────────────────────────────────────────────── */

export function chip(label, on, onClick, count) {
  const b = el('button', `chip${on ? ' on' : ''}`);
  b.append(document.createTextNode(label));
  if (count !== undefined) b.append(el('span', 'n', ` ${count}`));
  b.addEventListener('click', onClick);
  return b;
}

/* ── the trial morning ────────────────────────────────────────────────────
 * A trial day is not a meeting: 159 of them in the archive, and most fall on
 * mornings with no race card, so Layer 1 cannot reach them. Brief 08 §1's ban
 * on per-page date pickers is about four pages disagreeing over which MEETING
 * is on screen; this is a different calendar, and having no control for it is
 * what made the whole archive unreachable from this page.
 */
export function renderDayPicker() {
  const sel = $('day-select');
  sel.replaceChildren();
  const rolling = el('option', null, `MOST RECENT · ${state.batches.length} batches`);
  rolling.value = '';
  sel.append(rolling);
  state.days.forEach((d) => {
    const o = el('option', null,
      `${compactDate(d.trial_date)} · ${d.venues} · ${d.batches} batch`
      + `${d.batches === 1 ? '' : 'es'} · ${d.runners} runs`);
    o.value = d.trial_date;
    sel.append(o);
  });
  sel.value = state.day ?? '';

  const at = state.days.findIndex((d) => d.trial_date === state.day);
  // The list is newest first, so "earlier" is forward through it.
  $('day-prev').disabled = at >= state.days.length - 1;
  $('day-next').disabled = state.day === null || at <= 0;
  $('day-all').classList.toggle('on', state.day === null);
}

function wireDayPicker() {
  $('day-select').addEventListener('change', (e) => {
    state.day = e.target.value || null;
    load();
  });
  const step = (by) => {
    const at = state.days.findIndex((d) => d.trial_date === state.day);
    // From the rolling feed, stepping back lands on the newest morning.
    const next = state.day === null ? (by > 0 ? 0 : -1) : at + by;
    if (next < 0 || next >= state.days.length) return;
    state.day = state.days[next].trial_date;
    load();
  };
  $('day-prev').addEventListener('click', () => step(1));
  $('day-next').addEventListener('click', () => step(-1));
  $('day-all').addEventListener('click', () => { state.day = null; load(); });
}

export function renderChips() {
  const counts = new Map();
  state.batches.forEach((b) => b.runners.forEach((r) => {
    counts.set(r.quality_band, (counts.get(r.quality_band) ?? 0) + 1);
  }));
  $('band-chips').replaceChildren(...BANDS.map((band) =>
    chip(band, state.band === band, () => {
      state.band = state.band === band ? null : band;
      render();
    }, counts.get(band) ?? 0)));
  $('venue-chips').replaceChildren(...VENUES.map(([key, label]) =>
    chip(label, state.venue === key, () => {
      state.venue = key;
      load();
    })));
}

export function matches(r) {
  if (state.band && r.quality_band !== state.band) return false;
  const q = state.search.trim().toLowerCase();
  if (!q) return true;
  return `${r.horse_name} ${r.comment ?? ''}`.toLowerCase().includes(q);
}

/* ── render ──────────────────────────────────────────────────────────────── */

function renderSummary() {
  const host = $('tr-sum');
  host.replaceChildren();
  const stat = (value, label) => {
    const box = el('span');
    box.append(el('b', null, value));
    box.append(document.createTextNode(` ${label}`));
    return box;
  };
  if (state.view === 'declared') {
    cardStats().forEach(([v, k]) => host.append(stat(String(v), k)));
    return;
  }
  const c = state.calibration;
  if (!c) return;
  // WHAT IS ON SCREEN, not what is in the archive. The artboard's counts read
  // as a summary of the slice being looked at — "44 runs screened, 18
  // flagged" — and a lifetime figure under the same words would be a
  // different claim wearing the same label.
  const n = countShown();
  host.append(stat(String(n.total), 'RUNS SCREENED'));
  host.append(stat(String(n.flagged), 'FLAGGED'));
  host.append(stat(String(n.booked), 'BOOKED'));
  host.append(stat(String(n.notes), 'NOTES'));
  // The calibration behind the marks stays, quieter, on the right.
  // Against the price, not the raw strike rate: 16% against a baseline of 8%
  // read as an edge, and it is only the price moving with the band.
  const so = c.bands.STANDOUT;
  const hold = el('span', 'right');
  const ae = (a) => (a?.ae == null ? '—' : `${a.ae.toFixed(2)}×`);
  hold.append(document.createTextNode('STANDOUT v THE PRICE '));
  hold.append(el('b', null, ae(so.ae_win)));
  hold.append(document.createTextNode(' WINS · '));
  hold.append(el('b', null, ae(so.ae_place)));
  hold.append(document.createTextNode(' PLACINGS'));
  hold.title = so.hold ?? '';
  host.append(hold);
}

/** What the current filters are actually showing. One counter, so the header,
 *  the FLAGGED tab and the match count cannot disagree about the same slice. */
export function countShown() {
  let total = 0, flagged = 0, booked = 0, notes = 0;
  state.batches.forEach((b) => b.runners.forEach((r) => {
    if (!matches(r)) return;
    total += 1;
    if (['STANDOUT', 'POSITIVE'].includes(r.quality_band)) flagged += 1;
    if (r.blackbook) booked += 1;
    if (r.note) notes += 1;
  }));
  return { total, flagged, booked, notes };
}

export function render() {
  renderViewToggle();
  renderSummary();
  VIEWS.forEach(([key]) => { $(`view-${key}`).hidden = state.view !== key; });
  const filtersApply = state.view === 'batches' || state.view === 'flagged';
  document.querySelector('.filter-bar').hidden = !filtersApply;
  document.querySelector('.chip-bar').hidden = !filtersApply;
  if (state.view === 'batches') (state.horse ? renderHorse() : renderBatches());
  if (state.view === 'flagged') renderFlagged();
  if (state.view === 'calibration') renderCalibration();
  if (state.view === 'declared') renderCard($('declared'), render);
}

/** Switch view, loading the meeting's trials the first time DECLARED is
 *  asked for, and keeping the address so a reload lands on the same view. */
async function showView() {
  const url = new URL(window.location.href);
  if (state.view === 'declared') url.searchParams.set('view', 'declared');
  else url.searchParams.delete('view');
  window.history.replaceState(null, '', url);
  render();
  if (state.view === 'declared' && card.date !== context.date) {
    await loadCard(context.date);
    render();
  }
}

function wireSearch() {
  const input = $('search');
  const clear = $('clear-search');
  input.addEventListener('input', () => {
    state.search = input.value;
    clear.hidden = !input.value;
    // Typing again leaves the one-horse view; the text filter is a different
    // question from "show me this horse" and they must not stack.
    if (state.horse) { state.horse = null; state.horseTrials = []; }
    render();
  });
  clear.addEventListener('click', () => {
    input.value = '';
    state.search = '';
    clear.hidden = true;
    if (state.horse) { state.horse = null; state.horseTrials = []; }
    render();
  });

  // The names drop down as you type. Indexed over TRIALS, not runs, so the 107
  // horses that have trialled and never raced are findable here -- on the page
  // that is about trials, they are exactly the ones worth looking up.
  attachHorseSearch(input, {
    fetcher: (q) => api.trialHorseSearch(q, 12).then((b) => b.horses),
    label: (h) => `${h.trials} · ${h.last_trial ?? DASH}`,
    onPick: (h) => {
      input.value = h.horse_name;
      clear.hidden = false;
      state.search = '';
      showHorse(h.horse_name);
    },
  });
}

async function load() {
  const venue = state.venue === 'all' ? undefined : state.venue;
  // A named morning asks for ALL of that morning's batches; the rolling feed
  // asks for the newest twelve. Twelve on a nine-batch morning would silently
  // pull in the previous one and show two dates under one heading.
  // FLAGGED is these same batches filtered, not a separate feed — which is
  // what makes the count in the header checkable by clicking it.
  const [batches, days, calibration] = await Promise.all([
    api.trials(state.day ? 60 : 12, venue, state.day),
    api.trialDays(venue),
    api.trialCalibration(),
  ]);
  state.batches = batches.batches;
  state.days = days.days;
  state.calibration = calibration;
  render();
}

async function boot() {
  renderNav($('nav'), 'trials.html');
  wireSearch();
  wireDayPicker();
  // The tag vocabulary the promote form offers, loaded once.
  loadTags();
  // A trial morning is addressable, like the meeting is: ?day=2026-08-21
  // restores the view, so a note can link back to the trial it came from.
  const params = new URLSearchParams(window.location.search);
  state.day = params.get('day');
  // Arriving from the command palette: the horse's newest run was a TRIAL, so
  // it sent us here instead of to the Form Guide. Open its record straight
  // away rather than showing the recent mornings and making it be found.
  const wanted = params.get('horse');
  if (params.get('view') === 'declared') state.view = 'declared';
  installPalette();
  await context.init();
  // DECLARED follows the meeting in the header, like every page.
  context.onChange(async () => {
    if (state.view !== 'declared') { card.date = null; return; }
    await loadCard(context.date, { force: true });
    render();
  });
  render();
  if (state.view === 'declared') await showView();
  await load();
  if (wanted) {
    const input = $('search');
    if (input) { input.value = wanted; $('clear-search').hidden = false; }
    await showHorse(wanted.toUpperCase());
  }
}

boot().catch((err) => {
  document.body.append(el('div', 'no-match', `FAILED TO LOAD — ${err.message}`));
});
