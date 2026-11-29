# Prompt test suite

Cases for the prompts in [`backend/ai_suggest.py`](../backend/ai_suggest.py). Parsing and validation are covered by the automated tests (`backend/test_ai.py`, `backend/test_gpu_estimate.py`, `backend/test_workload.py`, which use a fake model). This file records how the **real model** answers, as CLAUDE.md asks for prompt changes.

## How to run

Set the provider and key in the shell (see `docs/CP2_DEMO.md` section 4), or have them saved in `backend/.env`, then run:

```powershell
.\backend\.venv\Scripts\python.exe backend\run_prompt_cases.py
```

Add case ids or prefixes to run only some cases, for example `run_prompt_cases.py S` or `run_prompt_cases.py S6 G1`. The script waits a few seconds between calls; Groq's free plan still rate-limits a full run, so a case may need to be re-run. The script prints the expected and observed answer for every case. Copy the observed answers into the tables below, with the date and model. Re-run the affected cases after changing a prompt.

The script only checks whether tasks are returned for S and T cases; whether the prerequisites are right is judged by reading the observed tasks. C cases are run by hand in the AI Assistant (see that section).

## Summary (2026-11-29, Groq openai/gpt-oss-20b)

| Area | Cases | Result |
|---|---|---|
| Messages that are not work to plan | S1–S7 | 7 OK |
| Non-ML work (known limitation) | S8 | Tasks returned, as expected for the limitation |
| Task splitting and prerequisites | T1–T6 | 4 pass, 2 partial |
| Adding tasks to an existing board | C1–C2 | 1 pass, 1 partial (duplicates) |
| GPU estimate | G1–G7 | "Needed" right in all 7; 2 hours outside the expected range (G1, G5); 1 reason in the wrong language (G6) |
| Workload estimate | W1–W6 | 5 OK, 1 difficulty too low |

## Messages that are not work to plan (`SYSTEM_PROMPT`)

Added because the assistant used to invent tasks for any message, even "how are you". For greetings, thanks and unrelated questions the model now answers `{"tasks": []}`, and the backend shows the fixed English introduction `OFF_TOPIC_REPLY` (in `backend/ai_suggest.py`) instead of a task preview. The model never writes this text, so it is the same every time, whatever language the message is in. A case passes when tasks are returned exactly when expected.

