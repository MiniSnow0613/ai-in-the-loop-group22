"""Build (or reset) the evaluation snapshot board in backend/data/board_eval.db.

    python backend/seed_eval.py --serve         # rebuild for today and start the board (port 5008)
    python backend/seed_eval.py                 # only rebuild the snapshot database
    python backend/seed_eval.py --db PATH       # rebuild at another path
    python backend/seed_eval.py --port 5009     # with --serve: use another port
    python backend/seed_eval.py --chat-html     # also rewrite docs/evaluation/chat_log.html

This is the "with our tool" side of the evaluation in docs/evaluation/README.md.
The "without our tool" side is the group chat in docs/evaluation/chat_log.html,
generated from CHAT below, so both sides come from the same facts.

Scenario (from the evaluation prompt): four members train a Franka arm to
arrange cutlery with LeRobot. Two datasets are collected in NVIDIA Isaac Sim
(randomized cutlery positions, and noise added to the trajectory), ACT and
Diffusion Policy are trained on both, checkpoints are evaluated, and the
results are compared. The team shares one GPU, GPU 0.

The snapshot is "today" between 09:00 and 22:00, as seen by Member D:
- Member A finished the randomized-position dataset yesterday.
- Member C is still collecting the noisy-trajectory dataset (ready tomorrow 18:00).
- Member B is training ACT on the randomized dataset on GPU 0 (08:00-22:00 today).
- Member D trains Diffusion Policy on the randomized dataset next: GPU 0 is
  booked for it from 22:00 today to 14:00 tomorrow (16 GPU hours, 1 GPU, 20 GB).
- Member A collects the next dataset version (v2) from tomorrow 10:00.
The chat never says when GPU 0 is free, when v2 starts, or what D's next task
needs; the board shows all three.

Times are fixed hours relative to the day the script runs, and the server
compares them with the real clock. Build the board on the day of the session,
and run the session between 09:00 and 22:00: after the chat's last message of
today and while the ACT job is running "now".
--serve does both steps and starts the server with BOARD_LOCAL_GPUS=0
(otherwise a machine with an NVIDIA GPU shows only its own GPUs and hides
GPU 0) and BOARD_ESTIMATE_BACKLOG=0.
The main board (data/board.db) and the demo boards are never touched.
"""
import argparse
import html
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import app as app_mod
import db as db_mod
import schedule
from app import DEFAULT_DB_PATH, SCHEMA, connect, now_iso

SERVE_PORT = 5008  # not the main board's 5000, so both can run at once
BACKEND_DIR = Path(__file__).resolve().parent
EVAL_DB_PATH = BACKEND_DIR / "data" / "board_eval.db"
CHAT_HTML_PATH = BACKEND_DIR.parent / "docs" / "evaluation" / "chat_log.html"
PROTECTED = (DEFAULT_DB_PATH, BACKEND_DIR / "data" / "board_demo.db", BACKEND_DIR / "data" / "board_empty_demo.db")

# The session runs after the chat's last message of today (08:45) and while the
# ACT job (08:00-22:00) is running, so the chat and the board describe the same moment.
SESSION_START, SESSION_END = "09:00", "22:00"

MEMBERS = [
    ("member-a", "Member A"),
    ("member-b", "Member B"),
    ("member-c", "Member C"),
    ("member-d", "Member D"),
]
PARTICIPANT = "member-d"  # "you" in the questions

GPU_ID = "eval-gpu-0"
GPUS = [(GPU_ID, "GPU 0", 24, "NVIDIA GeForce RTX 4090")]

# Task titles follow the AI Assistant's suggestions for the evaluation prompt
# (Groq openai/gpt-oss-20b, 2026-12-19), plus the next dataset version.
DATA_RANDOM = "eval-data-random"
DATA_NOISY = "eval-data-noisy"
TRAIN_ACT_RANDOM = "eval-act-random"
TRAIN_ACT_NOISY = "eval-act-noisy"
TRAIN_DP_RANDOM = "eval-dp-random"
TRAIN_DP_NOISY = "eval-dp-noisy"
EVAL_ACT_RANDOM = "eval-eval-act-random"
EVAL_ACT_NOISY = "eval-eval-act-noisy"
EVAL_DP_RANDOM = "eval-eval-dp-random"
EVAL_DP_NOISY = "eval-eval-dp-noisy"
COMPARE = "eval-compare"
DATA_RANDOM_V2 = "eval-data-random-v2"


