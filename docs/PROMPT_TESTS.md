# Prompt test suite

Cases for the prompts in [`backend/ai_suggest.py`](../backend/ai_suggest.py). Parsing and validation are covered by the automated tests (`backend/test_ai.py`, `backend/test_gpu_estimate.py`, `backend/test_workload.py`, which use a fake model). This file records how the **real model** answers, as CLAUDE.md asks for prompt changes.

## How to run

Set the provider and key in the shell (see `docs/CP2_DEMO.md` section 4), or have them saved in `backend/.env`, then run:

```powershell
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py
```

Add case ids or prefixes to run only some cases, for example `run_prompt_cases.py S` or `run_prompt_cases.py S6 G1`. The script waits a few seconds between calls; Groq's free plan still rate-limits a full run, so a case may need to be re-run. The script prints the expected and observed answer for every case. Copy the observed answers into the tables below, with the date and model. Re-run the affected cases after changing a prompt.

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

## GPU estimate (the `gpu` part of `TASK_ESTIMATE_PROMPT` and of `SYSTEM_PROMPT`)

Added when the board started asking the AI whether a task needs a GPU and for how long. The hours are rough: a case passes when "needed" matches and the hours fall inside a wide, plausible range.

| Case | Task (title · description) | Expected | Observed | Date · model |
|---|---|---|---|---|
| G1 | Fine-tune the driving policy on the new dataset · Train for about 200k steps with LeRobot. | needed, 4–72 h | Not run yet | |
| G2 | Write the CP2 progress report · Summarize what each member finished this week. | not needed | Not run yet | |
| G3 | Collect 500 cup-stacking demos in Isaac Sim · Run the simulator with randomized cup positions. | needed, 2–48 h | Not run yet | |
| G4 | Clean the raw CSV logs · Remove empty rows and fix column names in a 2 MB file. | not needed | Not run yet | |
| G5 | Evaluate checkpoints 10-20 in simulation · Run 50 rollouts per checkpoint and record success rate. | needed, 1–24 h | Not run yet | |
| G6 | 重新訓練模型 · 用新版資料集訓練 policy，大約跑 20 個 epoch。 | needed, 2–72 h; reason in Chinese | Not run yet | |
| G7 | 整理會議紀錄 · 把週會討論的重點整理成文件。 | not needed; reason in Chinese | Not run yet | |

Also check by hand in the AI Assistant: send 「更新資料集，再用新版資料訓練模型」. Expected: the training task is marked as needing a GPU with an hour estimate; the dataset task is usually not, unless its description mentions simulation or GPU work.

## Workload estimate (the `work` part of `TASK_ESTIMATE_PROMPT` and of `SYSTEM_PROMPT`)

Added when tasks got estimated work hours and a 1–5 star difficulty. To keep repeated estimates close together, single-task estimates use temperature 0, the prompt asks for hours from the scale 1, 2, 4, 8, 16, 32, 64, 128 with reference examples, and AI hours are snapped to that scale in `normalize_work`. The same call also returns the GPU part. A case passes when the difficulty falls in the expected range and the work hours are plausible. The pairs W1/W2 and W4/W5 check that difficulty is independent of hours (a long but easy task, a short but hard one), and W3 checks that waiting for a training run is not counted as human work.

| Case | Task (title · description) | Expected | Observed | Date · model |
|---|---|---|---|---|
| W1 | Fix a typo in the README · One wrong word in the setup section. | 0.5–2 h, ★1–2 | Not run yet | |
| W2 | Implement a custom CUDA kernel for the attention layer · Replace the PyTorch attention with a fused kernel and check it matches. | 8–80 h, ★4–5 | Not run yet | |
| W3 | Fine-tune the driving policy on the new dataset · Train for about 200k steps with LeRobot. | 1–24 h of work (not the GPU time), ★2–4 | Not run yet | |
| W4 | Write the CP2 progress report · Summarize what each member finished this week. | 1–8 h, ★1–2 | Not run yet | |
| W5 | Label 2,000 images by hand · Draw a box around the cup in every image. | 10–100 h, ★1–2 | Not run yet | |
| W6 | 設計新的 reward function · 讓機械手臂學會疊杯子，並驗證新的 reward 比舊的好。 | 8–80 h, ★4–5; reason in Chinese | Not run yet | |

To check that estimates are steady, run the script twice and compare: the same case should land on the same or a neighbouring step of the scale (for example 8 and 16, not 4 and 64).
