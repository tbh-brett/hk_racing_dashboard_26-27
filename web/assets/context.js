/* context.js — Layer 1. The meeting, chosen once, obeyed everywhere.
 *
 * Design brief 08 §1 names the fault this fixes: "the top-left button changing
 * identity between pages, the date colliding with it, and the mobile toggle
 * appearing where it shouldn't are ALL THE SAME FAULT — page-level content has
 * leaked into global chrome." Brief 01 puts it as a requirement: "Persistent
 * header — meeting date and venue, chosen once. Every part of the page obeys
 * it." PROMPTS.md Phase 4 states the negative form: "No page has its own date
 * picker."
 *
 * The first build gave four pages three different date pickers and no shared
 * state, which is the old dashboard's shape. This module is the whole of the
 * replacement: one context, one header, one URL.
 *
 * It is also addressable. `?date=2026-07-15&race=3` restores the view, so a bet
 * can link back to the race that produced it and a test can drive the UI by URL
 * (brief §3.4, the Datasette point).
 */
import { api } from './api.js';
import { el } from './vocab.js';
import { flyout, place } from './overlay.js';

/** The next Hong Kong race day, as {date, venue}.
 *
 *  Wednesday is Happy Valley, Saturday is Sha Tin. A default, not a schedule:
 *  the season has festival meetings on other days and the odd swapped venue,
 *  which is why the panel shows both fields rather than assuming. Today
 *  counts — a card goes up days ahead and is worth fetching on the day too.
 */
function nextRaceDay(from = new Date()) {
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate());
  for (let i = 0; i < 8; i += 1) {
    const day = d.getDay();
    if (day === 3) return { date: iso(d), venue: 'HV' };   // Wednesday
    if (day === 6) return { date: iso(d), venue: 'ST' };   // Saturday
    d.setDate(d.getDate() + 1);
  }
  return { date: iso(d), venue: 'ST' };
}

function iso(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    + `-${String(d.getDate()).padStart(2, '0')}`;
}


const LAYER_1 = '.chrome-meeting';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** One format, defined once, used everywhere: `15 Jul 2026` (brief 08 §1). */
export function formatMeetingDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  if (!m) return iso ?? '—';
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}


class MeetingContext {
  constructor() {
    this.date = null;
    this.race = null;
    this.meetings = [];
    this.freshness = null;
    this.summary = null;
    this.status = null;
    this._listeners = new Set();
  }

  get meeting() {
    return this.meetings.find((m) => m.race_date === this.date) ?? null;
  }

  get races() {
    return this.summary?.races ?? [];
  }

  /** Subscribe. Returns an unsubscribe so a page can tear down cleanly. */
  onChange(fn) {
    this._listeners.add(fn);
    return () => this._listeners.delete(fn);
  }

  _emit(what) {
    this._listeners.forEach((fn) => fn(this, what));
  }

  /** The URL is the state, not a copy of it — so a reload restores the view
   *  and a link carries it. replaceState rather than pushState: moving between
   *  races is not navigation, and filling the back stack with it would make
   *  the back button useless for leaving the page. */
  _writeUrl() {
    const url = new URL(window.location.href);
    if (this.date) url.searchParams.set('date', this.date);
    else url.searchParams.delete('date');
    if (this.race) url.searchParams.set('race', String(this.race));
    else url.searchParams.delete('race');
    window.history.replaceState(null, '', url);
  }

  static _readUrl() {
    const p = new URLSearchParams(window.location.search);
    const date = p.get('date');
    const race = Number(p.get('race'));
    return {
      date: /^\d{4}-\d{2}-\d{2}$/.test(date ?? '') ? date : null,
      race: Number.isInteger(race) && race > 0 ? race : null,
    };
  }

  /** Move to a meeting. `race` defaults to the first of that meeting rather
   *  than being carried across — race 9 of one card is not race 9 of another. */
  async setDate(date, { race = null } = {}) {
    if (date === this.date && (race === null || race === this.race)) return;
    this.date = date;
    this.summary = null;
    this.race = null;
    this._emit('date');                       // pages clear while it loads
    await this._loadMeeting();
    this.race = this._validRace(race) ?? this.races[0]?.race_no ?? null;
    this._writeUrl();
    this.render();
    this._emit('meeting');
  }

  setRace(race) {
    const next = this._validRace(race);
    if (next === null || next === this.race) return;
    this.race = next;
    this._writeUrl();
    this.render();
    this._emit('race');
  }