def task(tid, title, assignee, status, prereqs, desc, plan=None, gpu=None, work=(None, None)):
    """plan = (first day, start time, last day, end time), days counted from today.
    gpu = (GPU hours, GPUs at once, memory per GPU in GB), None = no GPU.
    work = (work hours, difficulty 1-5)."""
    return {"id": tid, "title": title, "assignee": assignee, "status": status, "prereqs": prereqs,
            "desc": desc, "plan": plan, "gpu": gpu, "work": work}


TASKS = [
    task(DATA_RANDOM, "Collect randomized cutlery dataset in Isaac Sim", "member-a", "done", [],
         "Record 200 demonstrations in Isaac Sim with randomized cutlery positions. "
         "Collected on the simulation workstation; saved to the NAS as LeRobot format.",
         plan=(-3, "09:00", -1, "18:00"), work=(10, 3)),
    task(DATA_NOISY, "Collect noisy trajectory dataset in Isaac Sim", "member-c", "todo", [],
         "Record 200 demonstrations with noise added to the arm trajectory. The first run used the "
         "wrong noise scale and is being re-collected. Runs on the simulation workstation.",
         plan=(-1, "09:00", 1, "18:00"), work=(12, 3)),
    task(TRAIN_ACT_RANDOM, "Train ACT policy on randomized dataset", "member-b", "todo", [DATA_RANDOM],
         "Train ACT with LeRobot on the randomized cutlery dataset and save a checkpoint every 10k steps.",
         plan=(0, "08:00", 0, "22:00"), gpu=(14, 1, 16), work=(4, 2)),
    task(TRAIN_DP_RANDOM, "Train Diffusion policy on randomized dataset", "member-d", "todo", [DATA_RANDOM],
         "Train Diffusion Policy with LeRobot on the randomized cutlery dataset and save a checkpoint "
         "every 10k steps.",
         plan=(0, "22:00", 1, "14:00"), gpu=(16, 1, 20), work=(4, 3)),
    task(DATA_RANDOM_V2, "Collect randomized cutlery dataset v2 (more cutlery types)", "member-a", "todo",
         [DATA_RANDOM],
         "Next dataset version: the randomized setup with spoons and chopsticks added. "
         "Runs on the simulation workstation.",
         plan=(1, "10:00", 2, "18:00"), work=(10, 3)),
    # Task Pool: not assigned or scheduled yet.
    task(TRAIN_ACT_NOISY, "Train ACT policy on noisy dataset", None, "todo", [DATA_NOISY],
         "Train ACT with LeRobot on the noisy trajectory dataset.", gpu=(13, 1, 16), work=(4, 2)),
    task(TRAIN_DP_NOISY, "Train Diffusion policy on noisy dataset", None, "todo", [DATA_NOISY],
         "Train Diffusion Policy with LeRobot on the noisy trajectory dataset.", gpu=(16, 1, 20), work=(4, 3)),
    task(EVAL_ACT_RANDOM, "Evaluate ACT checkpoints on randomized dataset", None, "todo", [TRAIN_ACT_RANDOM],
         "Run every saved ACT checkpoint in Isaac Sim and record the success rate.", gpu=(3, 1, 12), work=(3, 2)),
    task(EVAL_ACT_NOISY, "Evaluate ACT checkpoints on noisy dataset", None, "todo", [TRAIN_ACT_NOISY],
         "Run every saved ACT checkpoint in Isaac Sim and record the success rate.", gpu=(3, 1, 12), work=(3, 2)),
    task(EVAL_DP_RANDOM, "Evaluate Diffusion checkpoints on randomized dataset", None, "todo", [TRAIN_DP_RANDOM],
         "Run every saved Diffusion Policy checkpoint in Isaac Sim and record the success rate.",
         gpu=(4, 1, 12), work=(3, 2)),
    task(EVAL_DP_NOISY, "Evaluate Diffusion checkpoints on noisy dataset", None, "todo", [TRAIN_DP_NOISY],
         "Run every saved Diffusion Policy checkpoint in Isaac Sim and record the success rate.",
         gpu=(4, 1, 12), work=(3, 2)),
    task(COMPARE, "Compare results across policies and datasets", None, "todo",
         [EVAL_ACT_RANDOM, EVAL_ACT_NOISY, EVAL_DP_RANDOM, EVAL_DP_NOISY],
         "Compare the success rates of ACT and Diffusion Policy on both datasets and across checkpoints.",
         work=(6, 3)),
]

