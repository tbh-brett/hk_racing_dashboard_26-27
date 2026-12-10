/* Blackbook — ported from web/design-source/Blackbook.dc.html.
 *
 * A hypothesis tracker, not a list of favourites. Every entry is a claim that
 * this horse will run better than its public form suggests, for a stated
 * reason, and the page's job is to show whether those claims pay off.
 *
 * The two columns that carry that are RUNS SINCE and RECORD SINCE, and both
 * are DERIVED from the runners table rather than read from what anyone
 * remembered to log. The legacy export recorded a subsequent run for 25 of its
 * 196 entries; the derivation finds 355 across the same 196. That difference
 * is the page.
 */
import { api, num, signed } from './api.js';
import { el, $, DASH, MINUS, renderNav, periodPicker, accountPicker,
         styleClass, conditionLabel } from './vocab.js';
import { context } from './context.js';
import { install as installPalette } from './palette.js';
import { isBoth, isSystem, inBook, BOOKS, systemLine, stateClass, stateWord } from './book-origin.js';
import { renewButton, asleepBadge } from './book-renew.js';


const COLS = [
  { key: 'caret', label: '', cls: 'c' },
  { key: 'name', label: 'HORSE' },
  { key: 'tags', label: 'BOOKED FOR' },
  { key: 'added', label: 'BOOKED' },
  { key: 'source', label: 'SOURCE RUN' },
  { key: 'runs', label: 'RUNS', cls: 'r' },
  { key: 'record', label: 'RECORD', cls: 'r' },
  { key: 'next', label: 'NEXT' },
  { key: 'status', label: 'STATUS' },
  { key: 'acts', label: '' },
];

// EXPIRED is gone. It and RETIRED named one outcome — the thesis is no longer
// being followed — and only one of them was ever a decision somebody took; the
// other was a ninety-day clock closing entries nobody had looked at.
const STATUS_TABS = [
  ['all', 'ALL'], ['active', 'ACTIVE'],
  ['won_out', 'WON OUT'], ['retired', 'RETIRED'],
];

// Booked within the last N days. The book turns over in about a season, so the
// useful cuts are inside a month, inside a quarter, and everything else.
const RANGES = [
  ['all', 'ALL', null], ['30', '30d', 30], ['90', '90d', 90], ['old', '90d+', -90],
];

// Under this many runs a tag has not been tested, whatever its strike rate.
const THIN_RUNS = 20;

const state = {
  view: 'list', entries: [], tags: [], summary: null, tagMeta: null,
  search: '', tag: null, status: 'all', range: 'all', today: null,
  todayOnly: false, declared: new Set(), open: new Set(), details: {},
  // Where each declared horse runs at the meeting: name -> {race_no, horse_no}.
  // RUNNING TODAY lists them in race order (owner, 20 Nov 2026), so the book
  // reads in the order the card will be run.
  declaredAt: new Map(), beforeToday: null,
  backedMissed: null, account: null, tagBvm: null,
  // How far back every figure on the analysis view is measured. Defaults to
  // the season now open, like the Bets page — the book carries forward but
  // how it is PERFORMING is a question about the season being bet.
  period: 'season', season: null, seasons: [], window: null,
  sort: 'added', sortDir: -1, busy: new Set(),
  // Fetched once, on the first edit. The page must not hold its own copy of
  // what a condition can be — a form offering something the band cannot
  // evaluate would never match, and the horse would silently stop appearing.
  conditionVocab: null,
  // Whose entries the list shows, and whose record the analysis reads. The
  // list shows both books by default, the system's in its own colour; the
  // analysis reads the owner's, because that is the record being kept.
  book: 'all', analysisBook: 'owner',
};

/* ── chrome ──────────────────────────────────────────────────────────────── */

function renderViewToggle() {
  $('view-toggle').replaceChildren(...[['list', 'LIST'], ['analysis', 'ANALYSIS']]
    .map(([key, label]) => {
      const b = el('button', null, label);
      b.setAttribute('aria-pressed', String(state.view === key));
      b.addEventListener('click', () => { state.view = key; render(); });
      return b;
    }));
}

function pct(v, digits = 1) {
  return v === null || v === undefined ? DASH : `${(v * 100).toFixed(digits)}%`;
}

function signedPct(v) {
  if (v === null || v === undefined) return DASH;
  return `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`;
}

function renderSummary() {
  const s = state.summary;
  const host = $('bb-sum');
  if (!s) { host.replaceChildren(); return; }
  host.replaceChildren();
  const stat = (value, label, cls) => {
    const box = el('span');
    box.append(el('b', cls ?? null, String(value)));
    box.append(document.createTextNode(` ${label}`));
    return box;
  };
  host.append(stat(s.total, 'ENTRIES'));
  host.append(stat(s.active, 'ACTIVE', 'teal'));
  host.append(stat(s.declared_today, `RUN ${s.today ?? 'TODAY'}`, 'amber'));
  if (s.system_live) {
    // Beside the owner's figures, never inside them: every number on this
    // strip is the owner's book (`query/blackbook_origin`).
    const sys = stat(s.system_live, 'SYSTEM', 'orchid');
    sys.title = 'live entries the system booked off results and trials, not '
      + 'adopted — not counted in any figure on this strip';
    host.append(sys);
  }
  host.append(el('span', 'pipe', '|'));
  host.append(stat(s.runs_since, 'RUNS SINCE BOOKING'));

  const roi = el('span');
  roi.append(document.createTextNode('FLAT ROI '));
  roi.append(el('b', s.flat_roi >= 0 ? 'pos' : 'neg', signedPct(s.flat_roi)));
  host.append(roi);

  const ae = el('span');
  ae.append(document.createTextNode('A/E '));
  ae.append(el('b', null, s.ae === null ? DASH : s.ae.toFixed(2)));
  ae.append(document.createTextNode(
    s.ae === null ? '' : ` (${s.ae_lo}–${s.ae_hi})`));
  ae.title = `${s.wins_since} wins against ${s.expected_wins} the market implied `
    + `over ${s.ae_runs} fully priced runs`;
  host.append(ae);

  // The interval straddling 1.00 is the finding, not a gap in the data.
  const clears = s.ae !== null && (s.ae_lo > 1 || s.ae_hi < 1);
  host.append(el('span', 'caveat', clears
    ? 'THE BOOK BEATS THE PRICE AT 95%'
    : 'INTERVAL STRADDLES 1.00 — NOT SHOWN TO BEAT THE PRICE'));
}

/* ── filters ─────────────────────────────────────────────────────────────── */

function tagCounts() {
  const counts = {};
  state.entries.forEach((e) => e.tags.forEach((t) => {
    counts[t] = (counts[t] ?? 0) + 1;
  }));
  return counts;
}