  _validRace(race) {
    if (!Number.isInteger(race)) return null;
    return this.races.some((r) => r.race_no === race) ? race : null;
  }

  async _loadMeeting() {
    try {
      this.summary = await api.raceDayMeeting(this.date);
    } catch {
      // A meeting with no card is a real state (a date typed into the URL),
      // not an error to hide. Pages see an empty race list and say so.
      this.summary = { race_date: this.date, races: [] };
    }
  }

  /** Layer 1: venue · date · race count · status. Nothing page-specific ever
   *  enters it — that leak is the fault brief 08 §1 exists to fix. */
  render() {
    const host = document.querySelector(LAYER_1);
    if (!host) return;
    host.replaceChildren();

    const brand = el('div', 'brand');
    brand.append(el('span', 'dot'));
    brand.append(document.createTextNode('RACEDAY'));
    host.append(brand);

    const meeting = this.meeting;
    const box = el('button', 'meeting-ctx');
    box.type = 'button';
    box.append(el('span', 'venue', meeting?.venue ?? '—'));
    box.append(el('span', 'sep', '·'));
    box.append(el('span', 'date', formatMeetingDate(this.date)));
    box.append(el('span', 'sep', '·'));
    box.append(el('span', 'races', `${this.races.length || meeting?.races || 0} races`));
    // The caret is what makes this read as a control. Design brief 08 §1 keeps
    // the meeting in Layer 1 and PROMPTS.md Phase 4 forbids per-page date
    // pickers, so this is the ONLY meeting selector in the app — which makes
    // it the one control that cannot afford to be invisible.
    box.append(el('span', 'caret', '▾'));
    box.title = 'change meeting — or press ⌘K';
    box.setAttribute('aria-haspopup', 'dialog');
    box.addEventListener('click', () => {
      // Opens on MEETINGS. Clicking a control that shows a date and getting a
      // list of horses is why this read as "there is no way to change the
      // date" — the list was there and the dates were four hundred rows down
      // it. ⌘K still opens everything.
      window.dispatchEvent(new CustomEvent('palette:open',
        { detail: { seed: '', only: 'MEETING' } }));
    });
    host.append(box);

    const state = el('div', 'meeting-state');
    const latest = this.status?.latest_meeting;
    const isLatest = latest && latest === this.date;
    state.append(el('span', `pip${isLatest ? ' live' : ''}`));
    state.append(document.createTextNode(
      isLatest ? 'latest meeting' : latest ? `archive · latest is ${formatMeetingDate(latest)}` : ''));
    host.append(state);

    host.append(this._freshness());

    const hint = el('div', 'palette-hint', '⌘K');
    hint.title = 'search meetings, races, horses and pages';
    hint.addEventListener('click', () => {
      window.dispatchEvent(new CustomEvent('palette:open', { detail: { seed: '' } }));
    });
    host.append(hint);
  }

