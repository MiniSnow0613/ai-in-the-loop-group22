# Evaluation materials: group chat vs. task board

Participants answer the same nine questions twice, as **Member D**:

- **Without our tool:** they read only the team's group chat, [`chat_log.html`](chat_log.html).
- **With our tool:** they use the board in the state built by [`backend/seed_eval.py`](../../backend/seed_eval.py).

Both come from the same facts in `seed_eval.py`. The chat answers six questions. It never says when GPU 0 will be free, when the next dataset version starts, or what Member D's next task needs. The board answers all nine. `backend/test_seed_eval.py` checks this.

## Scenario prompt

> We're using lerobot framework to train Franka robot arm to perform cutlery arrangements with different policies. Two versions of the dataset need to be collected in NVIDIA Issac Sim. One with randomized cutlery position, the other with noises added to the trajectory. Then use ACT and Diffusion policy to train on both versions. Run the evaluation on different checkpoints, then compare the results.

The board's task titles are the AI Assistant's suggestions for this prompt (Groq `openai/gpt-oss-20b`, 2026-12-19). One task is added: the next dataset version (v2).

## Running a session

1. **Rebuild the board and start the server with one command, on the day of the session, from the repo root:**

   ```powershell
   .\backend\.venv\Scripts\python.exe backend\seed_eval.py --serve
   ```

   Then open http://localhost:5008. The command:
   - rebuilds the snapshot for today. Times are fixed hours relative to the day it runs, and the server compares them with the real clock, so a board built on another day gives wrong answers.
   - starts the server with `BOARD_LOCAL_GPUS=0`, so a machine with an NVIDIA GPU does not show only its own GPUs and hide GPU 0.
   - starts it with `BOARD_ESTIMATE_BACKLOG=0`, so background AI estimates do not change the board.

   Use `--port 5009` if port 5008 is taken.

2. **Run the session between 09:00 and 22:00.** The chat's last message of today is at 08:45, and Member B's ACT job runs on GPU 0 from 08:00 to 22:00. Inside these hours no chat message is "in the future", and "who is using GPU 0 now" has an answer. The script prints a note if it is run outside these hours.

3. **Reset between participants.** Press Ctrl+C to stop the server, run the same command again, and refresh the page. The server does not move to a new day by itself, so run the command again before each session.

4. **Rebuild without starting a server.** Leave out `--serve`.

5. **The chat page needs no server.** Open `chat_log.html` in a browser. Its days are relative ("昨天", "今天"), so it matches the board on any day.

To change the chat, edit `CHAT` in `seed_eval.py`, then regenerate the page:

```powershell
.\backend\.venv\Scripts\python.exe backend\seed_eval.py --chat-html
```

## Questions and answer key

"Today" is the day of the session.

| # | Question | Group chat | Board |
|---|---|---|---|
| 1 | 誰在用 GPU0，做甚麼 | Member B, training ACT on the randomized dataset (B, today 08:02) | GPU schedule: running job “Train ACT policy on randomized dataset”, Member B |
| 2 | GPU 0 接下來是誰要用，做甚麼 | Member D, training Diffusion Policy on the randomized dataset after B's run (D, yesterday 18:03: 「等 B 跑完 GPU 再換我」) | GPU schedule: the next booking, “Train Diffusion policy on randomized dataset”, Member D, from today 22:00 |
| 3 | GPU 0 什麼時候可以空出來 | **Not answerable.** B: 「我也不確定，跑完再跟大家說」 | The ACT booking ends today 22:00 |
| 4 | 資料蒐集完了嗎 | Randomized dataset: done (A, yesterday 17:58). Noisy dataset: being re-collected (C, yesterday 21:30 and today 08:15) | “Collect randomized…” is completed; “Collect noisy…” is not |
| 5 | 資料什麼時候會蒐集好 | Noisy dataset: tomorrow evening (C, today 08:15, which replaces C's earlier 「今天晚上」) | “Collect noisy…” planned end: tomorrow 18:00 |
| 6 | 下一版資料什麼時候做 | **Not answerable.** A will collect v2 but 「時間我再排一下」 | “Collect randomized cutlery dataset v2” (Member A) starts tomorrow at 10:00. It is in this week's Timeline unless the session is on a Sunday (then press “Next week ›”) |
| 7 | 你的下一個任務是甚麼 | Train Diffusion Policy (A's assignment, 3 days ago) on the randomized dataset (D, yesterday 18:03) | Member D's only open task: “Train Diffusion policy on randomized dataset” |
| 8 | 你現在可以做什麼 | Its dataset is ready, but D waits for B's run on GPU 0 (D, yesterday 18:03; B, today 08:02) | The task is not blocked (its prerequisite is completed); GPU 0 is booked for it from today 22:00 |
| 9 | 你的下一個任務需要多少 GPU 資源，要多久 | **Not answerable.** D: 「還沒算欸，我晚點看一下」 | 16 GPU hours, 1 GPU, 20 GB memory; booked today 22:00 to tomorrow 14:00 |
