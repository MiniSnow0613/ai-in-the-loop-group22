"""Task schedule rules for the hour-based Timeline (no database, no Flask).

The Timeline places a task from planned_start to planned_end: local times
"YYYY-MM-DDTHH:MM" on a 30-minute grid, end exclusive (a task from 09:00 to
18:00 ends when the next can start), like GPU bookings. These pure functions
check a proposed change against the board before anything is saved (PATCH
/api/tasks in app.py) and list current problems for the cards (build_board).
Nothing here moves other tasks: problems are reported and the user decides how
to fix them.

Rules
- Times: both set ("scheduled") or both empty ("unscheduled"); end > start.
  A plain date is accepted too: as a start it means 00:00 that day, as an end
  the end of that day (00:00 the next day).
- A task may start once each prerequisite's planned end has come: at that
  time or later, also on the same day.
- Completed tasks are finished work: a completed prerequisite no longer
  constrains its dependents, and a completed task is not checked against its
  prerequisites.
- These are blocking conflicts (errors). They apply to every kind of change:
  the task's own times, its prerequisite list, and a prerequisite's times
  moving later (the dependents it would break are listed).
- Warnings only (saving is allowed): a prerequisite is not scheduled yet, and
  one member has open tasks at overlapping times.
- Planned times are plans for the future (only when the caller passes `now`):
  a new start can't be before now, and a changed end must be later than now
  (error "past"). Times that don't change are not checked, so a task that
  already started can still get a later end.
- Clearing a task's times is always allowed; dependents get a warning.
- Work hours (human effort) are validated separately and never decide times.

GPU resources (only when the caller passes `resources`)
- Independent tasks can still not run at the same time when there are not
  enough GPUs. For every time range, the GPU hours still needed by the open GPU
  tasks planned entirely inside it must fit in the GPU time free in that range:
  every hour of every active GPU, minus planned or running bookings of other
  work. A task that needs a lot of memory only counts GPUs big enough for it
  (GPUs of unknown size count as big enough). Too little GPU time is a
  conflict (error) on every task involved; the message suggests running them
  one after another. Like prerequisites, it blocks moving a task's times.
- A task's GPU hours, spread over the GPUs it uses at once, must fit in its
  own planned time (error).
- A task that needs more memory than any active GPU has, or more GPUs at once
  than the board has, gets a warning: the requirement can't be met as is.
- GPU hours are the total over all GPUs a run uses. Hours of finished
  bookings are already done and don't count. Planned dates never create or
  move GPU bookings; bookings only take GPU time away.

A task is a dict with: id, title, status ("todo" | "done"), assignee_id,
planned_start, planned_end, prerequisites (list of task ids), and for the GPU
rules needs_gpu, gpu_hours, gpu_count, gpu_memory_gb, gpu_done_hours. Extra
keys are ignored. `tasks` maps task id -> task.

`resources` is {"gpus": [{"id", "memory_gb"}] (active GPUs only),
"bookings": [{"gpu_id", "task_id", "start_at", "end_at"}] (planned or
running, times "YYYY-MM-DDTHH:MM")}.
"""
import re
from datetime import date, datetime, timedelta

DATE_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
TIME_TEXT = "%Y-%m-%dT%H:%M"  # how planned times are stored and sent
SLOT_MINUTES = 30     # planned times are on the same half-hour grid as GPU bookings
MAX_SPAN_DAYS = 366   # longest planned range
MAX_WORK_HOURS = 1000  # estimated human work; unrelated to the planned dates
MAX_GPU_COUNT = 64     # GPUs one run uses at the same time
MAX_GPU_MEMORY_GB = 4096
DAY_HOURS = 24         # a GPU can run day and night
KEEP = object()  # "this field is not part of the change"

ERROR, WARNING = "error", "warning"

# Issues about GPU resources. Capacity and run length depend on the dates; the
# requirement warnings depend only on the task and the board's GPUs.
GPU_DATE_CODES = ("gpu_capacity", "gpu_run_too_long")
GPU_REQUIREMENT_CODES = ("gpu_memory_too_small", "gpu_count_too_high")
GPU_FIELDS = ("needs_gpu", "gpu_hours", "gpu_count", "gpu_memory_gb")


class ScheduleError(ValueError):
    """Input that is not a valid schedule at all (bad format, end before start)."""


