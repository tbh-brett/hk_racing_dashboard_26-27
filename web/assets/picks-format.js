/* picks-format.js — how the picks and the desk write a price, a chance, an
 * amount of money and a time. Pure functions, no DOM.
 */
import { DASH, MINUS, ordinal } from './vocab.js';

export { ordinal };
export const odds = (v) => (v === null || v === undefined ? DASH : Number(v).toFixed(1));
export const pct = (v) => (v === null || v === undefined ? DASH : `${Math.round(Number(v))}%`);
export const money = (v) => (v === null || v === undefined ? DASH : `$${Math.round(v).toLocaleString('en-US')}`);
export const gain = (v) => `${v < 0 ? MINUS : '+'}${money(Math.abs(v))}`;

// Spelled out: a browser's own en-GB says "4 Sept" where every page says "4 Sep".
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WEEK = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const weekday = (iso) => WEEK[new Date(`${iso.slice(0, 10)}T12:00`).getDay()];
/** 13 Oct */
export const shortDay = (iso) => `${Number(iso.slice(8, 10))} ${MON[Number(iso.slice(5, 7)) - 1]}`;
/** Fri 1 Jan */
export const longDay = (iso) => `${weekday(iso)} ${shortDay(iso)}`;

/** Minutes until a race goes, by Hong Kong's clock whatever this one says. */
export function minutesTo(date, off) {
  if (!off) return null;
  return Math.round((Date.parse(`${date}T${off.slice(0, 5)}:00+08:00`) - Date.now()) / 6e4);
}

/** "in 12 min", "in 3 h 10", "Fri 12:30"; '' once it is past. */
export function until(date, off) {
  const m = minutesTo(date, off);
  if (m === null || m <= 0) return '';
  if (m < 60) return `in ${m} min`;
  if (m < 12 * 60) return `in ${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`;
  return `${weekday(date)} ${off}`;
}

export const isToday = (date) => date === new Date(Date.now() + 8 * 36e5).toISOString().slice(0, 10);
