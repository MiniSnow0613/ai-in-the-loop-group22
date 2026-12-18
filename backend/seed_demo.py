"""Build (or reset) the Group 22 demo board in backend/data/board_demo.db.

    python backend/seed_demo.py             # rebuild the demo database
    python backend/seed_demo.py --db PATH   # rebuild at another path

Every run restores the same starting point. Tables are dropped and recreated
inside the existing file, so a reset also works while the demo server is
running (refresh the page afterwards). The main board (data/board.db) is
never touched: the script refuses to write to it.

The cards are an example machine learning experiment: training a Franka arm
to set a table with the LeRobot framework. Data is collected in NVIDIA Isaac
Sim in three versions, ACT and Diffusion Policy are trained on it, both are
evaluated in Isaac Sim, and the results are compared.

Scenario: "Train ACT policy" starts in the Task Pool and needs the three
datasets (A's is collected, B's and C's not yet), while D's pilot GPU run is
on its own chain.
"""
import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import db as db_mod
import schedule
from app import DEFAULT_DB_PATH, SCHEMA, connect, now_iso

DEMO_DB_PATH = Path(__file__).resolve().parent / "data" / "board_demo.db"

MEMBERS = [
    ("member-a", "Member A"),
    ("member-b", "Member B"),
    ("member-c", "Member C"),
    ("member-d", "Member D"),
]

# id, title, assignee (None = Task Pool), status, prerequisite ids, description.
TASKS = [
    # A: simulation scene, dataset 1 and the evaluation script
    ("demo-sim-scene", "Build Isaac Sim table-setting scene", "member-a", "done", [],
     "Set up the Franka arm, the table and the tableware in NVIDIA Isaac Sim, with a scripted "
     "demonstration of the table-setting task."),
    ("demo-dataset-1", "Collect dataset 1: fixed start, noisy trajectory", "member-a", "done",
     ["demo-sim-scene", "demo-traj-noise"],
     "Record demonstrations in Isaac Sim with fixed initial positions and noise added to the arm "
     "trajectory. Rendering the camera images needs a GPU."),
    ("demo-eval-script", "Write Isaac Sim evaluation script", "member-a", "todo", ["demo-sim-scene"],
     "Write the script that runs a trained policy in Isaac Sim and reports the success rate "
     "of placing each piece of tableware."),
    # B: randomized start positions and dataset 2
    ("demo-random-start", "Add randomized start positions", "member-b", "done", ["demo-sim-scene"],
     "Randomize the initial positions of the arm and the tableware at the start of each episode."),
    ("demo-dataset-2", "Collect dataset 2: random start, clean trajectory", "member-b", "todo",
     ["demo-random-start"],
     "Record demonstrations with random initial positions and no trajectory noise. "
     "Rendering the camera images needs a GPU."),
    # C: trajectory noise and dataset 3
    ("demo-traj-noise", "Add arm trajectory noise", "member-c", "done", ["demo-sim-scene"],
     "Add configurable noise to the scripted arm trajectory."),
    ("demo-dataset-3", "Collect dataset 3: random start, noisy trajectory", "member-c", "todo",
     ["demo-random-start", "demo-traj-noise"],
     "Record demonstrations with random initial positions and trajectory noise. "
     "Rendering the camera images needs a GPU."),
    # D: training setup, independent of data collection
    ("demo-train-config", "Set up LeRobot training config", "member-d", "done", [],
     "Prepare the LeRobot training configs for ACT and Diffusion Policy."),
    ("demo-pilot-run", "Pilot run: time one epoch of ACT and Diffusion Policy", "member-d", "todo",
     ["demo-train-config"],
     "Train each policy for one epoch on a small sample to measure GPU memory and time per epoch, "
     "then suggest the number of epochs and the GPU hours for full training."),
    # Task Pool (unassigned)
    ("demo-train-act", "Train ACT policy", None, "todo",
     ["demo-dataset-1", "demo-dataset-2", "demo-dataset-3"],
     "Train ACT on each of the three datasets with LeRobot."),
    ("demo-train-dp", "Train Diffusion Policy", None, "todo",
     ["demo-dataset-1", "demo-dataset-2", "demo-dataset-3"],
     "Train Diffusion Policy on each of the three datasets with LeRobot."),
    ("demo-evaluate", "Evaluate policies in Isaac Sim", None, "todo",
     ["demo-train-act", "demo-train-dp", "demo-eval-script"],
     "Run the evaluation script in Isaac Sim for every trained policy and dataset."),
    ("demo-analyze", "Analyze results and propose improvements", None, "todo", ["demo-evaluate"],
     "Compare the success rates across datasets and policies, and propose what to change next."),
]

# GPUs on the GPU schedule tab. No bookings: they depend on the date of the demo.
GPUS = [
    ("demo-gpu-0", "lab-server / GPU 0", 24),
    ("demo-gpu-1", "lab-server / GPU 1", 24),
]