def parse_date(value, field="date"):
    """'YYYY-MM-DD' -> date. None or '' -> None."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ScheduleError(f"{field} must be a date in YYYY-MM-DD format.")
    text = value.strip()
    # fromisoformat alone also accepts forms like 20261123 or 2026-W48-1.
    if not DATE_FORMAT.match(text):
        raise ScheduleError(f"{field} must be a date in YYYY-MM-DD format, got “{value}”.")
    try:
        return date.fromisoformat(text)
    except ValueError:  # e.g. 2026-02-30
        raise ScheduleError(f"{field} is not a real date: “{value}”.") from None


def parse_time(value, field="time", end=False):
    """'YYYY-MM-DDTHH:MM' -> datetime on the half-hour grid. None or '' -> None.

    A plain date 'YYYY-MM-DD' means the start of that day, or for an end
    (end=True) the end of that day, i.e. 00:00 the next day.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        t = value
    elif isinstance(value, date):
        t = datetime.combine(value + timedelta(days=1) if end else value, datetime.min.time())
    elif not isinstance(value, str):
        raise ScheduleError(f"{field} must be a time like 2026-11-23T09:00.")
    else:
        text = value.strip()
        if DATE_FORMAT.match(text):
            d = parse_date(text, field)
            t = datetime.combine(d + timedelta(days=1) if end else d, datetime.min.time())
        elif TIME_FORMAT.match(text):
            try:
                t = datetime.strptime(text, TIME_TEXT)
            except ValueError:  # e.g. 2026-02-30T09:00 or 25:00
                raise ScheduleError(f"{field} is not a real time: “{value}”.") from None
        else:
            raise ScheduleError(f"{field} must be a time like 2026-11-23T09:00, got “{value}”.")
    if t.second or t.microsecond or t.minute % SLOT_MINUTES:
        raise ScheduleError(f"{field} must be on the hour or half hour, got “{value}”.")
    return t


def format_time(t):
    """'2026-11-23 09:00' for messages."""
    return t.strftime("%Y-%m-%d %H:%M")


def parse_range(start, end):
    """(start, end) as datetimes, both None for unscheduled. Raises ScheduleError."""
    s = parse_time(start, "Planned start")
    e = parse_time(end, "Planned end", end=True)
    if (s is None) != (e is None):
        raise ScheduleError("Set both the planned start and end times, or clear both.")
    if s is not None and e <= s:
        raise ScheduleError("The planned end must be after the planned start.")
    if s is not None and e - s > timedelta(days=MAX_SPAN_DAYS):
        raise ScheduleError(f"A planned range can be at most {MAX_SPAN_DAYS} days.")
    return s, e


def store_range(start, end):
    """(start, end) as stored and sent: 'YYYY-MM-DDTHH:MM' strings, or (None, None)."""
    s, e = parse_range(start, end)
    return (s.strftime(TIME_TEXT), e.strftime(TIME_TEXT)) if s else (None, None)


