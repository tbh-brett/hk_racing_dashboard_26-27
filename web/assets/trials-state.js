/* trials-state.js — the Trials page's state and the constants every part of
 * it reads. Split out of trials.js on 8 Dec 2026, which had grown to 992
 * lines against the 600-line cap (AGENTS.md).
 */

// DECLARED is the meeting in the header read by race: every declared runner's
// recent trials (trials-card.js). The other three are the trial mornings.
export const VIEWS = [['batches', 'BATCHES'], ['declared', 'DECLARED'],
                      ['flagged', 'FLAGGED'], ['calibration', 'DOES IT HOLD']];

export const BANDS = ['STANDOUT', 'POSITIVE', 'NEUTRAL', 'NEGATIVE', 'UNTESTED'];
export const VENUES = [['all', 'ALL'], ['ST', 'ST'], ['HV', 'HV']];

/* The screening artboard's columns. The unlabelled third is the finishing
   position, which reads as part of the horse rather than as a column of its
   own; SCREEN is the last, and is where a run leaves this page for the book. */
export const COLS = [
  ['DR', 'r'], ['Q', 'c'], ['', 'r'], ['HORSE', ''], ['GEAR', ''],
  ['JOCKEY', ''], ['SECTIONS', ''], ['MGN', 'r'], ['TIME', 'r'],
  ['TRIAL COMMENT', ''], ['NEXT START', ''], ['SCREEN', ''],
];

export const state = {
  view: 'batches', batches: [], calibration: null,
  search: '', band: null, venue: 'all',
  // The trial morning on screen. Null is the rolling feed of the most recent
  // batches, which is what the page opened on before there was any way to
  // choose — and remains the default, because the newest trials are what the
  // page is usually for.
  days: [], day: null,
  // Which panel a SCREEN control asked for, so + BB lands on the blackbook
  // form rather than on an expansion the reader has to search.
  focus: null,
  // Which trial rows are expanded, and each horse's recent form once fetched.
  // Keyed by horse + batch, because the same horse can appear in two mornings
  // and they are different rows with different notes.
  open: new Set(), form: {},
  // ONE HORSE, ITS WHOLE TRIAL RECORD. The text search filters the batches that
  // happen to be loaded -- twelve of them -- so a horse that trialled in March
  // matched nothing and the page looked like it had no record of it. Picking a
  // name from the typeahead asks the server for every trial that horse has
  // ever run instead, and the batch list is replaced by those until cleared.
  horse: null, horseTrials: [], horseLoading: false,
};