function renderChips() {
  const counts = tagCounts();
  $('tag-chips').replaceChildren(...Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .map(([tag, n]) => {
      const b = el('button', `chip${state.tag === tag ? ' on' : ''}`);
      b.append(document.createTextNode(tag));
      b.append(el('span', 'n', String(n)));
      b.title = state.tagMeta?.[tag] ?? '';
      b.addEventListener('click', () => {
        state.tag = state.tag === tag ? null : tag;
        render();
      });
      return b;
    }));

  $('range-chips').replaceChildren(...RANGES.map(([key, label]) => {
    const b = el('button', `chip${state.range === key ? ' on' : ''}`, label);
    b.addEventListener('click', () => { state.range = key; render(); });
    return b;
  }));

  $('book-chips').replaceChildren(...BOOKS.map(([key, label]) => {
    const b = el('button', `chip${state.book === key ? ' on' : ''}`
      + `${key === 'system' ? ' sys' : ''}`);
    b.append(document.createTextNode(`${label} `));
    b.append(el('span', 'n', String(
      state.entries.filter((e) => inBook(e, key)).length)));
    b.addEventListener('click', () => { state.book = key; render(); });
    return b;
  }));

  const today = el('button', `chip${state.todayOnly ? ' on' : ''}`);
  today.append(document.createTextNode('RUNNING TODAY '));
  today.append(el('span', 'n', String(state.declared.size)));
  today.title = state.summary?.today
    ? `declared at the ${state.summary.today} meeting`
    : 'no meeting loaded';
  today.addEventListener('click', () => {
    state.todayOnly = !state.todayOnly;
    // Switching to the runners puts them in race order; switching back
    // restores the order the list had before.
    if (state.todayOnly) {
      state.beforeToday = { sort: state.sort, sortDir: state.sortDir };
      state.sort = 'next';
      state.sortDir = 1;
    } else if (state.beforeToday) {
      ({ sort: state.sort, sortDir: state.sortDir } = state.beforeToday);
      state.beforeToday = null;
    }
    render();
  });
  $('today-chip').replaceChildren(today);

  const byStatus = {};
  state.entries.forEach((e) => { byStatus[e.status] = (byStatus[e.status] ?? 0) + 1; });
  $('status-tabs').replaceChildren(...STATUS_TABS.map(([key, label]) => {
    const b = el('button');
    b.setAttribute('aria-pressed', String(state.status === key));
    b.append(document.createTextNode(`${label} `));
    b.append(el('span', 'n', String(
      key === 'all' ? state.entries.length : byStatus[key] ?? 0)));
    b.addEventListener('click', () => { state.status = key; render(); });
    return b;
  }));
}

function activeFilters() {
  const out = [];
  if (state.search) out.push(['SEARCH', state.search, () => { state.search = ''; }]);
  if (state.tag) out.push(['TAG', state.tag, () => { state.tag = null; }]);
  if (state.status !== 'all') {
    out.push(['STATUS', state.status, () => { state.status = 'all'; }]);
  }
  if (state.range !== 'all') {
    const r = RANGES.find((x) => x[0] === state.range);
    out.push(['BOOKED', r[1], () => { state.range = 'all'; }]);
  }
  if (state.todayOnly) out.push(['', 'RUNNING TODAY', () => { state.todayOnly = false; }]);
  if (state.book !== 'all') {
    out.push(['BOOK', BOOKS.find((b) => b[0] === state.book)[1],
              () => { state.book = 'all'; }]);
  }
  return out;
}

function renderActiveFilters(matched) {
  const host = $('active-filters');
  const active = activeFilters();
  host.replaceChildren();
  if (!active.length) {
    host.append(el('span', 'none',
      `NO FILTERS — SHOWING ALL ${state.entries.length}`));
  } else {
    host.append(el('span', 'lab', 'ACTIVE'));
    active.forEach(([kind, label, clear]) => {
      const b = el('button', 'chip on');
      if (kind) b.append(el('span', 'kind', kind));
      b.append(document.createTextNode(label));
      b.append(document.createTextNode(' ×'));
      b.addEventListener('click', () => { clear(); render(); });
      host.append(b);
    });
    const all = el('button', 'chip clear-all', 'CLEAR ALL ×');
    all.addEventListener('click', () => {
      state.search = '';
      state.tag = null;
      state.status = 'all';
      state.range = 'all';
      state.todayOnly = false;
      state.book = 'all';
      $('search').value = '';
      render();
    });
    host.append(all);
  }
  $('clear-search').hidden = !state.search;

  const count = $('match-count');
  count.replaceChildren();
  count.append(el('b', null, String(matched)));
  count.append(document.createTextNode(`OF ${state.entries.length} MATCH`));
}

function daysAgo(date) {
  const t = Date.parse(date);
  return Number.isNaN(t) ? null : Math.round((Date.now() - t) / 86400000);
}

function matches(e) {
  if (!inBook(e, state.book)) return false;
  if (state.tag && !e.tags.includes(state.tag)) return false;
  if (state.status !== 'all' && e.status !== state.status) return false;
  if (state.todayOnly && !state.declared.has(e.horse_name)) return false;
  if (state.range !== 'all') {
    const days = daysAgo(e.added_date);
    const limit = RANGES.find((r) => r[0] === state.range)[2];
    if (days === null) return false;
    if (limit > 0 && days > limit) return false;
    if (limit < 0 && days <= -limit) return false;
  }
  if (state.search) {
    const q = state.search.toLowerCase();
    const hay = [e.horse_name, e.reasoning ?? '', e.tags.join(' '),
                 e.source_race ?? ''].join(' ').toLowerCase();
    if (!hay.includes(q)) return false;
  }
  return true;
}

function sortValue(e, key) {
  switch (key) {
    case 'name': return e.horse_name;
    case 'tags': return e.tags[0] ?? 'zzz';
    case 'added': return e.added_date;
    case 'source': return e.source_date ?? '';
    case 'runs': return e.runs_since;
    // Best record first, and a horse with no runs sorts last rather than as a
    // 0% one — "not tested" is not the same as "tested and failed".
    case 'record': return e.runs_since ? e.wins_since / e.runs_since : -1;
    // Race order: race, then number. A horse not running sorts after the card.
    case 'next': {
      const at = state.declaredAt.get(e.horse_name);
      return at ? at.race_no * 100 + at.horse_no : 1e6;
    }
    case 'status': return e.status;
    default: return 0;
  }
}

/* ── the list ────────────────────────────────────────────────────────────── */

function renderHead() {
  $('bb-head').replaceChildren(...COLS.map((c) => {
    if (!c.label) return el('div', c.cls ?? null);
    const b = el('button', c.cls ?? null);
    b.append(document.createTextNode(c.label));
    if (state.sort === c.key) {
      b.setAttribute('aria-sort', state.sortDir > 0 ? 'ascending' : 'descending');
      b.append(el('span', 'ind', state.sortDir > 0 ? '▲' : '▼'));
    }
    b.addEventListener('click', () => {
      if (state.sort === c.key) state.sortDir *= -1;
      else { state.sort = c.key; state.sortDir = 1; }
      render();
    });
    return b;
  }));
}

function recordLabel(e) {
  if (!e.runs_since) return DASH;
  return `${e.wins_since}W-${e.places_since}P`;
}

/** The record over the runs that actually asked the thesis's question.
 *
 *  A horse booked for 1200m and beaten four times at 1650m has not failed; it
 *  has not been tested, and the whole-record figure says the opposite. Only
 *  shown for an entry that STATES conditions — for the rest the two numbers are
 *  identical and a second column would be noise on every row in the book.
 */
function conditionRecord(e) {
  if (!e.conditions?.length) return null;
  if (!e.runs_on_conditions) {
    return { text: 'NOT YET TESTED', cls: 'untested',
             title: `${e.runs_since} runs since booking, none of them `
                    + `${e.conditions_text} — the claim has not been asked yet` };
  }
  return {
    text: `${e.wins_on_conditions}W-${e.places_on_conditions}P `
          + `/ ${e.runs_on_conditions}`,
    cls: e.wins_on_conditions ? 'hit' : 'miss',
    title: `over the ${e.runs_on_conditions} of ${e.runs_since} runs since `
           + `booking that met ${e.conditions_text}`,
  };
}

