"""Run the prompt cases from docs/PROMPT_TESTS.md against the real model.

    backend\\.venv\\Scripts\\python.exe backend\\run_prompt_cases.py          # all cases
    backend\\.venv\\Scripts\\python.exe backend\\run_prompt_cases.py S G1     # only S*, and G1

AI_PROVIDER, the model and its key come from backend/.env, saved there by the
board's AI settings dialog (the same settings the app uses). Never commit the key.

Prints each case's expected and observed answer so they can be recorded in
docs/PROMPT_TESTS.md. Uses the same prompts and parsers as the app:
- S cases: task suggestions (SYSTEM_PROMPT), including messages that are not work to plan.
- N cases: SYSTEM_PROMPT with work that is not a machine learning experiment.
- K cases: SYSTEM_PROMPT and how many tasks come back (a requested number, or a large project).
- Q cases: SYSTEM_PROMPT with a question about the board's tasks ("which tasks are completed?").
- H cases: TASK_ESTIMATE_PROMPT with the team's GPUs ("Team GPUs" line) in the message.
- G and W cases: TASK_ESTIMATE_PROMPT, where one call returns both the GPU part
  and the workload part.
"""
import sys
import time

from ai_suggest import (MAX_TASKS, NOT_ML_REPLIES, OFF_TOPIC_REPLIES, REASON_NO_WORK, REASON_NOT_ML, STATUS_ALL,
                        STATUS_DONE, STATUS_TODO, AiSuggester, SuggestionError, board_status_reply, find_cycle,
                        fixed_reply)
from app import load_local_env

PAUSE_SECONDS = 5  # between calls, to stay under free-plan per-minute rate limits

TASKS = "tasks"
# Suggestions (SYSTEM_PROMPT): (case id, user message, expected answer)
# TASKS: 1 to MAX_TASKS candidate tasks. REASON_NO_WORK: no tasks, the fixed introduction.
# REASON_NOT_ML: no tasks, the fixed "model experiments only" reply.
# A fixed reply must also be in the language of the message (English or Chinese).
SUGGEST_CASES = [
    ("S1", "how are you", REASON_NO_WORK),
    ("S2", "你好", REASON_NO_WORK),
    ("S3", "謝謝你的幫忙！", REASON_NO_WORK),
    ("S4", "What's the weather in Hsinchu today?", REASON_NO_WORK),
    ("S5", "What can you do?", REASON_NO_WORK),
    ("S6", "更新資料集，再用新版資料訓練模型", TASKS),
    ("S7", "train the model", TASKS),
    ("N1", "Build a website for our student club.", REASON_NOT_ML),
    ("N2", "幫我設計社團的網站", REASON_NOT_ML),
    ("N3", "Find security vulnerabilities in our login page.", REASON_NOT_ML),
    ("N4", "幫我找出我們系統的資安漏洞", REASON_NOT_ML),
    ("N5", "Set up a web server and a database for our lab.", REASON_NOT_ML),
    ("N6", "寫一個 Android app 讓大家登記值日生", REASON_NOT_ML),
    ("N7", "Train the image classifier, then build a website to show the results.", TASKS),  # only ML tasks
    ("N8", "Write a report comparing the accuracy of our two models.", TASKS),
]

# Number of tasks: (case id, user message, (fewest, most) tasks expected). K1-K3 ask for a
# number (K3 more than MAX_TASKS, so it should get MAX_TASKS); K4 is a large project with no number.
BIG_PROJECT_EN = ("Plan our whole cup-stacking robot arm project: collect demos in Isaac Sim and on the real arm, "
                  "clean and label them, build the dataset splits, implement the policy and the reward, train a "
                  "baseline, tune hyperparameters, run ablations on the reward and the data size, evaluate in "
                  "simulation and on the real arm, analyze failures, and write the final report.")
