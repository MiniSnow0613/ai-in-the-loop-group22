"""CP2 prototype backend: shared task board stored in SQLite.

Run:  python app.py   (serves the API, and the built frontend if frontend/dist exists)
"""
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, g, jsonify, make_response, request, send_from_directory

import ai_store
import ai_suggest
import auth
import db as db_mod
import gpu
import schedule
from ai_suggest import AiSuggester, SuggestionError

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
DEFAULT_DB_PATH = BASE_DIR / "data" / "board.db"

VALID_STATUSES = {"todo", "done"}

# Databases created before multi-prerequisite support also have a legacy
# tasks.depends_on column. It is copied into task_dependencies once (see
# migrate_legacy_dependencies) and is no longer read or written afterwards.
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    is_example   INTEGER NOT NULL DEFAULT 0,
    assignee_id  TEXT REFERENCES members(id),
    status       TEXT NOT NULL DEFAULT 'todo',
    waiting_text TEXT,
    position     INTEGER NOT NULL DEFAULT 0,
    updated_at   TEXT NOT NULL,
    description  TEXT,
    summary      TEXT,
    needs_gpu    INTEGER NOT NULL DEFAULT 0,
    -- Total GPU hours the task needs; "ai" = AI estimate, "user" = set or confirmed by a person.
    gpu_hours           REAL,
    gpu_hours_source    TEXT,
    -- Background AI estimate for hand-made tasks: NULL, 'pending', 'done' or 'failed'.
    gpu_estimate_status TEXT,
    gpu_estimate_reason TEXT,
    gpu_estimate_error  TEXT,
    -- What one run needs: GPUs at the same time (NULL = 1) and memory per GPU in GB
    -- (NULL = any GPU). Checked against the board's GPUs in schedule.py.
    gpu_count           INTEGER,
    gpu_memory_gb       INTEGER,
    -- Hour-based Timeline (rules in schedule.py): local "YYYY-MM-DDTHH:MM", end exclusive.
    -- A task is scheduled only when both times are set.
    planned_start TEXT,
    planned_end   TEXT,
    -- Estimated human work hours. Separate from gpu_hours; never decides the dates.
    work_hours    REAL,
    -- Difficulty in stars (1-5), independent of the hours. work_source ("ai" or "user")
    -- is for work_hours, difficulty_source for difficulty: the AI may fill one while
    -- a person set the other.
    difficulty           INTEGER,
    work_source          TEXT,
    difficulty_source    TEXT,
    work_estimate_reason TEXT,
    -- While an AI estimate is pending: whether its GPU / workload part may still be
    -- written. A person's own edit of that part clears it (NULL counts as yes).
    estimate_gpu_wanted  INTEGER,
    estimate_work_wanted INTEGER
);
CREATE TABLE IF NOT EXISTS task_dependencies (
    task_id         TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    prerequisite_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, prerequisite_id),
    CHECK (task_id <> prerequisite_id)
);
CREATE INDEX IF NOT EXISTS idx_task_dependencies_prerequisite
    ON task_dependencies (prerequisite_id);
