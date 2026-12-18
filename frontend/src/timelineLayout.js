/*
 * Card layout for one member's column of the Timeline (WeekTimeline.jsx).
 *
 * The Timeline shows one week a page (DAYS, Monday first), the week of the
 * day the GPU schedule shows. Rows are half hours: 48 a day, PAGE_ROWS a page. A card spans the rows from its
 * planned start to its planned end ("YYYY-MM-DDTHH:MM", end exclusive), but
 * is drawn at least MIN_ROWS tall so a short task stays readable. Lanes are
 * only for cards whose drawn rows overlap: cards are split into overlap groups
 * (also through chains: A-B and B-C put A, B and C in one group), and each
 * group divides the full column width among its own lanes. A card that
 * overlaps nothing gets the whole width.
 *
 * The column grid has `slots` = least common multiple of every group's lane
 * count; a card spans `slots / groupLanes` of them. Pure functions, no DOM.
 */
import { addDays, dayStart, isScheduled, minutesBetween, SLOT_MINUTES } from "./dates.js";
import { runMinutes } from "./gpuState.js";

export const DAYS = 7; // days on one Timeline page: a week, Monday first
export const ROWS_PER_DAY = (24 * 60) / SLOT_MINUTES;
export const PAGE_ROWS = DAYS * ROWS_PER_DAY;
export const MIN_ROWS = 12; // 6 hours, so a short task stays visible however small the days are

/** End-exclusive time ranges share some time. */
export const overlaps = (a, b) => a.plannedStart < b.plannedEnd && b.plannedStart < a.plannedEnd;

const gcd = (a, b) => (b === 0 ? a : gcd(b, a % b));
const lcm = (a, b) => (a * b) / gcd(a, b);

/** Deterministic order: start, then the longer card first, then id. */
function compareCards(a, b) {
  return a.rowStart - b.rowStart || b.rowEnd - a.rowEnd || String(a.id).localeCompare(String(b.id));
}

/** Split start-sorted cards ({rowStart, rowEnd}, end exclusive) into groups connected by overlaps. */
export function overlapGroups(sortedCards) {
  const groups = [];
  let current = null;
  let currentEnd = -Infinity;
  for (const c of sortedCards) {
    if (current && c.rowStart < currentEnd) {
      current.push(c);
      currentEnd = Math.max(currentEnd, c.rowEnd);
    } else {
      current = [c];
      currentEnd = c.rowEnd;
      groups.push(current);
    }
  }
  return groups;
}

/** Lane per card inside one group: the first lane whose last card has ended. */
function assignLanes(group) {
  const laneEnds = [];
  const lanes = new Map();
  for (const c of group) {
    let lane = laneEnds.findIndex((end) => end <= c.rowStart);
    if (lane === -1) lane = laneEnds.length;
    laneEnds[lane] = c.rowEnd;
    lanes.set(c.id, lane);
  }
  return { lanes, count: laneEnds.length };
}

/**
 * Minutes a task takes when dropped on the Timeline: a scheduled task keeps
 * its length; a new GPU task gets the length of its GPU run in whole hours, so
 * the plan and the booking line up; any other task gets a day (work hours
 * don't decide the length).
 */
export function dropLengthMinutes(task) {
  if (isScheduled(task)) return minutesBetween(task.plannedStart, task.plannedEnd);
  const run = runMinutes(task);
  return run ? Math.ceil(run / 60) * 60 : 24 * 60;
}

/** Row (0 = 00:00 of the first day) of a time on the page starting `pageStart`. */
export const rowOf = (pageStart, time) => minutesBetween(dayStart(pageStart), time) / SLOT_MINUTES;

/**
 * Layout of one member's tasks for the `days` days starting on `pageStart`.
 * Returns { items, slots, maxLanes }; each item has the task, its grid rows
 * (1-based, end exclusive), its lane within its group, its grid column span,
 * and page-boundary flags. Only the visible part of the page decides overlaps.
 */
export function layoutMember(tasks, pageStart, days = DAYS) {
  const from = dayStart(pageStart);
  const to = dayStart(addDays(pageStart, days));
  const pageRows = days * ROWS_PER_DAY;
  const visible = tasks
    .filter((t) => isScheduled(t) && t.plannedStart < to && t.plannedEnd > from)
    .map((t) => {
      // Clip to the page, so overlaps outside it don't split cards here.
      const rowStart = Math.max(0, Math.floor(rowOf(pageStart, t.plannedStart)));
      const realEnd = Math.min(pageRows, Math.ceil(rowOf(pageStart, t.plannedEnd)));
      const rowEnd = Math.min(pageRows, Math.max(realEnd, rowStart + MIN_ROWS));
      return { task: t, id: t.id, rowStart: Math.min(rowStart, rowEnd - MIN_ROWS), rowEnd, realRows: realEnd - rowStart };
    })
    .sort(compareCards);

  const groups = overlapGroups(visible).map((group, index) => ({ index, group, ...assignLanes(group) }));
  const slots = groups.reduce((acc, g) => lcm(acc, g.count), 1);

  const items = [];
  for (const g of groups) {
    const span = slots / g.count;
    for (const v of g.group) {
      const lane = g.lanes.get(v.id);
      items.push({
        task: v.task,
        group: g.index,
        lane,
        groupLanes: g.count,
        rowStart: v.rowStart + 1,
        rowEnd: v.rowEnd + 1,
        realRows: v.realRows,
        colStart: lane * span + 1,
        colSpan: span,
        continuesBefore: v.task.plannedStart < from,
        continuesAfter: v.task.plannedEnd > to,
      });
    }
  }
  return { items, slots, maxLanes: Math.max(1, ...groups.map((g) => g.count)) };
}