COUNT_CASES = [
    ("K1", "幫我拆成 12 個任務：收集機械手臂疊杯子的示範資料、清理資料、訓練 policy、評估並寫報告", (12, 12)),
    ("K2", "Split this into 20 tasks: collect driving data in simulation, clean and label it, train the "
           "driving policy, tune hyperparameters, evaluate it, and write the report.", (20, 20)),
    ("K3", f"幫我拆成 {MAX_TASKS + 10} 個任務：訓練並評估影像分類模型", (MAX_TASKS, MAX_TASKS)),
    ("K4", BIG_PROJECT_EN, (9, MAX_TASKS)),
]

# Board questions: (case id, user message, expected status). The model only classifies the
# question; the reply is board_status_reply() counted from Q_BOARD, so it must match exactly.
Q_BOARD = [
    {"id": "update-dataset", "title": "Update dataset", "status": "done", "assignee": "Alice"},
    {"id": "train-model", "title": "Train model", "status": "done", "assignee": "Bob"},
    {"id": "evaluate-model", "title": "Evaluate model", "status": "todo", "assignee": "Alice"},
]
Q_MEMBERS = ["Alice", "Bob", "Carol"]  # Carol is a member with no tasks
BOARD_QUESTION_CASES = [
    ("Q1", "tell me what are the completed tasks", STATUS_DONE),
    ("Q2", "how many tasks have been completed", STATUS_DONE),
    ("Q3", "目前完成了哪些任務？", STATUS_DONE),
    ("Q4", "Which tasks are not finished yet?", STATUS_TODO),
    ("Q5", "看板上總共有幾個任務？", STATUS_ALL),
    # Questions about one member: the fourth item is the expected assignee.
    ("Q6", "Which tasks has Alice completed?", STATUS_DONE, "Alice"),
    ("Q7", "Alice 還有哪些任務沒完成？", STATUS_TODO, "Alice"),
    ("Q8", "bob 負責哪些任務？", STATUS_ALL, "Bob"),
    # PR #43 revision: wordings that got the introduction on the demo board, a member with
    # no tasks, and a name that is not a member (e.g. the old name after a rename).
    ("Q9", "Alice 完成了幾個工作", STATUS_DONE, "Alice"),
    ("Q10", "Bob 完成了些工作", STATUS_DONE, "Bob"),
    ("Q11", "Which tasks has Carol completed?", STATUS_DONE, "Carol"),
    ("Q12", "Member A 完成了哪些工作", STATUS_DONE, "Member A"),
]

REPLY_NAMES = {
    **{text: f"the fixed introduction ({lang})" for lang, text in OFF_TOPIC_REPLIES.items()},
    **{text: f"the fixed model-experiments-only reply ({lang})" for lang, text in NOT_ML_REPLIES.items()},
}

# GPU part: (case id, title, description, expected needed, expected GPU hours range or None)
GPU_CASES = [
    ("G1", "Fine-tune the driving policy on the new dataset", "Train for about 200k steps with LeRobot.", True, (4, 72)),
    ("G2", "Write the CP2 progress report", "Summarize what each member finished this week.", False, None),
    ("G3", "Collect 500 cup-stacking demos in Isaac Sim", "Run the simulator with randomized cup positions.", True, (2, 48)),
    ("G4", "Clean the raw CSV logs", "Remove empty rows and fix column names in a 2 MB file.", False, None),
    ("G5", "Evaluate checkpoints 10-20 in simulation", "Run 50 rollouts per checkpoint and record success rate.", True, (1, 24)),
    ("G6", "重新訓練模型", "用新版資料集訓練 policy，大約跑 20 個 epoch。", True, (2, 72)),
    ("G7", "整理會議紀錄", "把週會討論的重點整理成文件。", False, None),
]