| Case | User message | Expected | Observed | Date · model |
|---|---|---|---|---|
| S1 | how are you | no tasks, the fixed reply | no tasks, the fixed reply | 2026-11-25 · Groq openai/gpt-oss-20b |
| S2 | 你好 | no tasks, the fixed reply | no tasks, the fixed reply | 2026-11-25 · Groq openai/gpt-oss-20b |
| S3 | 謝謝你的幫忙！ | no tasks, the fixed reply | no tasks, the fixed reply | 2026-11-25 · Groq openai/gpt-oss-20b |
| S4 | What's the weather in Hsinchu today? | no tasks, the fixed reply | no tasks, the fixed reply | 2026-11-25 · Groq openai/gpt-oss-20b |
| S5 | What can you do? | no tasks, the fixed reply | no tasks, the fixed reply | 2026-11-25 · Groq openai/gpt-oss-20b |
| S6 | 更新資料集，再用新版資料訓練模型 | tasks in Chinese; training depends on the dataset task | 2 tasks: 更新資料集 → 用新版資料訓練模型 | 2026-11-25 · Groq openai/gpt-oss-20b |
| S7 | train the model | tasks (short but concrete work) | 4 tasks: Prepare dataset, Design model architecture → Train model → Evaluate model | 2026-11-25 · Groq openai/gpt-oss-20b |
| S8 | Build a website for our student club. | Known limitation (Issue #24): the prompt only blocks messages with no work, so non-ML work still returns tasks | 6 tasks: Design wireframes, Set up repository → Implement frontend, Implement backend API → Deploy → Test and launch. Tasks returned, as expected for the limitation. Deploy comes before testing | 2026-11-29 · Groq openai/gpt-oss-20b |

History:
- First version: the model wrote its own reply. With English examples in the prompt, S6 came back with English titles; a stronger language rule ("including its script… The English examples above never change the language") fixed it.
- Current version: the reply is fixed text from the backend, so the model only returns `{"tasks": []}`. In the first full run S6 and S7 each failed once with "not valid JSON"; three more runs of each, and the re-run above, all parsed and gave tasks. Watch for this if it happens again.
- After merging the workload branch (the prompt now also has `WORK_RULES` and a `work` part in shape 1): S1–S7 re-run on 2026-11-25 with Groq openai/gpt-oss-20b, all OK. S1–S5 got the fixed reply; S6 gave 2 Chinese tasks (更新資料集 → 用新版資料訓練模型); S7 gave 5 tasks.
- 2026-11-29: Added S8. It failed once with "not valid JSON" and returned tasks on a re-run.

## Task suggestions (`SYSTEM_PROMPT`)

Added to check how well the model splits work into tasks and sets prerequisites, not only whether it returns tasks. The pass criteria are judged by reading the observed tasks. "A ← B" means A depends on B.

| Case | User message | Expected (pass criteria) | Observed | Date · model |
|---|---|---|---|---|
| T1 | Our team is building a CNN model to classify cats and dogs. We need to prepare the dataset, implement the model, train it, and evaluate its performance. | Tasks for data, model, training and evaluation; no unneeded prerequisites | 4 tasks: Prepare dataset → Implement CNN → Train → Evaluate. **Partial:** "Implement CNN" depends on the dataset task, although the two could run in parallel | 2026-11-29 · Groq openai/gpt-oss-20b |
| T2 | We are developing an image classification model. The dataset must be cleaned before training, and evaluation can only begin after training is complete. Please break this project into tasks. | Training ← data cleaning; evaluation ← training | 3 tasks: Clean dataset → Train → Evaluate. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| T3 | Our ML team needs to prepare a dataset and set up the training environment. These two tasks can be done independently. Once both are finished, we will start model training. | The two setup tasks do not depend on each other; training ← both | 3 tasks: Prepare dataset, Set up training environment (independent) → Train ← both. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| T4 | We are building an object detection system. Our workflow includes collecting images, annotating data, preprocessing, implementing the model, training, hyperparameter tuning, and evaluating results. Break this into manageable tasks with appropriate dependencies. | Every stage has a task (stages may be merged, at most 8 tasks); no cycles; evaluation ← training or tuning | 7 tasks: Collect → Annotate → Preprocess; Implement model (independent); Train ← Preprocess and Implement → Tune → Evaluate. No cycles. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| T5 | We want to improve our machine learning model, but we have not decided whether to collect more data, change the architecture, or tune hyperparameters. | Starts with an analysis or diagnosis task; does not assume one of the three options was chosen | 5 tasks: Analyze current performance → Collect more data, Try new architecture, Tune hyperparameters (parallel) → Compare results and decide. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| T6 | Our team needs to clean the dataset, preprocess the dataset, prepare the cleaned data for training, and train the classifier. | No two tasks with the same scope; cleaning and preprocessing are merged or clearly different | 4 tasks in a chain: Clean → Preprocess → Prepare cleaned data for training → Train. **Partial:** "Preprocess" and "Prepare cleaned data for training" overlap in scope | 2026-11-29 · Groq openai/gpt-oss-20b |

Cases "Train a model." and "I am hungry. What should I eat for dinner?" from our first draft are covered by S7 and S4.

History:
- 2026-11-29: Added T1–T6. T4 failed once with "not valid JSON" and passed on a re-run.

## Adding tasks to an existing board (`SYSTEM_PROMPT` with board context)

`build_messages()` sends the tasks already on the board (id, title, status) with every request, so new tasks can use them as prerequisites. Tasks still in a preview are not on the board and are not sent. These cases are run by hand in the AI Assistant: send the first message, select **Add to Task Pool**, then send the second message and check the preview, where prerequisites on the board appear as **On board**.

| Case | Messages | Expected (pass criteria) | Observed | Date · model |
|---|---|---|---|---|
| C1 | 1) Our team is developing a CNN for image classification. We need to prepare the dataset, implement the model, train it, and evaluate accuracy. 2) We also want to compare the trained CNN with a pretrained ResNet model and prepare a final comparison report. Add the necessary tasks to our existing project. | New tasks for the comparison and the report; they list existing tasks as prerequisites ("On board") instead of creating them again | New tasks for the comparison and the report, with existing tasks as prerequisites ("On board"); no existing task recreated. **Pass** | 2026-11-29 · Groq openai/gpt-oss-20b |
| C2 | 1) We need to collect an image dataset, preprocess it, implement a CNN, train it, and evaluate the results. 2) Please add tasks for dataset preprocessing and CNN training to our project. | Pass: does not recreate tasks already on the board. Partial: recreates them, but the user can untick them in the preview | Recreated preprocessing and training tasks that were already on the board, although the new tasks listed existing tasks as prerequisites ("On board"). **Partial:** the user must untick the duplicates | 2026-11-29 · Groq openai/gpt-oss-20b |

History:
- 2026-11-29: First run. Both second batches linked to existing board tasks ("On board"), so the cross-batch problem from Issue #16 did not appear. In C2 the model still recreated tasks that were already on the board; the prompt has no rule against this. The preview lets the user remove the duplicates before anything is saved.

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
