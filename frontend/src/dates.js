/*
 * Local dates "YYYY-MM-DD" and times "YYYY-MM-DDTHH:MM" as strings (no time
 * zone shifts), used by the hour-based Timeline and the Scheduling section of
 * the task details. Planned times are on a 30-minute grid and the end is
 * exclusive (a task from 09:00 to 18:00 ends when the next one can start).
 * Weeks start on Monday. Strings of the same form compare in time order.
 */

const pad = (n) => String(n).padStart(2, "0");

export const SLOT_MINUTES = 30;
export const DAY_MINUTES = 24 * 60;

export function toDateStr(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function todayStr() {
  return toDateStr(new Date());
}

export function parseDateStr(s) {
  const [y, m, d] = s.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(dateStr, n) {
  const d = parseDateStr(dateStr);
  d.setDate(d.getDate() + n);
  return toDateStr(d);
}

/** Monday of the week containing dateStr. */
export function startOfWeek(dateStr) {
  const d = parseDateStr(dateStr);
  const offset = (d.getDay() + 6) % 7; // Mon = 0 ... Sun = 6
  d.setDate(d.getDate() - offset);
  return toDateStr(d);
}

/** Whole days from a to b (b - a). */
export function daysBetween(a, b) {
  return Math.round((parseDateStr(b) - parseDateStr(a)) / 86400000);
}

export const dayName = (s) => parseDateStr(s).toLocaleDateString("en-US", { weekday: "short" });
export const monthDay = (s) => parseDateStr(s).toLocaleDateString("en-US", { month: "short", day: "numeric" });

// ---------- times ----------

export function toTimeStr(d) {
  return `${toDateStr(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "YYYY-MM-DDTHH:MM" (or a plain date, meaning 00:00) -> local Date. */
export function parseTimeStr(s) {
  const d = parseDateStr(s);
  if (s.length > 10) d.setHours(Number(s.slice(11, 13)), Number(s.slice(14, 16)), 0, 0);
  return d;
}

/** 00:00 of a date. */
export const dayStart = (dateStr) => `${dateStr.slice(0, 10)}T00:00`;

export const dateOf = (timeStr) => timeStr.slice(0, 10);
export const clockOf = (timeStr) => (timeStr.length > 10 ? timeStr.slice(11, 16) : "00:00");

export function addMinutes(timeStr, n) {
  const d = parseTimeStr(timeStr);
  d.setMinutes(d.getMinutes() + n);
  return toTimeStr(d);
}

/** Minutes from a to b (b - a). Uses calendar fields, so a DST change does not shift the grid. */
export function minutesBetween(a, b) {
  const days = daysBetween(a, b);
  const clock = (s) => Number(clockOf(s).slice(0, 2)) * 60 + Number(clockOf(s).slice(3, 5));
  return days * DAY_MINUTES + clock(b) - clock(a);
}

/** "2 h", "1.5 h", "3 d 4 h". */
export function formatDuration(minutes) {
  const hours = minutes / 60;
  if (hours < 24) return `${Number(hours.toFixed(1))} h`;
  const days = Math.floor(hours / 24);
  const rest = Number((hours - days * 24).toFixed(1));
  return rest ? `${days} d ${rest} h` : `${days} d`;
}

/** "HH:MM" of an end time, as "24:00" when it is midnight after `startDate`. */
function endClock(end, startDate) {
  return clockOf(end) === "00:00" && dateOf(end) === addDays(startDate, 1) ? "24:00" : clockOf(end);
}

/**
 * "Nov 24, 09:00–13:30" within one day (an end at midnight shows as 24:00),
 * otherwise "Nov 24 09:00 – Nov 26 18:00".
 */
export function formatPlanned(start, end) {
  const startDate = dateOf(start);
  const sameDay = dateOf(end) === startDate || (clockOf(end) === "00:00" && dateOf(end) === addDays(startDate, 1));
  if (sameDay) return `${monthDay(startDate)}, ${clockOf(start)}–${endClock(end, startDate)}`;
  return `${monthDay(startDate)} ${clockOf(start)} – ${monthDay(dateOf(end))} ${clockOf(end)}`;
}

/** "Mon Nov 24 09:00" for one point in time. */
export const formatTime = (s) => `${dayName(s)} ${monthDay(s)} ${clockOf(s)}`;

/** A task is on the Timeline only when both planned times are set. */
export const isScheduled = (task) => Boolean(task.plannedStart && task.plannedEnd);
