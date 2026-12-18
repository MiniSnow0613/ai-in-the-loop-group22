/*
 * When GPUs are free, for the colours on the Timeline (WeekTimeline.jsx).
 * Only a hint while planning: the server still checks every change (gpu.py,
 * schedule.py). Pure functions, no DOM. Times are "YYYY-MM-DDTHH:MM" strings.
 */
import { addDays, addMinutes, dayStart, isScheduled, minutesBetween, SLOT_MINUTES } from "./dates.js";
import { ACTIVE_BOOKING, eligibleGpus, findConflicts, runMinutes, shortGpuName } from "./gpuState.js";

/** Planned bookings that move along when this scheduled task is moved. */
const movingBookings = (task, bookings) =>
  task && isScheduled(task) ? bookings.filter((b) => b.taskId === task.id && b.status === "planned") : [];

/**
 * The GPUs that count for a task (any active GPU when null), how many it uses
 * at once, and the bookings in its way. A task that already has bookings keeps
 * them on their GPUs when it moves, so only those GPUs count for it.
 */
function demandOf({ gpus, bookings }, task) {
  const moving = movingBookings(task, bookings);
  const bookedIds = new Set(moving.map((b) => b.gpuId));
  const pool = moving.length ? gpus.filter((g) => bookedIds.has(g.id)) : eligibleGpus(gpus, task);
  const blocking = bookings.filter((b) => ACTIVE_BOOKING.has(b.status) && !moving.includes(b));
  return { pool, moving, blocking, count: moving.length ? pool.length : task?.gpuCount || 1 };
}

/**
 * The `days` days from `pageStart`, from `now` on, as ranges of equal GPU availability:
 * [{ from, to, row, rows, free, total, state }]. `row` is the 0-based half-hour
 * row. state: "free" (every GPU), "partial" (enough for the task, but not every
 * GPU) or "busy" (too few). Past time is left out.
 */
export function gpuBands(schedule, task, pageStart, now, days = 7) {
  const { pool, blocking, count } = demandOf(schedule, task);
  const page = dayStart(pageStart);
  const pageEnd = dayStart(addDays(pageStart, days));
  const relevant = blocking.filter((b) => b.startAt < pageEnd && b.endAt > page);
  const bands = [];
  const slots = (days * 24 * 60) / SLOT_MINUTES;
  for (let row = 0; row < slots; row += 1) {
    const from = addMinutes(page, row * SLOT_MINUTES);
    const to = addMinutes(from, SLOT_MINUTES);
    if (to <= now) continue;
    const free = pool.filter((g) => findConflicts(relevant, g.id, from, to).length === 0).length;
    const state = free < count || free === 0 ? "busy" : free === pool.length ? "free" : "partial";
    const last = bands[bands.length - 1];
    if (last && last.free === free) {
      last.to = to;
      last.rows += 1;
    } else {
      bands.push({ from, to, row, rows: 1, free, total: pool.length, state });
    }
  }
  return bands;
}

/**
 * Can the task's GPU run happen if it is planned from `start` to `end`?
 * { ok, text } for the drop preview. Planned bookings are checked at the time
 * they would move to; otherwise enough GPUs must be free for the whole run.
 */
export function dropVerdict(schedule, task, start, end, now) {
  const { pool, moving, blocking, count } = demandOf(schedule, task);
  if (moving.length) {
    // Bookings the task's time doesn't cover yet line up with its new start (like gpu.follow_task).
    const first = moving.map((b) => b.startAt).sort()[0];
    const covered = moving.every((b) => task.plannedStart <= b.startAt && b.endAt <= task.plannedEnd);
    const shift =
      start === task.plannedStart ? 0 : minutesBetween(covered ? task.plannedStart : first, start);
    for (const b of moving) {
      const s = addMinutes(b.startAt, shift);
      if (s < now && shift !== 0) return { ok: false, text: "GPU booking would be in the past" };
      if (findConflicts(blocking, b.gpuId, s, addMinutes(b.endAt, shift)).length) {
        return { ok: false, text: `${shortGpuName(b.gpuName)} is booked then` };
      }
      if (shift !== 0 && addMinutes(b.endAt, shift) > end) return { ok: false, text: "Too short for its GPU booking" };
    }
    return { ok: true, text: "GPU free · its booking moves along" };
  }
  const span = minutesBetween(start, end);
  const run = Math.min(span, Math.ceil((runMinutes(task) || span) / SLOT_MINUTES) * SLOT_MINUTES);
  for (let offset = 0; offset + run <= span; offset += SLOT_MINUTES) {
    const s = addMinutes(start, offset);
    if (s < now) continue;
    const free = pool.filter((g) => findConflicts(blocking, g.id, s, addMinutes(s, run)).length === 0).length;
    if (free >= count) return { ok: true, text: "GPU free" };
  }
  return { ok: false, text: end <= now || start < now ? "Part of this time has passed" : "GPU not free for the whole run" };
}