function entryRow(e) {
  const open = state.open.has(e.id);
  const today = state.declared.has(e.horse_name);
  // An owner's live entry wears what it has done since it was booked
  // (query/book_state): gold for a win, aqua for a place, dim when asleep.
  const st = e.status === 'active' ? stateClass(e) : '';
  const row = el('div', `bb-row${open ? ' open' : ''}${today ? ' today' : ''}`
    + `${isSystem(e) ? ' system' : isBoth(e) ? ' both' : st ? ` ${st}` : ''}`);
  row.addEventListener('click', (event) => {
    if (event.target.closest('.acts')) return;
    toggleEntry(e);
  });

  row.append(el('div', 'caret', open ? '▼' : '▶'));

  const who = el('div', 'who');
  who.append(el('span', 'id', e.id.replace('bb_', '#')));
  who.append(el('span', 'nm', e.horse_name));
  row.append(who);

  const tags = el('div', 'tags');
  e.tags.forEach((t) => {
    const pill = el('span', 'tag-pill', t);
    pill.title = state.tagMeta?.[t] ?? 'no definition written for this tag';
    tags.append(pill);
  });
  // The circumstances the claim depends on, beside the reason for it. They
  // belong together: "traffic" is why, "1200-1400m" is when, and an entry
  // showing only the first is the one the book could never test.
  if (e.conditions_text) {
    const cond = el('span', 'cond-pill', e.conditions_text);
    cond.title = `booked for ${e.conditions_text} — runs outside that are not `
      + 'a test of this thesis';
    tags.append(cond);
  }
  row.append(tags);

  const booked = el('div', 'booked', e.added_date);
  const age = daysAgo(e.added_date);
  booked.title = age === null ? '' : `${age} days ago`;
  row.append(booked);

  const src = el('div', 'src', e.source_race || DASH);
  if (e.source_date_from === 'matched') {
    src.title = `date recovered from the horse's own runs: ${e.source_date}`;
    src.textContent = `${e.source_race} → ${e.source_date}`;
  }
  row.append(src);

  row.append(el('div', `runs${e.runs_since ? '' : ' none'}`,
    String(e.runs_since)));

  const rec = el('div', `record ${e.wins_since ? 'hit' : 'miss'}`);
  rec.append(el('span', 'all', recordLabel(e)));
  rec.title = e.runs_since
    ? `${e.wins_since} wins and ${e.places_since} places from ${e.runs_since} runs `
      + `since ${e.added_date}, derived from the runners table`
    : 'no runs since booking';
  const on = conditionRecord(e);
  if (on) {
    const sub = el('span', `on-cond ${on.cls}`, on.text);
    sub.title = on.title;
    rec.append(sub);
  }
  row.append(rec);

  const next = el('div');
  const at = state.declaredAt.get(e.horse_name);
  next.append(el('span', today ? 'badge today' : 'badge quiet',
    today ? (at ? `R${at.race_no} · #${at.horse_no}` : 'DECLARED')
      : (e.last_run ? `LAST ${e.last_run}` : 'NO RUNS')));
  if (today) next.title = 'declared at the latest meeting — click NEXT to list in race order';
  row.append(next);

  // One word in a narrow column. A live entry that has done something since
  // it was booked says WHAT in place of ACTIVE -- RAN WELL, WON, ASLEEP --
  // in its state's colour; a new one still reads ACTIVE.
  const stCell = el('div');
  const asleep = asleepBadge(e);
  const word = e.status === 'active' ? stateWord(e) : '';
  if (asleep) stCell.append(asleep);
  else if (word && word !== 'NEW' && word !== 'WOKEN') {
    const b = el('span', 'badge state', word === 'WON · UP IN CLASS' ? 'WON · UP' : word);
    if (e.state?.text) b.title = e.state.text;
    stCell.append(b);
  } else {
    stCell.append(el('span', `badge ${e.status}`, e.status.replace('_', ' ').toUpperCase()));
  }
  row.append(stCell);

  const acts = el('div', 'acts');
  if (e.review_due) {
    // The reason travels with the flag rather than being rebuilt here. The row
    // and the health line above it then say the same thing about the same
    // entry, and a threshold moves in one place — `query/blackbook.REVIEW_RUNS`
    // carries the measurements it was chosen from.
    const r = el('span', 'review', `REVIEW · ${e.review_reason.toUpperCase()}`);
    r.title = 'owed a verdict — nothing closes an entry but you';
    acts.append(r);
  }
  if (isSystem(e)) {
    // A system entry ends one of two ways: the owner takes it on, or lets it
    // go. Left alone it closes itself after its tested starts
    // (`jobs/auto_book`), so WON OUT is not a decision anyone has to take.
    if (e.status === 'active') acts.append(adoptButton(e));
    if (e.status === 'active') acts.append(statusButton(e, 'retired', 'DISMISS', 'retire'));
    if (e.status !== 'active') acts.append(statusButton(e, 'active', 'REOPEN'));
    row.append(acts);
    return row;
  }
  const renew = renewButton(e, { busy: state.busy, render });
  if (renew) acts.append(renew);
  // No WON OUT any more (7 Dec 2026): a win since booking is the WON state,
  // read off the runs, and the horse stays on watch -- dimmed while it races
  // above the class it won in. RISING PHOENIX ran 2nd at 66/1 back in its
  // class while "won out" read it as closed. Closing is RETIRE.
  if (e.status !== 'retired') acts.append(statusButton(e, 'retired', 'RETIRE', 'retire'));
  if (e.status !== 'active') acts.append(statusButton(e, 'active', 'REOPEN'));
  row.append(acts);
  return row;
}

/* What each button asks for before it acts.
 *
 * Closing asks WHY, and takes silence for an answer — retiring has to stay as
 * cheap as booking, or the book goes back to only growing. Reopening asks for
 * the NEW thesis, because that is the whole point of reopening: the horse is
 * worth following again for a reason that is not the reason it failed on. The
 * old thesis is not overwritten either way; it goes to the entry's history.
 */
const PROMPTS = {
  retired: { reason: 'Why retire this one? (optional)' },
  won_out: { reason: 'What settled it? (optional)' },
  active: {
    reasoning: 'Reopening — what is the thesis NOW?\n\n'
      + 'Leave blank to keep the one it already carries. The previous thesis '
      + 'is kept on the entry either way.',
    reason: 'Why is it worth following again? (optional)',
  },
};

/** Re-read the list. Narrower than the whole page load, and used where a
 *  write has changed something DERIVED from the rows rather than on them —
 *  setting a condition changes which runs count as a test, so every record
 *  column in the book can move. Patching the one row would leave the others
 *  stating a figure the server no longer agrees with. */
async function reloadEntries() {
  const list = await api.blackbook();
  // The open panels are keyed by id and their detail is refetched separately,
  // so replacing the rows wholesale keeps whatever is expanded expanded.
  state.entries = list.entries;
}

/* Editing the circumstances a thesis depends on.
 *
 * One line per condition, typed as `kind op value` — "distance between
 * 1200-1400", "surface is Turf", "draw <= 6". A text form rather than a row of
 * pickers because this is edited rarely and read constantly, and because the
 * same three words are what the API takes and what `query/triggers.describe`
 * prints back.
 *
 * The VOCABULARY is fetched, never hard-coded here: a page holding its own copy
 * of the list is how a form comes to offer a condition the band cannot
 * evaluate, which then never matches and makes the horse silently disappear.
 */
async function editConditions(e) {
  let vocab = state.conditionVocab;
  if (!vocab) {
    try {
      vocab = await api.blackbookConditionVocabulary();
      state.conditionVocab = vocab;
    } catch (err) {
      window.alert(`cannot read the condition vocabulary — ${err.message}`);
      return;
    }
  }

  const current = (e.conditions ?? [])
    .map((c) => `${c.kind} ${c.op} ${c.value}`).join('\n');
  const typed = window.prompt(
    'One condition per line, as "what how value".\n\n'
    + `WHAT: ${vocab.kinds.join(', ')}\n`
    + `HOW:  ${vocab.ops.join(', ')}  (<=, >= and between need a number)\n\n`
    + 'distance between 1200-1400\nsurface is Turf\ndraw <= 6\n\n'
    + 'Lines are ANDed. Leave it empty to clear them, which says the claim is '
    + 'about the horse rather than about a race.',
    current);
  if (typed === null) return;

  const conditions = [];
  for (const line of typed.split('\n').map((l) => l.trim()).filter(Boolean)) {
    // Three parts, and the value keeps its spaces — a jockey is "Z Purton".
    const [kind, op, ...rest] = line.split(/\s+/);
    if (!rest.length) {
      window.alert(`"${line}" needs three parts: what, how, and a value.`);
      return;
    }
    conditions.push({ kind, op, value: rest.join(' ') });
  }

  state.busy.add(e.id);
  render();
  try {
    const out = await api.setBlackbookConditions(e.id, conditions);
    e.conditions = out.conditions;
    // The record is measured against these, so it has to be re-read rather
    // than patched — which runs count as a test has just changed.
    delete state.details[e.id];
    await reloadEntries();
    if (state.open.has(e.id)) await loadDetail(e.id);
  } catch (err) {
    window.alert(err.message);
  } finally {
    state.busy.delete(e.id);
    render();
  }
}

