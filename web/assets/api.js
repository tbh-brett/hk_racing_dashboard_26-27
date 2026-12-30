/* api.js — the only place that knows the endpoint shapes.
 *
 * Every call goes through here so a route change is one edit. Errors surface:
 * a failed fetch throws with the status and the server's message rather than
 * resolving to an empty list, because a silently empty table is the failure
 * mode this rebuild exists to eliminate.
 */

const BASE = '/api';

async function get(path) {
  const res = await fetch(`${BASE}${path}`, { headers: { Accept: 'application/json' } });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* keep statusText */ }
    throw new Error(`${res.status} ${detail}`);
  }
  return res.json();
}

/* The two endpoints a page polls answer conditionally, so their ETag matters
 * as much as their body: handing it to `Live.seed` makes the first poll after
 * a load a conditional one rather than a second full download of what is
 * already on screen. `cache: 'no-store'` keeps the browser's own cache out of
 * it — with it in play a 304 can be turned back into a 200 before JS sees it.
 */
async function getLive(path) {
  const res = await fetch(`${BASE}${path}`, {
    cache: 'no-store',
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* keep statusText */ }
    throw new Error(`${res.status} ${detail}`);
  }
  return {
    body: await res.json(),
    etag: res.headers.get('ETag'),
    pollAfter: Number(res.headers.get('X-Poll-After')) || null,
  };
}

async function post(path, body) {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  });
  const out = await res.json().catch(() => ({}));
  // `detail` first, then whatever the body reported, and the status line only
  // when the server said nothing at all. Reading `detail` alone turned a job
  // that had named its own failure into "500 Internal Server Error".
  if (!res.ok) {
    throw new Error(out.detail
      ?? (out.errors?.length ? out.errors.join('; ') : null)
      ?? `${res.status} ${res.statusText}`);
  }
  return out;
}

/* PATCH and DELETE, for correcting the ledger. Same error contract as `post`:
 * the server's own `detail` reaches the page, because a refusal here always
 * says why ("race 1 on 2026-09-06 has no runner 22") and a bare status line
 * would throw that away. */
async function send(method, path, body) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  });
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail ?? `${res.status} ${res.statusText}`);
  return out;
}

