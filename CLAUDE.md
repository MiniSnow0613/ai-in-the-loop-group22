# Group 22 CP2 — Project Instructions

## Project overview

This project is a shared task board built with React, Flask, and SQLite.
Teammates can schedule tasks by dragging them onto a member and a time, track
prerequisites, and review AI-generated task suggestions before adding them to
the Task Pool.

## Rules for code changes

- The Timeline is hour-based: members are columns and the 7 days of a week (Monday first) are rows, each split into half hours. A task is on the Timeline only when both `planned_start` and `planned_end` are set (`YYYY-MM-DDTHH:MM` on the half hour, end exclusive, like GPU bookings); otherwise it is in the Task Pool, even if it has an assignee. A plain date is still read as a whole day, and `init_db()` converts stored date-only values (`migrate_planned_dates()`).
- Validate every schedule change on the backend with [`backend/schedule.py`](backend/schedule.py) before saving, including dependency edits and upstream time changes. A task may start at or after the planned end of each unfinished prerequisite, not before. Unscheduled prerequisites and overlapping tasks for one member are warnings, not errors. Never reschedule other tasks automatically; report the conflict instead.
- Keep the dependency-level calculation (`compute_rows`, the `row` field) for a future dependency graph view, but do not use it to place Timeline cards.
- Keep estimated human work hours (`work_hours`) separate from GPU hours (`gpu_hours`). Work hours never decide the planned times. Planned times never create GPU bookings, but a task's planned time and its bookings stay in step (`cover_task()` and `follow_task()` in [`backend/gpu.py`](backend/gpu.py)): a scheduled task covers its planned and running bookings, moving or resizing a booking moves the task's start and end by the same amount (only stretched, or left alone when it still covers the booking, if the schedule rules don't allow that), a first booking stretches the task to cover it or moves the task there when the two don't touch (a Task Pool task with an owner gets the booking's time), and moving a task (same length, new start) moves its planned bookings by the same amount (bookings the old time did not cover start with the task instead). If the other side can't follow (schedule conflict, overlap, the past, a running job left outside), the whole change is refused and nothing is saved.
- GPU resources also order the Timeline (`resource_issues()` in [`backend/schedule.py`](backend/schedule.py), resources from `gpu.schedule_resources()`). For any time range, the GPU hours still needed by open GPU tasks planned inside it must fit in the free time of the active GPUs they can use: every hour of each GPU, minus planned or running bookings of other work. Each task may set `gpu_count` (GPUs at once, empty = 1) and `gpu_memory_gb` (memory per GPU, empty = any GPU). `gpu_hours` is the total over all GPUs, and hours of finished bookings are done. Too little GPU time (`gpu_capacity`) and a run longer than its own planned time (`gpu_run_too_long`) are errors. They block a change of the task's times, but a change of GPU needs, a GPU deactivation or an AI estimate is saved and the conflict is shown. Needs no active GPU can meet (`gpu_memory_too_small`, `gpu_count_too_high`) are warnings.
- A GPU task dropped from the Task Pool gets the length of its GPU run (`gpu_hours / gpu_count`, whole hours), any other task a day (`dropLengthMinutes()`). The Timeline colours when GPUs are free ([`frontend/src/gpuAvailability.js`](frontend/src/gpuAvailability.js)): always on the day axis, and across the columns while a GPU task is dragged or resized. The colours are only a hint; the backend decides.
- GPU bookings are plans for the future (`check_not_past()` in [`backend/gpu.py`](backend/gpu.py)). A new booking, or a booking moved to a new start or another GPU, can't start before now, and a changed end time must be later than now. The booking rules read the time from `gpu.current_time()`; `conftest.py` fixes it before the tests' dates, and tests about the past set it themselves.
- The server machine's GPUs are read with `nvidia-smi` in [`backend/gpu.py`](backend/gpu.py) (`LocalGpuMonitor`, `GET /api/gpus/local`). Live use is only shown on the GPU schedule; it never creates, moves or finishes a booking. Only the process file name is sent to the browser, never its full path. The AI estimate prompts get the team's GPUs from `hardware_summary()` as the `Team GPUs` line. Tests never run the real `nvidia-smi` (`BOARD_LOCAL_GPUS=0` in `conftest.py`; pass a fake `gpu_monitor`).
- Keep AI suggestions in preview until the user selects **Add to Task Pool**. Before saving, validate that prerequisite IDs exist and that the proposed dependencies contain no cycles.
- Keep provider API keys on the backend. A key comes only from the **AI settings** dialog, which sends it once to `PUT /api/ai/settings`; the server saves it in `backend/.env` (git-ignored) and applies it without a restart. `backend/.env` is the only source of the provider, model and keys (`load_local_env()` in `create_app()`, for every way of starting the server); do not read them from shell environment variables. Only a browser on the server's own machine (`127.0.0.1` / `::1`) may change AI settings. Validate keys with `API_KEY_PATTERN` so they cannot inject other lines into `.env`. Never return a key: `/api/ai/status` only reports `hasKey` per provider. Do not expose keys in frontend code, API responses, error messages, logs, or committed files. Tests must use a temp env file, never the real `backend/.env`.
- Offer only free models. Providers are OpenRouter, Groq, and Google Gemini (`PROVIDERS` in `backend/ai_suggest.py`). The model list in AI settings comes live from each provider's models endpoint (`list_models()`), filtered to chat models. On OpenRouter only `openrouter/free` and models ending in `:free` are allowed, on save and when read from `.env` (`is_free_model()`), because other OpenRouter models are billed. The picked model is saved as `<PROVIDER>_MODEL`. Each provider's default model is the one tested with the prompt test suite; record prompt test results before changing a default.

## Security and Privacy

- Do not read, modify, or expose sensitive files, including `.env`, `.env.*`, private keys, credentials, and secrets.
- Do not bypass permission restrictions through shell commands, scripts, search tools, or other tools.
- Do not access runtime database contents without explicit user approval.
- Use fake credentials or mock data when testing features that require sensitive information.
- Keep API keys and other credentials out of prompts, logs, API responses, documentation, and Git commits.
- Do not modify the project's security settings without explicit user approval.
- Project-level permission rules are defined in `.claude/settings.json`. They provide basic protection but do not guarantee complete isolation from external programs.

## AI Assistant prompt

The prompt sent to the model is `SYSTEM_PROMPT` in [`backend/ai_suggest.py`](backend/ai_suggest.py). The function `build_messages()` adds the user's work description and existing board task context.

The prompt requests JSON with 1–8 candidate tasks. Each task has an `id`, `title`, `description`, and `prerequisites`. Prerequisite IDs must refer to another candidate or an existing board task. Titles and descriptions should use the same language as the user's work description.

The assistant only plans machine learning experiment work (data, training, evaluation, and similar steps). When the message gets no tasks, the model returns `{"tasks": [], "reason": ...}` instead of inventing tasks:

- `"no_work"`: a greeting, thanks, or a question about the assistant. The reply is the fixed introduction `OFF_TOPIC_REPLIES`.
- `"not_ml"`: work that is not a machine learning experiment, including other computer science work such as building a website or finding security vulnerabilities. The reply is the fixed `NOT_ML_REPLIES` (「我只提供模型實驗的服務」 / "I only provide services for model experiments.").
- `"board_status"`: a question about the tasks already on the board, such as "which tasks are completed?" or "how many tasks have been completed?". The model also returns `"status"` (`"done"`, `"todo"` or `"all"`), and `board_status_reply()` counts and lists those tasks from the database using the fixed templates `BOARD_STATUS_TEXTS`. The model never writes the counts or the list. The model also gets the list of team members. For a question about one member ("which tasks has Alice completed?") the server finds the member's name in the user's message (`find_member_in_text()`, ignoring case) and answers only for that member's tasks, or says that member has no tasks. The model's `"assignee"` only tells the server that the question is about a person: it is never used to pick a member, because the model sometimes swaps an unknown name for a similar member. When the message names no member but the model gives an assignee (an old name after a rename, a typo), the reply says the member was not found and lists the current members. The reply shows the board's spelling of the name, never the model's text.

The server picks the reply, never the model. The reply is in Traditional Chinese when the message contains Chinese characters, otherwise in English (`reply_language()`). `/api/suggestions` returns it as `reply`, and the AI Assistant shows it as a chat message with no preview. Keep these texts and templates fixed, keep both languages in step, and update them when the tool's features change.

## Verification

- For backend changes, run `python -m pytest backend` from the repo root with the backend environment active.
- For frontend changes, run `npm run build` from `frontend/`.
- For prompt changes, record the input, expected behavior, and observed output in the prompt test suite. Re-run the affected cases after a fix.