function statusButton(e, status, label, extra) {
  const b = el('button', `act-btn${extra ? ` ${extra}` : ''}`, label);
  b.disabled = state.busy.has(e.id);
  b.addEventListener('click', async (event) => {
    event.stopPropagation();
    const ask = PROMPTS[status] ?? {};
    const body = {};
    if (ask.reasoning) {
      // Cancel means cancel. An empty string is a deliberate "keep the thesis
      // it has", and the two must not collapse into one another.
      const next = window.prompt(ask.reasoning, '');
      if (next === null) return;
      if (next.trim()) body.reasoning = next.trim();
    }
    if (ask.reason) {
      const why = window.prompt(ask.reason, '');
      if (why === null) return;
      if (why.trim()) body.reason = why.trim();
    }

    state.busy.add(e.id);
    render();
    try {
      const out = await api.setBlackbookStatus(e.id, status, body);
      e.status = out.status;
      e.closed_date = out.closed_date;
      e.closed_reason = out.closed_reason;
      e.reasoning = out.reasoning;
      // The detail panel holds a cached copy with the history on it, and the
      // history is exactly what has just changed.
      delete state.details[e.id];
      if (state.open.has(e.id)) loadDetail(e.id);
      // The summary counts by status, so it has to be re-read, not patched.
      state.summary = await api.blackbookSummary(state.today);
    } catch (err) {
      b.textContent = err.message;
    } finally {
      state.busy.delete(e.id);
      render();
    }
  });
  return b;
}

/** Take a system entry into the owner's book. One click and no question:
 *  the reason it was booked is already on the row. */
function adoptButton(e) {
  const b = el('button', 'act-btn adopt', 'ADOPT');
  b.disabled = state.busy.has(e.id);
  b.title = 'make this entry yours: it joins your record and is no longer '
    + 'closed after its tested starts';
  b.addEventListener('click', async (event) => {
    event.stopPropagation();
    state.busy.add(e.id);
    render();
    try {
      const out = await api.adoptBlackbookEntry(e.id);
      e.adopted_date = out.adopted_date;
      // The owner's record has just gained an entry, so the strip is re-read.
      state.summary = await api.blackbookSummary(state.today);
    } catch (err) {
      b.textContent = err.message;
    } finally {
      state.busy.delete(e.id);
      render();
    }
  });
  return b;
}

function finClass(r) {
  if (r.place === 1) return 'win';
  if (r.place !== null && r.place <= 3) return 'placed';
  return 'unplaced';
}

function runLine(r, cls) {
  const line = el('div', `run-line${cls ? ` ${cls}` : ''}`);
  const when = el('div', 'when');
  when.append(document.createTextNode(`${r.race_date} `));
  when.append(el('span', 'cond', conditionLabel(r)));
  line.append(when);

  const st = el('div');
  st.append(el('span',
    `tag-pill ${styleClass(r.pace_style, { chip: false })}`,
    r.pace_style ?? 'UNKNOWN'));
  line.append(st);

  line.append(el('div', 'jockey', r.jockey ?? DASH));
  line.append(el('div', 'wt', r.win_odds ? num(r.win_odds, 1) : DASH));
  line.append(el('div', `fin ${finClass(r)}`,
    r.place === null || r.place === undefined
      ? (r.place_code ?? DASH) : `${r.place}`));

  const figs = el('div', 'figs');
  const figCls = r.et_figure === null || r.et_figure === undefined
    ? '' : r.et_figure >= 100 ? 'above' : 'below';
  // 100 + lengths ahead of the middle of the field (et-v6.0). The confidence
  // word that sat beside it described the par sample, which this figure no
  // longer leans on, so it is not printed against it.
  figs.append(el('span', `fig ${figCls}`, r.et_figure === null
    || r.et_figure === undefined ? DASH : r.et_figure.toFixed(1)));
  line.append(figs);

  const trail = el('div', 'trail');
  trail.append(el('span', 'pos', `${r.field_size ?? DASH} RAN`));
  trail.append(el('span', 'trip', r.placed ? 'placed' : ''));
  line.append(trail);
  // `on_conditions` is 1 for an entry with no conditions at all, so the mark
  // is drawn from the ENTRY having some — otherwise every run in the book
  // would carry a tick that meant nothing.
  if (cls !== 'source' && r.on_conditions === 0) {
    line.classList.add('off-cond');
    line.title = 'this run did not meet the conditions on the entry, so it is '
      + 'not a test of the thesis';
  }
  return line;
}

/** SINCE BOOKED and BY CLASS for an opened entry. The ladder is a reading,
 *  never a verdict: 100 is the middle of the field and a point a length, and
 *  the price already knows all of it. */
function stateBlock(d) {
  const box = el('div', `state-block${stateClass(d) ? ` ${stateClass(d)}` : ''}`);
  if (d.state) {
    const line = el('div', 'state-line');
    line.append(el('span', 'k', `SINCE BOOKED · ${d.state.label.toUpperCase()}`));
    line.append(el('span', 'v', d.state.text));
    box.append(line);
  }
  const rungs = d.ladder ?? [];
  if (rungs.length) {
    box.append(el('div', 'sub-cap', 'BY CLASS · LAST 2 YEARS · ET FIGURE (100 = MID-FIELD)'));
    rungs.forEach((g) => {
      const r = el('div', `rung${g.reading === 'runs like a placed horse' ? ' good' : ''}`);
      r.append(el('span', 'cl', g.label),
               el('span', 'n', `${g.runs} run${g.runs === 1 ? '' : 's'} · ${g.won} won · ${g.placed} placed`),
               el('span', 'fig', g.figure === null || g.figure === undefined ? '–' : g.figure.toFixed(1)),
               el('span', 'rd', g.reading ?? 'no figure'));
      box.append(r);
    });
  }
  return box;
}