# Planned time on the Timeline, as (first day, last day) counted from Monday of
# the week the demo is built (0 = that Monday), plus estimated human work hours.
# A task runs from 09:00 on its first day to 18:00 on its last day. Finished
# work is in the past; the four Task Pool cards have no time.
DAY_START, DAY_END = "09:00", "18:00"
PLAN = {
    "demo-sim-scene": (-7, -6, 12),
    "demo-dataset-1": (-3, -2, 8),
    "demo-eval-script": (1, 3, 12),
    "demo-random-start": (-5, -4, 6),
    "demo-dataset-2": (0, 2, 8),
    "demo-traj-noise": (-5, -4, 6),
    "demo-dataset-3": (0, 3, 8),
    "demo-train-config": (-5, -3, 6),
    "demo-pilot-run": (1, 2, 4),
}


def planned_dates(today=None):
    """{task id: (planned_start, planned_end, work_hours)} for the week of `today`."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    return {
        tid: (f"{(monday + timedelta(days=a)).isoformat()}T{DAY_START}",
              f"{(monday + timedelta(days=b)).isoformat()}T{DAY_END}", hours)
        for tid, (a, b, hours) in PLAN.items()
    }


def check_scenario(today=None):
    """Fail loudly if the seed data contradicts the board's own rules."""
    status = {t[0]: t[3] for t in TASKS}
    prereqs = {t[0]: t[4] for t in TASKS}
    for tid, deps in prereqs.items():
        unknown = [d for d in deps if d not in status]
        if unknown:
            raise ValueError(f"{tid} depends on unknown task(s): {unknown}")
        if status[tid] == "done" and any(status[d] != "done" for d in deps):
            raise ValueError(f"{tid} is done but has an unfinished prerequisite")
    plans = planned_dates(today)
    unknown = set(plans) - set(status)
    if unknown:
        raise ValueError(f"PLAN names unknown task(s): {sorted(unknown)}")
    board = {
        tid: {"id": tid, "title": title, "status": st, "assignee_id": who,
              "planned_start": plans.get(tid, (None,))[0], "planned_end": plans.get(tid, (None, None))[1],
              "prerequisites": deps}
        for tid, title, who, st, deps, _ in TASKS
    }
    errors = [i for issues in schedule.board_issues(board).values() for i in issues if i["severity"] == "error"]
    if errors:
        raise ValueError("Demo dates break the schedule rules: " + "; ".join(i["message"] for i in errors))


def build(db_path, today=None):
    remote = db_mod.is_remote(db_path)
    if not remote:
        db_path = Path(db_path).resolve()
        if db_path == DEFAULT_DB_PATH.resolve():
            sys.exit(f"Refusing to overwrite the main board database: {db_path}")
        db_path.parent.mkdir(parents=True, exist_ok=True)
    check_scenario(today)
    plans = planned_dates(today)

    conn = connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")  # allow dropping in any order
        for table in ("gpu_bookings", "gpus", "task_dependencies", "tasks", "members", "meta"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA foreign_keys = ON")

        ts = now_iso()
        # Mark as seeded (so app.init_db() never adds the two example cards here)
        # and as already using task_dependencies (nothing legacy to migrate).
        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [("seeded", ts), ("dependencies_migrated", ts), ("demo", "group22-dev"), ("gpus_seeded", ts)],
        )
        conn.executemany(
            "INSERT INTO gpus (id, name, memory_gb, active, position) VALUES (?, ?, ?, 1, ?)",
            [(gid, name, mem, i) for i, (gid, name, mem) in enumerate(GPUS)],
        )
        conn.executemany(
            "INSERT INTO members (id, name, position) VALUES (?, ?, ?)",
            [(mid, name, i) for i, (mid, name) in enumerate(MEMBERS)],
        )
        conn.executemany(
            """INSERT INTO tasks
               (id, title, is_example, assignee_id, status, waiting_text,
                position, updated_at, description, summary,
                planned_start, planned_end, work_hours)
               VALUES (?, ?, 0, ?, ?, NULL, ?, ?, ?, NULL, ?, ?, ?)""",
            [
                (tid, title, assignee, status, position, ts, desc, *plans.get(tid, (None, None, None)))
                for position, (tid, title, assignee, status, _, desc) in enumerate(TASKS)
            ],
        )
        conn.executemany(
            "INSERT INTO task_dependencies (task_id, prerequisite_id) VALUES (?, ?)",
            [(tid, dep) for tid, _, _, _, deps, _ in TASKS for dep in deps],
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=DEMO_DB_PATH, help="output path (default: data/board_demo.db)")
    path = build(parser.parse_args().db)
    print(f"Demo board rebuilt: {path} ({len(MEMBERS)} members, {len(TASKS)} tasks)")


if __name__ == "__main__":
    main()
