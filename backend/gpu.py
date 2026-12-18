"""GPU list and GPU bookings for the shared board.

Rules (deterministic, no AI):
- Two bookings on the same GPU may not overlap while they are planned or
  running. Times are half-open [start, end): one booking may end at 14:00 and
  the next start at 14:00.
- A job may only start (planned -> running) once the linked task's
  prerequisites are all completed. Booking ahead of that is allowed.
- A task may have several bookings (its total GPU hours split into runs).
- A planned booking can move (time and GPU) and change length; a running one
  can only change its end time; a finished one stays as it is.
- Bookings are plans for the future: a new or moved booking can't start
  before now, and a changed end time must be later than now.
- A GPU with planned or running bookings cannot be deleted, only deactivated.
  A deactivated GPU keeps its bookings but takes no new ones.
- The Timeline checks that tasks planned at the same time have enough GPU
  time together (schedule.py, using schedule_resources()); bookings of other
  work take GPU time away.
- A task's planned time and its bookings stay in step (cover_task(),
  follow_task()): a scheduled task always covers its planned and running
  bookings. Moving or resizing a booking moves the task's start and end along
  by the same amount (if the schedule rules don't allow that, the task is only
  stretched to cover the booking, or stays when it already does). A first
  booking outside the task's time stretches the task, or moves it there when
  the two don't touch; a task in the Task Pool with an owner gets the
  booking's time. Moving a task on the Timeline (same length, new start) moves its
  planned bookings by the same amount. If the other side can't follow (a
  schedule conflict, an overlap, the past, a running job left outside), the
  whole change is refused and nothing is saved. A task without planned time
  keeps its bookings as they are.

The server machine's own GPUs are read with nvidia-smi: they are added at
start-up (sync_local_gpus(), also "Detect GPUs"), and while they are on the
board the schedule shows only them (shown_gpu_ids()); without local GPUs the
board's default GPUs are shown. Model and memory come from nvidia-smi, GET /api/gpus/local reports their live use, and
hardware_summary() tells the AI estimate prompts how many GPUs the team has
and how much memory each has. Live use never creates or moves a booking.

Times are local wall-clock strings "YYYY-MM-DDTHH:MM" (the lab's time zone),
which sort and compare correctly as plain strings.
"""
import ntpath
import re
import shutil
import socket
import subprocess
import threading
import uuid
from datetime import datetime, timedelta

from flask import current_app, has_app_context, jsonify, request

import schedule

TIME_FORMAT = "%Y-%m-%dT%H:%M"
ACTIVE_STATUSES = ("planned", "running")
MAX_BOOKING = timedelta(days=14)
MAX_NAME = 80
MAX_MEMORY_GB = 4096

DEFAULT_GPU = ("gpu-0", "GPU 0")


class GpuError(Exception):
    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra

    def response(self):
        return jsonify(error=self.message, **self.extra), self.status


def seed_default_gpu(conn, ts):
    """Give a fresh board one GPU so the schedule is never empty (once per database)."""
    if conn.execute("SELECT 1 FROM meta WHERE key = 'gpus_seeded'").fetchone():
        return
    if conn.execute("SELECT 1 FROM gpus").fetchone() is None:
        conn.execute(
            "INSERT OR IGNORE INTO gpus (id, name, memory_gb, active, position) VALUES (?, ?, NULL, 1, 0)",
            DEFAULT_GPU,
        )
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('gpus_seeded', ?)", (ts,))


def current_time():
    """Now, as the booking rules see it (the tests replace this with a fixed time)."""
    return datetime.now()


def now_minute():
    return current_time().strftime(TIME_FORMAT)


def check_not_past(start, end, start_changed=True):
    """Bookings are plans: a new or moved booking can't start before now, and
    no planned or running booking can be set to end before now."""
    now = now_minute()
    if start_changed and start < now:
        raise GpuError(
            f"A booking can't start in the past. It is now {now.replace('T', ' ')}; "
            "pick a start time from now on.",
            code="past",
        )
    if end <= now:
        raise GpuError(
            f"The end time has already passed (it is now {now.replace('T', ' ')}). "
            "Pick an end time later than now, or mark a running job finished.",
            code="past",
        )


def parse_time(value, field):
    if not isinstance(value, str) or not value.strip():
        raise GpuError(f"{field} is required.")
    try:
        t = datetime.fromisoformat(value.strip())
    except ValueError:
        raise GpuError(f"{field} must look like 2026-11-16T14:00.") from None
    if t.tzinfo is not None:
        raise GpuError(f"{field} must be a local time without a time zone.")
    return t.replace(second=0, microsecond=0).strftime(TIME_FORMAT)


def fmt_range(start, end):
    """2026-11-16 14:00–20:00, or with both dates when it crosses midnight."""
    s, e = start.replace("T", " "), end.replace("T", " ")
    return f"{s}–{e[11:]}" if s[:10] == e[:10] else f"{s} – {e}"


def clean_name(value):
    if not isinstance(value, str) or not value.strip():
        raise GpuError("Enter a GPU name.")
    name = " ".join(value.split())
    if len(name) > MAX_NAME:
        raise GpuError(f"The GPU name is too long (max {MAX_NAME} characters).")
    return name