  /* Per SOURCE, not per derived table.
   *
   * This strip read `/api/status` — the MODEL status endpoint — and rendered
   * its `tables` key, so it showed et/pace/sarr/tags: how much of the archive
   * has been derived. Useful, but not the question. Design brief 07 §6 asks
   * what is CURRENT: Card, Odds, Results, Trials, Vet, each judged against
   * what is normal for it, because odds go stale in minutes and trials are
   * published weekly.
   *
   * Clicking a stale source is how you refresh just that source — the brief's
   * inversion, where the system says what needs attention instead of the user
   * remembering to check.
   */
  _freshness() {
    const box = el('div', 'freshness');
    const sources = this.freshness?.sources;
    if (!sources) return box;
    sources.forEach((s) => {
      const chip = el('span', `src${s.stale ? ' is-stale' : ''}`);
      chip.dataset.source = s.key;      // so an outcome can find it after a redraw
      chip.append(el('span', 'name', s.name));
      chip.append(el('span', s.stale ? 'stale' : s.minutes === null ? 'never' : 'ok',
        `${s.mark}${s.minutes === null ? '' : ` ${s.age}`}`));
      // Never a bare mark: what the last run wrote travels with it, because a
      // job that ran and stored nothing is the failure this strip exists for.
      chip.title = s.minutes === null
        ? `${s.name}: no successful run on record (normal: every ${s.normal})`
        : `${s.name}: last landed ${s.age} ago, normal is every ${s.normal}`
          + (s.detail ? `\n${s.detail}` : '');
      // What the server judged the age against: a results chip that is old
      // and NOT stale says why (nothing owed; the comments are HKJC's lag).
      if (s.note) chip.title += `\n${s.note}`;
      chip.title += '\n\nclick to fetch this source now';
      // The comment above this method has said "clicking a stale source is how
      // you refresh just that source" since it was written. It was never wired.
      chip.setAttribute('role', 'button');
      chip.tabIndex = 0;
      // A meeting scrape needs a meeting, and the header only ever knows one
      // that is ALREADY in the database — which a new card, by definition, is
      // not. So the button that exists to fetch a card that has just gone up
      // could only ever re-fetch one already held, and clicking it on the
      // newest stored meeting asked HKJC for a card taken down weeks ago.
      // Ask which meeting instead, defaulting to the next race day.
      const go = (e) => (s.key === 'card' || s.key === 'results' || s.key === 'vet')
        ? this._askMeeting(e, s, chip)
        : this._scrape(s, chip);
      chip.addEventListener('click', go);
      chip.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); }
      });
      box.append(chip);
    });
    return box;
  }

  /** Which meeting to fetch. Defaults to the next race day, editable.
   *
   *  Hong Kong races Wednesday and Saturday — Happy Valley midweek, Sha Tin at
   *  the weekend — so the default is right most weeks and wrong harmlessly:
   *  it is two fields the reader can see and correct before anything is
   *  fetched.
   */
  _askMeeting(ev, source, chip) {
    const next = nextRaceDay();
    const panel = el('div', 'panel meeting-panel');
    panel.append(el('div', 'cap', `FETCH ${source.name.toUpperCase()} FOR`));

    const row = el('div', 'meeting-pick');
    const date = el('input');
    date.type = 'date';
    date.value = next.date;
    const venue = el('select');
    [['ST', 'Sha Tin'], ['HV', 'Happy Valley']].forEach(([v, name]) => {
      const o = el('option', null, name);
      o.value = v;
      if (v === next.venue) o.selected = true;
      venue.append(o);
    });
    row.append(date, venue);
    panel.append(row);

    const act = el('button', 'go', 'FETCH');
    panel.append(act);
    panel.append(el('div', 'note',
      'The card goes up a few days before the meeting. Nothing is stored '
      + 'until HKJC has published it.'));

    // A flyout, not the hover panel used elsewhere on this strip: this one has
    // fields in it, and a panel that closes when the pointer leaves cannot be
    // typed into.
    const close = flyout(panel, {});
    const pos = place(chip.getBoundingClientRect(),
                      { width: panel.offsetWidth, height: panel.offsetHeight });
    panel.style.left = `${pos.left}px`;
    panel.style.top = `${pos.top}px`;
    act.addEventListener('click', () => {
      close();
      this._scrape(source, chip, { date: date.value, venue: venue.value });
    });
    date.focus();
  }

  /** Fetch one source now, and say what it wrote.
   *
   *  Never a spinner that ends in silence: the counts land on the chip itself,
   *  because a scrape that ran and stored nothing looks exactly like one that
   *  worked until somebody checks a price.
   */
  async _scrape(source, chip, meeting = null) {
    if (chip.dataset.running) return;
    chip.dataset.running = '1';
    const was = chip.lastChild.textContent;
    chip.lastChild.textContent = '…';
    try {
      const body = { source: source.key };
      // The meeting the reader chose, or the one on screen for the sources
      // that do not ask (odds price the meeting you are looking at).
      if (meeting) {
        body.date = meeting.date;
        body.venue = meeting.venue;
      } else if (source.key !== 'trials') {
        if (this.date) body.date = this.date;
        if (this.meeting?.venue) body.venue = this.meeting.venue;
      }
      const r = await api.scrape(body);
      const wrote = Object.entries(r.wrote ?? {})
        .filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(' · ');
      // The analysis is reported beside the rows, not added to them: a
      // rebuild touches the whole archive and its counts would swamp the
      // field that was just fetched.
      const built = Object.entries(r.derived ?? {})
        .filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(' · ');
      const outcome = `${source.name}: ${wrote || 'wrote nothing'}`
        + (built ? `\nanalysis: ${built}` : '')
        + (r.warnings?.length ? `\n${r.warnings.join('\n')}` : '')
        + (r.errors?.length ? `\n${r.errors.join('\n')}` : '');
      // Re-read the strip so every source's age is the truth again, not just
      // the one that was clicked. THEN report — the refresh rebuilds these
      // chips, so an outcome written before it lands on a discarded node and
      // the counts this method exists to show never reach the screen.
      await this.refreshFreshness();
      const fresh = this._chipFor(source.key) ?? chip;
      fresh.lastChild.textContent = r.ok ? '✓ now' : '⚠';
      if (!r.ok) fresh.classList.add('is-stale');
      fresh.title = outcome;

      // A card fetched for a meeting the page is not on is a meeting the page
      // should go to. Without this the scrape worked, the strip said so, and
      // every table on screen still showed the old card — which reads as
      // nothing having happened at all.
      if (r.ok && meeting?.date && meeting.date !== this.date) {
        this.meetings = await api.meetings(60).catch(() => this.meetings);
        if (this.meetings.some((m) => m.race_date === meeting.date)) {
          await this.setDate(meeting.date);
        } else {
          fresh.title = `${outcome}\nStored, but ${meeting.date} is not on the `
            + 'meeting list yet — reload the page.';
        }
      }
    } catch (e) {
      chip.lastChild.textContent = '⚠';
      chip.title = `${source.name}: ${e.message}`;
      chip.classList.add('is-stale');
      // Restore the age after a moment; the failure is on the hover.
      setTimeout(() => { chip.lastChild.textContent = was; }, 4000);
    } finally {
      delete chip.dataset.running;
    }
  }

  /** The chip for a source, after a redraw has replaced the old element. */
  _chipFor(key) {
    return document.querySelector(`.freshness .src[data-source="${key}"]`);
  }

  /** Re-read per-source freshness and redraw Layer 1. */
  async refreshFreshness() {
    try {
      this.freshness = await api.freshness();
      this.render();
    } catch {
      // A strip that cannot refresh keeps the last honest reading rather than
      // blanking, which would read as "nothing has ever run".
      throw new Error('could not re-read freshness');
    }
  }

  /** Called once per page. Resolves the meeting from the URL, then the latest.
   *  Pages get a fully populated context before their first render.
   *
   *  `resulted` is for a page about what happened: with no date in the URL it
   *  opens on the newest meeting that has a result, not the newest card —
   *  which, between a card going up and its races being run, is a meeting
   *  with nothing on it to read. */
  async init({ resulted = false } = {}) {
    const url = MeetingContext._readUrl();
    // The card for a date the URL names is asked for BESIDE the meeting list,
    // not after it: every page's first data waits on it, and one more round
    // trip in series is ~45 ms from Hong Kong on every load. Used only if the
    // date survives the checks below; a failure falls back to asking again.
    const early = url.date ? api.raceDayMeeting(url.date).catch(() => null) : null;
    const [meetings, status, freshness] = await Promise.all([
      api.meetings(60).catch(() => []),
      api.status().catch(() => null),
      api.freshness().catch(() => null),
    ]);
    this.meetings = meetings;
    this.status = status;
    this.freshness = freshness;

    // A DATE IN THE URL IS TRUSTED UNTIL THE SERVER SAYS OTHERWISE. This used
    // to require the date to appear in `meetings`, which holds the 60 most
    // recent — a reasonable guard when the archive was 178 meetings and a
    // silent trapdoor now that it is 607. Nine dates in ten were thrown away
    // and replaced with the latest meeting, so a link to an older race, or the
    // command palette sending you to a horse's last run, landed on today's
    // card instead and looked like the link was broken.
    //
    // The membership test is replaced by asking for the card: if it has races
    // the date was real, and if it has none it was a typo or a meeting we do
    // not hold, and falling back to the latest is still the right answer. That
    // costs one extra request, and only in the case that was already wrong.
    const fallback = (resulted ? status?.latest_result : null)
      ?? status?.latest_meeting ?? meetings[0]?.race_date ?? null;
    this.date = url.date ?? fallback;

    if (this.date) {
      const got = early && this.date === url.date ? await early : null;
      if (got) this.summary = got;
      else await this._loadMeeting();
      if (!this.races.length && this.date !== fallback) {
        this.date = fallback;
        if (this.date) await this._loadMeeting();
      }
      this.race = this._validRace(url.race) ?? this.races[0]?.race_no ?? null;
    }
    this._writeUrl();
    this.render();
    // Browser back/forward should restore the view, since the URL carries it.
    window.addEventListener('popstate', () => {
      const next = MeetingContext._readUrl();
      if (next.date && next.date !== this.date) this.setDate(next.date, { race: next.race });
      else if (next.race) this.setRace(next.race);
    });
    return this;
  }
}

export const context = new MeetingContext();
