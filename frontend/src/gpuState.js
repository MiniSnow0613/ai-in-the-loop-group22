// Shared helpers for GPU bookings: card bands, the GPU schedule tab, task details.
// Booking times are local "YYYY-MM-DDTHH:MM" strings (same format as <input type="datetime-local">).

export const ACTIVE_BOOKING = new Set(["planned", "running"]);

export const KIND_LABEL = {
  planned: "Booked",
  blocked: "Booked · prerequisites not completed",
  running: "Running",
  done: "Finished",
  external: "Other use",
};

/** Colour/state of a booking. "blocked" = planned, but the task can't start yet. */
export function bookingKind(b) {
  if (b.status === "done") return "done";
  if (!b.taskId) return "external";
  if (b.status === "running") return "running";
  return b.taskBlocked ? "blocked" : "planned";
}

/** "lab-server / GPU 0" -> "GPU 0" (the part after the last slash). */
export function shortGpuName(name) {
  return name.split(" / ").pop();
}

export function bookingTitle(b) {
  return b.taskId ? b.taskTitle : b.label;
}

const pad = (n) => String(n).padStart(2, "0");

export function parseTime(s) {
  const [date, time] = s.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [h, mi] = time.split(":").map(Number);
  return new Date(y, m - 1, d, h, mi);
}