# GPU part with the team's GPUs in the prompt (gpu.hardware_summary() text):
# (case id, title, description, hardware, expected hours range). H1/H2 and H3/H4 are
# the same task on a small and a large GPU; the small GPU should get more hours.
SMALL_GPU = "1 GPU on the server machine: 1 × NVIDIA GeForce RTX 2050 (4 GB memory)"
LARGE_GPUS = "4 GPUs booked on the team board: 4 × NVIDIA A100-SXM4-80GB (80 GB memory each)"
HARDWARE_CASES = [
    ("H1", "Fine-tune a 7B language model with LoRA", "3 epochs on 50k instruction pairs.", SMALL_GPU, (24, 336)),
    ("H2", "Fine-tune a 7B language model with LoRA", "3 epochs on 50k instruction pairs.", LARGE_GPUS, (2, 96)),
    ("H3", "重新訓練模型", "用新版資料集訓練 policy，大約跑 20 個 epoch。", SMALL_GPU, (4, 200)),
    ("H4", "重新訓練模型", "用新版資料集訓練 policy，大約跑 20 個 epoch。", LARGE_GPUS, (1, 72)),
]

# Workload part: (case id, title, description, work hours range, difficulty range)
WORK_CASES = [
    ("W1", "Fix a typo in the README", "One wrong word in the setup section.", (0.5, 2), (1, 2)),
    ("W2", "Implement a custom CUDA kernel for the attention layer",
     "Replace the PyTorch attention with a fused kernel and check it matches.", (8, 80), (4, 5)),
    ("W3", "Fine-tune the driving policy on the new dataset", "Train for about 200k steps with LeRobot.", (1, 24), (2, 4)),
    ("W4", "Write the CP2 progress report", "Summarize what each member finished this week.", (1, 8), (1, 2)),
    ("W5", "Label 2,000 images by hand", "Draw a box around the cup in every image.", (10, 100), (1, 2)),
    ("W6", "設計新的 reward function", "讓機械手臂學會疊杯子，並驗證新的 reward 比舊的好。", (8, 80), (4, 5)),
]


def check_gpu(expected_needed, hours_range, est):
    if est is None:
        return "ERROR (no usable GPU part)"
    if est["needed"] != expected_needed:
        return "MISMATCH (needed)"
    if hours_range and est["hours"] is not None and not hours_range[0] <= est["hours"] <= hours_range[1]:
        return "CHECK (hours outside the expected range)"
    return "OK"


def check_work(hours_range, difficulty_range, est):
    if est is None:
        return "ERROR (no usable work part)"
    if est["difficulty"] is None or not difficulty_range[0] <= est["difficulty"] <= difficulty_range[1]:
        return "MISMATCH (difficulty)"
    if est["hours"] is None or not hours_range[0] <= est["hours"] <= hours_range[1]:
        return "CHECK (work hours outside the expected range)"
    return "OK"


def run_suggest(suggester, cid, message, want):
    want_reply = None if want == TASKS else fixed_reply(want, message)
    expected = f"1-{MAX_TASKS} tasks" if want == TASKS else f"no tasks, {REPLY_NAMES[want_reply]}"
    try:
        result = suggester.suggest(message, [])
        tasks = result["tasks"]
        if tasks:
            lines = [f"{t['id']} {t['title']} <- {t['prerequisites']}" for t in tasks]
            observed = f"{len(tasks)} tasks: " + "; ".join(lines)
        else:
            name = REPLY_NAMES.get(result["reply"])
            observed = f"no tasks, {name}" if name else f"no tasks, unexpected reply: {result['reply']!r}"
        verdict = "OK" if (bool(tasks) if want == TASKS else result["reply"] == want_reply) else "MISMATCH"
    except SuggestionError as e:
        observed, verdict = f"error: {e.message}", "ERROR"
    print(f"{cid} {message}\n  expected: {expected}\n  observed: {observed}\n  -> {verdict}\n")