# GPU 0 bookings: (id, task id, status, (day, time), (day, time)).
BOOKINGS = [
    ("eval-booking-act", TRAIN_ACT_RANDOM, "running", (0, "08:00"), (0, "22:00")),
    ("eval-booking-dp", TRAIN_DP_RANDOM, "planned", (0, "22:00"), (1, "14:00")),
]

# The group chat before the snapshot, oldest first: (day, "HH:MM", member id, text).
# It must answer the six chat questions in docs/evaluation/README.md, and never say
# when GPU 0 is free, when the next dataset version starts, or what D's next task needs
# (test_seed_eval.py checks the board facts against it).
CHAT = [
    (-3, "10:02", "member-a", "大家早，餐具擺放那個實驗今天開始動工囉"),
    (-3, "10:05", "member-a", "我先分一下：我收隨機餐具位置那份資料，C 收軌跡加雜訊那份，B 用 ACT 訓練，D 用 Diffusion 訓練。eval 跟比較結果等模型出來再分"),
    (-3, "10:06", "member-c", "OK"),
    (-3, "10:07", "member-b", "沒問題"),
    (-3, "10:11", "member-d", "好，兩份資料都要各跑一次對吧"),
    (-3, "10:12", "member-a", "對，ACT 跟 Diffusion 都要在兩份資料上各訓練一次"),
    (-3, "12:30", "member-b", "有人要訂便當嗎"),
    (-3, "12:31", "member-c", "+1 雞腿"),
    (-3, "12:31", "member-d", "我排骨"),
    (-3, "16:40", "member-c", "Isaac Sim 那台模擬機好卡，有人在上面開別的東西嗎"),
    (-3, "16:52", "member-a", "我在收資料，應該是我"),
    (-2, "09:15", "member-b", "訓練用的 config 我先開好了，ACT 跟 Diffusion 都放在 repo 的 configs/ 底下"),
    (-2, "09:20", "member-d", "感謝"),
    (-2, "11:03", "member-c", "雜訊的大小要設多少？"),
    (-2, "11:10", "member-a", "先用 0.01 看看吧"),
    (-2, "15:30", "member-a", "隨機位置那份收了一半了"),
    (-2, "17:45", "member-c", "有人知道 NAS 帳號是哪個嗎"),
    (-2, "17:46", "member-b", "釘選訊息裡面有"),
    (-1, "10:20", "member-c", "加雜訊那批今天晚上應該收得完"),
    (-1, "14:02", "member-d", "GPU0 現在有人在用嗎？我想先測一下 Diffusion 的 config 能不能跑"),
    (-1, "14:05", "member-b", "沒人在用吧"),
    (-1, "14:40", "member-d", "測完了，config 沒問題"),
    (-1, "17:58", "member-a", "隨機位置那份收好了！放在 NAS 的 datasets/cutlery_random 底下"),
    (-1, "18:01", "member-b", "讚，那我明天早上開始跑 ACT"),
    (-1, "18:03", "member-d", "那我 Diffusion 也用這份，等 B 跑完 GPU 再換我"),
    (-1, "18:10", "member-a", "之後要不要再收一版，多加湯匙跟筷子？現在只有刀叉"),
    (-1, "18:12", "member-c", "好啊，不然場景太單調"),
    (-1, "18:15", "member-a", "那下一版我來收，時間我再排一下"),
    (-1, "21:30", "member-c", "糟糕，雜訊參數設錯了，剛剛那批要重收 QQ"),
    (0, "07:52", "member-b", "早"),
    (0, "08:02", "member-b", "我開始用 GPU0 跑 ACT 了，用隨機位置那份"),
    (0, "08:05", "member-d", "大概要跑多久？"),
    (0, "08:07", "member-b", "我也不確定，跑完再跟大家說"),
    (0, "08:15", "member-c", "雜訊那批重新開始收了，明天傍晚應該會好"),
    (0, "08:17", "member-a", "辛苦了"),
    (0, "08:30", "member-a", "D 你的 Diffusion 要跑多久？我想抓一下大家用 GPU 的時間"),
    (0, "08:34", "member-d", "還沒算欸，我晚點看一下"),
    (0, "08:41", "member-c", "會議室今天被借走了，站會改線上開喔"),
    (0, "08:42", "member-b", "收到"),
    (0, "08:45", "member-d", "OK"),
]