def clean_memory(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        raise GpuError("Memory must be a whole number of GB.")
    value = int(value)
    if not 1 <= value <= MAX_MEMORY_GB:
        raise GpuError(f"Memory must be between 1 and {MAX_MEMORY_GB} GB.")
    return value


BOOKING_SELECT = """
    SELECT b.*, g.name AS gpu_name, t.title AS task_title, t.status AS task_status,
           m.name AS assignee_name
    FROM gpu_bookings b
    JOIN gpus g ON g.id = b.gpu_id
    LEFT JOIN tasks t ON t.id = b.task_id
    LEFT JOIN members m ON m.id = t.assignee_id
"""


def unfinished_prerequisites(conn, task_id):
    return conn.execute(
        """SELECT p.title FROM task_dependencies d
           JOIN tasks p ON p.id = d.prerequisite_id
           WHERE d.task_id = ? AND p.status <> 'done'
           ORDER BY p.position""",
        (task_id,),
    ).fetchall()


def booking_owner(row):
    if row["task_id"] is None:
        return row["label"]
    who = row["assignee_name"] or "Task Pool"
    return f"“{row['task_title']}” ({who})"


def booking_json(row, blocked_ids):
    return {
        "id": row["id"],
        "gpuId": row["gpu_id"],
        "gpuName": row["gpu_name"],
        "taskId": row["task_id"],
        "taskTitle": row["task_title"],
        "assigneeName": row["assignee_name"],
        "label": row["label"],
        "startAt": row["start_at"],
        "endAt": row["end_at"],
        "status": row["status"],
        "taskBlocked": row["task_id"] in blocked_ids,
    }


def blocked_task_ids(conn):
    return {
        r["task_id"]
        for r in conn.execute(
            """SELECT DISTINCT d.task_id FROM task_dependencies d
               JOIN tasks p ON p.id = d.prerequisite_id WHERE p.status <> 'done'"""
        )
    }


def task_bookings(conn):
    """{task_id: the booking its card shows}: running, else the next planned, else the last done."""
    rank = {"running": 0, "planned": 1, "done": 2}
    chosen = {}
    blocked = blocked_task_ids(conn)
    for r in conn.execute(BOOKING_SELECT + " WHERE b.task_id IS NOT NULL ORDER BY b.start_at"):
        current = chosen.get(r["task_id"])
        if current is None or rank[r["status"]] < rank[current["status"]] or (
            r["status"] == current["status"] == "done"  # later done booking wins
        ):
            chosen[r["task_id"]] = r
    return {tid: booking_json(r, blocked) for tid, r in chosen.items()}


def booked_hours(conn):
    """{task_id: hours} over planned, running and finished bookings."""
    totals = {}
    for r in conn.execute(
        "SELECT task_id, start_at, end_at FROM gpu_bookings WHERE task_id IS NOT NULL "
        "AND status IN ('planned', 'running', 'done')"
    ):
        span = datetime.strptime(r["end_at"], TIME_FORMAT) - datetime.strptime(r["start_at"], TIME_FORMAT)
        totals[r["task_id"]] = totals.get(r["task_id"], 0) + span.total_seconds() / 3600
    return {tid: round(h, 2) for tid, h in totals.items()}


def done_hours(conn):
    """{task_id: hours} of finished bookings: GPU work that is already done."""
    totals = {}
    for r in conn.execute(
        "SELECT task_id, start_at, end_at FROM gpu_bookings WHERE task_id IS NOT NULL AND status = 'done'"
    ):
        span = datetime.strptime(r["end_at"], TIME_FORMAT) - datetime.strptime(r["start_at"], TIME_FORMAT)
        totals[r["task_id"]] = totals.get(r["task_id"], 0) + span.total_seconds() / 3600
    return totals


def _app_monitor():
    """The app's LocalGpuMonitor while serving a request, else None."""
    return current_app.config.get("GPU_MONITOR") if has_app_context() else None


def shown_gpu_ids(conn, monitor=None):
    """Board GPUs this server uses, or None for all of them.

    When nvidia-smi sees GPUs on this machine and they are on the board, only
    those are shown on the GPU schedule and used by the GPU rules; the other
    board GPUs (e.g. the default "lab-server" ones) are left out. A machine
    without GPUs (or with detection off) keeps every board GPU.
    """
    monitor = monitor or _app_monitor()
    if monitor is None:
        return None
    snap = monitor.snapshot()
    names = {g["name"] for g in snap["gpus"]} if snap["available"] else set()
    if not names:
        return None
    ids = {r["id"] for r in conn.execute("SELECT id, name FROM gpus") if r["name"] in names}
    return ids or None


def sync_local_gpus(conn, monitor):
    """Put this machine's GPUs (as nvidia-smi sees them) on the board. Commits.
    Returns the names added; nothing happens when no GPU is found."""
    snap = monitor.snapshot()
    if not snap["available"] or not snap["gpus"]:
        return []
    found = [
        (g["name"], round(g["memoryTotalMb"] / 1024) or None if g["memoryTotalMb"] else None, g["model"])
        for g in snap["gpus"]
    ]
    added, _ = add_found_gpus(conn, found)
    conn.commit()
    return added


def schedule_resources(conn):
    """What schedule.py's GPU rules need: active GPUs and planned or running bookings
    (only the GPUs of shown_gpu_ids())."""
    shown = shown_gpu_ids(conn)
    return {
        "gpus": [
            {"id": r["id"], "memory_gb": r["memory_gb"]}
            for r in conn.execute("SELECT id, memory_gb FROM gpus WHERE active = 1 ORDER BY position, id")
            if shown is None or r["id"] in shown
        ],
        "bookings": [
            dict(r)
            for r in conn.execute(
                "SELECT gpu_id, task_id, start_at, end_at FROM gpu_bookings WHERE status IN ('planned', 'running')"
            )
            if shown is None or r["gpu_id"] in shown
        ],
    }


def build_schedule(conn, can_detect_gpus=None):
    shown = shown_gpu_ids(conn)
    upcoming = {
        r["gpu_id"]: r["n"]
        for r in conn.execute(
            "SELECT gpu_id, COUNT(*) AS n FROM gpu_bookings WHERE status IN ('planned', 'running') GROUP BY gpu_id"
        )
    }
    gpus = [
        {
            "id": r["id"],
            "name": r["name"],
            "memoryGb": r["memory_gb"],
            "model": r["model"],
            "active": bool(r["active"]),
            "upcomingCount": upcoming.get(r["id"], 0),
        }
        for r in conn.execute("SELECT * FROM gpus ORDER BY position, id")
        if shown is None or r["id"] in shown
    ]
    blocked = blocked_task_ids(conn)
    bookings = [
        booking_json(r, blocked)
        for r in conn.execute(BOOKING_SELECT + " ORDER BY b.start_at, b.id")
        if shown is None or r["gpu_id"] in shown
    ]
    can_detect = (shutil.which("nvidia-smi") is not None) if can_detect_gpus is None else bool(can_detect_gpus)
    return {"gpus": gpus, "bookings": bookings, "canDetectGpus": can_detect}


def find_conflicts(conn, gpu_id, start, end, exclude_id=None):
    return conn.execute(
        BOOKING_SELECT
        + """ WHERE b.gpu_id = ? AND b.status IN ('planned', 'running')
              AND b.start_at < ? AND ? < b.end_at AND b.id <> ?
            ORDER BY b.start_at""",
        (gpu_id, end, start, exclude_id or ""),
    ).fetchall()


def check_slot(conn, gpu_id, start, end, exclude_id=None):
    if start >= end:
        raise GpuError("The end time must be after the start time.")
    if datetime.strptime(end, TIME_FORMAT) - datetime.strptime(start, TIME_FORMAT) > MAX_BOOKING:
        raise GpuError("A booking can be at most 14 days long.")
    conflicts = find_conflicts(conn, gpu_id, start, end, exclude_id)
    if conflicts:
        gpu_name = conflicts[0]["gpu_name"]
        listed = "; ".join(f"{booking_owner(c)}, {fmt_range(c['start_at'], c['end_at'])}" for c in conflicts)
        raise GpuError(
            f"This time overlaps another booking on {gpu_name}: {listed}.",
            409,
            code="overlap",
            conflicts=[c["id"] for c in conflicts],
        )


# ---------- keeping a task's planned time and its bookings in step ----------

SLOT = timedelta(minutes=schedule.SLOT_MINUTES)


def _t(text):
    return datetime.strptime(text, TIME_FORMAT)


def _grid(text, up):
    """A booking time on the Timeline's half-hour grid, rounded outwards."""
    t = _t(text)
    off = timedelta(minutes=t.minute % schedule.SLOT_MINUTES)
    if off:
        t = t - off + (SLOT if up else timedelta(0))
    return t.strftime(TIME_FORMAT)


def _active_span(conn, task_id, exclude_id=None):
    """(first start, last end) of the task's planned and running bookings, or None."""
    row = conn.execute(
        "SELECT MIN(start_at), MAX(end_at) FROM gpu_bookings WHERE task_id = ? AND status IN ('planned', 'running') "
        "AND id <> ?",
        (task_id, exclude_id or ""),
    ).fetchone()
    return (row[0], row[1]) if row[0] else None


def _grid_span(start, end):
    return _grid(start, up=False), _grid(end, up=True)


def _followed_range(old, before, span):
    """The task's new (start, end) after its GPU time went from `before` (None =
    it had no bookings) to `span`. All are (start, end) pairs on the grid."""
    if before is None:
        if span[0] < old[1] and old[0] < span[1]:
            return min(old[0], span[0]), max(old[1], span[1])
        # Booked at a completely different time: the task moves there, keeping its length.
        length = _t(old[1]) - _t(old[0])
        return span[0], max(span[1], (_t(span[0]) + length).strftime(TIME_FORMAT))
    # Both edges keep their distance to the GPU time (work before and after the
    # run), so a task that matched its GPU time exactly still does.
    lead = max(timedelta(0), _t(before[0]) - _t(old[0]))
    tail = max(timedelta(0), _t(old[1]) - _t(before[1]))
    return (_t(span[0]) - lead).strftime(TIME_FORMAT), (_t(span[1]) + tail).strftime(TIME_FORMAT)


def cover_task(conn, task_id, start, end, load_tasks, exclude_id=None):
    """Booking -> task: the task's planned time follows a booking that is
    created, moved or resized to `start`..`end` (`exclude_id` is the booking
    being changed, still stored with its old time). Returns a sentence about
    the change, or None.

    A changed booking moves the task's start and end along (_followed_range());
    one more booking next to existing ones only stretches it.
    When the schedule rules don't allow that, the task is only stretched to
    cover its bookings, or stays as it is when it already does. A task in the
    Task Pool gets the bookings' time when it has an owner (so it appears on
    the Timeline); without an owner it stays unscheduled. Raises GpuError
    (nothing written) when no allowed time covers the bookings.
    """
    task = conn.execute(
        "SELECT title, assignee_id, planned_start, planned_end FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    others = _active_span(conn, task_id, exclude_id)
    if others:
        start, end = min(start, others[0]), max(end, others[1])
    span = _grid_span(start, end)
    old = (task["planned_start"], task["planned_end"])
    if old[0] and old[1]:
        before = _active_span(conn, task_id)
        stretched = (min(old[0], span[0]), max(old[1], span[1]))
        if before and exclude_id is None:
            options = [stretched]  # one more booking: the others did not move
        else:
            options = [_followed_range(old, before and _grid_span(*before), span), stretched]
    elif task["assignee_id"]:
        options = [span]
    else:
        return None

    problem = None
    for new in options:
        if new == old:
            return None
        what = f"“{task['title']}” would run {fmt_range(*new)} on the Timeline"
        try:
            result = schedule.check_change(load_tasks(conn), task_id, planned_start=new[0], planned_end=new[1],
                                           resources=schedule_resources(conn), now=current_time())
        except schedule.ScheduleError as err:
            problem = problem or GpuError(f"Not saved. {what}, but: {err}", 409, code="schedule_conflict")
            continue
        if not result["errors"]:
            conn.execute("UPDATE tasks SET planned_start = ?, planned_end = ? WHERE id = ?", (*new, task_id))
            return f"“{task['title']}” now runs {fmt_range(*new)} on the Timeline, to match its GPU time."
        problem = problem or GpuError(
            f"Not saved. To follow this booking, {what}, but: " + " ".join(i["message"] for i in result["errors"]),
            409,
            code="schedule_conflict",
            conflicts=result["errors"],
        )
    raise problem


def follow_task(conn, task_id, title, old, new):
    """Task -> bookings: after the task's planned time changed from `old` to
    `new` ((start, end) pairs, None when unscheduled), move its bookings along.

    Moving a scheduled task (same length, new start) moves its planned
    bookings by the same amount. If the old time did not cover them (saved
    before the two were kept in step), the first one starts with the task
    instead, so moving the task lines them up. Afterwards every planned or running booking
    must lie inside the new planned time. Returns how many bookings moved;
    raises GpuError, and the caller rolls back, when they can't follow.
    """
    if not (new[0] and new[1]):
        return 0  # cleared: the bookings stay where they are
    moved = 0
    was = {}  # {booking id: (start, end) before it moved}
    if old[0] and old[1]:
        delta = _t(new[0]) - _t(old[0])
        if delta and _t(new[1]) - _t(new[0]) == _t(old[1]) - _t(old[0]):
            planned = conn.execute(
                "SELECT id, start_at, end_at FROM gpu_bookings WHERE task_id = ? AND status = 'planned'", (task_id,)
            ).fetchall()
            span = _active_span(conn, task_id)
            if planned and not (old[0] <= span[0] and span[1] <= old[1]):
                delta = _t(new[0]) - _t(_grid(min(b["start_at"] for b in planned), up=False))
            was = {b["id"]: (b["start_at"], b["end_at"]) for b in planned}
            for b in planned:
                conn.execute(
                    "UPDATE gpu_bookings SET start_at = ?, end_at = ? WHERE id = ?",
                    ((_t(b["start_at"]) + delta).strftime(TIME_FORMAT),
                     (_t(b["end_at"]) + delta).strftime(TIME_FORMAT), b["id"]),
                )
            for b in conn.execute(BOOKING_SELECT + " WHERE b.task_id = ? AND b.status = 'planned'", (task_id,)):
                where = f"its GPU booking would move to {fmt_range(b['start_at'], b['end_at'])} on {b['gpu_name']}"
                try:
                    check_not_past(b["start_at"], b["end_at"])
                except GpuError as err:
                    raise GpuError(f"Moving “{title}” moves its GPU bookings too, but {where}, "
                                   f"which is in the past. {err.message}", 409, code="past") from None
                clash = find_conflicts(conn, b["gpu_id"], b["start_at"], b["end_at"], exclude_id=b["id"])
                if clash:
                    listed = "; ".join(f"{booking_owner(c)}, {fmt_range(c['start_at'], c['end_at'])}" for c in clash)
                    raise GpuError(f"Moving “{title}” moves its GPU bookings too, but {where}, "
                                   f"which overlaps {listed}. Pick another time, or move that booking first.",
                                   409, code="overlap", conflicts=[c["id"] for c in clash])
            moved = len(planned)
    outside = conn.execute(
        BOOKING_SELECT + """ WHERE b.task_id = ? AND b.status IN ('planned', 'running')
                             AND (b.start_at < ? OR b.end_at > ?) ORDER BY b.start_at""",
        (task_id, new[0], new[1]),
    ).fetchall()
    if outside:
        listed = "; ".join(
            f"{'a running job' if b['status'] == 'running' else 'a booking'} on {b['gpu_name']}, "
            + (f"now {fmt_range(*was[b['id']])}, which would move to " if b["id"] in was else "")
            + fmt_range(b["start_at"], b["end_at"]) for b in outside
        )
        raise GpuError(
            f"“{title}” would no longer cover its GPU time ({listed}). Plan it to include that time, "
            "or move or cancel the booking on the GPU schedule first.",
            409,
            code="outside_bookings",
        )
    return moved


def get_gpu(conn, gpu_id):
    row = conn.execute("SELECT * FROM gpus WHERE id = ?", (gpu_id,)).fetchone()
    if row is None:
        raise GpuError("Unknown GPU.", 404)
    return row


def get_booking(conn, booking_id):
    row = conn.execute(BOOKING_SELECT + " WHERE b.id = ?", (booking_id,)).fetchone()
    if row is None:
        raise GpuError("Booking not found.", 404)
    return row


def active_gpu_count(conn):
    return conn.execute("SELECT COUNT(*) FROM gpus WHERE active = 1").fetchone()[0]


def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def local_gpu_name(host, index):
    """Board name of a GPU on the server machine, e.g. "lab-server / GPU 0"."""
    return f"{host} / GPU {index}"


def _number(text):
    return float(text) if re.fullmatch(r"\d+(\.\d+)?", text or "") else None


def _run_nvidia_smi(args, run):
    exe = shutil.which("nvidia-smi")
    if exe is None:
        raise GpuError("nvidia-smi was not found on this machine. Add the GPUs by hand instead.", 404,
                       code="no_nvidia_smi")
    try:
        return run([exe, *args], capture_output=True, text=True, timeout=10, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        raise GpuError("nvidia-smi could not list the GPUs on this machine.", 502, code="detect_failed") from None


def query_local_gpus(run=subprocess.run):
    """Live state of every NVIDIA GPU on this machine, from nvidia-smi.

    [{"index", "uuid", "model", "memoryTotalMb", "memoryUsedMb", "utilization",
      "processes": [{"pid", "name", "memoryMb"}]}]. GpuError if nvidia-smi is
    missing or fails. Fields nvidia-smi reports as [N/A] (common on Windows
    laptops) become None.
    """
    out = _run_nvidia_smi(
        ["--query-gpu=index,uuid,name,memory.total,memory.used,utilization.gpu",
         "--format=csv,noheader,nounits"],
        run,
    )
    gpus, by_uuid = [], {}
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6 or not parts[0].isdigit():
            continue
        total, used, util = (_number(p) for p in parts[3:6])
        gpu = {
            "index": int(parts[0]),
            "uuid": parts[1],
            "model": parts[2][:MAX_NAME] or None,
            "memoryTotalMb": int(total) if total else None,
            "memoryUsedMb": int(used) if used is not None else None,
            "utilization": int(util) if util is not None else None,
            "processes": [],
        }
        gpus.append(gpu)
        by_uuid[gpu["uuid"]] = gpu
    try:
        apps = _run_nvidia_smi(
            ["--query-compute-apps=gpu_uuid,pid,process_name,used_memory", "--format=csv,noheader,nounits"],
            run,
        )
    except GpuError:
        apps = ""  # the GPU list is still useful without the process list
    for line in apps.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4 or parts[0] not in by_uuid or not parts[1].isdigit():
            continue
        mem = _number(parts[3])
        by_uuid[parts[0]]["processes"].append({
            "pid": int(parts[1]),
            # Only the program's file name, never its full path.
            "name": ntpath.basename(parts[2])[:MAX_NAME] or "unknown",
            "memoryMb": int(mem) if mem is not None else None,
        })
    return gpus


def no_local_gpus():
    """Query used when local GPU detection is turned off (BOARD_LOCAL_GPUS=0, the tests)."""
    raise GpuError("Reading this machine's GPUs is turned off.", 404, code="disabled")


def detect_local_gpus():
    """[(name, memory_gb, model)] from nvidia-smi on this machine; GpuError if unavailable."""
    host = socket.gethostname()
    return [
        (
            local_gpu_name(host, g["index"]),
            round(g["memoryTotalMb"] / 1024) or None if g["memoryTotalMb"] else None,
            g["model"],
        )
        for g in query_local_gpus()
    ]


# ---------- live use of the server machine's GPUs ----------

BUSY_UTILIZATION = 10  # percent; below this an idle desktop GPU often still shows a few percent
LOCAL_CACHE_SECONDS = 3  # every open GPU schedule polls; nvidia-smi runs at most this often


def is_busy(g):
    """A GPU is in use when a compute process runs on it or it is clearly working."""
    return bool(g["processes"]) or (g["utilization"] or 0) >= BUSY_UTILIZATION


class LocalGpuMonitor:
    """Caches nvidia-smi and remembers since when each GPU has been busy.

    "busySince" is the first poll that saw the GPU busy, so it is only as
    accurate as the polling: the server cannot know when a job started before
    anyone looked.
    """

    def __init__(self, query=query_local_gpus, clock=datetime.now, host=None):
        self._query = query
        self._clock = clock
        self._host = host or socket.gethostname()
        self._lock = threading.Lock()
        self._cached = None  # (taken_at, result)
        self._busy_since = {}

    @property
    def host(self):
        return self._host

    def snapshot(self):
        """{"available", "host", "checkedAt", "gpus", "error", "code"} (cached a few seconds)."""
        with self._lock:
            now = self._clock()
            if self._cached and (now - self._cached[0]).total_seconds() < LOCAL_CACHE_SECONDS:
                return self._cached[1]
            checked = now.strftime(TIME_FORMAT)
            try:
                gpus = self._query()
                error = code = None
            except GpuError as e:
                gpus, error, code = [], e.message, e.extra.get("code")
            busy_now = {}
            for g in gpus:
                g["name"] = local_gpu_name(self._host, g["index"])
                g["busy"] = is_busy(g)
                if g["busy"]:
                    busy_now[g["uuid"]] = self._busy_since.get(g["uuid"], checked)
                g["busySince"] = busy_now.get(g["uuid"])
            self._busy_since = busy_now
            result = {
                "available": error is None,
                "host": self._host,
                "checkedAt": checked,
                "gpus": gpus,
                "error": error,
                "code": code,
            }
            self._cached = (now, result)
            return result


def local_status(conn, monitor):
    """The monitor's snapshot, with each GPU linked to its board GPU and bookings.

    "boardGpuId": the board GPU with the same name (as "Detect GPUs" names them).
    "booking": the planned or running booking on that GPU right now, if any; a
    busy GPU without one is someone using it without booking.
    """
    snap = monitor.snapshot()
    board = {r["name"]: r for r in conn.execute("SELECT id, name, active FROM gpus")}
    now = datetime.now().strftime(TIME_FORMAT)
    blocked = blocked_task_ids(conn)
    gpus = []
    for g in snap["gpus"]:
        row = board.get(g["name"])
        current = None
        if row is not None:
            hit = conn.execute(
                BOOKING_SELECT + """ WHERE b.gpu_id = ? AND b.status IN ('planned', 'running')
                                     AND b.start_at <= ? AND ? < b.end_at
                                   ORDER BY b.status = 'running' DESC LIMIT 1""",
                (row["id"], now, now),
            ).fetchone()
            current = booking_json(hit, blocked) if hit else None
        public = {k: v for k, v in g.items() if k != "uuid"}
        gpus.append({**public, "boardGpuId": row["id"] if row else None, "booking": current})
    return {**snap, "gpus": gpus, "now": now}


def hardware_summary(conn, monitor=None):
    """One line describing the team's GPUs for the AI estimate prompts, or None.

    Uses the active GPUs on the board (what the team can book). When none of
    them has a known model or memory (e.g. only the placeholder "GPU 0"), the
    server machine's own GPUs are used instead, if nvidia-smi can see them.
    """
    shown = shown_gpu_ids(conn, monitor)
    rows = conn.execute("SELECT id, model, memory_gb FROM gpus WHERE active = 1 ORDER BY position, id").fetchall()
    specs = [(r["model"], r["memory_gb"]) for r in rows if shown is None or r["id"] in shown]
    source = "booked on the team board"
    if not any(model or mem for model, mem in specs) and monitor is not None:
        snap = monitor.snapshot()
        if snap["available"] and snap["gpus"]:
            specs = [
                (g["model"], round(g["memoryTotalMb"] / 1024) if g["memoryTotalMb"] else None)
                for g in snap["gpus"]
            ]
            source = "on the server machine"
    if not specs:
        return None
    groups = {}
    for spec in specs:
        groups[spec] = groups.get(spec, 0) + 1
    parts = []
    for (model, mem), n in groups.items():
        memory = f"{mem} GB memory each" if n > 1 and mem else f"{mem} GB memory" if mem else "memory unknown"
        parts.append(f"{n} × {model or 'unknown model'} ({memory})")
    total = len(specs)
    return f"{total} GPU{'s' if total != 1 else ''} {source}: " + "; ".join(parts)


def add_found_gpus(conn, found):
    """Put detected GPUs [(name, memory_gb, model)] on the board: new ones are
    added, ones already there get their memory and model refreshed. No commit.
    Returns (added names, updated names)."""
    taken = {r["name"] for r in conn.execute("SELECT name FROM gpus")}
    pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM gpus").fetchone()[0]
    added, updated = [], []
    # The placeholder "GPU 0" a fresh board starts with stands for "a GPU we haven't
    # described yet": the first detected GPU takes its place instead of adding a
    # second row, as long as nobody renamed, described or booked it.
    placeholder = conn.execute(
        """SELECT id FROM gpus g WHERE id = ? AND name = ? AND memory_gb IS NULL AND model IS NULL
           AND NOT EXISTS (SELECT 1 FROM gpu_bookings b WHERE b.gpu_id = g.id)""",
        DEFAULT_GPU,
    ).fetchone()
    for name, mem, *rest in found:
        model = rest[0] if rest else None
        if name not in taken and placeholder is not None:
            conn.execute(
                "UPDATE gpus SET name = ?, memory_gb = ?, model = ?, active = 1 WHERE id = ?",
                (name, mem, model, placeholder["id"]),
            )
            placeholder = None
            taken.add(name)
            added.append(name)
            continue
        if name in taken:
            # Already on the board: refresh what the hardware reports.
            cur = conn.execute(
                "UPDATE gpus SET memory_gb = COALESCE(?, memory_gb), model = COALESCE(?, model) "
                "WHERE name = ? AND (memory_gb IS NOT COALESCE(?, memory_gb) "
                "OR model IS NOT COALESCE(?, model))",
                (mem, model, name, mem, model),
            )
            if cur.rowcount:
                updated.append(name)
            continue
        conn.execute(
            "INSERT INTO gpus (id, name, memory_gb, model, active, position) VALUES (?, ?, ?, ?, 1, ?)",
            (new_id("gpu"), name, mem, model, pos + len(added)),
        )
        added.append(name)
    return added, updated


def register_gpu_routes(app, db, build_board, now_iso, detector=detect_local_gpus, monitor=None, load_tasks=None,
                        can_detect=None):
    """GPU list + booking endpoints. Every write returns the fresh schedule.

    `load_tasks(conn)` gives the board's tasks in schedule.py's form; with it,
    a task's booking keeps the task's planned time in step (cover_task()).
    """
    monitor = monitor or LocalGpuMonitor()
    app.config["GPU_MONITOR"] = monitor
    if can_detect is None:
        if detector is detect_local_gpus:
            can_detect = lambda: shutil.which("nvidia-smi") is not None
        else:
            can_detect = lambda: True

    def handle(fn):
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except GpuError as e:
                db().rollback()
                return e.response()

        wrapper.__name__ = fn.__name__
        return wrapper

    def schedule_response(**extra):
        conn = db()
        return jsonify(
            schedule=build_schedule(conn, can_detect_gpus=can_detect()),
            board=build_board(conn),
            **extra,
        )

    @app.get("/api/gpus")
    def get_schedule():
        return jsonify(build_schedule(db(), can_detect_gpus=can_detect()))

    @app.get("/api/gpus/local")
    def get_local_gpus():
        """Live use of the server machine's GPUs (nvidia-smi), linked to the board's GPUs."""
        return jsonify(local_status(db(), monitor))

    # ---------- GPU list ----------

    @app.post("/api/gpus")
    @handle
    def create_gpu():
        body = request.get_json(silent=True) or {}
        conn = db()
        name = clean_name(body.get("name"))
        if conn.execute("SELECT 1 FROM gpus WHERE name = ?", (name,)).fetchone():
            raise GpuError(f"A GPU named “{name}” already exists.", 409)
        pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM gpus").fetchone()[0]
        conn.execute(
            "INSERT INTO gpus (id, name, memory_gb, active, position) VALUES (?, ?, ?, 1, ?)",
            (new_id("gpu"), name, clean_memory(body.get("memoryGb")), pos),
        )
        conn.commit()
        return schedule_response()

    @app.post("/api/gpus/detect")
    @handle
    def detect_gpus():
        conn = db()
        found = detector()
        added, updated = add_found_gpus(conn, found)
        conn.commit()
        return schedule_response(found=len(found), added=added, updated=updated)

    @app.patch("/api/gpus/<gpu_id>")
    @handle
    def update_gpu(gpu_id):
        conn = db()
        gpu = get_gpu(conn, gpu_id)
        body = request.get_json(silent=True) or {}
        updates = {}
        if "name" in body:
            name = clean_name(body["name"])
            if conn.execute("SELECT 1 FROM gpus WHERE name = ? AND id <> ?", (name, gpu_id)).fetchone():
                raise GpuError(f"A GPU named “{name}” already exists.", 409)
            updates["name"] = name
        if "memoryGb" in body:
            updates["memory_gb"] = clean_memory(body["memoryGb"])
        if "active" in body:
            if not isinstance(body["active"], bool):
                raise GpuError("active must be true or false.")
            if not body["active"] and gpu["active"] and active_gpu_count(conn) <= 1:
                raise GpuError("Keep at least one active GPU.", 409)
            updates["active"] = int(body["active"])
        if not updates:
            raise GpuError("Nothing to update.")
        cols = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE gpus SET {cols} WHERE id = ?", (*updates.values(), gpu_id))
        conn.commit()
        return schedule_response()

    @app.delete("/api/gpus/<gpu_id>")
    @handle
    def delete_gpu(gpu_id):
        conn = db()
        gpu = get_gpu(conn, gpu_id)
        upcoming = conn.execute(
            "SELECT COUNT(*) FROM gpu_bookings WHERE gpu_id = ? AND status IN ('planned', 'running')",
            (gpu_id,),
        ).fetchone()[0]
        if upcoming:
            raise GpuError(
                f"“{gpu['name']}” still has {upcoming} planned or running "
                f"booking{'s' if upcoming != 1 else ''}. Cancel or finish them first, or deactivate the GPU instead.",
                409,
            )
        if gpu["active"] and active_gpu_count(conn) <= 1:
            raise GpuError("Keep at least one active GPU.", 409)
        conn.execute("DELETE FROM gpu_bookings WHERE gpu_id = ?", (gpu_id,))
        conn.execute("DELETE FROM gpus WHERE id = ?", (gpu_id,))
        conn.commit()
        return schedule_response()

    # ---------- bookings ----------

    @app.post("/api/gpu-bookings")
    @handle
    def create_booking():
        body = request.get_json(silent=True) or {}
        conn = db()
        gpu = get_gpu(conn, body.get("gpuId"))
        if not gpu["active"]:
            raise GpuError(f"“{gpu['name']}” is deactivated and takes no new bookings.", 409)
        start = parse_time(body.get("startAt"), "Start time")
        end = parse_time(body.get("endAt"), "End time")

        task_id, label, warning = body.get("taskId"), None, None
        if task_id:
            task = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if task is None:
                raise GpuError("Task not found.", 404)
            if task["status"] == "done":
                raise GpuError(f"“{task['title']}” is already completed.", 409)
            if unfinished_prerequisites(conn, task_id):
                warning = (f"Booked. “{task['title']}” still has unfinished prerequisites, "
                           "so the job can't start until they are completed.")
        else:
            task_id = None
            label = body.get("label")
            if not isinstance(label, str) or not label.strip():
                raise GpuError("Choose a task, or describe who else is using the GPU.")
            label = " ".join(label.split())[:MAX_NAME]

        check_not_past(start, end)
        check_slot(conn, gpu["id"], start, end)
        task_notice = cover_task(conn, task_id, start, end, load_tasks) if task_id and load_tasks else None
        ts = now_iso()
        booking_id = new_id("booking")
        conn.execute(
            """INSERT INTO gpu_bookings
               (id, gpu_id, task_id, label, start_at, end_at, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'planned', ?, ?)""",
            (booking_id, gpu["id"], task_id, label, start, end, ts, ts),
        )
        if task_id:
            conn.execute("UPDATE tasks SET needs_gpu = 1 WHERE id = ?", (task_id,))
        conn.commit()
        return schedule_response(bookingId=booking_id, warning=warning, taskNotice=task_notice)

    @app.patch("/api/gpu-bookings/<booking_id>")
    @handle
    def update_booking(booking_id):
        conn = db()
        booking = get_booking(conn, booking_id)
        body = request.get_json(silent=True) or {}
        updates = {}
        task_notice = None

        if any(k in body for k in ("gpuId", "startAt", "endAt")):
            if booking["status"] == "done":
                raise GpuError("A finished booking can't be changed.", 409)
            if booking["status"] == "running" and (
                body.get("gpuId", booking["gpu_id"]) != booking["gpu_id"]
                or ("startAt" in body and parse_time(body["startAt"], "Start time") != booking["start_at"])
            ):
                raise GpuError("A running job can only change its end time.", 409)
            gpu_id = body.get("gpuId", booking["gpu_id"])
            gpu = get_gpu(conn, gpu_id)
            if gpu_id != booking["gpu_id"] and not gpu["active"]:
                raise GpuError(f"“{gpu['name']}” is deactivated and takes no new bookings.", 409)
            start = parse_time(body["startAt"], "Start time") if "startAt" in body else booking["start_at"]
            end = parse_time(body["endAt"], "End time") if "endAt" in body else booking["end_at"]
            # Moving a booking (new start or another GPU) re-plans it, so it must start
            # from now on; only changing the end (e.g. a running job) keeps the start.
            moved = start != booking["start_at"] or gpu_id != booking["gpu_id"]
            if moved or end != booking["end_at"]:
                check_not_past(start, end, start_changed=moved)
            check_slot(conn, gpu_id, start, end, exclude_id=booking_id)
            if booking["task_id"] and load_tasks and (start, end) != (booking["start_at"], booking["end_at"]):
                task_notice = cover_task(conn, booking["task_id"], start, end, load_tasks, exclude_id=booking_id)
            updates.update(gpu_id=gpu_id, start_at=start, end_at=end)

        if "status" in body:
            status = body["status"]
            allowed = {"planned": {"running"}, "running": {"done"}, "done": set()}
            if status not in ("planned", "running", "done"):
                raise GpuError('Invalid status. Use "running" or "done".')
            if status != booking["status"]:
                if status not in allowed[booking["status"]]:
                    raise GpuError(f"A {booking['status']} booking can't become {status}.", 409)
                if status == "running" and booking["task_id"]:
                    unfinished = unfinished_prerequisites(conn, booking["task_id"])
                    if unfinished:
                        names = ", ".join(f"“{r['title']}”" for r in unfinished)
                        raise GpuError(f"Can't start this job yet. Unfinished prerequisites: {names}.", 409,
                                       code="prerequisites")
                updates["status"] = status

        if not updates:
            raise GpuError("Nothing to update.")
        updates["updated_at"] = now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE gpu_bookings SET {cols} WHERE id = ?", (*updates.values(), booking_id))
        conn.commit()
        return schedule_response(taskNotice=task_notice)

    @app.delete("/api/gpu-bookings/<booking_id>")
    @handle
    def delete_booking(booking_id):
        conn = db()
        booking = get_booking(conn, booking_id)
        if booking["status"] == "running":
            raise GpuError("This job is running. Mark it finished first.", 409)
        conn.execute("DELETE FROM gpu_bookings WHERE id = ?", (booking_id,))
        conn.commit()
        return schedule_response()
