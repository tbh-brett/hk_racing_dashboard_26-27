/* form-guide-state.js — the Form Guide's page state and the constants every
 * part of it reads. Split out of form-guide.js on 8 Dec 2026, which had
 * grown to 1,520 lines against the 600-line cap (AGENTS.md).
 */
import { RECENT_HINT } from './recent-form.js';
/* How a figure is shaded in the six-run sequence. The figure is 100 + lengths
   ahead of the middle of the field (et-v6.0), and the bands are read off what
   finishing positions earn on it over 2021-26: a third-placed horse's median
   is 102.3 and a ninth's 98.4. So BEST is a run like a placed horse's (24% of
   runs) and WEAK one two lengths or more behind the middle (27%), where the
   par figure's 98 shaded 46% of all runs weak.

   There is no trend tint any more. Measured over 37,059 six-run windows, the
   tint flipped at the next start more often than it held (45% kept it), a
   horse tinted up gave back 3.0 points next time and one tinted down
   recovered 4.5, and the odds already priced what was left. */
export const FIG_BEST = 102;
export const FIG_WEAK = 98;

export const COLS = [
  { key: 'no', label: 'NO', cls: 'c' },
  { key: 'name', label: 'HORSE' },
  // The HABIT, not the last run — said on the header because the column is
  // one word and the two readings look identical in it.
  { key: 'style', label: 'STYLE',
    hint: 'how the horse RUNS — the habit over its last 15 classified runs, '
        + 'weighted to the latest, not the last run alone. Hover a badge for '
        + 'the tally.' },
  { key: 'draw', label: 'DR', cls: 'c' },
  { key: 'jockey', label: 'JOCKEY' },
  { key: 'trainer', label: 'TRAINER' },
  { key: 'wt', label: 'WT', cls: 'r' },
  { key: 'odds', label: 'ODDS', cls: 'r' },
  { key: 'seq', label: 'LAST 6 FIGURES · NEWEST LEFT',
    hint: 'each figure is 100 + lengths ahead of the middle of that race’s '
        + 'field: 104 beat the middle by four lengths, 97 was three behind it' },
  { key: 'recent', label: 'LAST 3', cls: 'r', hint: RECENT_HINT },
  { key: 'flags', label: 'FLAGS' },
];

export const state = {
  date: null, race: 1, races: [], guide: null, pace: null,
  // The pace map (form-guide-pace.js). The pace it is read under is chosen race by
  // race and kept there, not here.
  paceView: null,
  open: new Set(), openRuns: new Set(), focus: null,
  sort: null, sortDir: 1, fit: null, fitFor: null,
  notes: {}, h2h: {}, quality: {}, trials: {}, popover: null,
  // One-shot: the ?horse= arrival opens that horse once. Re-opening it on
  // every render would make the row impossible to collapse.
  focusedFromUrl: false,
};
