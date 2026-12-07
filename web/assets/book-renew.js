/* book-renew.js — the Blackbook page's answer to an ASLEEP entry.
 *
 * An entry with three starts since it was booked (or renewed) and no place
 * is ASLEEP (hkrd/query/book_state.py): muted on race day, woken by a class
 * drop, a gear change or a trial note, and never closed by anything but the
 * owner. RETIRE was already on the row; RENEW is the other answer: keep
 * following it, and count its starts again from today.
 */
import { api } from './api.js';
import { el } from './vocab.js';

/** The ASLEEP mark for the status column, or null when the entry is awake. */
export function asleepBadge(e) {
  if (!e.asleep_starts || e.status !== 'active') return null;
  const b = el('span', 'badge stale', 'ASLEEP');
  b.title = `${e.asleep_starts} starts since ${e.renewed_date ? `renewed ${e.renewed_date}` : 'booked'}`
    + ', never placed — muted on race day until a class drop, a gear change or your'
    + ' trial note wakes it. RENEW to count again from today, RETIRE to let it go.';
  return b;
}

/** RENEW, for an asleep entry. `busy` is the page's set of entries
 *  mid-request; `render` redraws the page. */
export function renewButton(e, { busy, render }) {
  if (!e.asleep_starts || e.status !== 'active') return null;
  const b = el('button', 'act-btn', 'RENEW');
  b.disabled = busy.has(e.id);
  b.title = 'keep following this horse: its starts are counted again from today';
  b.addEventListener('click', async (event) => {
    event.stopPropagation();
    busy.add(e.id);
    render();
    try {
      const out = await api.renewBlackbookEntry(e.id);
      e.renewed_date = out.renewed_date;
      e.asleep_starts = null;
    } catch (err) {
      b.textContent = err.message;
    } finally {
      busy.delete(e.id);
      render();
    }
  });
  return b;
}