def work_hours_value(value):
    """Estimated human work hours as a float, or None to clear. Raises ScheduleError.

    Work hours never decide the planned dates (and are separate from GPU hours).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ScheduleError("Work hours must be a number.")
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
        try:
            value = float(text)
        except ValueError:
            raise ScheduleError("Work hours must be a number.") from None
    if not isinstance(value, (int, float)) or value != value:  # NaN
        raise ScheduleError("Work hours must be a number.")
    if not 0 < value <= MAX_WORK_HOURS:
        raise ScheduleError(f"Work hours must be more than 0 and at most {MAX_WORK_HOURS}.")
    return round(float(value), 2)


def _whole_number(value, field, low, high, unit=""):
    """A whole number from low to high, or None to clear. Raises ScheduleError."""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            value = None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value != int(value):
        raise ScheduleError(f"{field} must be a whole number{unit}.")
    if not low <= value <= high:
        raise ScheduleError(f"{field} must be from {low} to {high}{unit}.")
    return int(value)


def gpu_count_value(value):
    """GPUs one run of the task uses at the same time; None = 1."""
    return _whole_number(value, "GPUs at once", 1, MAX_GPU_COUNT)


def gpu_memory_value(value):
    """Memory the task needs on each GPU, in GB; None = any GPU will do."""
    return _whole_number(value, "Memory per GPU", 1, MAX_GPU_MEMORY_GB, " GB")


def _issue(severity, code, message, task_id, related=()):
    return {"severity": severity, "code": code, "message": message,
            "taskId": task_id, "relatedIds": list(related)}


def _title(task):
    return f"“{task.get('title') or task['id']}”"


def _range(task):
    """Parsed (start, end) of a stored task; (None, None) if unscheduled or invalid."""
    try:
        return parse_range(task.get("planned_start"), task.get("planned_end"))
    except ScheduleError:
        return None, None


def _open(task):
    return task.get("status") != "done"


def dependents_of(tasks, task_id):
    return [t for t in tasks.values() if task_id in (t.get("prerequisites") or [])]


def prerequisite_issues(tasks, task):
    """Conflicts/warnings between `task` and its own prerequisites."""
    issues = []
    start, _ = _range(task)
    if start is None or not _open(task):
        return issues
    for pid in task.get("prerequisites") or []:
        pre = tasks.get(pid)
        if pre is None or not _open(pre):
            continue
        _, pre_end = _range(pre)
        if pre_end is None:
            issues.append(_issue(
                WARNING, "prerequisite_unscheduled",
                f"Prerequisite {_title(pre)} has no planned time yet.", task["id"], [pid]))
        elif start < pre_end:
            issues.append(_issue(
                ERROR, "starts_before_prerequisite_ends",
                f"{_title(task)} starts at {format_time(start)}, but its prerequisite {_title(pre)} "
                f"is planned to end at {format_time(pre_end)}. Start it at {format_time(pre_end)} or later.",
                task["id"], [pid]))
    return issues


def dependent_issues(tasks, task):
    """Conflicts/warnings between `task` and the open, scheduled tasks that depend on it."""
    issues = []
    if not _open(task):
        return issues
    _, end = _range(task)
    for dep in dependents_of(tasks, task["id"]):
        dep_start, _ = _range(dep)
        if dep_start is None or not _open(dep):
            continue
        if end is None:
            issues.append(_issue(
                WARNING, "prerequisite_unscheduled",
                f"{_title(dep)} depends on {_title(task)}, which has no planned time.", dep["id"], [task["id"]]))
        elif dep_start < end:
            issues.append(_issue(
                ERROR, "ends_after_dependent_starts",
                f"{_title(task)} would end at {format_time(end)}, but {_title(dep)} depends on it and "
                f"starts at {format_time(dep_start)}. Move {_title(dep)} later first, or end this task earlier.",
                dep["id"], [task["id"]]))
    return issues


def overlap_issues(tasks, task):
    """Warnings for open tasks of the same member at overlapping times."""
    start, end = _range(task)
    member = task.get("assignee_id")
    if start is None or member is None or not _open(task):
        return []
    issues = []
    for other in tasks.values():
        if other["id"] == task["id"] or other.get("assignee_id") != member or not _open(other):
            continue
        o_start, o_end = _range(other)
        if o_start is not None and start < o_end and o_start < end:
            issues.append(_issue(
                WARNING, "member_overlap",
                f"{_title(task)} overlaps {_title(other)} for the same member "
                f"({format_time(max(start, o_start))} to {format_time(min(end, o_end))}).",
                task["id"], [other["id"]]))
    return issues


# ---------- GPU resources ----------

def _hours(h):
    return f"{h:g} h" if h == int(h) else f"{h:.1f} h"


def _gpus_text(n, memory):
    text = f"{n} active GPU{'s' if n != 1 else ''}"
    return f"{text} with at least {memory} GB" if memory else text


def gpu_need(task):
    """(GPU hours still needed, GPUs at once, memory per GPU or None) of an open
    GPU task with an estimate, else None."""
    if not _open(task) or not task.get("needs_gpu") or not task.get("gpu_hours"):
        return None
    left = task["gpu_hours"] - (task.get("gpu_done_hours") or 0)
    if left <= 0:
        return None
    return round(left, 2), task.get("gpu_count") or 1, task.get("gpu_memory_gb")


def eligible_gpus(resources, memory):
    """Active GPUs a task needing `memory` GB per GPU can use (unknown size counts)."""
    return [g for g in resources["gpus"]
            if not memory or g.get("memory_gb") is None or g["memory_gb"] >= memory]


def _fits(resources, need):
    """True when the board has enough suitable GPUs for one run of the task."""
    return need[1] <= len(eligible_gpus(resources, need[2]))


def requirement_issues(task, resources):
    """Warnings for a GPU requirement the board's active GPUs can't meet at all."""
    need = gpu_need(task)
    if need is None:
        return []
    _, count, memory = need
    usable = eligible_gpus(resources, memory)
    if memory and not usable:
        biggest = max((g["memory_gb"] for g in resources["gpus"] if g.get("memory_gb")), default=None)
        have = f"the largest active GPU has {biggest} GB" if biggest else "the board has no active GPU"
        return [_issue(WARNING, "gpu_memory_too_small",
                       f"{_title(task)} needs {memory} GB of memory per GPU, but {have}. Lower the need "
                       f"(smaller batch, model or precision) or add a bigger GPU.", task["id"])]
    if count > len(usable):
        return [_issue(WARNING, "gpu_count_too_high",
                       f"{_title(task)} needs {count} GPUs at once, but the board has "
                       f"{_gpus_text(len(usable), memory)}.", task["id"])]
    return []


def _span_hours(start, end):
    return (end - start).total_seconds() / 3600


def run_length_issues(task, resources):
    """The task's GPU hours must fit in its own planned time on the GPUs it uses at once."""
    need = gpu_need(task)
    start, end = _range(task)
    if need is None or start is None or not _fits(resources, need):
        return []
    left, count, _ = need
    planned = _span_hours(start, end)
    if left / count <= planned + 1e-6:
        return []
    on = f"{count} GPUs at once" if count > 1 else "one GPU"
    return [_issue(ERROR, "gpu_run_too_long",
                   f"{_title(task)} needs {_hours(left)} of GPU time on {on}, which takes at least "
                   f"{_hours(round(left / count, 1))}, but it is planned for {_hours(planned)} "
                   f"({format_time(start)} to {format_time(end)}). Plan more time for it.", task["id"])]


