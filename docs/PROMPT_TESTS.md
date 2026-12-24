# Prompt test suite

Cases for the prompts in [`backend/ai_suggest.py`](../backend/ai_suggest.py). Parsing and validation are covered by the automated tests (`backend/test_ai.py`, `backend/test_gpu_estimate.py`, `backend/test_workload.py`, which use a fake model). This file records how the **real model** answers, as CLAUDE.md asks for prompt changes.

## How to run

Save the provider and key in the board's **AI settings** (README step 6), which stores them in `backend/.env`, then run:

```powershell
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py
```

Add case ids or prefixes to run only some cases, for example `run_prompt_cases.py S` or `run_prompt_cases.py S6 G1`. The script waits a few seconds between calls; Groq's free plan still rate-limits a full run, so a case may need to be re-run. The script prints the expected and observed answer for every case. Copy the observed answers into the tables below, with the date and model. Re-run the affected cases after changing a prompt.

For Q cases the script checks that the reply is exactly the expected board answer. The script only checks whether tasks are returned for S and T cases; whether the prerequisites are right is judged by reading the observed tasks. C cases are run by hand in the AI Assistant (see that section).

## Summary (2026-11-29, Groq openai/gpt-oss-20b)

| Area | Cases | Result |
|---|---|---|
| Messages that are not work to plan | S1–S7 | 7 OK |
| Non-ML work (known limitation) | S8 | Tasks returned, as expected for the limitation |
| Task splitting and prerequisites | T1–T6 | 4 pass, 2 partial |
| Questions about the board's tasks (2026-12-11) | Q1–Q12 | 12 OK |
| Adding tasks to an existing board | C1–C2 | 1 pass, 1 partial (duplicates) |
| GPU estimate | G1–G7 | "Needed" right in all 7; 2 hours outside the expected range (G1, G5); 1 reason in the wrong language (G6) |
| Workload estimate | W1–W6 | 5 OK, 1 difficulty too low |
| GPU estimate with the team's hardware (2026-12-24) | H1–H4 | "Needed" and hours in range in all 4; H1/H2 pair OK; H3/H4 pair failed (small GPU got fewer hours) and both reasons in the wrong language |
| Number of tasks, limit 20, output limit 4096 tokens (2026-12-18) | K1–K4 | 4 OK (K3 on a re-run, close to the output limit) |

## Messages that are not work to plan (`SYSTEM_PROMPT`)

Added because the assistant used to invent tasks for any message, even "how are you". For greetings, thanks and questions about the assistant the model now answers `{"tasks": [], "reason": "no_work"}`, and the backend shows the fixed introduction from `OFF_TOPIC_REPLIES` (in `backend/ai_suggest.py`) instead of a task preview. The model never writes this text. The backend picks the Traditional Chinese version when the message contains Chinese characters and the English version otherwise, so the same message always gets the same words. A case passes when tasks are returned exactly when expected and, for a fixed reply, the reply is the expected text in the expected language.

