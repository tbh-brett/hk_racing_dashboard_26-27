/* Race shape — THE COURSE: what the archive says of a race's course and trip, in one line, and THE GATE
 * THIS SEASON: how much the draw is counting beside what it usually counts (Speed Map).
 *
 * Brett (26 Oct) for the all-weather, then every course (30 Oct): which horses suit it. Every figure
 * is against the price (A/E, wins over the wins the price expected; 1.00 is the price exactly), over
 * every season since 2019 and then in its two halves, to 2022/23 and since: by running profile -- the
 * thirds of the field by where a horse usually races early, known before the race -- by the draw, by
 * body weight at the venue (its thirds, and where they start), and the margins. A figure the same side
 * of 1.00 in both halves has held; most don't. Measured 30 Oct, none of it improved on the price or
 * v2 when tried on later seasons, so it is context for reading a race, never a rating, and it moves
 * nothing: the simulation's own tables already carry each course's average trip.
 *
 * THE GATE (31 Dec). Brett thought the draw had stopped deciding races this season; at Happy Valley it had
 * lost about half its usual effect and nowhere else. So the season stands beside the usual, by track, with
 * what may be said of the gap (`read`, model/gate_season): a gap of three standard errors never came up by
 * chance in six seasons, one of two did. It is context too: v2 does not read it.
 */
import { el } from './vocab.js';

const PLACE = { HV: 'HAPPY VALLEY', ST: 'SHA TIN' }, NAMED = { HV: 'Happy Valley', ST: 'Sha Tin' };
const x = (v) => (v == null ? '—' : `${v.toFixed(2)}×`);
const pc = (v) => (v == null ? '—' : `${Math.round(100 * v)}%`);
const span = (r, f) => (r ? `${f(r[0])}–${f(r[1])}` : '—');
const L = (v) => (v == null ? '—' : v.toFixed(1));
const lb = (v) => `${Math.round(v).toLocaleString()} lb`;
// a cell: all seasons, then its two halves
const cell = (c) => (c ? `${x(c.ae)} (${c.early == null ? '—' : c.early.toFixed(2)} / ${c.late == null ? '—' : c.late.toFixed(2)})` : '—');

/** The line for a race whose course and trip has facts on the archive, or null. */
export function tripFacts(data) {
  const F = data.trip_facts;
  if (!F || !F.profile) return null;          // a record fitted before 30 Oct has no profile: hidden until the next fit
  const awt = data.race.surface === 'AWT';
  const where = awt ? 'THE AWT' : PLACE[data.race.venue] || data.race.venue;
  const P = F.profile || {}, B = F.body, T = F.turf || {};
  const p = el('p', 'shape-line');
  p.append(el('b', null, `${where} AT ${data.race.distance} M SINCE 2019 (${F.races} RACES): `),
    'against the price (1.00× is what the odds expected), all seasons, then to 2022/23 / since. By where a horse '
    + `usually races, known before the race: the front third ${cell(P.front)}, the middle ${cell(P.middle)}, `
    + `the back third ${cell(P.back)}. Gates 1–3 won ${pc(F.inside_win)} of their runs, ${cell(F.inside)}; `
    + `10–14 ${pc(F.wide_win)}, ${cell(F.wide)}. `
    + (B ? `By body weight at ${NAMED[data.race.venue] || data.race.venue}: the lightest third (under ${lb(B.cuts[0])}) `
      + `${cell(B.light)}, the heaviest (over ${lb(B.cuts[1])}) ${cell(B.heavy)}. ` : '')
    + `Won by 2 lengths or more in ${pc(F.won_by_2)} of races${awt ? ` (turf ${span(T.won_by_2, pc)})` : ''}; `
    + `the last horse a median ${L(F.last_median)} L behind${awt ? ` (turf ${span(T.last_median, L)} L)` : ''}. `
    + 'A figure the same side of 1.00 in both halves has held; none of it improved on the price when tried on later '
    + 'seasons. What happened on the archive, not a rating of this race.');
  return p;
}