function entryDetail(e) {
  const detail = state.details[e.id];
  const box = el('div', 'entry-detail');
  const main = el('div', 'main');

  const thesis = el('div', 'thesis');
  const cap = el('div', 'cap');
  // "THE THESIS" is the one standing NOW, and on a reopened entry that is not
  // the one it was booked on. Saying which is the difference between a claim
  // and a claim with a date on it.
  cap.append(document.createTextNode(
    e.reopened ? 'THE THESIS · AS REOPENED' : 'THE THESIS'));
  cap.append(el('span', 'meta',
    `BOOKED ${e.added_date}${e.source_race ? ` FROM ${e.source_race}` : ''}`
    + `${e.confidence ? ` · ${e.confidence.toUpperCase()} CONFIDENCE` : ''}`));
  thesis.append(cap);
  thesis.append(el('div', 'body', e.reasoning || 'no reason was recorded'));
  // The conditions, and a way to change them. On the panel rather than the
  // row because writing one is a considered act — it decides which runs count
  // as evidence — and because the row has no space for a form.
  const cond = el('div', 'cond-line');
  cond.append(el('span', 'k', 'ONLY COUNTS AT'));
  cond.append(el('span', 'v', e.conditions_text
    || 'no conditions — every run tests this thesis'));
  const editBtn = el('button', 'act-btn', e.conditions_text ? 'EDIT' : 'SET');
  editBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    editConditions(e);
  });
  cond.append(editBtn);
  thesis.append(cond);

  if (e.closed) {
    // The close, under the thesis it closed on. An entry that reads only as
    // its claim, with a status word somewhere else on the row, is how a
    // retired horse went on looking like one still being followed.
    const shut = el('div', 'closed-line');
    shut.append(el('span', 'k', e.status === 'won_out' ? 'WON OUT' : 'RETIRED'));
    if (e.closed_date) shut.append(el('span', null, e.closed_date));
    shut.append(el('span', 'why', e.closed_reason || 'no reason recorded'));
    thesis.append(shut);
  }
  main.append(thesis);

  // What it has done since it was booked, and whether it is good enough for
  // the classes it has run in, on the ET figure (query/book_state).
  if (detail && (detail.state || (detail.ladder ?? []).length)) main.append(stateBlock(detail));

  if (!detail) {
    main.append(el('div', 'empty-line', 'LOADING'));
    box.append(main);
    return box;
  }

  // The run the thesis was written from, on its own and NOT in the record
  // below. It is what the claim was made about, not a test of it — and in 71
  // of the 193 legacy entries with a source date it falls after the booking,
  // so folding it in credited the book with the run that inspired it.
  if (detail.source_run) {
    main.append(el('div', 'sub-cap', 'SOURCE RUN · IN FULL'));
    main.append(runLine(detail.source_run, 'source'));
  } else if (e.source_race) {
    main.append(el('div', 'sub-cap', 'SOURCE RUN · IN FULL'));
    main.append(el('div', 'empty-line',
      `${e.source_race} — NOT MATCHED TO A RUN ON RECORD`));
  }

  const since = detail.runs ?? [];
  const verdict = since.length
    ? `${detail.wins_since}W-${detail.places_since}P FROM ${since.length}`
    : 'NOT YET TESTED';
  const cap2 = el('div', 'sub-cap');
  cap2.append(document.createTextNode('EVERY RUN SINCE BOOKING · DID THE THESIS PLAY OUT'));
  cap2.append(el('span', 'aside', ` — ${verdict}`));
  main.append(cap2);

  if (!since.length) {
    main.append(el('div', 'empty-line',
      'NO RUNS SINCE — THE CLAIM HAS NOT BEEN TESTED YET'));
  } else {
    since.forEach((r) => main.append(runLine(r)));
  }
  box.append(main);

  const side = el('div', 'entry-side');

  // Every thesis this entry has carried, and what closed each one.
  //
  // Only worth the space once there is more than the opening line: an entry
  // booked and never touched has its whole history in THE THESIS above, and
  // repeating it here would push the notes and the money down the panel for
  // nothing. A reopened entry is the case this exists for — its current claim
  // is not the claim it was booked on, and the one it replaced is the record
  // of a thesis that failed, which is the most useful thing the book holds.
  const history = detail.history ?? [];
  if (history.length > 1) {
    side.append(el('div', 'sub-cap', 'HOW THIS ENTRY HAS CHANGED'));
    history.forEach((h) => {
      const row = el('div', 'hist-row');
      row.append(el('span', 'd', (h.changed_at ?? '').slice(0, 10)));
      row.append(el('span', `mv ${h.to_status}`,
        h.from_status === null ? 'BOOKED'
          : h.to_status === 'active' ? 'REOPENED'
            : h.to_status.replace('_', ' ').toUpperCase()));
      const txt = el('span', 'txt', h.reason || h.reasoning || '');
      // The thesis that was standing at the time, which is the half a status
      // word cannot carry.
      txt.title = h.reasoning ? `thesis then: ${h.reasoning}` : '';
      row.append(txt);
      side.append(row);
    });
  }

  side.append(el('div', 'sub-cap', 'HAND-WRITTEN NOTES ON THIS HORSE'));
  const written = detail.notes_written ?? [];
  if (!written.length) {
    side.append(el('div', 'empty-line',
      'NONE — THE RUNS ABOVE ARE DERIVED, NOT LOGGED'));
  } else {
    written.forEach((n) => {
      const row = el('div', 'note-row');
      row.append(el('span', 'd', n.race_date));
      row.append(el('span', 'v', n.finish ?? DASH));
      if (n.verdict) row.append(el('span', `verdict verdict-${n.verdict}`, n.verdict));
      const txt = el('span', 'txt', n.notes ?? '');
      txt.title = n.notes ?? '';
      row.append(txt);
      side.append(row);
    });
  }

  // Brief 06 calls missed bets "the single most important feature", so a run
  // with no ticket against it stays in the timeline marked NOT BACKED rather
  // than being dropped — a missing row would read as "nothing was missed".
  // Real money, run by run, with the balance carried forward. Not a notional
  // flat stake: one run here attracted eight tickets at four different sizes,
  // so a fixed-stake figure would describe a bet that was never placed.
  const money = detail.totals;
  side.append(el('div', 'sub-cap', 'BETS SINCE BOOKING · RUNNING BALANCE'));

  if (!money) {
    side.append(el('div', 'empty-line', 'LOADING'));
  } else if (!money.runs) {
    side.append(el('div', 'empty-line', 'NO RUNS SINCE BOOKING'));
  } else {
    (detail.runs_since ?? []).forEach((r) => {
      const row = el('div',
        `bet-run${r.backed ? '' : ' missed'}${r.is_source ? ' source' : ''}`);
      if (r.is_source) {
        row.title = 'The run this entry was written from. It does not test the '
          + 'thesis, so the record above leaves it out — but the money on it '
          + 'was real.';
      }
      const head = el('div', 'line');
      head.append(el('span', 'd', r.race_date));
      head.append(el('span', 'pl', `R${r.race_no} · ${r.place ?? r.place_code ?? DASH}`));
      head.append(el('span', 'sp', r.win_odds ? num(r.win_odds, 1) : DASH));
      if (r.backed) {
        head.append(el('span', 'stake', `$${r.staked.toLocaleString()}`));
        head.append(el('span', `pnl ${r.pnl >= 0 ? 'pos' : 'neg'}`,
          `${r.pnl >= 0 ? '+' : ''}${Math.round(r.pnl)}`));
      } else {
        // A missed chance is a run with no money against it. Shown in the same
        // timeline, not as a counterfactual — no bet was placed, so there is
        // no return to claim.
        head.append(el('span', 'not-backed', 'NOT BACKED'));
      }
      head.append(el('span', `bal ${r.balance >= 0 ? 'pos' : 'neg'}`,
        `${r.balance >= 0 ? '+' : ''}${Math.round(r.balance)}`));
      row.append(head);

      if (r.backed) {
        const tickets = el('div', 'tickets');
        r.bets.forEach((b) => {
          const multi = (b.legs ?? 1) > 1;
          const t = el('span', `ticket${multi ? ' multi' : ''}`);
          t.append(el('span', 'ty', b.bet_type.replace('_BANKER', '·B')));
          t.append(el('span', null, `$${b.stake}`));
          if (multi) t.append(el('span', 'legs', `${b.legs}L`));
          if (b.returned > 0) t.append(el('span', 'won', `→$${Math.round(b.returned)}`));
          t.title = `${b.bet_type}${b.is_banker ? ' · banker' : ''}`
            + (multi ? ` · ${b.legs}-leg ticket, whole stake shown here` : '')
            + ` · staked $${b.stake} · returned $${b.returned ?? 0}`;
          tickets.append(t);
        });
        row.append(tickets);
      }
      side.append(row);
    });
  }

  const ledger = el('div', 'ledger-box');
  if (money) {
    const row = (k, v, cls) => {
      const line = el('div', 'row');
      line.append(el('span', 'k', k));
      line.append(el('span', 'v', v));
      if (cls) line.append(el('span', `n ${cls[0]}`, cls[1]));
      ledger.append(line);
    };
    row('STAKED', `$${money.staked.toLocaleString()} over ${money.bets} tickets`);
    row('RETURNED', `$${money.returned.toLocaleString()}`,
      money.roi === null ? null
        : [money.pnl >= 0 ? 'pos' : 'neg',
           `${money.pnl >= 0 ? '+' : MINUS}$${Math.abs(Math.round(money.pnl)).toLocaleString()}`]);
    row('RUNS', `${money.backed_runs} backed · ${money.missed_runs} not backed`);
    if (money.roi !== null) {
      ledger.append(el('div', 'caveat',
        `ROI ${signedPct(money.roi)} on money actually staked — not a notional `
        + 'flat bet on every run.'));
    }
    if (money.multi_leg_bets) {
      ledger.append(el('div', 'caveat',
        `${money.multi_leg_bets} of these are all-up tickets spanning other `
        + 'races. An all-up cannot be split between its legs, so the whole '
        + 'stake is counted here — the money was riding on other horses too.'));
    }
    if (detail.unmatched_bets) {
      ledger.append(el('div', 'caveat',
        `${detail.unmatched_bets} bet(s) on this horse fall outside the runs `
        + 'above and are not counted here.'));
    }
  }
  side.append(ledger);
  box.append(side);
  return box;
}