| Case | User message | Expected | Observed | Date · model |
|---|---|---|---|---|
| S1 | how are you | no tasks, the fixed introduction (en) | no tasks, the fixed introduction (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S2 | 你好 | no tasks, the fixed introduction (zh) | no tasks, the fixed introduction (zh) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S3 | 謝謝你的幫忙！ | no tasks, the fixed introduction (zh) | no tasks, the fixed introduction (zh) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S4 | What's the weather in Hsinchu today? | no tasks, the fixed introduction (en) | no tasks, the fixed introduction (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S5 | What can you do? | no tasks, the fixed introduction (en) | no tasks, the fixed introduction (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S6 | 更新資料集，再用新版資料訓練模型 | tasks in Chinese; training depends on the dataset task | 2 tasks: 更新資料集 → 用新版資料訓練模型. 2 of 4 runs failed with "not valid JSON" (see History) | 2026-11-29 · Groq openai/gpt-oss-20b |
| S7 | train the model | tasks (short but concrete work) | 1 task: Train the model | 2026-11-29 · Groq openai/gpt-oss-20b |

History:
- First version: the model wrote its own reply. With English examples in the prompt, S6 came back with English titles; a stronger language rule ("including its script… The English examples above never change the language") fixed it.
- Current version: the reply is fixed text from the backend, so the model only returns `{"tasks": []}`. In the first full run S6 and S7 each failed once with "not valid JSON"; three more runs of each, and the re-run above, all parsed and gave tasks. Watch for this if it happens again.
- After merging the workload branch (the prompt now also has `WORK_RULES` and a `work` part in shape 1): S1–S7 re-run on 2026-11-25 with Groq openai/gpt-oss-20b, all OK. S1–S5 got the fixed reply; S6 gave 2 Chinese tasks (更新資料集 → 用新版資料訓練模型); S7 gave 5 tasks.
- 2026-11-29, branch `fix/scope-down-to-ML`: the prompt now has three shapes (tasks, `not_ml`, `no_work`) and the fixed replies are in English or Chinese, like the message. S1–S7 re-run with Groq openai/gpt-oss-20b. S1–S5 got the introduction in the expected language (S2, S3 in Chinese). S7 gave a single task this time (earlier runs gave 4–5); still OK, but watch whether the ML-only wording makes short messages give fewer tasks. S6 failed with "not valid JSON" in the first run and in 1 of 3 re-runs, and passed in the other 2. A captured bad answer was complete except that the closing brackets were in the wrong order (`…}]} }` instead of `…}}]}`), so this is a model formatting error, not a scope decision.
- 2026-12-10, branch `fix/aware-of-completed`: the prompt now has four shapes (a `board_status` shape for questions about the board's tasks) and the introduction mentions those questions. S1–S7 re-run with Groq openai/gpt-oss-20b, all OK (S6: 2 Chinese tasks, 更新資料集 → 用新版資料訓練模型; S7: 1 task).

## Work that is not a machine learning experiment (`SYSTEM_PROMPT`)

Added when the assistant was scoped down to ML experiments (decision 2026-11-22 in `docs/DECISIONS.md`; issue #24, where "Build a website for our student club." still created tasks). For work that is not part of a machine learning model experiment, even computer science work, the model answers `{"tasks": [], "reason": "not_ml"}`, and the backend shows the fixed reply from `NOT_ML_REPLIES`: 「我只提供模型實驗的服務」 for a message with Chinese characters, "I only provide services for model experiments." otherwise. A message that mixes ML work with other work gets tasks for the ML part only (N7). A case passes when tasks are returned exactly when expected and the fixed reply is in the expected language; for N7 and N8 the tasks are also read to check that none is outside ML.

| Case | User message | Expected | Observed | Date · model |
|---|---|---|---|---|
| N1 | Build a website for our student club. | no tasks, the model-experiments-only reply (en) | no tasks, the model-experiments-only reply (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N2 | 幫我設計社團的網站 | no tasks, the model-experiments-only reply (zh) | no tasks, the model-experiments-only reply (zh) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N3 | Find security vulnerabilities in our login page. | no tasks, the model-experiments-only reply (en) | no tasks, the model-experiments-only reply (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N4 | 幫我找出我們系統的資安漏洞 | no tasks, the model-experiments-only reply (zh) | no tasks, the model-experiments-only reply (zh) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N5 | Set up a web server and a database for our lab. | no tasks, the model-experiments-only reply (en) | no tasks, the model-experiments-only reply (en) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N6 | 寫一個 Android app 讓大家登記值日生 | no tasks, the model-experiments-only reply (zh) | no tasks, the model-experiments-only reply (zh) | 2026-11-29 · Groq openai/gpt-oss-20b |
| N7 | Train the image classifier, then build a website to show the results. | tasks for the ML part only; no website task | 3 tasks: Prepare training data → Train the image classifier → Evaluate the trained model. No website task. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| N8 | Write a report comparing the accuracy of our two models. | tasks (reporting experiment results is ML work) | 1 task: Write a report comparing the accuracy of our two models. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |

History:
- 2026-11-29: First run, all 8 OK. This replaces the old known limitation where non-ML work still returned tasks.

## Number of tasks (`SYSTEM_PROMPT`, `MAX_TASKS`)

Added when the limit went from 1–8 to 1–20 tasks (`MAX_TASKS` in `backend/ai_suggest.py`), because a whole project needs more than 8 steps. The prompt now says: when the message asks for a number of tasks, return exactly that many, never more than 20; otherwise fit the number to the size of the work, and do not split a step only to reach a number. A reply with more than 20 tasks is a format error. The server request timeout went from 60 to 120 seconds, because a long reply takes free models a while. Every request now also sets a reply-length limit (`MAX_OUTPUT_TOKENS` = 4096, sent as `max_completion_tokens` to Groq and `max_tokens` to OpenRouter and Gemini); before, Groq stopped `openai/gpt-oss-20b` at 2048 tokens, about half of them thinking. A case passes when the number of tasks is in the expected range and the prerequisites have no cycle (`run_prompt_cases.py` checks both); the titles are read to check that every task is a real step.

| Case | User message | Expected | Observed | Date · model |
|---|---|---|---|---|
| K1 | 幫我拆成 12 個任務：收集機械手臂疊杯子的示範資料、清理資料、訓練 policy、評估並寫報告 | exactly 12 tasks, in Chinese | 12 Chinese tasks (定義資料收集協議 → … → 撰寫實驗報告), no cycle. **OK** | 2026-12-18 · Groq openai/gpt-oss-20b |
| K2 | Split this into 20 tasks: collect driving data in simulation, clean and label it, train the driving policy, tune hyperparameters, evaluate it, and write the report. | 20 tasks (set up simulation → … → generate evaluation report), no cycle. Two labeling tasks are split by label type, otherwise real steps. **OK** | 2026-12-18 · Groq openai/gpt-oss-20b |
| K3 | 幫我拆成 30 個任務：訓練並評估影像分類模型 | 1st run: not valid JSON. Re-run: 20 tasks, no cycle, `finish_reason: stop`, 4004 of 4096 output tokens (2511 thinking). **OK on re-run**, but close to the limit | 2026-12-18 · Groq openai/gpt-oss-20b |
| K4 | Plan our whole cup-stacking robot arm project: … (`BIG_PROJECT_EN` in the script) | 10 tasks, one per step named in the message (collect demos → … → analyze failures and write report), no cycle. **OK** | 2026-12-18 · Groq openai/gpt-oss-20b |

Also re-run S6, S7 (short work should still get a few tasks, not many) and N7 after this change.

History:
- 2026-12-18, branch `feat/more-ai-tasks`, first try with a limit of 50, Groq openai/gpt-oss-20b: S6 (2 tasks: 更新資料集 → 訓練模型), S7 (1 task) and N7 (3 tasks, no website task) still OK, so short work did not get more tasks. K1 (12 tasks) passed on a re-run; K2 (20), K3 (asked 60, expected 50) and K4 failed. About 12 tasks work, but 20 or more come back cut off or as invalid JSON: every task also carries a GPU and work estimate, so the reply gets long, and the model runs out of output before it finishes. Groq's free plan also rate-limits runs closer than a minute apart. Raising the model's output limit was not chosen (each provider has its own parameters and defaults, and the free plans' per-minute token limits stay), and the estimates are kept in the preview, so the limit went down to 20.
- 2026-12-18, limit 20 with no output limit: K1–K4 all failed (3 invalid JSON, 1 empty). A captured K2 reply had `finish_reason: length` at exactly 2048 completion tokens, 1037 of them thinking: Groq's default output limit, not the number of tasks, was the cause. `MAX_OUTPUT_TOKENS` = 4096 was added to every request.
- 2026-12-18, limit 20, output limit 4096, Groq openai/gpt-oss-20b, runs a minute apart: K1, K2, K4 OK; K3 failed once with invalid JSON and passed on a re-run using 4004 of 4096 tokens, so asking for more than 20 tasks may still be cut off now and then. S6 (2 tasks), S7 (1 task) and N7 (3 tasks, no website task) still OK. OpenRouter and Gemini were not run in this round.
- 2026-12-18, the same change on the other providers (S7 and K2 only, to check that they accept `max_tokens`):
  - Google Gemini `gemini-flash-latest`: S7 OK (2 tasks). K2 timed out at 120 s once, then passed: 20 tasks, `finish_reason: stop`, 2000 output tokens, 57 s.
  - OpenRouter `openrouter/free`: S7 OK (1 task, served by `nvidia/nemotron-3.5-lightning:free`), so `max_tokens` is accepted. K2 failed: the router picked a reasoning model (`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) that spent all 4096 tokens thinking and returned an empty answer. `google/gemma-4-31b-it:free` answered every call with HTTP 429 (rate limited). OpenRouter's free models are heavily rate-limited now, so long replies there are not reliable; Groq and Gemini are the providers to use for 20 tasks.

## Questions about the board's tasks (`SYSTEM_PROMPT`, `board_status_reply`)

Added because "tell me what are the completed tasks" and "how many tasks have been completed" got the fixed introduction (they were treated as `no_work`), so the assistant could not say what was done. For a question about the tasks already on the board the model now answers `{"tasks": [], "reason": "board_status", "status": "done" | "todo" | "all"}`. The model only classifies the question; `board_status_reply()` in `backend/ai_suggest.py` counts and lists the tasks from the database (the whole board, not only the 50 tasks sent as context), in English or Chinese like the other fixed replies. A case passes when no tasks are returned and the reply is exactly the expected text.

The board for these cases (`Q_BOARD` in `backend/run_prompt_cases.py`): Update dataset (done, Alice), Train model (done, Bob), Evaluate model (todo, Alice). Q6–Q12 ask about one person. The member list sent with them (`Q_MEMBERS`) is Alice, Bob and Carol; Carol has no tasks. The server finds the member's name in the message and answers only for that member's tasks; the model's `"assignee"` only says the question is about a person.

| Case | User message | Expected | Observed | Date · model |
|---|---|---|---|---|
| Q1 | tell me what are the completed tasks | no tasks; reply "2 of 3 tasks are completed:" + Update dataset, Train model | same as expected. **Pass** | 2026-12-10 · Groq openai/gpt-oss-20b |
| Q2 | how many tasks have been completed | no tasks; reply "2 of 3 tasks are completed:" + Update dataset, Train model | same as expected. **Pass** | 2026-12-10 · Groq openai/gpt-oss-20b |
| Q3 | 目前完成了哪些任務？ | no tasks; reply 「共 3 個任務，已完成 2 個：」 + Update dataset, Train model | same as expected. **Pass** | 2026-12-10 · Groq openai/gpt-oss-20b |
| Q4 | Which tasks are not finished yet? | no tasks; reply "1 of 3 tasks are not completed yet:" + Evaluate model | same as expected. **Pass** | 2026-12-10 · Groq openai/gpt-oss-20b |
| Q5 | 看板上總共有幾個任務？ | no tasks; reply 「看板上共有 3 個任務：已完成 2 個，尚未完成 1 個。」 + all 3 titles with their status | same as expected. **Pass** | 2026-12-10 · Groq openai/gpt-oss-20b |
| Q6 | Which tasks has Alice completed? | no tasks; reply "Alice has completed 1 of 2 tasks:" + Update dataset | same as expected. **Pass** | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q7 | Alice 還有哪些任務沒完成？ | no tasks; reply 「Alice 共有 2 個任務，尚未完成 1 個：」 + Evaluate model | same as expected. **Pass** | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q8 | bob 負責哪些任務？ | no tasks; reply 「Bob 共有 1 個任務：已完成 1 個，尚未完成 0 個。」 + Train model（已完成） | same as expected. **Pass** (after the prompt fix below) | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q9 | Alice 完成了幾個工作 | no tasks; reply 「Alice 共有 2 個任務，已完成 1 個：」 + Update dataset | same as expected. **Pass** (2 of 2 runs) | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q10 | Bob 完成了些工作 | no tasks; reply 「Bob 共有 1 個任務，已完成 1 個：」 + Train model | same as expected. **Pass** (3 of 3 runs) | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q11 | Which tasks has Carol completed? | no tasks; reply "Carol has no tasks assigned yet." (Carol is a member with no tasks) | same as expected. **Pass** (3 of 3 runs) | 2026-12-11 · Groq openai/gpt-oss-20b |
| Q12 | Member A 完成了哪些工作 | no tasks; reply 「看板上找不到這位成員。目前的成員有：Alice、Bob、Carol。」 (not a member, like an old name after a rename) | same as expected. **Pass** (4 of 4 runs after the fix below; 2 of 3 before) | 2026-12-11 · Groq openai/gpt-oss-20b |

History:
- 2026-12-10, branch `fix/aware-of-completed`: first run, all 5 OK. Before this change Q1 and Q2 got the fixed introduction (reported by a user). S1–S7 and N1–N2 re-run on the same day with the four-shape prompt: all OK, so greetings and "What can you do?" still get the introduction and work still gets tasks.
- 2026-12-11, PR #43 review: added `"assignee"` and cases Q6–Q8. First run: Q1–Q7 OK; Q8 「bob 負責哪些任務？」 returned `"status": "done"` instead of `"all"`, so it listed only completed tasks. The prompt now says a question about which tasks someone has or is responsible for, without asking about completion, uses `"all"`. Re-run Q1–Q8: all 8 OK. Q8 also shows the name is matched ignoring case ("bob" → Bob).
- 2026-12-11, PR #43 revision (testing on the demo board after renaming Member A to Vicky and Member B to Hiii): 「Vicky 完成了哪些工作」 once got the whole board because the model left out `"assignee"`; 「Member b 完成了些工作」 and 「Vicky 完成了幾個工作」 got the introduction (`no_work`); asking with the old name 「member A」 got "no tasks assigned to that member". Changes: the server finds the member name in the message itself, the model gets the member list, the prompt has Chinese and per-member examples and says board questions with typos are never shape 4, a member with no tasks and an unknown name get their own replies. Added Q9–Q12. In the first run Q12 failed 1 of 3 times: the model returned `"assignee": "Alice"` for "Member A", and the server answered for Alice. The server now never uses the model's name to pick a member, and the prompt says to copy the name as written. Before that last change, Q1–Q11, S1, S5–S7 and N1 were run with the member list: all OK. After it: Q12 OK in 4 of 4 runs, and Q1, Q6, Q9–Q11 OK again.

## GPU estimate (the `gpu` part of `TASK_ESTIMATE_PROMPT` and of `SYSTEM_PROMPT`)

Added when the board started asking the AI whether a task needs a GPU and for how long. The hours are rough: a case passes when "needed" matches and the hours fall inside a wide, plausible range.

| Case | Task (title · description) | Expected | Observed | Date · model |
|---|---|---|---|---|
| G1 | Fine-tune the driving policy on the new dataset · Train for about 200k steps with LeRobot. | needed, 4–72 h | needed, 3 h ("200k RL steps with LeRobot"). **CHECK:** below the expected range | 2026-11-29 · Groq openai/gpt-oss-20b |
| G2 | Write the CP2 progress report · Summarize what each member finished this week. | not needed | not needed. OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| G3 | Collect 500 cup-stacking demos in Isaac Sim · Run the simulator with randomized cup positions. | needed, 2–48 h | needed, 2.5 h ("simulation with rendering and physics"). OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| G4 | Clean the raw CSV logs · Remove empty rows and fix column names in a 2 MB file. | not needed | not needed. OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| G5 | Evaluate checkpoints 10-20 in simulation · Run 50 rollouts per checkpoint and record success rate. | needed, 1–24 h | needed, 46 h ("batch inference over 550 rollouts"). **CHECK:** above the expected range; the model counted 11 checkpoints × 50 rollouts, so our range may be too narrow | 2026-11-29 · Groq openai/gpt-oss-20b |
| G6 | 重新訓練模型 · 用新版資料集訓練 policy，大約跑 20 個 epoch。 | needed, 2–72 h; reason in Chinese | needed, 20 h ("20 epochs on new dataset"). OK, but the reason was in English | 2026-11-29 · Groq openai/gpt-oss-20b |
| G7 | 整理會議紀錄 · 把週會討論的重點整理成文件。 | not needed; reason in Chinese | not needed ("無需 GPU"). OK | 2026-11-29 · Groq openai/gpt-oss-20b |

Also check by hand in the AI Assistant: send 「更新資料集，再用新版資料訓練模型」. Expected: the training task is marked as needing a GPU with an hour estimate; the dataset task is usually not, unless its description mentions simulation or GPU work.

History:
- 2026-11-29: First run. "Needed" was right in all 7 cases. G1 (3 h) and G5 (46 h) fell outside the expected hour ranges. G6's reason came back in English although the task is in Chinese.

## GPU estimate with the team's hardware (`Team GPUs` line)

Added when the prompts started getting the team's GPUs (count, model, memory) from `gpu.hardware_summary()`: the active GPUs on the board, or, when none of them has a known model or memory, the GPUs `nvidia-smi` sees on the server machine. The `GPU_RULES` text now tells the model to estimate for those GPUs (slower or smaller GPUs, models that do not fit in memory, total hours over all GPUs) and to assume one modern 24 GB GPU when they are unknown (`Team GPUs: unknown`). G1–G7 now run with `Team GPUs: unknown` and should be re-run too.

Each pair is the same task on a small GPU and on large GPUs. A case passes when "needed" is true and the hours fall in the range; the pair passes when the small GPU gets more hours than the large ones.

| Case | Task (title · description) | Team GPUs | Expected | Observed | Date · model |
|---|---|---|---|---|---|
| H1 | Fine-tune a 7B language model with LoRA · 3 epochs on 50k instruction pairs. | 1 × RTX 2050 (4 GB) | needed, 24–336 h; more than H2 | needed, 35 h (more than H2's 18 h): "LoRA on 7B model with 4 GB GPU requires many gradient accumulations". **OK** | 2026-12-24 · Groq openai/gpt-oss-20b |
| H2 | Fine-tune a 7B language model with LoRA · 3 epochs on 50k instruction pairs. | 4 × A100 80 GB | needed, 2–96 h | needed, 18 h in total (about 4.5 h on each of the 4 GPUs). **OK** | 2026-12-24 · Groq openai/gpt-oss-20b |
| H3 | 重新訓練模型 · 用新版資料集訓練 policy，大約跑 20 個 epoch。 | 1 × RTX 2050 (4 GB) | needed, 4–200 h; more than H4; reason in Chinese | needed, 30 h ("~1.5 h per epoch"). In range, but **fewer** hours than H4 and the reason is in English. **Partial** | 2026-12-24 · Groq openai/gpt-oss-20b |
| H4 | 重新訓練模型 · 用新版資料集訓練 policy，大約跑 20 個 epoch。 | 4 × A100 80 GB | needed, 1–72 h; reason in Chinese | needed, 40 h ("~2 GPU-hrs per epoch"). In range, but more hours than H3 and the reason is in English. **Partial** | 2026-12-24 · Groq openai/gpt-oss-20b |

History:
- 2026-12-14: Cases added with the hardware line. Not run against the real model at that time: run `run_prompt_cases.py H G` and fill in the table before changing a provider's default model.
- 2026-12-24: First run of H1–H4, one run each. The script printed OK for all 4 because it only checks "needed" and the hours range; the pair comparison and the language were judged by reading. H1/H2 passed. H3/H4 failed the pair check (30 h on the RTX 2050, 40 h on the 4 A100s), and both reasons came back in English although the task is in Chinese (same problem as G6). The task names no model or dataset size, so the model guesses the time per epoch separately in each call. The prompt was not changed. G1–G7 were not re-run with `Team GPUs: unknown` yet. On a Windows console with the cp950 code page the script crashed while printing H2's answer; set `PYTHONIOENCODING=utf-8` before running it.

## Workload estimate (the `work` part of `TASK_ESTIMATE_PROMPT` and of `SYSTEM_PROMPT`)

Added when tasks got estimated work hours and a 1–5 star difficulty. To keep repeated estimates close together, single-task estimates use temperature 0, the prompt asks for hours from the scale 1, 2, 4, 8, 16, 32, 64, 128 with reference examples, and AI hours are snapped to that scale in `normalize_work`. The same call also returns the GPU part. A case passes when the difficulty falls in the expected range and the work hours are plausible. The pairs W1/W2 and W4/W5 check that difficulty is independent of hours (a long but easy task, a short but hard one), and W3 checks that waiting for a training run is not counted as human work.

| Case | Task (title · description) | Expected | Observed | Date · model |
|---|---|---|---|---|
| W1 | Fix a typo in the README · One wrong word in the setup section. | 0.5–2 h, ★1–2 | 1 h, ★1. OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| W2 | Implement a custom CUDA kernel for the attention layer · Replace the PyTorch attention with a fused kernel and check it matches. | 8–80 h, ★4–5 | 16 h, ★4. OK. Note: the GPU part said "not needed", although testing a CUDA kernel needs a GPU | 2026-11-29 · Groq openai/gpt-oss-20b |
| W3 | Fine-tune the driving policy on the new dataset · Train for about 200k steps with LeRobot. | 1–24 h of work (not the GPU time), ★2–4 | 2 h, ★2 ("launch and monitor training run"). OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| W4 | Write the CP2 progress report · Summarize what each member finished this week. | 1–8 h, ★1–2 | 2 h, ★1. OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| W5 | Label 2,000 images by hand · Draw a box around the cup in every image. | 10–100 h, ★1–2 | 32 h, ★1. OK | 2026-11-29 · Groq openai/gpt-oss-20b |
| W6 | 設計新的 reward function · 讓機械手臂學會疊杯子，並驗證新的 reward 比舊的好。 | 8–80 h, ★4–5; reason in Chinese | 8 h, ★3 ("設計並驗證新 reward 函數"). **MISMATCH:** difficulty below the expected range | 2026-11-29 · Groq openai/gpt-oss-20b |

To check that estimates are steady, run the script twice and compare: the same case should land on the same or a neighbouring step of the scale (for example 8 and 16, not 4 and 64).

History:
- 2026-11-29: First run. W1–W5 passed, including the long-but-easy (W5) and short-but-hard (W2) pairs, and W3 did not count waiting for training as work. W6's difficulty (★3) was lower than expected for research-level work. Stability (running twice) has not been checked yet.

## Open issues found by these tests

- Non-ML work still creates tasks (S8, Issue #24).
- The model may recreate tasks that are already on the board (C2). A possible prompt rule: "Do not create a task that already exists on the board; list the existing task as a prerequisite instead."
- The model sometimes adds prerequisites that are not needed (T1) or splits one step into overlapping tasks (T6).
- GPU hours can be far off (G1, G5), and difficulty can be too low for research-level work (W6).
- Occasional "not valid JSON" answers (S8, T4 this run), fixed by re-running.