export const api = {
  // Correcting the ledger. See store/bet_edits.py for why a re-import cannot
  // undo any of these.
  editBet: (betId, changes, selections) => send('PATCH',
    `/bets/${encodeURIComponent(betId)}`,
    { changes, ...(selections ? { selections } : {}) }),
  deleteBet: (betId, reason) => send('DELETE',
    `/bets/${encodeURIComponent(betId)}`
    + (reason ? `?reason=${encodeURIComponent(reason)}` : '')),
  restoreBet: (betId) => send('POST', `/bets/${encodeURIComponent(betId)}/restore`),
  deletedBets: (account) => get(
    `/bets/deleted${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  betHistory: (betId) => get(`/bets/${encodeURIComponent(betId)}/history`),
  /* A statement, uploaded as TEXT. The dashboard runs on a machine in
   * Singapore and the file is downloaded on whichever device is to hand, so
   * the older `path` form is a route only the server can use. */
  importStatementText: (text, name) => post('/jobs/import-statement',
    { text, name }),
  betsAnchor: (qs) => get(`/bets/anchor${qs}`),
  meetings: (limit = 50) => get(`/meetings?limit=${limit}`),
  meeting: (date) => get(`/meeting/${date}`),
  horses: (limit = 400, q) => get(
    `/horses?limit=${limit}` + (q ? `&q=${encodeURIComponent(q)}` : '')),
  // Where typing a horse's name should land: the race it runs in on the newest
  // card, else whichever of its last race or last trial came later.
  horseWhere: (name) => get(`/horse/${encodeURIComponent(name)}/where`),
  // The same answer for many names at once, so the palette can label the rows
  // it is drawing without a request per row.
  horsesWhere: (names) => get(
    `/horses/where?horses=${encodeURIComponent(names.join(','))}`),
  race: (date, no) => get(`/race/${date}/${no}`),
  horse: (name, limit = 6) => get(`/horse/${encodeURIComponent(name)}?limit=${limit}`),
  raceCard: (date, no) => get(`/raceday/${date}/${no}`),
  raceCardLive: (date, no) => getLive(`/raceday/${date}/${no}`),
  speedMap: (date) => get(`/speedmap/${date}`),
  // the race simulation (jobs/sim_card); reads only -- no request ever simulates
  shapeSim: (date, no) => get(`/shape/sim/${date}/${no}`),
  shapeCard: (date) => get(`/shape/sim/${date}`),
  shapeRecord: () => get('/shape/record'),
  // a race day as it is run: its finished races, Brett's straight-lane reads, the fetch of results so far
  shapeDay: (date) => get(`/shape/day/${date}`),
  saveDayLane: (body) => post('/shape/day/lane', body),
  clearDayLanes: (body) => post('/shape/day/clear', body),
  fetchDayResults: (date) => post(`/shape/day/${date}/fetch`),
  raceDayMeeting: (date) => get(`/raceday/${date}`),
  money: (date) => get(`/money/${date}`),
  tipsSummary: (date) => get(`/tips/summary/${date}`),
  tipsRecord: () => get('/tips/record'),
  backgroundRecord: () => get('/background/record'),
  briefing: (date, asOf) => get(`/briefing/${date}${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''}`),
  screen: (date) => get(`/screen/${date}`),
  meetingBlackbook: (date) => get(`/raceday/${date}/blackbook`),
  blackbook: (q = '') => get(`/blackbook${q}`),
  blackbookEntry: (id) => get(`/blackbook/${encodeURIComponent(id)}`),
  blackbookTags: (qs = '') => get(`/blackbook/tags${qs ? `?${qs}` : ''}`),
  blackbookDeclared: (date) => get(`/blackbook/declared/${date}`),
  backedVsMissed: (entryId, account, qs = '') => get(
    '/blackbook/backed-vs-missed'
    + `?${[entryId ? `entry_id=${entryId}` : '',
           account ? `account=${account}` : '', qs]
      .filter(Boolean).join('&')}`),
  blackbookByAccount: (entryId) => get(
    `/blackbook/by-account${entryId ? `?entry_id=${entryId}` : ''}`),
  tagsBackedVsMissed: (account, qs = '') => get(
    '/blackbook/tags/backed-vs-missed'
    + `?${[account ? `account=${encodeURIComponent(account)}` : '', qs]
      .filter(Boolean).join('&')}`),
  bets: (q = '') => get(`/bets${q}`),
  betsSummary: () => get('/bets/summary'),
  betsForRace: (date, no) => get(`/bets/race/${date}/${no}`),
  // A query string, not just an account: these take the window too, and the
  // page builds it once so all three calls agree.
  betsAnalysis: (qs = '') => get(`/bets/analysis${qs ? `?${qs}` : ''}`),
  betsReconciliation: (qs = '') => get(`/bets/reconciliation${qs ? `?${qs}` : ''}`),
  periods: () => get('/periods'),
  seasons: () => get('/seasons'),
  saveTrialNote: (body) => post('/trial-notes', body),
  trialsForMeeting: (date) => get(`/trials/meeting/${date}`),
  // Entry. `prebet` prices a ticket without writing it; `placeBet` writes.
  betAccounts: () => get('/bets/accounts'),
  betRaceday: (date, account) => get(
    `/bets/raceday/${date}${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  betCard: (date, no) => get(`/bets/card/${date}/${no}`),
  prebet: (body) => post('/bets/prebet', body),
  placeBet: (body) => post('/bets', body),
  vetHistory: (name, limit = 20) => get(
    `/vet/${encodeURIComponent(name)}?limit=${limit}`),
  freshness: () => get('/freshness'),
  // Fetch one source now. The only write the header can make, and it goes
  // through jobs/ like every other write — see AGENTS.md on api → jobs.
  scrape: (body) => post('/jobs/scrape', body),
  changes: (date, since) => get(
    `/changes/${date}${since ? `?since=${encodeURIComponent(since)}` : ''}`),
  lookup: (q) => get(`/lookup?${q}`),
  lookupInsight: (q) => get(`/lookup/insight?${q}`),
  lookupFilters: () => get('/lookup/filters'),
  lookupBreakdown: (q, dimension) => get(
    `/lookup/breakdown?dimension=${encodeURIComponent(dimension)}${q ? `&${q}` : ''}`),
  lookupPivot: (q, rows, cols, metric) => get(
    `/lookup/pivot?rows=${encodeURIComponent(rows)}&cols=${encodeURIComponent(cols)}`
    + `&metric=${encodeURIComponent(metric)}${q ? `&${q}` : ''}`),
  lookupOutliers: (q, delta) => get(
    `/lookup/outliers?delta=${delta}${q ? `&${q}` : ''}`),
  lookupCorpus: () => get('/lookup/corpus'),
  meetingResults: (date) => get(`/results/${date}`),
  raceResult: (date, no) => get(`/results/${date}/${no}`),
  trialDays: (venue) => get(
    `/trials/days${venue ? `?venue=${encodeURIComponent(venue)}` : ''}`),
  trials: (limit = 12, venue, date) => get(
    `/trials?limit=${limit}` + (venue ? `&venue=${venue}` : '')
    + (date ? `&date=${date}` : '')),
  trialStandouts: (days = 21) => get(`/trials/standouts?days=${days}`),
  trialCalibration: () => get('/trials/calibration'),
  // Indexed over TRIALS, so a horse that has only ever trialled is findable.
  trialHorseSearch: (q, limit = 20) => get(
    `/trials/horse-search?limit=${limit}` + (q ? `&q=${encodeURIComponent(q)}` : '')),
  // `limit` is per horse. The Form Guide's inline band wants the default two;
  // the Trials page asking for one horse's whole record wants all of them, and
  // silently dropped the argument before this parameter existed -- so a horse
  // with three trials showed two and looked complete.
  // `next` asks for each trial's next race start as well. The Trials search
  // shows it; the Form Guide's band does not, so it is not paid for there.
  trialsForHorses: (horses, before, limit, { next = false } = {}) => get(
    `/trials/horses?horses=${encodeURIComponent(horses.join(','))}`
    + (before ? `&before=${before}` : '')
    + (limit ? `&limit=${limit}` : '')
    + (next ? '&next=true' : '')),
  blackbookSummary: (today) => get(
    `/blackbook/summary${today ? `?today=${today}` : ''}`),
  adoptBlackbookEntry: (id) => post(
    `/blackbook/${encodeURIComponent(id)}/adopt`, {}),
  renewBlackbookEntry: (id) => post(
    `/blackbook/${encodeURIComponent(id)}/renew`, {}),
  // `body` carries `reason` (why the decision was taken) and, on a reopen,
  // `reasoning` (the new thesis). Both optional; the route refuses a new
  // thesis on a CLOSE, which would be rewriting history rather than recording
  // it.
  blackbookConditionVocabulary: () => get('/blackbook/conditions'),
  // Replace, not append: editing "1200m" to "1200-1400m" has to leave one
  // condition, not two that contradict each other and match nothing between.
  setBlackbookConditions: (id, conditions) => post(
    `/blackbook/${encodeURIComponent(id)}/conditions`, { conditions }),
  setBlackbookStatus: (id, status, body = {}) => post(
    `/blackbook/${encodeURIComponent(id)}/status`, { status, ...body }),
  concentration: (date, no) => get(`/market/concentration/${date}/${no}`),
  coverage: () => get('/market/coverage'),
  formGuide: (date, no, history = 6) =>
    get(`/formguide/${date}/${no}?history=${history}`),
  raceQuality: (date, no) => get(`/race-quality/${date}/${no}`),
  racePace: (date, no) => get(`/pace/${date}/${no}`),
  paceMap: (date, no) => get(`/pacemap/${date}/${no}`),
  conditionFit: (name, q = '') =>
    get(`/condition-fit/${encodeURIComponent(name)}${q}`),
  headToHead: (a, b, before) => get(
    `/head-to-head/${encodeURIComponent(a)}/${encodeURIComponent(b)}`
    + (before ? `?before=${before}` : '')),
  notes: (horses) => get(`/notes?horses=${encodeURIComponent(horses.join(','))}`),
  saveNote: (body) => post('/notes', body),
  createBlackbookEntry: (body) => post('/blackbook', body),
  etRace: (date, no) => get(`/model/et/${date}/${no}`),
  etSummary: () => get('/model/et/summary'),
  sarrRace: (date, no) => get(`/model/sarr/${date}/${no}`),
  blendRace: (date, no, weight) => get(
    `/model/blend/${date}/${no}` + (weight === undefined ? '' : `?weight=${weight}`)),
  blendRaceLive: (date, no, weight) => getLive(
    `/model/blend/${date}/${no}` + (weight === undefined ? '' : `?weight=${weight}`)),
  modelBacktest: (q = '') => get(`/model/backtest${q ? `?${q}` : ''}`),
  modelGbmRecord: () => get('/model/gbm/record'),
  status: () => get('/status'),
  rebuildEt: (months = 24) => post(`/jobs/rebuild-et?window_months=${months}`),
  // The ticket desk and the banker scorecard (docs/ticket-desk.md, docs/banker-card.md).
  desk: (date) => get(`/tickets/${date}`),
  deskTicket: (date, no, banker, partners) => get(
    `/tickets/${date}/${no}/${banker}`
    + (partners && partners.length ? `?partners=${partners.join(',')}` : '')),
  deskDecide: (date, no, banker, body) => post(
    `/tickets/${date}/${no}/${banker}/decision`, body),
  deskDay: (date) => get(`/tickets/${date}/day`),
  deskPlan: (date, plan) => post(`/tickets/${date}/stake`, plan),
  bankerScorecard: (account) => get(
    `/tickets/scorecard${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  // The banker review (docs/banker-review.md): under /bets, behind its password.
  review: (account) => get(`/bets/review${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  reviewSummary: (account) => get(
    `/bets/review/summary${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  reviewMeeting: (date, account) => get(
    `/bets/review/${date}${account ? `?account=${encodeURIComponent(account)}` : ''}`),
  reviewSave: (date, no, horse, body) => post(`/bets/review/${date}/${no}/${horse}`, body),
  reviewNote: (date, body) => post(`/bets/review/${date}/note`, body),
};

/** Numbers never render bare: a null becomes an explicit dash, not a blank. */
export function num(v, digits = 1) {
  return v === null || v === undefined ? '—' : Number(v).toFixed(digits);
}

export function signed(v, digits = 1) {
  if (v === null || v === undefined) return '—';
  return `${v >= 0 ? '+' : ''}${Number(v).toFixed(digits)}`;
}