-- GPU schedule (rules in gpu.py). Times are local "YYYY-MM-DDTHH:MM" strings.
CREATE TABLE IF NOT EXISTS gpus (
    id        TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    memory_gb INTEGER,
    model     TEXT,
    active    INTEGER NOT NULL DEFAULT 1,
    position  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gpu_bookings (
    id         TEXT PRIMARY KEY,
    gpu_id     TEXT NOT NULL REFERENCES gpus(id),
    task_id    TEXT REFERENCES tasks(id) ON DELETE CASCADE,
    label      TEXT,
    start_at   TEXT NOT NULL,
    end_at     TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'planned',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (start_at < end_at),
    CHECK (task_id IS NOT NULL OR label IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_gpu_bookings_gpu ON gpu_bookings (gpu_id, start_at);
CREATE INDEX IF NOT EXISTS idx_gpu_bookings_task ON gpu_bookings (task_id);
CREATE TABLE IF NOT EXISTS ai_settings (
    scope TEXT NOT NULL,
    key   TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (scope, key)
);
"""

# Columns added after the first CP2 version; added in place to older databases.
ADDED_TASK_COLUMNS = {
    "description": "TEXT",
    "summary": "TEXT",
    "needs_gpu": "INTEGER NOT NULL DEFAULT 0",
    "gpu_hours": "REAL",
    "gpu_hours_source": "TEXT",
    "gpu_estimate_status": "TEXT",
    "gpu_estimate_reason": "TEXT",
    "gpu_estimate_error": "TEXT",
    "gpu_count": "INTEGER",
    "gpu_memory_gb": "INTEGER",
    "planned_start": "TEXT",
    "planned_end": "TEXT",
    "work_hours": "REAL",
    "difficulty": "INTEGER",
    "work_source": "TEXT",
    "difficulty_source": "TEXT",
    "work_estimate_reason": "TEXT",
    "estimate_gpu_wanted": "INTEGER",
    "estimate_work_wanted": "INTEGER",
}

ADDED_GPU_COLUMNS = {
    "model": "TEXT",  # e.g. "NVIDIA GeForce RTX 4090", filled by "Detect GPUs"
}

ESTIMATE_PARTS = ("gpu", "work")

ESTIMATE_INTERRUPTED = "The estimate was interrupted because the server restarted. Ask AI again."

SEED_MEMBERS = [
    ("member-a", "Member A", 0),
    ("member-b", "Member B", 1),
]

# Task IDs are stable: dragging a card only changes assignee_id, so
# dependencies (task_dependencies rows) keep pointing at the same tasks.
SEED_TASKS = [
    # id, title, prerequisite ids, waiting_text, position
    ("example-update-dataset", "Update dataset", [], None, 0),
    ("example-train-model", "Train model", ["example-update-dataset"], "Waiting for dataset update", 1),
]

SEED_DESCRIPTIONS = {
    "example-update-dataset": "Re-collect and clean the experiment data to produce a new dataset for training.",
    "example-train-model": "Train the model on the updated dataset and save a checkpoint for evaluation.",
}


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path):
    return db_mod.connect(db_path)


def task_columns(conn):
    return {r["name"] for r in conn.execute("PRAGMA table_info(tasks)")}


def migrate_legacy_dependencies(conn):
    """Copy tasks.depends_on into task_dependencies, once per database.

    The meta flag makes this a one-time step, so a dependency removed later
    (e.g. by a future editor) is never brought back from the old column.
    """
    if conn.execute("SELECT 1 FROM meta WHERE key = 'dependencies_migrated'").fetchone():
        return
    if "depends_on" in task_columns(conn):
        conn.execute(
            """INSERT OR IGNORE INTO task_dependencies (task_id, prerequisite_id)
               SELECT id, depends_on FROM tasks
               WHERE depends_on IS NOT NULL AND depends_on <> id
                 AND depends_on IN (SELECT id FROM tasks)"""
        )
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('dependencies_migrated', ?)", (now_iso(),))


def migrate_planned_dates(conn):
    """Planned dates from the day-based Timeline ("YYYY-MM-DD", end day included)
    become times: start at 00:00, end at 00:00 the day after the last day."""
    conn.execute("UPDATE tasks SET planned_start = planned_start || 'T00:00' WHERE length(planned_start) = 10")
    conn.execute(
        "UPDATE tasks SET planned_end = strftime('%Y-%m-%dT%H:%M', planned_end, '+1 day') "
        "WHERE length(planned_end) = 10"
    )


def init_db(db_path):
    """Create/upgrade tables and insert example data exactly once (tracked in meta)."""
    if not db_mod.is_remote(db_path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        existing = task_columns(conn)
        for col, col_type in ADDED_TASK_COLUMNS.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {col_type}")
        gpu_columns = {r["name"] for r in conn.execute("PRAGMA table_info(gpus)")}
        for col, col_type in ADDED_GPU_COLUMNS.items():
            if col not in gpu_columns:
                conn.execute(f"ALTER TABLE gpus ADD COLUMN {col} {col_type}")
        migrate_legacy_dependencies(conn)
        migrate_planned_dates(conn)

        if conn.execute("SELECT 1 FROM meta WHERE key = 'seeded'").fetchone() is None:
            conn.executemany(
                "INSERT OR IGNORE INTO members (id, name, position) VALUES (?, ?, ?)", SEED_MEMBERS
            )
            ts = now_iso()
            conn.executemany(
                """INSERT OR IGNORE INTO tasks
                   (id, title, is_example, assignee_id, status, waiting_text, position, updated_at)
                   VALUES (?, ?, 1, NULL, 'todo', ?, ?, ?)""",
                [(tid, title, wait, pos, ts) for tid, title, _, wait, pos in SEED_TASKS],
            )
            conn.executemany(
                "INSERT OR IGNORE INTO task_dependencies (task_id, prerequisite_id) VALUES (?, ?)",
                [(tid, dep) for tid, _, deps, _, _ in SEED_TASKS for dep in deps],
            )
            conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('seeded', ?)", (ts,))
        # Fill descriptions of example tasks (also for databases created before
        # the column existed); never overwrites a description already stored.
        conn.executemany(
            "UPDATE tasks SET description = ? WHERE id = ? AND is_example = 1 AND description IS NULL",
            [(desc, tid) for tid, desc in SEED_DESCRIPTIONS.items()],
        )
        gpu.seed_default_gpu(conn, now_iso())
        # An estimate still "pending" belonged to a server that has stopped.
        conn.execute(
            "UPDATE tasks SET gpu_estimate_status = 'failed', gpu_estimate_error = ? "
            "WHERE gpu_estimate_status = 'pending'",
            (ESTIMATE_INTERRUPTED,),
        )
        conn.commit()
    finally:
        conn.close()


def load_prerequisites(conn, task_ids):
    """{task_id: [prerequisite ids]} for every task, ordered like the board."""
    prereqs = {tid: [] for tid in task_ids}
    for r in conn.execute(
        """SELECT d.task_id, d.prerequisite_id FROM task_dependencies d
           JOIN tasks p ON p.id = d.prerequisite_id
           ORDER BY p.position, p.id"""
    ):
        if r["task_id"] in prereqs:
            prereqs[r["task_id"]].append(r["prerequisite_id"])
    return prereqs


def compute_rows(prereqs):
    """Shared Timeline row ("dependency level", 1-based) for every task.

    `prereqs` maps every task id to its prerequisite ids. No prerequisites ->
    row 1; otherwise one after the latest prerequisite row. Uses all tasks
    (assigned or still in the Task Pool) and ignores assignee and status, so
    completing or moving a task never shifts any card's row.
    """
    rows, visiting = {}, set()

    def row_of(task_id):
        if task_id in rows:
            return rows[task_id]
        if task_id in visiting:  # dependency cycle: break it instead of recursing forever
            return 0
        visiting.add(task_id)
        deps = [d for d in prereqs.get(task_id, []) if d in prereqs]
        rows[task_id] = 1 + max((row_of(d) for d in deps), default=0)
        visiting.discard(task_id)
        return rows[task_id]

    for task_id in prereqs:
        row_of(task_id)
    return rows


def state_text(row, pending, member_names):
    """Short card status: what the task is actually waiting for."""
    if row["status"] == "done":
        return "Completed"
    if not pending:
        return "Ready"
    if len(pending) > 1:
        return f"Waiting for {len(pending)} prerequisites"
    dep = pending[0]
    owner = member_names.get(dep["assignee_id"])
    default = f"Waiting for {owner}: {dep['title']}" if owner else f"Waiting for “{dep['title']}”"
    # A task's own waiting_text (e.g. "Waiting for dataset update") wins for its single blocker.
    return row["waiting_text"] or default


def schedule_tasks(rows, prereqs, done_gpu_hours=None):
    """Tasks in the plain form schedule.py works on: {id: {...}}."""
    done_gpu_hours = done_gpu_hours or {}
    return {
        r["id"]: {
            "id": r["id"],
            "title": r["title"],
            "status": r["status"],
            "assignee_id": r["assignee_id"],
            "planned_start": r["planned_start"],
            "planned_end": r["planned_end"],
            "prerequisites": list(prereqs.get(r["id"], [])),
            "needs_gpu": bool(r["needs_gpu"]),
            "gpu_hours": r["gpu_hours"],
            "gpu_count": r["gpu_count"],
            "gpu_memory_gb": r["gpu_memory_gb"],
            "gpu_done_hours": done_gpu_hours.get(r["id"], 0),
        }
        for r in rows
    }


def load_schedule_tasks(conn):
    rows = conn.execute("SELECT * FROM tasks ORDER BY position, id").fetchall()
    return schedule_tasks(rows, load_prerequisites(conn, {r["id"] for r in rows}), gpu.done_hours(conn))


def prerequisite_link_blocks(by_id, prereqs, dependents):
    """{task id: {candidate id: reason}}: which tasks can't be added as a prerequisite.

    The Dependency Graph looks these up while dragging, for instant feedback
    without its own copy of the rules. Candidates that may be linked are left
    out. Uses prerequisites_rule, the same check as saving.
    """
    blocks = {}
    for tid, row in by_id.items():
        downstream = downstream_of(dependents, tid)
        blocks[tid] = {}
        for cid, cand in by_id.items():
            if cid in prereqs[tid]:
                blocks[tid][cid] = f"“{row['title']}” already depends on “{cand['title']}”."
                continue
            problem = prerequisites_rule(by_id, downstream, tid, [cid], row["status"])
            if problem:
                blocks[tid][cid] = problem[0]
    return blocks


def build_board(conn):
    members = [dict(r) for r in conn.execute("SELECT id, name FROM members ORDER BY position")]
    names = {m["id"]: m["name"] for m in members}
    rows = conn.execute("SELECT * FROM tasks ORDER BY position, id").fetchall()
    by_id = {r["id"]: r for r in rows}
    prereqs = load_prerequisites(conn, by_id)
    dependents = {tid: [] for tid in by_id}
    for tid in by_id:  # board order, so dependents are listed in a stable order
        for p in prereqs[tid]:
            dependents[p].append(tid)
    # Dependency levels ("row") are kept for a future dependency graph view;
    # the Timeline itself is placed by planned times.
    timeline_rows = compute_rows(prereqs)
    schedule_issues = schedule.board_issues(
        schedule_tasks(rows, prereqs, gpu.done_hours(conn)), gpu.schedule_resources(conn)
    )
    link_blocks = prerequisite_link_blocks(by_id, prereqs, dependents)
    gpu_bookings = gpu.task_bookings(conn)
    booked_hours = gpu.booked_hours(conn)

    def ref(tid):
        t = by_id[tid]
        return {
            "id": tid,
            "title": t["title"],
            "assigneeId": t["assignee_id"],
            "assigneeName": names.get(t["assignee_id"]),
            "status": t["status"],
        }

    def part_status(r, wanted_col):
        # One AI call estimates both parts. While it runs, a part a person already
        # decided is not "pending" any more; afterwards both share the call's result.
        job = r["gpu_estimate_status"]
        if job == "pending":
            return "pending" if r[wanted_col] in (None, 1) else None
        return job

    tasks = []
    for r in rows:
        pending = [by_id[p] for p in prereqs[r["id"]] if by_id[p]["status"] != "done"]
        tasks.append(
            {
                "id": r["id"],
                "title": r["title"],
                "description": r["description"],
                "summary": r["summary"],
                "isExample": bool(r["is_example"]),
                "assigneeId": r["assignee_id"],
                "status": r["status"],
                "prerequisites": [ref(p) for p in prereqs[r["id"]]],
                "dependents": [ref(d) for d in dependents[r["id"]]],
                # {task id: reason} for every task that can't be added as a prerequisite.
                "linkBlocks": link_blocks[r["id"]],
                "pendingCount": len(pending),
                "blocked": bool(pending),
                "stateText": state_text(r, pending, names),
                "row": timeline_rows[r["id"]],
                "updatedAt": r["updated_at"],
                "needsGpu": bool(r["needs_gpu"]) or r["id"] in gpu_bookings,
                "gpuBooking": gpu_bookings.get(r["id"]),
                "gpuHours": r["gpu_hours"],
                "gpuHoursSource": r["gpu_hours_source"],
                "bookedGpuHours": booked_hours.get(r["id"], 0),
                # One run's needs: GPUs at once (null = 1) and memory per GPU (null = any).
                "gpuCount": r["gpu_count"],
                "gpuMemoryGb": r["gpu_memory_gb"],
                "gpuEstimate": {
                    "status": part_status(r, "estimate_gpu_wanted"),
                    "reason": r["gpu_estimate_reason"],
                    "error": r["gpu_estimate_error"],
                },
                # Human workload: hours and 1-5 star difficulty, AI estimate or set by a person.
                "difficulty": r["difficulty"],
                "workSource": r["work_source"],
                "difficultySource": r["difficulty_source"],
                "workEstimate": {
                    "status": part_status(r, "estimate_work_wanted"),
                    "reason": r["work_estimate_reason"],
                    "error": r["gpu_estimate_error"],
                },
                # Hour-based Timeline ("YYYY-MM-DDTHH:MM", end exclusive). Scheduled only when both are set.
                "plannedStart": r["planned_start"],
                "plannedEnd": r["planned_end"],
                "scheduled": bool(r["planned_start"] and r["planned_end"]),
                "workHours": r["work_hours"],
                "scheduleIssues": schedule_issues[r["id"]],
            }
        )
    return {"members": members, "tasks": tasks}


def titles(rows):
    return ", ".join(f"“{r['title']}”" for r in rows)


def suggestion_preview(tasks, existing_titles):
    """Candidate tasks plus what the browser needs to show who depends on whom."""
    batch = {t["id"]: t for t in tasks}
    unlocks = {t["id"]: [] for t in tasks}
    for t in tasks:
        for p in t["prerequisites"]:
            if p in unlocks:
                unlocks[p].append(t["id"])

    def ref(pid):
        if pid in batch:
            return {"id": pid, "kind": "new", "title": batch[pid]["title"]}
        if pid in existing_titles:
            return {"id": pid, "kind": "existing", "title": existing_titles[pid]}
        return {"id": pid, "kind": "unknown", "title": None}

    return [
        {**t, "prerequisiteRefs": [ref(p) for p in t["prerequisites"]], "unlocks": unlocks[t["id"]]}
        for t in tasks
    ]


MAX_MEMBER_NAME = 80


def clean_member_name(value):
    if not isinstance(value, str) or not value.strip():
        return None, "Enter a member name."
    name = " ".join(value.split())
    if len(name) > MAX_MEMBER_NAME:
        return None, f"The member name is too long (max {MAX_MEMBER_NAME} characters)."
    return name, None


def new_member_id(conn):
    taken = {r["id"] for r in conn.execute("SELECT id FROM members")}
    while True:
        mid = f"member-{uuid.uuid4().hex[:8]}"
        if mid not in taken:
            return mid


def new_task_id(taken, prefix="ai"):
    while True:
        tid = f"{prefix}-{uuid.uuid4().hex[:8]}"
        if tid not in taken:
            taken.add(tid)
            return tid


def insert_tasks(conn, tasks, id_map):
    """Insert unassigned tasks and their prerequisites at the end of the board.

    `tasks` are normalized dicts (id, title, description, prerequisites, and
    optionally gpu); `id_map` maps each task's temporary id to its new board id.
    Prerequisites not in id_map are existing board ids. The caller commits or
    rolls back.
    """
    start = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM tasks").fetchone()[0]
    ts = now_iso()

    def gpu_columns(t):
        g = t.get("gpu")
        if not g:
            return (0, None, None, None)
        return (int(g["needed"]), g["hours"], g["source"], g["reason"] or None)

    def work_columns(t):
        w = t.get("work")
        if not w:
            return (None, None, None, None, None)
        return (
            w["hours"], w["difficulty"],
            w["source"] if w["hours"] is not None else None,
            w["source"] if w["difficulty"] is not None else None,
            w["reason"] or None,
        )

    conn.executemany(
        """INSERT INTO tasks
           (id, title, is_example, assignee_id, status, waiting_text,
            position, updated_at, description, summary,
            needs_gpu, gpu_hours, gpu_hours_source, gpu_estimate_reason,
            work_hours, difficulty, work_source, difficulty_source, work_estimate_reason)
           VALUES (?, ?, 0, NULL, 'todo', NULL, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (id_map[t["id"]], t["title"], start + i, ts, t["description"] or None,
             *gpu_columns(t), *work_columns(t))
            for i, t in enumerate(tasks)
        ],
    )
    conn.executemany(
        "INSERT INTO task_dependencies (task_id, prerequisite_id) VALUES (?, ?)",
        [(id_map[t["id"]], id_map.get(p, p)) for t in tasks for p in t["prerequisites"]],
    )


def downstream_of(dependents, task_id):
    """Every task that (directly or indirectly) depends on task_id. dependents: {id: [ids]}."""
    downstream, stack = set(), [task_id]
    while stack:
        for d in dependents.get(stack.pop(), []):
            if d not in downstream:
                downstream.add(d)
                stack.append(d)
    return downstream


def prerequisite_problem(conn, task_id, prereqs, status):
    """(message, http status) if `prereqs` can't be the prerequisites of `task_id`, else None."""
    by_id = {r["id"]: r for r in conn.execute("SELECT id, title, status FROM tasks")}
    dependents = {}
    for r in conn.execute("SELECT task_id, prerequisite_id FROM task_dependencies"):
        dependents.setdefault(r["prerequisite_id"], []).append(r["task_id"])
    return prerequisites_rule(by_id, downstream_of(dependents, task_id), task_id, prereqs, status)


def prerequisites_rule(by_id, downstream, task_id, prereqs, status):
    """The dependency rules for one task's prerequisite list, without the database.

    by_id: {id: row with title and status}; downstream: downstream_of(task_id).
    Used when saving (prerequisite_problem) and for the Dependency Graph's
    linkBlocks, so the graph refuses exactly what saving would refuse.
    """
    missing = [p for p in prereqs if p not in by_id]
    if missing:
        return f"Unknown prerequisite: {', '.join(missing)}.", 422
    if task_id in prereqs:
        return "A task cannot depend on itself.", 422
    # Tasks that (directly or indirectly) depend on task_id can't become its prerequisites.
    loops = [p for p in prereqs if p in downstream]
    if loops:
        return f"Circular dependency: {titles([by_id[p] for p in loops])} already depends on this task.", 422
    if status == "done":
        unfinished = [by_id[p] for p in prereqs if by_id[p]["status"] != "done"]
        if unfinished:
            return (
                f"This task is completed, so its prerequisites must be completed too: {titles(unfinished)}. Undo completion first.",
                409,
            )
    return None


# estimate_gpu_wanted / estimate_work_wanted while an estimate is pending.
WANT_NONE = 0          # a person decided this part: leave it alone
WANT_OVERWRITE = 1     # a new task or "Ask AI again": replace the values (NULL means this too)
WANT_FILL_MISSING = 2  # the automatic backfill: only fill fields that are still empty

BACKLOG_PAUSE_SECONDS = 3  # between backfill calls, to stay under free-plan rate limits
BACKLOG_STOP_CODES = {"missing_key", "invalid_key", "invalid_provider", "insufficient_credits", "forbidden"}


def run_task_estimate(db_path, suggester, task_id, monitor=None):
    """Ask the AI about one task (GPU need and human workload) and store the answer.

    Runs outside any request, so it opens its own connection. Only a task whose
    estimate is still "pending" is updated, and each part only while it is still
    wanted: a person who edits the GPU fields (or the work hours / difficulty)
    meanwhile keeps their own values for that part, while the other part is
    still filled in. In "fill missing" mode only empty fields are written, so
    values a person entered are never replaced. A deleted task matches nothing.

    Returns the SuggestionError when the call failed, else None.
    """
    conn = connect(db_path)
    error = None
    try:
        row = conn.execute("SELECT title, description FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        try:
            # The team's GPUs (count, model, memory) make the GPU-hours estimate fit the hardware.
            hardware = gpu.hardware_summary(conn, monitor)
            est = suggester.estimate_task(row["title"], row["description"] or "", hardware=hardware)
        except SuggestionError as e:
            error = e
            conn.execute(
                "UPDATE tasks SET gpu_estimate_status = 'failed', gpu_estimate_error = ? "
                "WHERE id = ? AND gpu_estimate_status = 'pending'",
                (e.message, task_id),
            )
        except Exception:  # never leave the card stuck on "Estimating…"
            error = SuggestionError("unexpected", "The AI estimate failed unexpectedly. Ask AI again.")
            conn.execute(
                "UPDATE tasks SET gpu_estimate_status = 'failed', gpu_estimate_error = ? "
                "WHERE id = ? AND gpu_estimate_status = 'pending'",
                (error.message, task_id),
            )
        else:
            pending = "id = ? AND gpu_estimate_status = 'pending'"
            overwrite = "COALESCE({col}, 1) = 1"
            fill = "({col} = 2 AND {field} IS NULL)"
            gpu_est, work_est = est.get("gpu"), est.get("work")
            if gpu_est:
                gpu_ok = (overwrite.format(col="estimate_gpu_wanted") + " OR "
                          + fill.format(col="estimate_gpu_wanted", field="gpu_hours_source"))
                conn.execute(
                    f"""UPDATE tasks SET needs_gpu = ?, gpu_hours = ?, gpu_hours_source = 'ai',
                           gpu_estimate_reason = ?
                       WHERE {pending} AND ({gpu_ok})""",
                    (int(gpu_est["needed"]), gpu_est["hours"], gpu_est["reason"] or None, task_id),
                )
            if work_est:
                # Hours and difficulty are written one by one: a value the AI left out,
                # or (when filling) one that is already there, is kept.
                for field, source_col, value in (
                    ("work_hours", "work_source", work_est["hours"]),
                    ("difficulty", "difficulty_source", work_est["difficulty"]),
                ):
                    if value is None:
                        continue
                    ok = (overwrite.format(col="estimate_work_wanted") + " OR "
                          + fill.format(col="estimate_work_wanted", field=field))
                    conn.execute(
                        f"""UPDATE tasks SET {field} = ?, {source_col} = 'ai', work_estimate_reason = ?
                           WHERE {pending} AND ({ok})""",
                        (value, work_est["reason"] or None, task_id),
                    )
            conn.execute(
                f"UPDATE tasks SET gpu_estimate_status = 'done', gpu_estimate_error = NULL WHERE {pending}",
                (task_id,),
            )
        conn.commit()
    finally:
        conn.close()
    return error


BACKLOG_QUERY = """
SELECT id, gpu_open, work_open FROM (
    SELECT t.id, t.position,
           (t.gpu_hours_source IS NULL AND t.needs_gpu = 0
            AND NOT EXISTS (SELECT 1 FROM gpu_bookings b WHERE b.task_id = t.id)) AS gpu_open,
           (t.work_hours IS NULL OR t.difficulty IS NULL) AS work_open
    FROM tasks t
    WHERE t.status <> 'done' AND COALESCE(t.gpu_estimate_status, 'failed') = 'failed'
)
WHERE gpu_open OR work_open
ORDER BY position, id
"""


def run_estimate_backlog(db_path, suggester, pause=BACKLOG_PAUSE_SECONDS, sleep=time.sleep, monitor=None):
    """Fill in missing AI estimates (GPU need, work hours, difficulty) for unfinished tasks.

    Runs once in the background when the server starts with an API key. Tasks
    are done one at a time with a pause in between; a rate limit waits and
    retries once, and an error that would fail every task (no or wrong key)
    stops the run. Only empty fields are filled: whatever a person set stays.
    A task that has had an AI estimate before is skipped; a failed one is retried.
    """
    conn = connect(db_path)
    try:
        candidates = [(r["id"], r["gpu_open"], r["work_open"]) for r in conn.execute(BACKLOG_QUERY)]
    finally:
        conn.close()

    def mark_pending(task_id, gpu_open, work_open):
        conn = connect(db_path)
        try:
            cur = conn.execute(
                """UPDATE tasks SET gpu_estimate_status = 'pending', gpu_estimate_error = NULL,
                       estimate_gpu_wanted = ?, estimate_work_wanted = ?
                   WHERE id = ? AND status <> 'done' AND COALESCE(gpu_estimate_status, 'failed') = 'failed'""",
                (WANT_FILL_MISSING if gpu_open else WANT_NONE,
                 WANT_FILL_MISSING if work_open else WANT_NONE, task_id),
            )
            conn.commit()
            return cur.rowcount == 1
        finally:
            conn.close()

    for i, (task_id, gpu_open, work_open) in enumerate(candidates):
        if i:
            sleep(pause)
        if not mark_pending(task_id, gpu_open, work_open):
            continue  # finished, deleted, or estimated meanwhile
        error = run_task_estimate(db_path, suggester, task_id, monitor=monitor)
        if error and error.code == "rate_limited":
            sleep(error.retry_after if error.retry_after is not None else 30)
            if mark_pending(task_id, gpu_open, work_open):
                error = run_task_estimate(db_path, suggester, task_id, monitor=monitor)
        if error and error.code in BACKLOG_STOP_CODES:
            break


def run_in_background(job):
    threading.Thread(target=job, daemon=True).start()


LOCAL_ADDRESSES = {"127.0.0.1", "::1"}
MODELS_CACHE_SECONDS = 600
ENV_FILE_LOCK = threading.Lock()


def create_app(db_path=None, suggester=None, gpu_detector=None, gpu_estimate_runner=None,
               estimate_backlog=None, backlog_pause=BACKLOG_PAUSE_SECONDS, env_path=None, passcode=None,
               gpu_monitor=None):
    app = Flask(__name__, static_folder=None)
    # Where the AI settings dialog saves the provider and keys in local mode (tests pass a temp file).
    app.config["ENV_PATH"] = str(env_path or LOCAL_ENV_PATH)
    # Fill missing AI estimates at start-up (on by default; BOARD_ESTIMATE_BACKLOG=0 turns it
    # off, which the tests do in conftest.py so no test triggers it by accident).
    if estimate_backlog is None:
        estimate_backlog = os.environ.get("BOARD_ESTIMATE_BACKLOG", "1").strip() != "0"
    target = db_mod.resolve_db_target(db_path=db_path, default_path=DEFAULT_DB_PATH)
    app.config["DB_TARGET"] = target
    app.config["DB_PATH"] = target.url if db_mod.is_remote(target) else target
    use_cloud_ai = db_mod.is_remote(target) and suggester is None
    # Tests pass a fake suggester. In local mode, the real one uses backend/.env;
    # in cloud mode, each request reads board-default + per-browser settings from Turso.
    app.config["SUGGESTER"] = suggester or AiSuggester(
        environ={} if use_cloud_ai else load_local_env(app.config["ENV_PATH"])
    )
    # Tests run GPU estimates inline; the server runs them on a background thread.
    app.config["GPU_ESTIMATE_RUNNER"] = gpu_estimate_runner or run_in_background
    # Live use of this machine's GPUs (nvidia-smi). BOARD_LOCAL_GPUS=0 turns it off,
    # which the tests do in conftest.py so no test depends on the developer's GPU.
    sync_local = False
    if gpu_monitor is None:
        local_on = os.environ.get("BOARD_LOCAL_GPUS", "1").strip() != "0"
        gpu_monitor = gpu.LocalGpuMonitor() if local_on else gpu.LocalGpuMonitor(query=gpu.no_local_gpus)
        sync_local = local_on
    app.config["GPU_MONITOR"] = gpu_monitor
    init_db(app.config["DB_TARGET"])
    app.config["AUTH_REQUIRED"] = auth.register_auth(app, passcode=passcode)
    if sync_local:
        # This machine's GPUs go on the board at start-up; while they are there the
        # GPU schedule shows only them (gpu.shown_gpu_ids()). Without GPUs the board
        # keeps its default GPUs.
        conn = connect(app.config["DB_TARGET"])
        try:
            gpu.sync_local_gpus(conn, gpu_monitor)
        finally:
            conn.close()

    def db():
        if "db" not in g:
            g.db = connect(app.config["DB_TARGET"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.get("/api/health")
    def health():
        return jsonify(status="ok", db="turso" if db_mod.is_remote(app.config["DB_TARGET"]) else "sqlite")

    @app.get("/api/board")
    def get_board():
        return jsonify(build_board(db()))

    @app.post("/api/members")
    def create_member():
        body = request.get_json(silent=True) or {}
        name, err = clean_member_name(body.get("name"))
        if err:
            return jsonify(error=err), 400
        conn = db()
        if conn.execute("SELECT 1 FROM members WHERE LOWER(name) = LOWER(?)", (name,)).fetchone():
            return jsonify(error=f"A member named “{name}” already exists."), 409
        member_id = new_member_id(conn)
        pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM members").fetchone()[0]
        conn.execute("INSERT INTO members (id, name, position) VALUES (?, ?, ?)", (member_id, name, pos))
        conn.commit()
        return jsonify(board=build_board(conn), memberId=member_id), 201

    @app.patch("/api/members/<member_id>")
    def update_member(member_id):
        conn = db()
        if conn.execute("SELECT 1 FROM members WHERE id = ?", (member_id,)).fetchone() is None:
            abort(404, description="Member not found.")
        body = request.get_json(silent=True) or {}
        if "name" not in body:
            return jsonify(error="Nothing to update."), 400
        name, err = clean_member_name(body.get("name"))
        if err:
            return jsonify(error=err), 400
        if conn.execute(
            "SELECT 1 FROM members WHERE LOWER(name) = LOWER(?) AND id <> ?",
            (name, member_id),
        ).fetchone():
            return jsonify(error=f"A member named “{name}” already exists."), 409
        conn.execute("UPDATE members SET name = ? WHERE id = ?", (name, member_id))
        conn.commit()
        return jsonify(build_board(conn))

    @app.delete("/api/members/<member_id>")
    def delete_member(member_id):
        conn = db()
        if conn.execute("SELECT 1 FROM members WHERE id = ?", (member_id,)).fetchone() is None:
            abort(404, description="Member not found.")
        if conn.execute("SELECT COUNT(*) FROM members").fetchone()[0] <= 1:
            return jsonify(error="Keep at least one member."), 409
        conn.execute(
            "DELETE FROM gpu_bookings WHERE task_id IN (SELECT id FROM tasks WHERE assignee_id = ?)",
            (member_id,),
        )
        conn.execute(
            """UPDATE tasks
               SET assignee_id = NULL, planned_start = NULL, planned_end = NULL, updated_at = ?
               WHERE assignee_id = ?""",
            (now_iso(), member_id),
        )
        conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
        conn.commit()
        return jsonify(build_board(conn))

    @app.patch("/api/tasks/<task_id>")
    def update_task(task_id):
        row = db().execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            abort(404, description="Task not found.")
        body = request.get_json(silent=True) or {}
        updates = {}

        if "assigneeId" in body:
            assignee = body["assigneeId"]
            if assignee is not None:
                exists = db().execute("SELECT 1 FROM members WHERE id = ?", (assignee,)).fetchone()
                if exists is None:
                    return jsonify(error="Unknown member."), 400
            updates["assignee_id"] = assignee

        if "status" in body:
            status = body["status"]
            if status not in VALID_STATUSES:
                return jsonify(error="Invalid status. Use \"todo\" or \"done\"."), 400
            if status == "done":
                unfinished = db().execute(
                    """SELECT p.title FROM task_dependencies d
                       JOIN tasks p ON p.id = d.prerequisite_id
                       WHERE d.task_id = ? AND p.status <> 'done'
                       ORDER BY p.position""",
                    (task_id,),
                ).fetchall()
                if unfinished:
                    return jsonify(error=f"Cannot complete this task yet. Unfinished prerequisites: {titles(unfinished)}."), 409
            if status == "todo":
                done_dependents = db().execute(
                    """SELECT t.title FROM task_dependencies d
                       JOIN tasks t ON t.id = d.task_id
                       WHERE d.prerequisite_id = ? AND t.status = 'done'
                       ORDER BY t.position""",
                    (task_id,),
                ).fetchall()
                if done_dependents:
                    return (
                        jsonify(error=f"Undo completion of {titles(done_dependents)} first. It depends on this task and is already completed."),
                        409,
                    )
            updates["status"] = status

        if "needsGpu" in body:
            needs = body["needsGpu"]
            if not isinstance(needs, bool):
                return jsonify(error="needsGpu must be true or false."), 400
            if not needs and db().execute(
                "SELECT 1 FROM gpu_bookings WHERE task_id = ? AND status IN ('planned', 'running')",
                (task_id,),
            ).fetchone():
                return jsonify(error="This task has a planned or running GPU booking. Cancel it first."), 409
            updates["needs_gpu"] = int(needs)
            updates["gpu_hours_source"] = "user"

        if "gpuHours" in body:
            # A person sets or confirms the total GPU hours; null = "needs a GPU, time unknown".
            raw = body["gpuHours"]
            hours = None if raw is None else ai_suggest.gpu_hours_value(raw)
            if raw is not None and hours is None:
                return jsonify(
                    error=f"GPU hours must be a number from {ai_suggest.MIN_GPU_HOURS:g} to {ai_suggest.MAX_GPU_HOURS}."
                ), 400
            updates.update(gpu_hours=hours, gpu_hours_source="user")
            if updates.get("needs_gpu") != 0:
                updates["needs_gpu"] = 1

        # What one run needs; null clears (1 GPU, any memory). Checked against the
        # board's GPUs in schedule.py; never creates or moves a booking.
        for field, column, parse in (("gpuCount", "gpu_count", schedule.gpu_count_value),
                                     ("gpuMemoryGb", "gpu_memory_gb", schedule.gpu_memory_value)):
            if field in body:
                try:
                    updates[column] = parse(body[field])
                except schedule.ScheduleError as e:
                    return jsonify(error=str(e), code="invalid_gpu_need"), 400

        if "needs_gpu" in updates and row["gpu_estimate_status"] == "pending":
            # The person decided the GPU part; a late AI answer must not overwrite
            # it (its workload part may still be filled in).
            updates["estimate_gpu_wanted"] = 0

        if "title" in body:
            title = body["title"]
            if not isinstance(title, str) or not title.strip():
                return jsonify(error="Give the task a title."), 400
            updates["title"] = " ".join(title.split())[: ai_suggest.MAX_TITLE]

        if "description" in body:
            description = body["description"] or ""
            if not isinstance(description, str):
                return jsonify(error="The description must be text."), 400
            updates["description"] = " ".join(description.split())[: ai_suggest.MAX_DESCRIPTION] or None

        # Planned times: send both, or one to keep the other as stored; null clears.
        if "plannedStart" in body or "plannedEnd" in body:
            try:
                updates["planned_start"], updates["planned_end"] = schedule.store_range(
                    body.get("plannedStart", row["planned_start"]),
                    body.get("plannedEnd", row["planned_end"]),
                )
            except schedule.ScheduleError as e:
                return jsonify(error=str(e), code="invalid_schedule"), 400

        # A person set or confirmed the work hours / the difficulty. Re-sending the
        # same value (e.g. saving other fields) does not confirm an AI estimate.
        hours_decided = difficulty_decided = False
        if "workHours" in body:
            # Human effort only: never changes the dates or the GPU hours.
            try:
                updates["work_hours"] = schedule.work_hours_value(body["workHours"])
            except schedule.ScheduleError as e:
                return jsonify(error=str(e), code="invalid_work_hours"), 400
            hours_decided = updates["work_hours"] != row["work_hours"]

        if "difficulty" in body:
            raw = body["difficulty"]
            value = None if raw is None else ai_suggest.difficulty_value(raw)
            if raw is not None and (value is None or value != raw):
                return jsonify(error="Difficulty must be a whole number of stars from 1 to 5.",
                               code="invalid_difficulty"), 400
            updates["difficulty"] = value
            difficulty_decided = value != row["difficulty"]

        if "confirmWork" in body:
            if body["confirmWork"] is not True:
                return jsonify(error="confirmWork must be true."), 400
            hours_decided = difficulty_decided = True

        if hours_decided:
            updates["work_source"] = "user"
        if difficulty_decided:
            updates["difficulty_source"] = "user"
        if (hours_decided or difficulty_decided) and row["gpu_estimate_status"] == "pending":
            updates["estimate_work_wanted"] = 0

        new_prereqs = None
        if "prerequisites" in body:
            prereqs = body["prerequisites"]
            if not isinstance(prereqs, list) or not all(isinstance(p, str) for p in prereqs):
                return jsonify(error="Prerequisites must be a list of task ids."), 400
            new_prereqs = list(dict.fromkeys(p.strip() for p in prereqs if p.strip()))
            problem = prerequisite_problem(db(), task_id, new_prereqs, row["status"])
            if problem:
                return jsonify(error=problem[0]), problem[1]

        if not updates and new_prereqs is None:
            return jsonify(error="Nothing to update."), 400

        # Schedule rules (schedule.py), checked before anything is saved. Only
        # fields that actually change count, so e.g. re-sending the same
        # prerequisite list with a new title is not blocked by an old conflict.
        board_tasks = load_schedule_tasks(db())
        current = board_tasks[task_id]
        change = {}
        if "planned_start" in updates and (
            updates["planned_start"], updates["planned_end"]
        ) != (current["planned_start"], current["planned_end"]):
            change.update(planned_start=updates["planned_start"], planned_end=updates["planned_end"])
        if new_prereqs is not None and set(new_prereqs) != set(current["prerequisites"]):
            change["prerequisites"] = new_prereqs
        if "assignee_id" in updates and updates["assignee_id"] != current["assignee_id"]:
            change["assignee_id"] = updates["assignee_id"]
        gpu_change = {k: updates[k] for k in schedule.GPU_FIELDS if k in updates and updates[k] != current[k]}
        if gpu_change:
            change["gpu"] = gpu_change
        warnings = []
        if change:
            result = schedule.check_change(board_tasks, task_id, resources=gpu.schedule_resources(db()),
                                           now=gpu.current_time(), **change)
            # New dates or prerequisites can't be saved into a date conflict, and new
            # dates can't be saved into too little GPU time. A new owner or new GPU
            # needs are saved; GPU time problems they reveal come back as warnings
            # (the needs are facts to plan around, not something to refuse).
            dates_changed = "planned_start" in change
            blocking = [
                i for i in result["errors"]
                if (dates_changed if i["code"] in schedule.GPU_DATE_CODES else dates_changed or "prerequisites" in change)
            ]
            if blocking:
                return (
                    jsonify(
                        error="Not saved. " + " ".join(i["message"] for i in blocking),
                        code="schedule_conflict",
                        conflicts=blocking,
                        warnings=result["warnings"],
                    ),
                    409,
                )
            warnings = result["warnings"]
            if "gpu" in change:
                warnings = [i for i in result["errors"] if i["code"] in schedule.GPU_DATE_CODES] + warnings

        updates["updated_at"] = now_iso()
        cols = ", ".join(f"{k} = ?" for k in updates)
        db().execute(f"UPDATE tasks SET {cols} WHERE id = ?", (*updates.values(), task_id))
        if new_prereqs is not None:
            db().execute("DELETE FROM task_dependencies WHERE task_id = ?", (task_id,))
            db().executemany(
                "INSERT INTO task_dependencies (task_id, prerequisite_id) VALUES (?, ?)",
                [(task_id, p) for p in new_prereqs],
            )
        # The task's GPU bookings follow its new planned time; if they can't,
        # nothing of this change is saved.
        moved_bookings = 0
        if "planned_start" in change:
            try:
                moved_bookings = gpu.follow_task(
                    db(), task_id, current["title"],
                    (current["planned_start"], current["planned_end"]),
                    (change["planned_start"], change["planned_end"]),
                )
            except gpu.GpuError as e:
                db().rollback()
                return jsonify(error="Not saved. " + e.message, **e.extra), e.status
        db().commit()
        # The board, plus warnings about this change (saving was allowed).
        return jsonify({**build_board(db()), "warnings": warnings, "movedBookings": moved_bookings})

    @app.delete("/api/tasks/<task_id>")
    def delete_task(task_id):
        """Delete a task. Tasks that depended on it lose that prerequisite; its GPU bookings go too."""
        conn = db()
        if conn.execute("SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone() is None:
            abort(404, description="Task not found.")
        # task_dependencies and gpu_bookings rows go with it (ON DELETE CASCADE).
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.commit()
        return jsonify(build_board(conn))

    def existing_titles():
        return {r["id"]: r["title"] for r in db().execute("SELECT id, title FROM tasks")}

    @app.post("/api/tasks")
    def create_task():
        """Add one task by hand. It goes to the Task Pool; prerequisites must be board tasks."""
        body = request.get_json(silent=True) or {}
        title = body.get("title")
        description = body.get("description") or ""
        prereqs = body.get("prerequisites") or []
        if not isinstance(title, str) or not title.strip():
            return jsonify(error="Give the task a title.", code="invalid_task"), 400
        if not isinstance(description, str):
            return jsonify(error="The description must be text.", code="invalid_task"), 400
        if not isinstance(prereqs, list) or not all(isinstance(p, str) for p in prereqs):
            return jsonify(error="Prerequisites must be a list of task ids.", code="invalid_task"), 400
        task = {
            "id": "new",
            "title": " ".join(title.split())[: ai_suggest.MAX_TITLE],
            "description": " ".join(description.split())[: ai_suggest.MAX_DESCRIPTION],
            "prerequisites": list(dict.fromkeys(p.strip() for p in prereqs if p.strip())),
        }

        conn = db()
        titles_by_id = existing_titles()
        missing = [p for p in task["prerequisites"] if p not in titles_by_id]
        if missing:
            return jsonify(error=f"Unknown prerequisite: {', '.join(missing)}.", code="invalid_dependencies"), 422

        id_map = {"new": new_task_id(set(titles_by_id), prefix="task")}
        try:
            insert_tasks(conn, [task], id_map)
            conn.commit()
        except sqlite3.Error as e:
            conn.rollback()
            return jsonify(error=f"The task was not added: the database rejected it ({e}).", code="db_error"), 500
        # Ask the AI about GPU use and workload in the background; the card shows up right away.
        req_suggester, *_ = request_ai_context(conn)
        if can_estimate(req_suggester):
            start_estimate(conn, id_map["new"], ESTIMATE_PARTS, suggester=req_suggester)
        return jsonify(board=build_board(conn), createdId=id_map["new"]), 201

    # ---------- AI estimate for one task: GPU need + workload, one call, in the background ----------

    def can_estimate(suggester=None):
        target_suggester = suggester or app.config["SUGGESTER"]
        return hasattr(target_suggester, "estimate_task") and target_suggester.configured()

    def start_estimate(conn, task_id, parts, suggester=None):
        """Mark the estimate pending for `parts`; the other part keeps its values."""
        target_suggester = suggester or app.config["SUGGESTER"]
        conn.execute(
            """UPDATE tasks SET gpu_estimate_status = 'pending', gpu_estimate_error = NULL,
                   estimate_gpu_wanted = ?, estimate_work_wanted = ?
               WHERE id = ?""",
            (int("gpu" in parts), int("work" in parts), task_id),
        )
        conn.commit()
        app.config["GPU_ESTIMATE_RUNNER"](
            lambda: run_task_estimate(app.config["DB_TARGET"], target_suggester, task_id,
                                      monitor=app.config["GPU_MONITOR"])
        )

    def request_estimate(task_id, parts):
        conn = db()
        row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            abort(404, description="Task not found.")
        if row["status"] == "done":
            return jsonify(error="This task is already completed.", code="task_done"), 409
        req_suggester, *_ = request_ai_context(conn)
        if not hasattr(req_suggester, "estimate_task"):
            return jsonify(error="AI estimates are not available.", code="unavailable"), 503
        status = req_suggester.status()
        if not status.get("configured"):
            key_env = status.get("keyEnv") or "the API key"
            return (
                jsonify(error=f"The AI assistant has no API key. Add {key_env} in AI settings.",
                        code="missing_key"),
                503,
            )
        start_estimate(conn, task_id, parts, suggester=req_suggester)
        return jsonify(build_board(conn)), 202

    @app.post("/api/tasks/<task_id>/estimate")
    def request_task_estimate(task_id):
        """Ask the AI again. Body {"parts": ["gpu", "work"]} picks what it may overwrite (default both)."""
        body = request.get_json(silent=True) or {}
        parts = body.get("parts", list(ESTIMATE_PARTS))
        if not isinstance(parts, list) or not parts or any(p not in ESTIMATE_PARTS for p in parts):
            return jsonify(error='parts must be a list with "gpu" and/or "work".', code="invalid_parts"), 400
        return request_estimate(task_id, set(parts))

    @app.post("/api/tasks/<task_id>/gpu-estimate")
    def request_gpu_estimate(task_id):
        """Ask the AI again whether this task needs a GPU (its workload stays as it is)."""
        return request_estimate(task_id, {"gpu"})

    # ---------- AI task suggestions (OpenRouter or Groq, see AI_PROVIDER) ----------

    def is_local_request():
        return request.remote_addr in LOCAL_ADDRESSES

    def can_edit_ai():
        if db_mod.is_remote(app.config["DB_TARGET"]):
            return is_local_request() or bool(app.config["AUTH_REQUIRED"])
        return is_local_request()

    def request_ai_context(conn, pid_override=None):
        if not use_cloud_ai:
            return app.config["SUGGESTER"], {}, {}, None
        pid = pid_override if pid_override is not None else ai_store.parse_profile_id(
            request.cookies.get(ai_store.PROFILE_COOKIE)
        )
        default_cfg = ai_store.load_scope(conn, ai_store.DEFAULT_SCOPE, SAVED_ENV_KEYS)
        user_cfg = ai_store.load_scope(conn, ai_store.user_scope(pid), SAVED_ENV_KEYS) if pid else {}
        merged = ai_store.merge_settings(default_cfg, user_cfg)
        return AiSuggester(environ=merged), default_cfg, user_cfg, pid

    def build_ai_status(conn, pid_override=None):
        req_suggester, default_cfg, user_cfg, _ = request_ai_context(conn, pid_override=pid_override)
        status = dict(req_suggester.status())
        status["canEdit"] = can_edit_ai() and hasattr(req_suggester, "apply_settings")
        if use_cloud_ai:
            status["storage"] = "cloud"
            status["hasDefault"] = ai_store.has_any_key(default_cfg)
            status["hasPersonal"] = bool(user_cfg)
        return status

    def cache_scope_for(user_cfg, pid):
        if not use_cloud_ai:
            return "local"
        return ai_store.user_scope(pid) if (pid and user_cfg) else ai_store.DEFAULT_SCOPE

    @app.get("/api/ai/status")
    def ai_status():
        """Provider, model and whether its key is set. Never returns the key."""
        return jsonify(build_ai_status(db()))

    @app.put("/api/ai/settings")
    def update_ai_settings():
        """Body {"provider": "groq", "model": "...", "apiKey": "...", "saveAsDefault": bool}.
        In local mode, saves to backend/.env (127.0.0.1 only).
        In cloud mode, stores in Turso under personal profile or shared board default."""
        if not can_edit_ai():
            msg = (
                "AI settings require BOARD_PASSCODE to be enabled in cloud mode."
                if db_mod.is_remote(app.config["DB_TARGET"])
                else "AI settings can only be changed on the computer that runs the server."
            )
            return jsonify(error=msg, code="local_only"), 403
        body = request.get_json(silent=True) or {}
        if use_cloud_ai:
            explicit_default = body.get("saveAsDefault")
            if explicit_default is not None and not isinstance(explicit_default, bool):
                return jsonify(error="saveAsDefault must be true or false."), 400
            try:
                updates = ai_suggest.settings_updates(body.get("provider"), body.get("apiKey"), body.get("model"))
            except SuggestionError as e:
                return jsonify(e.to_json()), e.http_status
            conn = db()
            default_cfg = ai_store.load_scope(conn, ai_store.DEFAULT_SCOPE, SAVED_ENV_KEYS)
            save_as_default = (
                explicit_default
                if explicit_default is not None
                else (not ai_store.has_any_key(default_cfg) and any(k.endswith("_API_KEY") for k in updates))
            )
            new_pid = None
            status_pid = None
            if save_as_default:
                target_scope = ai_store.DEFAULT_SCOPE
            else:
                existing_pid = ai_store.parse_profile_id(request.cookies.get(ai_store.PROFILE_COOKIE))
                pid = existing_pid or ai_store.new_profile_id()
                if not existing_pid:
                    new_pid = pid
                status_pid = pid
                target_scope = ai_store.user_scope(pid)
            try:
                ai_store.save_scope(conn, target_scope, updates)
            except sqlite3.Error:
                return jsonify(error="Could not save AI settings to the cloud database.", code="save_failed"), 500
            if any(k.endswith("_API_KEY") for k in updates):
                if save_as_default:
                    models_cache.clear()
                else:
                    for key in [k for k in models_cache if k[0] == target_scope]:
                        models_cache.pop(key, None)
            resp = make_response(jsonify(build_ai_status(conn, pid_override=status_pid)))
            if new_pid is not None:
                resp.set_cookie(
                    ai_store.PROFILE_COOKIE,
                    new_pid,
                    httponly=True,
                    samesite="Lax",
                    secure=auth._is_secure_request(),
                    max_age=ai_store.PROFILE_MAX_AGE,
                    path="/",
                )
            return resp

        suggester = app.config["SUGGESTER"]
        if not hasattr(suggester, "apply_settings"):
            return jsonify(error="AI settings are not available.", code="unavailable"), 503
        try:
            updates = ai_suggest.settings_updates(body.get("provider"), body.get("apiKey"), body.get("model"))
        except SuggestionError as e:
            return jsonify(e.to_json()), e.http_status
        with ENV_FILE_LOCK:
            try:
                save_local_env(updates, app.config["ENV_PATH"])
            except OSError:
                # Do not echo the exception: keep file details and the key out of the reply.
                return jsonify(error="Could not save the AI settings file.", code="save_failed"), 500
            suggester.apply_settings(updates)
        if any(k.endswith("_API_KEY") for k in updates):
            models_cache.clear()  # a new key may see other models
        status = dict(suggester.status())
        status["canEdit"] = True
        return jsonify(status)

    @app.delete("/api/ai/settings")
    def reset_ai_settings():
        """Clear this browser's personal cloud AI overrides so it falls back to the board default."""
        if not can_edit_ai():
            return jsonify(error="AI settings cannot be changed here.", code="local_only"), 403
        if not use_cloud_ai:
            return jsonify(error="Personal AI settings are only available in cloud mode.", code="cloud_only"), 400
        conn = db()
        pid = ai_store.parse_profile_id(request.cookies.get(ai_store.PROFILE_COOKIE))
        if pid:
            target_scope = ai_store.user_scope(pid)
            ai_store.clear_scope(conn, target_scope)
            for key in [k for k in models_cache if k[0] == target_scope]:
                models_cache.pop(key, None)
        return jsonify(build_ai_status(conn))

    # Model lists change slowly; keep each one for a few minutes so opening the
    # dialog does not spend the free tier's request quota.
    models_cache = {}

    @app.get("/api/ai/models")
    def ai_models():
        """?provider=groq -> {"models": [{"id", "name"}]}: free chat models the saved key
        may use, from the provider's own list."""
        if not can_edit_ai():
            msg = (
                "AI settings require BOARD_PASSCODE to be enabled in cloud mode."
                if db_mod.is_remote(app.config["DB_TARGET"])
                else "AI settings can only be changed on the computer that runs the server."
            )
            return jsonify(error=msg, code="local_only"), 403
        req_suggester, _, user_cfg, pid = request_ai_context(db())
        if not hasattr(req_suggester, "models"):
            return jsonify(error="AI settings are not available.", code="unavailable"), 503
        provider_key = (request.args.get("provider") or "").strip().lower()
        cache_key = (cache_scope_for(user_cfg, pid), provider_key)
        cached = models_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < MODELS_CACHE_SECONDS:
            return jsonify(models=cached[1])
        try:
            models = req_suggester.models(provider_key)
        except SuggestionError as e:
            return jsonify(e.to_json()), e.http_status
        models_cache[cache_key] = (time.monotonic(), models)
        return jsonify(models=models)

    @app.post("/api/suggestions")
    def suggest_tasks():
        """Ask the model for candidate tasks. Read-only: nothing is saved."""
        body = request.get_json(silent=True) or {}
        description = body.get("description")
        if not isinstance(description, str) or not description.strip():
            return jsonify(error="Describe the work you want to plan first.", code="empty_input"), 400
        description = description.strip()
        if len(description) > ai_suggest.MAX_INPUT:
            return (
                jsonify(error=f"The description is too long (max {ai_suggest.MAX_INPUT} characters).", code="too_long"),
                400,
            )
        conn = db()
        board_tasks = [
            dict(r)
            for r in conn.execute(
                """SELECT t.id, t.title, t.status, m.name AS assignee
                   FROM tasks t LEFT JOIN members m ON m.id = t.assignee_id
                   ORDER BY t.position, t.id"""
            )
        ]
        members = [r["name"] for r in conn.execute("SELECT name FROM members ORDER BY position, id")]
        req_suggester, *_ = request_ai_context(conn)
        try:
            hardware = gpu.hardware_summary(db(), app.config["GPU_MONITOR"])
            result = req_suggester.suggest(description, board_tasks, members, hardware=hardware)
        except SuggestionError as e:
            return jsonify(e.to_json()), e.http_status
        tasks = result["tasks"]
        titles_by_id = {t["id"]: t["title"] for t in board_tasks}
        # No tasks + "reply": the message was not work to plan (e.g. "how are you").
        return jsonify(
            provider=req_suggester.provider_name,
            model=req_suggester.model,
            tasks=suggestion_preview(tasks, titles_by_id),
            issues=ai_suggest.validate_batch(tasks, titles_by_id),
            reply=result.get("reply"),
        )

    def invalid_batch(reason):
        return SuggestionError("invalid_batch", f"The task list is invalid: {reason}.", 400)

    @app.post("/api/suggestions/check")
    def check_suggestions():
        """Check a preview while it is edited: {tasks, selected} -> {issues, warnings}.

        Read-only. The same rules run again when the batch is accepted, so the
        browser shows exactly what saving would say.
        """
        body = request.get_json(silent=True) or {}
        try:
            result = ai_suggest.select_batch(
                body.get("tasks"), body.get("selected"), existing_titles(), error=invalid_batch
            )
        except SuggestionError as e:
            return jsonify(e.to_json()), e.http_status
        return jsonify(issues=result["issues"], warnings=result["warnings"])

    @app.post("/api/suggestions/accept")
    def accept_suggestions():
        """Validate the previewed batch and save tasks + dependencies together.

        Body: {tasks, selected}: the whole preview and the ticked ids (checked
        like /api/suggestions/check), or just {tasks}: exactly the tasks to save.
        """
        body = request.get_json(silent=True) or {}
        conn = db()
        titles_by_id = existing_titles()
        try:
            if "selected" in body:
                result = ai_suggest.select_batch(body.get("tasks"), body["selected"], titles_by_id, error=invalid_batch)
                tasks, problems = result["tasks"], result["issues"]
                if not tasks:
                    raise invalid_batch("select at least one task")
            else:
                tasks = ai_suggest.normalize_tasks(body.get("tasks"), error=invalid_batch)
                problems = ai_suggest.validate_batch(tasks, titles_by_id)
        except SuggestionError as e:
            return jsonify(e.to_json()), e.http_status
        if problems:
            return (
                jsonify(
                    error="Nothing was added. " + " ".join(problems),
                    code="invalid_dependencies",
                    problems=problems,
                ),
                422,
            )

        taken = set(titles_by_id)
        id_map = {t["id"]: new_task_id(taken) for t in tasks}
        try:
            insert_tasks(conn, tasks, id_map)
            conn.commit()
        except sqlite3.Error as e:
            conn.rollback()
            return jsonify(error=f"Nothing was added: the database rejected the tasks ({e}).", code="db_error"), 500

        return jsonify(board=build_board(conn), createdIds=[id_map[t["id"]] for t in tasks], idMap=id_map)

    # ---------- GPU list and bookings (rules in gpu.py) ----------
    # Tests pass a fake detector; the real one runs nvidia-smi on this machine.
    gpu.register_gpu_routes(app, db, build_board, now_iso, detector=gpu_detector or gpu.detect_local_gpus,
                            monitor=gpu_monitor, load_tasks=load_schedule_tasks)

    # Serve the built React app (npm run build) so one URL is enough.
    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def frontend(path):
        if not FRONTEND_DIST.exists():
            return (
                "Frontend not built. Run `npm install` and `npm run build` in frontend/, "
                "or use the Vite dev server (npm run dev).",
                404,
            )
        target = FRONTEND_DIST / path
        if path and target.is_file():
            return send_from_directory(FRONTEND_DIST, path)
        return send_from_directory(FRONTEND_DIST, "index.html")

    # Tasks created before AI estimates existed (or while the key was missing) get
    # theirs filled in automatically, one by one in the background.
    if estimate_backlog:
        backlog_suggester = app.config["SUGGESTER"]
        if use_cloud_ai:
            conn = connect(app.config["DB_TARGET"])
            try:
                default_cfg = ai_store.load_scope(conn, ai_store.DEFAULT_SCOPE, SAVED_ENV_KEYS)
            finally:
                conn.close()
            backlog_suggester = AiSuggester(environ=default_cfg)
        if can_estimate(backlog_suggester):
            app.config["GPU_ESTIMATE_RUNNER"](
                lambda: run_estimate_backlog(app.config["DB_TARGET"], backlog_suggester, pause=backlog_pause,
                                             monitor=gpu_monitor)
            )

    return app


LOCAL_ENV_PATH = BASE_DIR / ".env"
SAVED_ENV_KEYS = ("AI_PROVIDER",) + tuple(
    name for p in ai_suggest.PROVIDERS.values() for name in (p.key_env, p.model_env) if name
)


def read_env_file(env_path):
    """KEY=value pairs from an env file ({} when it does not exist)."""
    path = Path(env_path)
    stored = {}
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                stored[key] = val
    return stored


def write_env_file(env_path, values):
    """Replace the env file in one step, so a crash never leaves half a file."""
    path = Path(env_path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    os.replace(tmp, path)


def save_local_env(updates, env_path=LOCAL_ENV_PATH):
    """Merge updates (from the AI settings dialog) into backend/.env, keeping other values."""
    stored = read_env_file(env_path)
    merged = {**stored, **updates}
    if merged != stored:
        write_env_file(env_path, merged)


def load_local_env(env_path=LOCAL_ENV_PATH):
    """The AI settings saved in backend/.env by the AI settings dialog.

    backend/.env is the only source of the provider, model and keys: shell
    environment variables such as GROQ_API_KEY are not read, so a value left in
    a PowerShell window can never override what was saved in AI settings. Every
    way of starting the server (python backend/app.py, flask run) reads it."""
    stored = read_env_file(env_path)
    return {k: v for k, v in stored.items() if k in SAVED_ENV_KEYS and v}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    create_app().run(host="127.0.0.1", port=port, debug=False)