function renderList() {
  renderChips();
  renderHead();

  const shown = state.entries.filter(matches).sort((a, b) => {
    const x = sortValue(a, state.sort);
    const y = sortValue(b, state.sort);
    const c = typeof x === 'string' ? x.localeCompare(y) : x - y;
    return c * state.sortDir;
  });
  renderActiveFilters(shown.length);

  const host = $('entries');
  if (!shown.length) {
    const box = el('div', 'no-match');
    box.append(document.createTextNode(
      state.entries.length ? 'NOTHING MATCHES THIS FILTER SET.'
        : 'THE BOOK IS EMPTY.'));
    box.append(el('br'));
    box.append(el('span', 'hint', state.entries.length
      ? 'Filters combine, so narrowing on tag and status and date together can '
        + 'easily reach zero. Remove a chip above.'
      : 'Import one with: python -m hkrd.jobs.import_blackbook --src blackbook.json'));
    host.replaceChildren(box);
  } else {
    const rows = [];
    shown.forEach((e) => {
      rows.push(entryRow(e));
      if (isSystem(e)) {
        const line = systemLine(e);
        line.addEventListener('click', () => toggleEntry(e));
        rows.push(line);
      }
      if (state.open.has(e.id)) rows.push(entryDetail(e));
    });
    host.replaceChildren(...rows);
  }

  const foot = $('bb-foot');
  foot.replaceChildren();
  foot.append(el('span', null,
    'CLICK AN ENTRY FOR THE THESIS AND EVERY RUN SINCE — DERIVED FROM THE '
    + 'RUNNERS TABLE, NOT FROM WHAT WAS LOGGED'));
  foot.append(el('span', 'amber', '■ DECLARED AT THE LATEST MEETING'));
  foot.append(el('span', 'orchid',
    '■ BOOKED BY THE SYSTEM OFF RESULTS (OFF STANDOUT TRIALS UNTIL 10 DEC) — '
    + 'CLOSES AFTER 3 STARTS UNLESS ADOPTED'));
  // The thresholds come off the summary rather than being typed here. This
  // repo has already paid for the other way: `sarr.MIN_PRIOR` was written as a
  // literal 2 in three places, and the page went on quoting a number the model
  // had stopped using.
  const rule = state.summary?.review_rule;
  if (rule) {
    foot.append(el('span', 'magenta',
      `REVIEW PROMPT AFTER ${rule.runs} RUNS ON AN ENTRY'S OWN CONDITIONS `
      + `WITH NOTHING IN THE TOP ${rule.top}`));
  }
  foot.append(el('span', 'right',
    'RETIRING IS ONE CLICK — A BOOK THAT ONLY GROWS IS UNUSABLE WITHIN A SEASON'));
}

/* ── analysis ────────────────────────────────────────────────────────────── */

/** The A/E interval, drawn against a fixed 0–3 scale with the tick at 1.00.
 *  A per-row scale would make every interval look the same width. */
function aeCell(t) {
  const cell = el('div', 'ae-cell');
  if (t.ae === null) {
    cell.append(el('span', 'v', DASH));
    cell.append(el('span', 'lab', 'no priced runs'));
    return cell;
  }
  const clears = t.ae_lo > 1 || t.ae_hi < 1;
  cell.append(el('span', `v${clears ? ' pos' : ''}`, t.ae.toFixed(2)));

  const track = el('div', 'track');
  track.append(el('div', 'tick'));
  const scale = (v) => Math.max(0, Math.min(100, v / 2 * 100));
  const ci = el('div', `ci${clears ? ' clears' : ''}`);
  ci.style.left = `${scale(t.ae_lo)}%`;
  ci.style.width = `${Math.max(1, scale(t.ae_hi) - scale(t.ae_lo))}%`;
  track.append(ci);
  const mark = el('div', 'mark');
  mark.style.left = `${scale(t.ae)}%`;
  track.append(mark);
  cell.append(track);

  cell.append(el('span', 'lab', `${t.ae_lo}–${t.ae_hi}`));
  cell.title = `${t.wins} wins against ${t.expected_wins} the market implied over `
    + `${t.ae_runs} fully priced runs · scale is 0 to 2, tick at 1.00`;
  return cell;
}

/** One tag's backed-versus-missed reading, or a why-not when it has none. */
function tagBackedVsMissed(d) {
  const box = el('div', 'bvm');
  if (!d || !d.runs) {
    box.append(el('span', 'none', 'NO RUNS SINCE BOOKING'));
    return box;
  }
  const side = (roi, runs, cls) => {
    const s = el('span', cls);
    // "36 runs · −15.0%". Without the unit and the separator the two numbers
    // ran together and read as one — "36-15.0%".
    s.append(el('span', 'n', `${runs} run${runs === 1 ? '' : 's'}`));
    s.append(el('span', 'v', roi === null || roi === undefined
      ? DASH : signedPct(roi)));
    return s;
  };
  box.append(side(d.backed_roi, d.backed_runs, 'backed'));
  box.append(el('span', 'v-sep', 'v'));
  box.append(side(d.missed_roi, d.missed_runs, 'missed'));
  // The gap is the finding. A tag whose MISSED side outperforms is one the
  // book is right about and the ledger is not — brief 06's whole argument,
  // read one reason at a time.
  if (d.gap !== null && d.gap !== undefined) {
    const note = el('span', `gap ${d.gap >= 0 ? 'pos' : 'neg'}`,
      d.gap >= 0 ? 'backed ahead' : 'missed ahead');
    note.title = `${signedPct(d.gap)} between the two sides`;
    box.append(note);
  }
  box.title = d.verdict ?? '';
  return box;
}

/** Which book and how far back — the same bar the Bets page carries. */
function renderScope() {
  const host = $('scope-bar');
  host.replaceChildren();
  host.append(accountPicker(state.account, (key) => {
    state.account = key;
    reloadScoped();
  }));
  // Whose record the BY TAG table reads. The system's is the control: the
  // same reasons, booked by rule, to set the owner's own picks against.
  // Drawn as the ledger switch beside it is, because it is the same kind of
  // question: whose record is this.
  const books = el('div', `acct-pick book-pick${state.analysisBook === 'system' ? ' sys' : ''}`);
  books.append(el('span', 'lab', 'BOOK'));
  [['owner', 'YOURS'], ['system', 'SYSTEM']].forEach(([key, label]) => {
    const on = state.analysisBook === key;
    const b = el('button', `a-chip${on ? ' on' : ''}`, label);
    b.type = 'button';
    b.setAttribute('aria-pressed', String(on));
    b.addEventListener('click', () => { state.analysisBook = key; reloadScoped(); });
    books.append(b);
  });
  host.append(books);
  host.append(periodPicker(state.period, (key) => {
    state.period = key;
    reloadScoped();
  }, {
    window: state.window,
    seasons: state.seasons,
    season: state.season,
    onSeason: (yr) => { state.season = yr; reloadScoped(); },
  }));
  // The list is the book itself — every horse being followed, whenever it was
  // added. Narrowing it by a results window would hide entries that simply
  // have not run yet, which is the opposite of what a watchlist is for.
  host.hidden = state.view !== 'analysis';
}