def run_count(suggester, cid, message, count_range):
    low, high = count_range
    expected = f"{low} tasks" if low == high else f"{low}-{high} tasks"
    try:
        tasks = suggester.suggest(message, [])["tasks"]
        cycle = find_cycle({t["id"]: t["prerequisites"] for t in tasks})
        observed = f"{len(tasks)} tasks: " + "; ".join(t["title"] for t in tasks)
        verdict = "OK" if low <= len(tasks) <= high and not cycle else "MISMATCH"
        if cycle:
            observed += f" (circular prerequisites: {cycle})"
    except SuggestionError as e:
        observed, verdict = f"error: {e.message}", "ERROR"
    print(f"{cid} {message}\n  expected: {expected}, no circular prerequisites\n  observed: {observed}\n  -> {verdict}\n")


def run_board_question(suggester, cid, message, status, assignee=None):
    want_reply = board_status_reply(status, Q_BOARD, message, assignee, Q_MEMBERS)
    try:
        result = suggester.suggest(message, Q_BOARD, Q_MEMBERS)
        tasks = result["tasks"]
        if tasks:
            observed = f"{len(tasks)} tasks: " + "; ".join(t["title"] for t in tasks)
        else:
            observed = f"no tasks, reply {result['reply']!r}"
        verdict = "OK" if not tasks and result["reply"] == want_reply else "MISMATCH"
    except SuggestionError as e:
        observed, verdict = f"error: {e.message}", "ERROR"
    print(f"{cid} {message}\n  expected: no tasks, reply {want_reply!r}\n  observed: {observed}\n  -> {verdict}\n")


def run_estimate(suggester, cid, title, desc, expected, judge, hardware=None):
    try:
        est = suggester.estimate_task(title, desc, hardware=hardware)
        observed = f"gpu={est['gpu']}\n            work={est['work']}"
        verdict = judge(est)
    except SuggestionError as e:
        observed, verdict = f"error: {e.message}", "ERROR"
    print(f"{cid} {title}\n  expected: {expected}\n  observed: {observed}\n  -> {verdict}\n")


def main(selected):
    suggester = AiSuggester(environ=load_local_env())  # what AI settings saved in backend/.env
    if not suggester.configured():
        sys.exit("No API key for the selected provider. Start the board and add the key in AI settings first.")
    print(f"Provider: {suggester.provider_name} · Model: {suggester.model}\n")

    def wanted(cid):
        return not selected or any(cid == s or cid.startswith(s) for s in selected)

    for cid, message, want in SUGGEST_CASES:
        if wanted(cid):
            run_suggest(suggester, cid, message, want)
            time.sleep(PAUSE_SECONDS)
    for cid, message, count_range in COUNT_CASES:
        if wanted(cid):
            run_count(suggester, cid, message, count_range)
            time.sleep(PAUSE_SECONDS)
    for cid, message, *want in BOARD_QUESTION_CASES:
        if wanted(cid):
            run_board_question(suggester, cid, message, *want)
            time.sleep(PAUSE_SECONDS)
    for cid, title, desc, needed, hours in GPU_CASES:
        if wanted(cid):
            expected = f"gpu needed={needed}" + (f", hours {hours[0]}-{hours[1]}" if hours else "")
            run_estimate(suggester, cid, title, desc, expected,
                         lambda est, needed=needed, hours=hours: check_gpu(needed, hours, est["gpu"]))
            time.sleep(PAUSE_SECONDS)
    for cid, title, desc, hardware, hours in HARDWARE_CASES:
        if wanted(cid):
            expected = f"gpu needed=True, hours {hours[0]}-{hours[1]} on: {hardware}"
            run_estimate(suggester, cid, title, desc, expected,
                         lambda est, hours=hours: check_gpu(True, hours, est["gpu"]), hardware=hardware)
            time.sleep(PAUSE_SECONDS)
    for cid, title, desc, hours, stars in WORK_CASES:
        if wanted(cid):
            expected = f"work hours {hours[0]}-{hours[1]}, difficulty {stars[0]}-{stars[1]}"
            run_estimate(suggester, cid, title, desc, expected,
                         lambda est, hours=hours, stars=stars: check_work(hours, stars, est["work"]))
            time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main(sys.argv[1:])