// what the server's read of the gap is called here
const READ = {
  less: ['WORTH LESS THAN USUAL', 'A gap this size did not come up by chance in any of the last six full seasons.'],
  more: ['WORTH MORE THAN USUAL', 'A gap this size did not come up by chance in any of the last six full seasons.'],
  'maybe less': ['MAY BE WORTH LESS', 'Not settled: about one past season in five looked this different by chance.'],
  'maybe more': ['MAY BE WORTH MORE', 'Not settled: about one past season in five looked this different by chance.'],
};
const TRACK = { 'HV Turf': 'AT HAPPY VALLEY', 'ST Turf': 'ON SHA TIN’S TURF', 'ST AWT': 'ON THE AWT',
                'ST straight': 'ON THE SHA TIN STRAIGHT' };

/** The gate this season beside the usual at the race's track, or null when the record has none for it. */
export function gateSeason(data) {
  const G = data.gate;
  if (!G) return null;
  // on the straight the low gates are the far side from the rail: "inside" would say the opposite
  const low = G.track === 'ST straight', side = low ? 'LOW GATES' : 'INSIDE';
  const few = G.read === 'few', R = READ[G.read];
  const [word, why] = R ? [`${side} ${R[0]}`, R[1]]
    : few ? ['TOO FEW RACES YET', `Read once the season has ${G.min_races} races here.`]
      : ['NO CLEAR CHANGE', 'The gap is within what a season does by chance.'];
  const beat = low ? 'LOW BEAT HIGH' : 'INSIDE BEAT WIDE';
  const box = el('div', 'shape-gate');
  const head = el('div', 'sc-head');
  head.append(el('span', 'label', `THE GATE THIS SEASON ${TRACK[G.track] || G.track}`),
              el('span', `gate-read${/^(less|more)$/.test(G.read) ? ' said' : ''}`, word));
  const grid = el('table', 'gate-grid'), over = el('tr'), top = el('tr');
  // the widest group stops at the track's widest gate: nobody is drawn 14 at Happy Valley
  const cols = G.gates.filter((g, i) => g.runs || G.usual.gates[i].runs);
  const by = el('th', 'by', 'BY GATE: WON · PLACED');
  by.colSpan = cols.length;
  over.append(el('th'), el('th'), el('th'), by);
  top.append(el('th', 'l', ''), el('th', null, 'RACES'), el('th', null, beat),
             ...cols.map((g) => el('th', null, `${g.lo}${g.hi > 9 ? '+' : `–${g.hi}`}`)));
  const row = (name, s, gates, cls) => {
    const tr = el('tr', cls);
    tr.append(el('td', 'l', name), el('td', 'dim', s.races.toLocaleString()), el('td', 'main', pc(s.share)),
              ...cols.map((c) => { const g = gates.find((x) => x.lo === c.lo); return el('td', null, g && g.runs ? `${pc(g.win)} · ${pc(g.place)}` : '—'); }));
    return tr;
  };
  const body = el('tbody'), thead = el('thead');
  thead.append(over, top);
  body.append(row(G.label, G.now, G.gates, 'now'), row(`usual, ${G.first} to ${G.last}`, G.usual, G.usual.gates));
  grid.append(thead, body);
  const scroll = el('div', 'shape-scroll');
  scroll.append(grid);
  const T = G.trip, trip = !T ? '' : T.now.races < G.min_races
    ? ` At ${data.race.distance} M alone there have been ${T.now.races} race${T.now.races === 1 ? '' : 's'}, too few to read.`
    : ` At ${data.race.distance} M alone: ${pc(T.now.share)} in ${T.now.races} races, usually ${pc(T.usual.share)}.`;
  const note = el('p', 'shape-line');
  note.append(el('b', null, `${why} `),
    `${beat}: of two horses drawn ${G.gap} or more gates apart, how often the ${low ? 'lower-drawn' : 'inside'} one finished in `
    + `front; 50% is no gate effect, and past seasons here ran from ${pc(G.usual.lowest)} to ${pc(G.usual.highest)}.${few ? '' : trip} `
    + `${low ? 'The low gates are the far side from the rail here. ' : ''}What happened, not a rating: v2 counts `
    + 'the gate as it always has, and weighing it by the season’s results did not predict the next races better.');
  box.append(head, scroll, note);
  return box;
}