def _booked_hours(bookings, gpu_ids, skip_tasks, lo, hi):
    """Hours of other work's bookings on gpu_ids inside [lo, hi)."""
    total = 0.0
    for b in bookings:
        if b["gpu_id"] not in gpu_ids or (b.get("task_id") and b["task_id"] in skip_tasks):
            continue
        s = max(lo, datetime.fromisoformat(b["start_at"]))
        e = min(hi, datetime.fromisoformat(b["end_at"]))
        if e > s:
            total += (e - s).total_seconds() / 3600
    return total


def capacity_issues(tasks, task, resources):
    """Not enough GPU time for `task` and the GPU tasks planned around it.

    Checks every time range from a GPU task's start to a GPU task's end that
    contains `task`: the hours still needed by the open GPU tasks planned
    entirely inside the range (for each memory need, the tasks needing at least
    that much) must fit in the free time of the GPUs they can use. Reports the
    shortest range that is short of time, with the other tasks involved.
    """
    need = gpu_need(task)
    start, end = _range(task)
    if need is None or start is None or not _fits(resources, need) or run_length_issues(task, resources):
        return []  # a run too long for its own time is reported once, as gpu_run_too_long
    planned = []  # (task, need, start, end) of every open, scheduled GPU task that can run
    for other in tasks.values():
        n = gpu_need(other)
        s, e = _range(other)
        if n is not None and s is not None and _fits(resources, n):
            planned.append((other, n, s, e))
    starts = sorted({s for _, _, s, _ in planned if s <= start}, reverse=True)
    ends = sorted({e for _, _, _, e in planned if e >= end})
    worst = None
    for a in starts:
        for b in ends:
            hours = _span_hours(a, b)
            if worst and hours >= worst["hours"]:
                break  # only the shortest problem range is reported
            inside = [p for p in planned if a <= p[2] and p[3] <= b]
            for memory in sorted({p[1][2] or 0 for p in inside}):
                group = [p for p in inside if (p[1][2] or 0) >= memory]
                if not any(p[0]["id"] == task["id"] for p in group):
                    continue
                pool = eligible_gpus(resources, memory)
                ids = {p[0]["id"] for p in group}
                booked = _booked_hours(resources["bookings"], {g["id"] for g in pool}, ids, a, b)
                free = max(0.0, len(pool) * hours - booked)
                demand = sum(p[1][0] for p in group)
                if demand > free + 1e-6:
                    worst = {"hours": hours, "a": a, "b": b, "group": group, "memory": memory,
                             "pool": len(pool), "free": free, "booked": booked, "demand": demand}
                    break
    if worst is None:
        return []
    others = [p for p in worst["group"] if p[0]["id"] != task["id"]]
    span = f"from {format_time(worst['a'])} to {format_time(worst['b'])}"
    gpus = _gpus_text(worst["pool"], worst["memory"])
    have = "has" if worst["pool"] == 1 else "have"
    by_others = f" ({_hours(round(worst['booked'], 1))} already booked by other work)" if worst["booked"] else ""
    if others:
        names = ", ".join(_title(p[0]) for p in others)
        after = max(p[3] for p in others)
        message = (
            f"Not enough GPU time: {_title(task)} and {names} need {_hours(round(worst['demand'], 1))} of GPU "
            f"time {span}, but the {gpus} {have} {_hours(round(worst['free'], 1))} free then{by_others}. "
            f"They can't all run in this time, even without depending on each other: run them one "
            f"after another, e.g. start {_title(task)} at {format_time(after)} or later, or plan more time."
        )
    else:
        message = (
            f"Not enough GPU time: {_title(task)} needs {_hours(round(worst['demand'], 1))} of GPU time {span}, "
            f"but the {gpus} {have} {_hours(round(worst['free'], 1))} free then{by_others}. "
            f"Move it or plan more time."
        )
    return [_issue(ERROR, "gpu_capacity", message, task["id"], [p[0]["id"] for p in others])]