def at(day, hhmm, today):
    return f"{(today + timedelta(days=day)).isoformat()}T{hhmm}"


def planned_times(today=None):
    """{task id: (planned_start, planned_end)} for the scheduled tasks."""
    today = today or date.today()
    return {t["id"]: (at(t["plan"][0], t["plan"][1], today), at(t["plan"][2], t["plan"][3], today))
            for t in TASKS if t["plan"]}


def bookings(today=None):
    today = today or date.today()
    return [{"id": bid, "gpu_id": GPU_ID, "task_id": tid, "status": status,
             "start_at": at(*start, today), "end_at": at(*end, today)}
            for bid, tid, status, start, end in BOOKINGS]


def board_tasks(today=None):
    """The tasks as schedule.py sees them."""
    plans = planned_times(today)
    return {
        t["id"]: {
            "id": t["id"], "title": t["title"], "status": t["status"], "assignee_id": t["assignee"],
            "planned_start": plans.get(t["id"], (None, None))[0],
            "planned_end": plans.get(t["id"], (None, None))[1],
            "prerequisites": t["prereqs"],
            "needs_gpu": bool(t["gpu"]),
            "gpu_hours": t["gpu"][0] if t["gpu"] else None,
            "gpu_count": t["gpu"][1] if t["gpu"] else None,
            "gpu_memory_gb": t["gpu"][2] if t["gpu"] else None,
            "gpu_done_hours": 0,
        }
        for t in TASKS
    }


def check_scenario(today=None):
    """Fail loudly if the snapshot contradicts the board's own rules."""
    status = {t["id"]: t["status"] for t in TASKS}
    for t in TASKS:
        unknown = [d for d in t["prereqs"] if d not in status]
        if unknown:
            raise ValueError(f"{t['id']} depends on unknown task(s): {unknown}")
        if t["status"] == "done" and any(status[d] != "done" for d in t["prereqs"]):
            raise ValueError(f"{t['id']} is done but has an unfinished prerequisite")
    tasks = board_tasks(today)
    booked = bookings(today)
    for b in booked:
        if b["status"] == "running" and any(status[d] != "done" for d in tasks[b["task_id"]]["prerequisites"]):
            raise ValueError(f"{b['id']} is running but its task has unfinished prerequisites")
        start, end = tasks[b["task_id"]]["planned_start"], tasks[b["task_id"]]["planned_end"]
        if not (start <= b["start_at"] and b["end_at"] <= end):
            raise ValueError(f"{b['id']} is outside its task's planned time")
    ordered = sorted(booked, key=lambda b: b["start_at"])
    for first, second in zip(ordered, ordered[1:]):
        if second["start_at"] < first["end_at"]:
            raise ValueError(f"{first['id']} and {second['id']} overlap on GPU 0")
    resources = {"gpus": [{"id": gid, "memory_gb": mem} for gid, _, mem, _ in GPUS],
                 "bookings": [{k: b[k] for k in ("gpu_id", "task_id", "start_at", "end_at")} for b in booked]}
    errors = [i for issues in schedule.board_issues(tasks, resources).values() for i in issues
              if i["severity"] == "error"]
    if errors:
        raise ValueError("Snapshot breaks the schedule rules: " + "; ".join(i["message"] for i in errors))