/** The window and account, as a query string. One builder, so the first paint
 *  and every reload ask for exactly the same thing. */
function _scopeQuery() {
  const q = new URLSearchParams({ period: state.period });
  if (state.analysisBook !== 'owner') q.set('book', state.analysisBook);
  if (state.account) q.set('account', state.account);
  if (state.season !== null) q.set('season', String(state.season));
  // Anchored on the meeting in the header, like the Bets page. Measuring back
  // from TODAY on an archive that ends in July returns an empty month and no
  // indication that the emptiness is about the calendar rather than the book.
  if (state.today) q.set('anchor', state.today);
  return q.toString();
}

/** Re-read everything the window and the account govern. */
async function reloadScoped() {
  const qs = _scopeQuery();
  const [tags, bm, tagBvm] = await Promise.all([
    api.blackbookTags(qs),
    api.backedVsMissed(null, state.account, qs).catch(() => null),
    api.tagsBackedVsMissed(state.account, qs).catch(() => ({ tags: {} })),
  ]);
  state.tags = tags.tags;
  state.cleared = tags.cleared;
  state.scored = tags.scored;
  state.expectedByChance = tags.expected_by_chance;
  state.window = tags.window ?? null;
  state.backedMissed = bm;
  state.tagBvm = tagBvm?.tags ?? {};
  render();
}

function renderAnalysis() {
  const meta = state.tagMeta ?? {};
  const rows = [...state.tags].sort((a, b) => b.runs - a.runs);
  $('analysis-sub').textContent =
    `EVERY FIGURE CARRIES ITS SAMPLE · UNDER ${THIN_RUNS} RUNS A TAG IS DIMMED `
    + 'AND SHOULD NOT BE READ AS SIGNAL';

  $('tag-rows').replaceChildren(...rows.map((t) => {
    const row = el('div', `tag-row${t.thin ? ' thin' : ''}`);
    const label = el('div', 'label', t.tag);
    label.title = t.definition ?? 'no definition written for this tag';
    row.append(label);
    row.append(el('div', 'r n', String(t.entries_booked)));
    row.append(el('div', 'r n', String(t.runs)));

    const sr = el('div', 'r');
    sr.append(el('span', 'rate', pct(t.strike_rate, 1)));
    sr.append(el('span', 'of', ` ${t.wins}/${t.runs}`));
    row.append(sr);

    const pr = el('div', 'r');
    pr.append(el('span', null, pct(t.place_rate, 1)));
    pr.append(el('span', 'of', ` ${t.places}/${t.runs}`));
    row.append(pr);

    row.append(aeCell(t));

    const roi = el('div', 'r roi');
    roi.textContent = signedPct(t.roi_win);
    if (t.roi_win !== null) roi.classList.add(t.roi_win >= 0 ? 'pos' : 'neg');
    roi.title = `${t.priced_runs} runs carried a price`;
    row.append(roi);

    // BACKED vs MISSED per booking reason — the artboard's own last column.
    // "Runs I booked for trip trouble and then did not back" is a sharper
    // question than the same one over the whole book, because it names the
    // reason the entry was made. The definition has not been dropped: it is
    // the tag label's hover, two columns to the left, where it always was.
    if (state.analysisBook === 'system') {
      // The ledger is the owner's. A system horse nobody meant to back is
      // not a miss, so the column says whose it is rather than show one.
      const box = el('div', 'bvm');
      box.append(el('span', 'none', 'YOUR BOOK ONLY'));
      row.append(box);
    } else {
      row.append(tagBackedVsMissed(state.tagBvm?.[t.tag]));
    }
    return row;
  }));

  const foot = $('analysis-foot');
  foot.replaceChildren();
  foot.append(el('span', null,
    'A/E = ACTUAL WINS ÷ WINS THE MARKET IMPLIED. 1.00 IS THE MARKET; '
    + 'THE TICK IS 1.00 AND THE BAR IS THE 95% INTERVAL'));
  const cleared = state.tagMeta ? state.cleared : [];
  foot.append(el('span', cleared?.length ? 'pos' : null,
    `${cleared?.length ?? 0} OF ${state.scored ?? 0} TAGS CLEAR 1.00 AT 95% — `
    + `${state.expectedByChance ?? 0} WOULD BY CHANCE`));
  foot.append(el('span', 'right',
    "A TAG THAT LOOKS LIKE IT'S WORKING ON SIX ENTRIES PROBABLY ISN'T"));

  renderWholeBook();
  renderStatusPanel();
}

/* The account this comparison is being asked about.
 *
 * BOTH is the book's own hit rate, independent of which wallet paid. A single
 * account is that account's selection discipline: a run the OTHER book took
 * counts as missed here, which is the honest reading and the whole reason the
 * split is worth having.
 *
 * The two readings must never be summed. A run Kelvin took and Brett did not
 * is missed-for-Brett and backed-overall; both are true, and adding them
 * breaks the invariant the page rests on — backed + missed equals runs since.
 */
const ACCOUNTS = [
  ['', 'BOTH', 'the book itself, whoever paid'],
  ['brett', 'BRETT', 'backed on Brett; a Kelvin-only run counts as missed'],
  ['kelvin', 'KELVIN', 'backed on Kelvin; a Brett-only run counts as missed'],
];

function accountSwitch() {
  const bar = el('div', `bm-acct${state.account ? ` acct-${state.account}` : ''}`);
  bar.append(el('span', 'lab', 'LEDGER'));
  ACCOUNTS.forEach(([key, label, why]) => {
    const on = (state.account ?? '') === key;
    const b = el('button', `bm-chip${on ? ' on' : ''}`, label);
    b.type = 'button';
    b.title = why;
    b.setAttribute('aria-pressed', String(on));
    b.addEventListener('click', async () => {
      state.account = key || null;
      state.backedMissed = null;
      renderWholeBook();
      state.backedMissed = await api.backedVsMissed(null, state.account);
      renderWholeBook();
    });
    bar.append(b);
  });
  const split = state.backedMissed?.by_account ?? {};
  if (Object.keys(split).length) {
    // Counted per account, never summed: a run both books took is one run and
    // appears in both counts.
    bar.append(el('span', 'split', Object.entries(split)
      .map(([a, n]) => `${a} ${n}`).join(' · ')));
  }
  return bar;
}