def resource_issues(tasks, task, resources):
    if resources is None:
        return []
    return requirement_issues(task, resources) + run_length_issues(task, resources) + capacity_issues(tasks, task, resources)


def apply_change(tasks, task_id, planned_start=KEEP, planned_end=KEEP, prerequisites=KEEP, assignee_id=KEEP,
                 gpu=KEEP):
    """A copy of `tasks` with one task changed. Raises ScheduleError on bad input.

    `gpu` is a dict with any of GPU_FIELDS to change.
    """
    if task_id not in tasks:
        raise ScheduleError(f"Unknown task “{task_id}”.")
    task = dict(tasks[task_id])
    start = task.get("planned_start") if planned_start is KEEP else planned_start
    end = task.get("planned_end") if planned_end is KEEP else planned_end
    task["planned_start"], task["planned_end"] = store_range(start, end)
    if prerequisites is not KEEP:
        prereqs = list(dict.fromkeys(prerequisites or []))
        unknown = [p for p in prereqs if p not in tasks]
        if unknown:
            raise ScheduleError(f"Unknown prerequisite(s): {', '.join(unknown)}.")
        if task_id in prereqs:
            raise ScheduleError("A task can't be its own prerequisite.")
        task["prerequisites"] = prereqs
    if assignee_id is not KEEP:
        task["assignee_id"] = assignee_id
    if gpu is not KEEP:
        task.update({k: v for k, v in gpu.items() if k in GPU_FIELDS})
    changed = dict(tasks)
    changed[task_id] = task
    return changed


def past_issues(old, new, now):
    """New planned times can't lie in the past. `old` and `new` are the task
    before and after the change; only a start or end that changes is checked.
    A completed task (status as stored, before this change) is a record of
    work already done, not a plan, so it may be put on past times."""
    if now is None or not _open(old):
        return []
    start, end = _range(new)
    if start is None:
        return []  # cleared: always allowed
    old_start, old_end = _range(old)
    now = now.replace(second=0, microsecond=0)
    if start != old_start and start < now:
        return [_issue(ERROR, "past", f"{_title(new)} can't start in the past. It is now {format_time(now)}; "
                                      "pick a start time from now on.", new["id"])]
    if end != old_end and end <= now:
        return [_issue(ERROR, "past", f"{_title(new)} can't end in the past. It is now {format_time(now)}; "
                                      "pick an end time later than now.", new["id"])]
    return []


def check_change(tasks, task_id, planned_start=KEEP, planned_end=KEEP, prerequisites=KEEP, assignee_id=KEEP,
                 gpu=KEEP, resources=None, now=None):
    """Check one proposed change: new dates (drag, date edit, clearing dates),
    a new prerequisite list, a new assignee, new GPU needs, or any combination.

    Returns {"ok": bool, "errors": [...], "warnings": [...]}; ok is False when
    there is any error. Raises ScheduleError for invalid input. Cycles are
    checked by the existing dependency code. GPU rules run only with
    `resources`; which errors block saving is the caller's decision (app.py
    blocks GPU time conflicts only when the dates change). With `now` (a
    datetime), new planned times before now are errors (past_issues()).
    """
    changed = apply_change(tasks, task_id, planned_start, planned_end, prerequisites, assignee_id, gpu)
    task = changed[task_id]
    issues = (past_issues(tasks[task_id], task, now) + prerequisite_issues(changed, task) + dependent_issues(changed, task) + overlap_issues(changed, task)
              + resource_issues(changed, task, resources))
    errors = [i for i in issues if i["severity"] == ERROR]
    warnings = [i for i in issues if i["severity"] == WARNING]
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def board_issues(tasks, resources=None):
    """Every current problem on the board, by task id (for showing on cards).

    Conflicts can exist in stored data even though changes are checked, e.g.
    after a completed prerequisite is reopened, a GPU is deactivated or an AI
    estimate arrives. Each issue is listed once, on the task whose dates need
    attention (the dependent for date conflicts; every task involved in a GPU
    time conflict, since moving any of them can fix it).
    """
    by_task = {tid: [] for tid in tasks}
    for task in tasks.values():
        for issue in prerequisite_issues(tasks, task) + overlap_issues(tasks, task) + resource_issues(tasks, task, resources):
            by_task[issue["taskId"]].append(issue)
    return by_task