def build(db_path, today=None):
    remote = db_mod.is_remote(db_path)
    if not remote:
        db_path = Path(db_path).resolve()
        if db_path in {p.resolve() for p in PROTECTED}:
            sys.exit(f"Refusing to overwrite another board's database: {db_path}")
        db_path.parent.mkdir(parents=True, exist_ok=True)
    check_scenario(today)
    plans = planned_times(today)

    conn = connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")  # allow dropping in any order
        for table in ("gpu_bookings", "gpus", "task_dependencies", "tasks", "members", "meta"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA foreign_keys = ON")

        ts = now_iso()
        # Seeded flags stop app.init_db() from adding the example cards or the default GPU.
        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [("seeded", ts), ("dependencies_migrated", ts), ("demo", "group22-eval"), ("gpus_seeded", ts)],
        )
        conn.executemany(
            "INSERT INTO gpus (id, name, memory_gb, model, active, position) VALUES (?, ?, ?, ?, 1, ?)",
            [(gid, name, mem, model, i) for i, (gid, name, mem, model) in enumerate(GPUS)],
        )
        conn.executemany(
            "INSERT INTO members (id, name, position) VALUES (?, ?, ?)",
            [(mid, name, i) for i, (mid, name) in enumerate(MEMBERS)],
        )
        # Every estimate is set by a person and marked done, so the start-up
        # estimate backlog has nothing to fill in.
        conn.executemany(
            """INSERT INTO tasks
               (id, title, is_example, assignee_id, status, position, updated_at, description,
                needs_gpu, gpu_hours, gpu_hours_source, gpu_estimate_status, gpu_count, gpu_memory_gb,
                planned_start, planned_end, work_hours, difficulty, work_source, difficulty_source)
               VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, 'user', 'done', ?, ?, ?, ?, ?, ?, 'user', 'user')""",
            [
                (t["id"], t["title"], t["assignee"], t["status"], position, ts, t["desc"],
                 int(bool(t["gpu"])), *(t["gpu"] or (None, None, None)),
                 *plans.get(t["id"], (None, None)), *t["work"])
                for position, t in enumerate(TASKS)
            ],
        )
        conn.executemany(
            "INSERT INTO task_dependencies (task_id, prerequisite_id) VALUES (?, ?)",
            [(t["id"], dep) for t in TASKS for dep in t["prereqs"]],
        )
        conn.executemany(
            """INSERT INTO gpu_bookings (id, gpu_id, task_id, label, start_at, end_at, status, created_at, updated_at)
               VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)""",
            [(b["id"], b["gpu_id"], b["task_id"], b["start_at"], b["end_at"], b["status"], ts, ts)
             for b in bookings(today)],
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


# ---------- the group chat (no tool) ----------

DAY_LABELS = {-3: "3 天前", -2: "前天", -1: "昨天", 0: "今天"}
AVATAR_COLORS = {"member-a": "#c0612b", "member-b": "#2f7d6d", "member-c": "#6a55a8", "member-d": "#3b6fb6"}

CHAT_STYLE = """
* { box-sizing: border-box; }
body { margin: 0; background: #e9ecef; font-family: "Microsoft JhengHei", "PingFang TC", "Noto Sans TC", sans-serif; color: #222; }
.chat { max-width: 720px; margin: 0 auto; min-height: 100vh; background: #f4f5f7; display: flex; flex-direction: column; }
header { position: sticky; top: 0; background: #3a4656; color: #fff; padding: 14px 18px; z-index: 1; }
header h1 { margin: 0; font-size: 17px; font-weight: 600; }
header p { margin: 2px 0 0; font-size: 12px; opacity: .8; }
main { padding: 8px 14px 24px; flex: 1; }
.day { text-align: center; margin: 18px 0 10px; }
.day span { background: rgba(0,0,0,.18); color: #fff; font-size: 12px; padding: 3px 12px; border-radius: 10px; }
.msg { display: flex; align-items: flex-start; gap: 8px; margin: 8px 0; }
.avatar { flex: none; width: 34px; height: 34px; border-radius: 50%; color: #fff; font-weight: 700; display: flex; align-items: center; justify-content: center; font-size: 15px; }
.body { max-width: 78%; }
.name { font-size: 12px; color: #666; margin: 0 0 3px 2px; }
.line { display: flex; align-items: flex-end; gap: 6px; }
.bubble { background: #fff; border-radius: 14px; padding: 8px 12px; font-size: 15px; line-height: 1.5; box-shadow: 0 1px 1px rgba(0,0,0,.06); white-space: pre-wrap; word-break: break-word; }
time { font-size: 11px; color: #888; white-space: nowrap; }
.me { flex-direction: row-reverse; }
.me .line { flex-direction: row-reverse; }
.me .bubble { background: #cfe6c4; }
.me .name { text-align: right; margin-right: 2px; }
"""


def chat_html():
    """The group chat as a self-contained HTML page (no scripts, no outside files)."""
    names = dict(MEMBERS)
    parts = []
    day = None
    for d, hhmm, who, text in CHAT:
        if d != day:
            parts.append(f'<div class="day"><span>{DAY_LABELS[d]}</span></div>')
            day = d
        me = who == PARTICIPANT
        name = names[who] + ("（你）" if me else "")
        parts.append(
            f'<div class="msg{" me" if me else ""}">'
            f'<div class="avatar" style="background:{AVATAR_COLORS[who]}">{names[who][-1]}</div>'
            f'<div class="body"><div class="name">{html.escape(name)}</div>'
            f'<div class="line"><div class="bubble">{html.escape(text)}</div><time>{hhmm}</time></div></div></div>'
        )
    messages = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>餐具擺放實驗小組 - 群組對話</title>
<!-- Generated by backend/seed_eval.py (python backend/seed_eval.py --chat-html). Edit CHAT there, not this file. -->
<style>{CHAT_STYLE}</style>
</head>
<body>
<div class="chat">
<header><h1>餐具擺放實驗小組（4）</h1><p>Member A、Member B、Member C、Member D（你）</p></header>
<main>
{messages}
</main>
</div>
</body>
</html>
"""


def write_chat_html(path=CHAT_HTML_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(chat_html(), encoding="utf-8", newline="\n")
    return path


def session_warning(now=None):
    """A sentence when the board is built outside the session hours, else None."""
    now = now or datetime.now()
    if not SESSION_START <= now.strftime("%H:%M") < SESSION_END:
        return (f"Note: it is {now:%H:%M}. Run the session (and rebuild the board) between "
                f"{SESSION_START}-{SESSION_END}: after the chat's last message of today and while "
                "GPU 0's ACT job is running.")
    return None


def serve(db_path, port=SERVE_PORT, create_app=None):
    """Start the board server on the snapshot with the evaluation settings
    (blocks until Ctrl+C). Sets the variables before the app is created,
    because create_app() reads them."""
    os.environ["BOARD_DB_PATH"] = str(db_path)
    os.environ["BOARD_LOCAL_GPUS"] = "0"       # show GPU 0, not this machine's own GPUs
    os.environ["BOARD_ESTIMATE_BACKLOG"] = "0"  # no background AI estimates changing the board
    create_app = create_app or app_mod.create_app
    print(f"Evaluation board: http://localhost:{port}  (Ctrl+C stops it; run this command again to reset)")
    create_app(db_path=db_path).run(host="127.0.0.1", port=port, debug=False)


def main(argv=None, serve_fn=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=EVAL_DB_PATH, help="output path (default: data/board_eval.db)")
    parser.add_argument("--chat-html", nargs="?", const=CHAT_HTML_PATH, default=None, metavar="PATH",
                        help="also write the group chat page (default: docs/evaluation/chat_log.html)")
    parser.add_argument("--serve", action="store_true",
                        help="after rebuilding, start the board server on the snapshot")
    parser.add_argument("--port", type=int, default=SERVE_PORT, help=f"port for --serve (default: {SERVE_PORT})")
    args = parser.parse_args(argv)
    path = build(args.db)
    print(f"Evaluation board rebuilt: {path} ({len(MEMBERS)} members, {len(TASKS)} tasks, "
          f"{len(BOOKINGS)} GPU 0 bookings)")
    if args.chat_html:
        print(f"Group chat written: {write_chat_html(args.chat_html)}")
    warning = session_warning()
    if warning:
        print(warning)
    if args.serve:
        (serve_fn or serve)(path, args.port)


if __name__ == "__main__":
    main()