function renderWholeBook() {
  const s = state.summary;
  const bm = state.backedMissed;
  const host = $('whole-book');
  host.replaceChildren();
  if (!s) return;

  const metric = (label, n, value, roi) => {
    const box = el('div', 'metric');
    const line = el('div', 'line');
    line.append(el('span', 'label', label));
    line.append(el('span', 'n', `n=${n}`));
    line.append(el('span', 'v', value));
    if (roi !== null && roi !== undefined) {
      line.append(el('span', `big ${roi >= 0 ? 'pos' : 'neg'}`, signedPct(roi)));
    }
    box.append(line);
    const bar = el('div', 'bar');
    const fill = el('i', roi === null || roi === undefined ? 'flat'
      : roi >= 0 ? 'pos' : 'neg');
    // ±50% fills the bar; beyond that it saturates rather than misleading.
    fill.style.width = `${Math.min(100, Math.abs(roi ?? 0) * 200)}%`;
    bar.append(fill);
    box.append(bar);
    return box;
  };

  if (!bm) {
    host.append(metric('EVERY RUN SINCE, FLAT $1 WIN', s.runs_since,
      `${s.wins_since} wins`, s.flat_roi));
    host.append(el('div', 'closing', 'LOADING THE BETS LEDGER'));
    return;
  }

  // The account switch lives in the page's scope bar now — it governs the tag
  // table and this panel alike, and two controls for one question is how they
  // end up disagreeing. The per-account split still travels with the numbers.
  const split = bm.by_account ?? {};
  if (Object.keys(split).length) {
    host.append(el('div', 'bm-split', Object.entries(split)
      .map(([a, n]) => `${a} ${n}`).join(' · ')));
  }

  // Both sides priced at the SAME notional flat win stake. The real ledger is
  // quinellas and multi-leg tickets; comparing those against a notional win
  // bet would measure the bet type, not the selection.
  ['backed', 'missed'].forEach((side) => {
    const d = bm[side];
    host.append(metric(side.toUpperCase(), d.runs,
      `${d.wins} wins · strike ${pct(d.strike_rate)}`, d.roi));
  });

  // Strike rate beside the chance the PRICE implied. This is the row that
  // says whether the selection did anything the board did not.
  const table = el('div', 'implied');
  ['backed', 'missed'].forEach((side) => {
    const d = bm[side];
    if (d.implied_rate === null) return;
    const row = el('div', 'implied-row');
    row.append(el('span', 'k', side.toUpperCase()));
    row.append(el('span', null, `median ${num(d.median_odds, 1)}`));
    row.append(el('span', null, `implied ${pct(d.implied_rate)}`));
    row.append(el('span', null, `actual ${pct(d.strike_rate)}`));
    const edge = el('span', 'edge', signedPct(d.vs_implied));
    // Within a point of the implied rate is the market's own number, not an
    // edge — so it is not coloured as one.
    if (Math.abs(d.vs_implied) > 0.01) edge.classList.add(d.vs_implied > 0 ? 'pos' : 'neg');
    row.append(edge);
    table.append(row);
  });
  host.append(table);

  const a = bm.actual;
  if (a.bets) {
    host.append(metric('WHAT WAS ACTUALLY STAKED ON THEM', a.bets,
      `$${a.staked.toLocaleString()} → $${a.returned.toLocaleString()}`, a.roi));
  }

  const backed = bm.backed;
  const missed = bm.missed;
  host.append(el('div', 'closing warn',
    `${backed.runs} of ${bm.runs} runs since booking were backed and `
    + `${missed.runs} were not — detected from the ledger, not logged by hand. `
    + `The backed side strikes ${pct(backed.strike_rate)} at a median `
    + `${num(backed.median_odds, 1)}, the missed side ${pct(missed.strike_rate)} `
    + `at ${num(missed.median_odds, 1)}. Both land within a point of what their `
    + `price implied, so the gap between those strike rates is the odds, not `
    + `the picking.`));
}

function renderStatusPanel() {
  const s = state.summary;
  const host = $('status-panel');
  host.replaceChildren();
  if (!s) return;

  const total = s.total || 1;
  const order = [['active', 'ACTIVE'], ['won_out', 'WON OUT'],
                 ['retired', 'RETIRED']];
  order.forEach(([key, label]) => {
    const n = s.status[key] ?? 0;
    const row = el('div', 'status-row');
    row.append(el('span', 'label', label));
    const track = el('div', 'track');
    const fill = el('i');
    fill.style.width = `${100 * n / total}%`;
    fill.style.background = key === 'active' ? 'var(--book)'
      : key === 'won_out' ? 'var(--win)'
        : key === 'retired' ? 'var(--loss)' : 'var(--text-faint)';
    track.append(fill);
    row.append(track);
    row.append(el('span', 'n', String(n)));
    row.append(el('span', 'note', `${(100 * n / total).toFixed(0)}%`));
    host.append(row);
  });

  // Every close is now a judgement, because a timer is no longer able to make
  // one. What the health line has to say instead is how much of the book is
  // still open and how much of THAT is overdue a verdict — which is the number
  // that decides whether the book is being kept or merely added to.
  const judged = (s.status.won_out ?? 0) + (s.status.retired ?? 0);
  host.append(el('div', 'closing',
    `${judged} of ${s.total} entries were closed by a decision — there is no `
    + 'longer any other way for one to close. '
    + `${s.review_due} of the ${s.active} still open have had their chances `
    + 'and are waiting on a verdict.'));
}

/* ── loading ─────────────────────────────────────────────────────────────── */

function render() {
  renderScope();
  renderViewToggle();
  renderSummary();
  $('view-list').hidden = state.view !== 'list';
  $('view-analysis').hidden = state.view !== 'analysis';
  if (state.view === 'list') renderList();
  else renderAnalysis();
}

/** The expanded panel's data. Its own function because closing or reopening an
 *  entry changes the history the panel draws, so the row's buttons have to be
 *  able to ask for it again. */
async function loadDetail(id) {
  try {
    state.details[id] = await api.blackbookEntry(id);
  } catch {
    state.details[id] = { runs: [], notes_written: [], history: [] };
  }
  render();
}

async function toggleEntry(e) {
  if (state.open.has(e.id)) {
    state.open.delete(e.id);
    render();
    return;
  }
  state.open.add(e.id);
  render();
  if (!state.details[e.id]) await loadDetail(e.id);
}

async function init() {
  renderNav($('nav'), 'blackbook.html');
  renderViewToggle();

  $('search').addEventListener('input', (e) => {
    state.search = e.target.value.trim();
    render();
  });
  $('clear-search').addEventListener('click', () => {
    state.search = '';
    $('search').value = '';
    render();
  });

  installPalette();
  context.onChange(() => { state.today = context.date; render(); });
  await context.init();
  // The book is meeting-independent, but "running today" is not — it follows
  // whichever meeting Layer 1 is on.
  const latest = context.date;
  state.today = latest;

  // Which season is open, before anything else is read.
  try {
    const { seasons } = await api.seasons();
    state.seasons = seasons;
    state.season = seasons.find((x) => x.current)?.season ?? null;
  } catch {
    state.seasons = [];
  }

  try {
    const [list, tags, summary, declared, backedMissed, tagBvm]
      = await Promise.all([
      api.blackbook(),
      // The window is on the URL from the first paint, so the bounds beside
      // the picker are true before anything is clicked.
      api.blackbookTags(_scopeQuery()),
      api.blackbookSummary(latest),
      // A meeting with nothing booked is normal, and a missing meeting must
              // not take the whole page down with it.
              latest ? api.blackbookDeclared(latest).catch(() => ({ entries: [] }))
        : Promise.resolve({ entries: [] }),
      api.backedVsMissed(null, null, _scopeQuery()).catch(() => null),
      // A per-tag pass over the ledger. Failing it must not take the page
      // down: the column reads "no runs since booking" and everything else
      // on the analysis view still renders.
      api.tagsBackedVsMissed(null, _scopeQuery()).catch(() => ({ tags: {} })),
    ]);
    state.entries = list.entries;
    state.tags = tags.tags;
    state.cleared = tags.cleared;
    state.scored = tags.scored;
    state.expectedByChance = tags.expected_by_chance;
    state.tagMeta = Object.fromEntries(
      tags.tags.map((t) => [t.tag, t.definition]).filter(([, d]) => d));
    state.summary = summary;
    state.backedMissed = backedMissed;
    state.tagBvm = tagBvm?.tags ?? {};
    state.window = tags.window ?? null;
    state.declared = new Set(declared.entries.map((d) => d.horse_name));
    state.declaredAt = new Map(declared.entries.map((d) => [d.horse_name,
      { race_no: d.race_no, horse_no: d.horse_no }]));
  } catch (e) {
    $('entries').replaceChildren(el('div', 'no-match', `failed to load: ${e.message}`));
    return;
  }
  render();
}

init();
