// Live use of the server machine's GPUs (GET /api/gpus/local, read with nvidia-smi).
// Shown on the GPU schedule next to the bookings; it never creates or moves a booking.

/** "NVIDIA GeForce RTX 4090" -> "RTX 4090". */
export function shortModel(model) {
  if (!model) return null;
  return model.replace(/^NVIDIA\s+/i, "").replace(/^GeForce\s+/i, "").trim() || model;
}

/** 20100 -> "19.6 GB", 512 -> "0.5 GB". */
export function formatMb(mb) {
  if (mb == null) return null;
  const gb = mb / 1024;
  return `${gb >= 100 ? Math.round(gb) : Math.round(gb * 10) / 10} GB`;
}

/** {boardGpuId: live GPU} for the GPUs that are on the board. */
export function liveByBoardGpu(local) {
  const map = new Map();
  for (const g of local?.gpus ?? []) if (g.boardGpuId) map.set(g.boardGpuId, g);
  return map;
}

/** Live GPUs of the server machine that are not on the board yet. */
export function missingFromBoard(local) {
  return (local?.gpus ?? []).filter((g) => !g.boardGpuId);
}

/**
 * State of one live GPU for its row on the schedule, compared with the booking
 * that covers the current time (if any):
 * "unbooked"    = in use, but no booking covers now (someone didn't book),
 * "notStarted"  = in use during a booking that is still only planned (press Start job),
 * "busy"        = in use during a running booking (as it should be),
 * "idleRunning" = a booking is marked running, but the GPU is idle (finished or crashed?),
 * "idle"        = not in use.
 */
export function liveState(g) {
  if (!g) return "idle";
  const status = g.booking?.status;
  if (!g.busy) return status === "running" ? "idleRunning" : "idle";
  if (!g.booking) return "unbooked";
  return status === "planned" ? "notStarted" : "busy";
}

const STATE_HINT = {
  unbooked: "In use · not booked",
  notStarted: "In use · booking not started",
  idleRunning: "Idle · job marked running",
};

/** Text under the GPU's name: a warning when use and bookings disagree, else the summary. */
export function liveLabel(g) {
  return STATE_HINT[liveState(g)] ?? liveSummary(g);
}

/** "In use · 97% · 19.6 / 24 GB", "Idle · 0 / 24 GB". Fields nvidia-smi can't read are left out. */
export function liveSummary(g) {
  const head = g.busy ? "In use" : "Idle";
  const util = g.utilization != null ? `${g.utilization}%` : null;
  const total = formatMb(g.memoryTotalMb);
  const used = g.memoryUsedMb != null ? formatMb(g.memoryUsedMb).replace(" GB", "") : null;
  const mem = total ? (used != null ? `${used} / ${total}` : total) : null;
  return [head, util, mem].filter(Boolean).join(" · ");
}

/** Tooltip: what runs on the GPU and whether it is booked. */
export function liveDetail(g) {
  const lines = [`${g.name}${g.model ? ` (${g.model})` : ""}`, liveSummary(g)];
  for (const p of g.processes ?? []) {
    lines.push(`${p.name} (PID ${p.pid})${p.memoryMb != null ? ` · ${formatMb(p.memoryMb)}` : ""}`);
  }
  const state = liveState(g);
  const booked = g.booking ? g.booking.taskTitle || g.booking.label : null;
  if (state === "unbooked") lines.push("No booking covers this time.");
  if (state === "notStarted") lines.push(`Booked for “${booked}”, still planned: press Start job if this is that job.`);
  if (state === "busy") lines.push(`Running: ${booked}`);
  if (state === "idleRunning") lines.push(`“${booked}” is marked running, but the GPU is idle. Mark it finished if it is done.`);
  if (g.busySince) lines.push(`In use since at least ${g.busySince.replace("T", " ")}`);
  return lines.join("\n");
}