export function toTimeString(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function startOfDay(d) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

export function addMinutes(d, minutes) {
  return new Date(d.getTime() + minutes * 60000);
}

export function sameDay(a, b) {
  return startOfDay(a).getTime() === startOfDay(b).getTime();
}

/** Now, rounded up to the next half hour. */
export function nextHalfHour(now = new Date()) {
  const d = new Date(now);
  d.setSeconds(0, 0);
  const m = d.getMinutes();
  d.setMinutes(m === 0 || m === 30 ? m : m < 30 ? 30 : 60);
  return d;
}

/*
 * Bookings are plans for the future (the server refuses the rest, see gpu.py):
 * a new or moved booking starts from now on, and an end time is later than now.
 */

/** Earliest start for a new or moved booking: now, rounded up to the half-hour grid. */
export const earliestStart = (now = new Date()) => nextHalfHour(now);

/** Earliest end a booking can be given: later than now, on the half-hour grid. */
export const earliestEnd = (now = new Date()) => nextHalfHour(addMinutes(now, 1));

/** Why these times can't be saved because they are in the past, or null. */
export function pastProblem(startAt, endAt, { startChanged = true, now = new Date() } = {}) {
  const current = toTimeString(now);
  if (startChanged && startAt < current) return "Starts in the past. Pick a start time from now on.";
  if (endAt <= current) return "Ends in the past. Pick an end time later than now.";
  return null;
}

function dayLabel(d, today) {
  if (sameDay(d, today)) return "Today";
  if (sameDay(d, addMinutes(startOfDay(today), 24 * 60))) return "Tomorrow";
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

const clock = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** "Today 14:00–20:00", "11/17 22:00 – 11/18 06:00"; an end at midnight shows as 24:00. */
export function formatRange(startAt, endAt, today = new Date()) {
  const s = parseTime(startAt);
  const e = parseTime(endAt);
  const endsAtMidnight = e.getHours() === 0 && e.getMinutes() === 0;
  if (sameDay(s, e) || (endsAtMidnight && sameDay(s, addMinutes(e, -1)))) {
    return `${dayLabel(s, today)} ${clock(s)}–${sameDay(s, e) ? clock(e) : "24:00"}`;
  }
  return `${dayLabel(s, today)} ${clock(s)} – ${dayLabel(e, today)} ${clock(e)}`;
}

/** Bookings on this GPU that block [startAt, endAt) (half-open, like the server). */
export function findConflicts(bookings, gpuId, startAt, endAt, excludeId = null) {
  return bookings.filter(
    (b) =>
      b.gpuId === gpuId &&
      b.id !== excludeId &&
      ACTIVE_BOOKING.has(b.status) &&
      b.startAt < endAt &&
      startAt < b.endAt,
  );
}

/** Earliest start >= from on this GPU where `minutes` fit without overlap. */
export function earliestFree(bookings, gpuId, from, minutes) {
  let start = from.getTime();
  const busy = bookings
    .filter((b) => b.gpuId === gpuId && ACTIVE_BOOKING.has(b.status))
    .map((b) => [parseTime(b.startAt).getTime(), parseTime(b.endAt).getTime()])
    .sort((a, b) => a[0] - b[0]);
  for (const [s, e] of busy) {
    if (e <= start) continue;
    if (s >= start + minutes * 60000) break;
    start = Math.max(start, e);
  }
  return new Date(start);
}

/** Earliest free slot across the given GPUs; ties go to the preferred GPU. */
export function earliestSlot(bookings, gpuIds, preferredId, from, minutes) {
  let best = null;
  for (const gpuId of gpuIds) {
    const start = earliestFree(bookings, gpuId, from, minutes);
    const better =
      !best ||
      start < best.start ||
      (start.getTime() === best.start.getTime() && gpuId === preferredId);
    if (better) best = { gpuId, start };
  }
  return best && {
    gpuId: best.gpuId,
    startAt: toTimeString(best.start),
    endAt: toTimeString(addMinutes(best.start, minutes)),
  };
}

/** 6 -> "6h", 2.5 -> "2.5h". */
export function formatHours(h) {
  const v = Math.round(h * 2) / 2;
  return `${Number.isInteger(v) ? v : v.toFixed(1)}h`;
}

/** GPU hours not covered by bookings yet, or null when the total is unknown. */
export function remainingHours(task) {
  if (task.gpuHours == null) return null;
  return Math.max(0, task.gpuHours - (task.bookedGpuHours || 0));
}

export const isAiEstimate = (task) => task.gpuHoursSource === "ai";

/** Minutes the task's whole GPU run takes on the GPUs it uses at once, or 0 when unknown. */
export function runMinutes(task) {
  return task.needsGpu && task.gpuHours ? (task.gpuHours / (task.gpuCount || 1)) * 60 : 0;
}

/** Minutes for a new booking (one GPU) of this task: its share of what is left, else the default. */
export function bookingMinutesFor(task, fallback) {
  const left = task ? remainingHours(task) : null;
  if (!left) return fallback;
  return Math.min(14 * 24 * 60, Math.max(30, Math.ceil((left / (task.gpuCount || 1)) * 2) * 30));
}

/** Active GPUs with enough memory for the task (unknown size counts, like the server). */
export function eligibleGpus(gpus, task) {
  return gpus.filter((g) => g.active && (!task?.gpuMemoryGb || g.memoryGb == null || g.memoryGb >= task.gpuMemoryGb));
}

/**
 * The slot suggested for the next booking of a task: { gpuId, startAt, endAt }.
 * A run on several GPUs gets the same time on each; otherwise it continues
 * after the task's last booking, or starts at the task's planned start, so the
 * booking matches the Timeline whenever that time is free.
 */
export function suggestSlot(task, { gpus, bookings }, fallback, now = new Date()) {
  const usable = eligibleGpus(gpus, task);
  const ids = (usable.length ? usable : gpus.filter((g) => g.active)).map((g) => g.id);
  const own = bookings
    .filter((b) => task && b.taskId === task.id && ACTIVE_BOOKING.has(b.status))
    .sort((a, b) => (a.endAt < b.endAt ? 1 : -1));
  const last = own[0];
  let from = nextHalfHour(now);
  if (last) {
    const together = own.filter((b) => b.startAt === last.startAt && b.endAt === last.endAt);
    if (together.length < (task.gpuCount || 1) && parseTime(last.startAt) >= from) {
      const other = ids.find((id) => findConflicts(bookings, id, last.startAt, last.endAt).length === 0);
      if (other) return { gpuId: other, startAt: last.startAt, endAt: last.endAt };
    }
    if (parseTime(last.endAt) > from) from = parseTime(last.endAt);
  } else if (task?.plannedStart && parseTime(task.plannedStart) > from) {
    from = parseTime(task.plannedStart);
  }
  const preferred = last && ids.includes(last.gpuId) ? last.gpuId : ids[0];
  return earliestSlot(bookings, ids, preferred, from, bookingMinutesFor(task, fallback));
}

/** "Needs a GPU · ~6h · AI estimate", "Needs a GPU · 4h left of 10h", … */
function needText(task) {
  const ai = isAiEstimate(task);
  const suffix = ai ? " · AI estimate" : "";
  if (task.gpuHours == null) return `Needs a GPU · time unknown${suffix}`;
  const left = remainingHours(task);
  if (task.bookedGpuHours > 0) return `Needs a GPU · ${formatHours(left)} left of ${formatHours(task.gpuHours)}${suffix}`;
  return `Needs a GPU · ${ai ? "~" : ""}${formatHours(task.gpuHours)}${suffix}`;
}

/** The text on a card's GPU band, or null when the card has none. */
export function cardBand(task) {
  const open = task.status !== "done";
  if (open && task.gpuEstimate?.status === "pending") return { kind: "estimating", text: "Estimating GPU need…" };
  const b = task.gpuBooking;
  if (b && ACTIVE_BOOKING.has(b.status)) {
    const kind = bookingKind(b);
    const gpu = shortGpuName(b.gpuName);
    if (kind === "running") return { kind, text: `${gpu} · Running · ${formatRange(b.startAt, b.endAt)}` };
    const text = `${gpu} · ${formatRange(b.startAt, b.endAt)}`;
    return { kind, text: kind === "blocked" ? `${text} · can't start yet` : text };
  }
  if (open && task.needsGpu && remainingHours(task) !== 0) {
    return { kind: isAiEstimate(task) ? "need ai" : "need", text: needText(task) };
  }
  if (b) return { kind: "done", text: `${shortGpuName(b.gpuName)} · Finished` };
  if (open && task.gpuEstimate?.status === "failed" && !task.needsGpu) {
    return { kind: "need", text: "GPU unknown · AI estimate failed" };
  }
  return null;
}
