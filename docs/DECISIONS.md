# Decisions Log

## 2026-09-21 — Initial code steward
**What:** YinXuan1223 is the initial code steward for the team.
**Why:** Just a coincidence.

## 2026-09-21 — Modify md files structure.
**What:** Modify md files structure. Only PULL_REQUEST_TEMPLATE.md will be kept in /.github. Others are moved to /docs
**Why:** Only files recognized by GitHub automatically should be placed in /.github. Other documentations for team member to read, discuss, track can be stored in /docs. 

## 2026-11-15 — Timeline organized by dependency level
**What:** Organize the Timeline by dependency level. Place tasks with prerequisites one level after their latest prerequisite.
**Why:** Aligning levels across teammates’ columns makes it easier to see which tasks must happen in order and which can proceed in parallel.

## 2026-11-16 — Preview AI task suggestions before adding them
**What:** Show a preview of AI-generated tasks and their dependencies. Validate and save them only after a user selects "Add to Task Pool".
**Why:** Teammates can check the suggested tasks and their prerequisites before they appear on the shared board.

## 2026-11-21 — Transfer code steward
**What:** Handed over the code steward role from YinXuan1223 to GalahadJr-1214.
**Why:** Routine role rotation / workload balancing.

## 2026-11-22 —  Scope the application scenario down to ML experiment
**What:** We’re designing this with the assumption that users are only here to make their ML experiment workflows and collaboration smoother—not to do unrelated things like building web apps or running security tests.
**Why:** Easier to deal with prompt dependency issue and generate test cases.

## 2026-11-23 — Date-based Timeline (replaces the 2026-11-15 dependency-level layout)
**What:** Replaced dependency-level rows with a date-based Timeline that supports task scheduling, drag-and-drop, resizing, and dependency validation.
**Why:** Dependency levels showed task order but not actual schedules, so a date-based Timeline helps teams plan work and identify scheduling conflicts.

## 2026-11-25 — Transfer code steward
**What:** Handed over the code steward role from GalahadJr-1214 to MiniSnow0613.
**Why:** Routine role rotation / workload balancing.

## 2026-11-25 — Transfer code steward
**What:** Handed over the code steward role from MiniSnow0613 to wachsu.
**Why:** Routine role rotation / workload balancing.

## 2026-11-25 — Editable dependency graph
**What:** Add a dependency graph to the Timeline tab where users can view, add, and remove task dependencies. Every change is validated by the backend.
**Why:** The Timeline shows when tasks happen but not which tasks wait for which, so the graph makes the order clear and easy to fix.

## 2026-11-25 — Fixed reply for off-topic messages
**What:** When a message contains no work to plan (a greeting, thanks or an unrelated question), the model returns no tasks and the server shows one fixed reply (OFF_TOPIC_REPLY) instead of letting the model write its own answer.
**Why:** The model used to invent tasks for random input (issue #24). A fixed reply keeps the behavior predictable and easy to test.

## 2026-11-29 — Fixed reply for non-ML work, in the user's language
**What:** The AI Assistant only plans machine learning experiment work. For other work, even computer science work such as designing a website or finding security vulnerabilities, the model returns no tasks with `"reason": "not_ml"` and the server shows the fixed reply 「我只提供模型實驗的服務」 / "I only provide services for model experiments." Every fixed reply now has an English and a Traditional Chinese version; the server picks Chinese when the message contains Chinese characters.
**Why:** Follows the 2026-11-22 decision to scope the tool down to ML experiments (issue #24: non-ML work still created tasks). Choosing the language in the server keeps the reply the same every time for the same message.

## 2026-11-30 — Add Claude Code security rules
**What:** Add shared permission rules and security guidelines to restrict Claude Code's access to sensitive files.
**Why:** Reduce the risk of exposing API keys, credentials, and private data during AI-assisted development.

## 2026-12-07 — AI settings dialog, key saved in backend/.env
**What:** An AI settings dialog lets the host pick the provider and model and paste an API key, which is saved in `backend/.env` and never sent back to the browser.
**Why:** No need to set environment variables by hand, and the key stays out of Git and the browser. Only the host can change it, so others on the network cannot replace the key.

## 2026-12-07 — Free models only; add Google Gemini
**What:** Add Google Gemini as a provider. The Model menu lists only free chat models (on OpenRouter, only `:free` models).
**Why:** The OpenRouter free router often gave wrong answers, and other OpenRouter models are billed.

## 2026-12-10 — Answer questions about completed tasks from the board
**What:** Questions about the tasks already on the board ("tell me what are the completed tasks", "how many tasks have been completed") no longer get the fixed introduction. The model returns no tasks with `"reason": "board_status"` and a `"status"` (`done`, `todo` or `all`), and the server counts and lists those tasks from the database in the user's language.
**Why:** The assistant could not answer these questions at all. Counting in the server, not the model, keeps the answer correct for the whole board (the model only sees 50 tasks) and keeps the "server picks the reply" rule.

## 2026-12-11 — Board questions can be about one member
**What:** A board question about one member ("which tasks has Alice completed?", 「Alice 還有哪些任務沒完成？」) now answers only for that member's tasks. The model adds `"assignee"` to the `board_status` answer, the task context sent to the model has an assignee column, and the server matches the name to the board (ignoring case) and counts that member's tasks with fixed templates. An unknown name gets a reply that lists the current members (changed in the PR #43 revision, see below).
**Why:** Raised in the review of PR #43: before this, such a question listed every completed task on the board. The name in the reply comes from the board, not from the model, so the "server picks the reply" rule still holds.

## 2026-12-11 — The server, not the model, decides which member a question is about
**What:** For a board question about one member, the server finds the member's name in the user's message (ignoring case, longest name first) and uses only that. The model gets the team member list, and its `"assignee"` only signals that the question is about a person. A member with no tasks gets "{name} has no tasks assigned yet."; a name that is not a member (an old name after a rename, a typo) gets "I couldn't find that member on the board. Current members: …". The prompt also has Chinese and per-member examples so such questions are not answered with the introduction.
**Why:** Testing PR #43 on the demo board after renaming members showed three problems: the model sometimes left out the name, so the whole board was answered as if it were that member's; some questions got the introduction; and in prompt case Q12 the model swapped an unknown name ("Member A") for a real member ("Alice"), so the reply answered for the wrong person. Reading the name from the message makes the member deterministic and keeps the "server picks the reply" rule.
**Alternative rejected:** Trusting the model's `"assignee"` when it matches a member: it handles typos and nicknames, but it can silently answer for the wrong person.

## 2026-12-11 — AI settings is the only way to set the key
**What:** The server reads the AI provider, model and keys only from `backend/.env`, which the AI settings dialog writes. Environment variables such as `GROQ_API_KEY` and `AI_PROVIDER` are no longer read, and `create_app()` loads `.env`, so `flask run` (LAN mode) uses the saved settings too.
**Why:** With two sources, a variable left in the PowerShell window overwrote the provider and key saved in AI settings on every restart, and `flask run` did not read `.env` at all. One source means what the user saved is what the server uses.
**Alternatives considered:** Keep both and let `.env` win. Rejected: users still could not tell which value was in use, and the README had to explain two setups.

## 2026-12-14 — Cloud Turso + Render hosting, cloud AI settings store, and one-step deploy script
**What:** Ported the Turso Hrana HTTP v2 client (`backend/db.py`), shared team passcode authentication (`backend/auth.py`), and Render Docker configuration (`Dockerfile`, `render.yaml`, `backend/wsgi.py`) onto `main`. Added `backend/ai_store.py` so in cloud mode (`TURSO_DATABASE_URL` set) AI provider, model, and API keys selected in the **AI settings** dialog are persisted automatically in Turso (`ai_settings` table) with per-browser overrides (`board_ai_profile` `HttpOnly` cookie) falling back to a shared board default (`scope = 'default'`). Added a pure-Python stdlib provisioning script (`scripts/deploy_cloud.py`) that automates Turso DB/token creation and Render Free Docker Web Service creation without requiring extra CLIs or upfront AI keys.
**Why:** Lets any team host a permanent, cross-network URL without keeping a local Flask server running, preserves AI settings across Render cold starts and redeploys, lets teammates either share the board default or use their own AI keys/models, and replaces ~15 manual dashboard steps with one script. Local SQLite mode keeps `backend/.env` and `127.0.0.1`-only AI settings editing unchanged.
## 2026-12-16 — Transfer code steward
**What:** Handed over the code steward role from wachsu to YinXuan1223.
**Why:** Routine role rotation / workload balancing.

## 2026-12-18 — GPU resources order the Timeline
**What:** The schedule check also counts GPU time. Within any time range, the GPU hours still needed by open GPU tasks planned in it must fit in the free time of the active GPUs they can use (bookings of other work taken out). Tasks can say how many GPUs a run uses at once and how much memory each GPU needs. Too little GPU time blocks a change of the times; a change of GPU needs is saved and the conflict is shown.
**Why:** Two tasks without a dependency could still not run together when there were not enough GPUs, and the board showed them side by side without a warning.

## 2026-12-18 — Hour-based Timeline (replaces the 2026-11-23 date-based one)
**What:** Planned start and end are times on the half hour (`YYYY-MM-DDTHH:MM`, end exclusive, like GPU bookings). Each Timeline day is split into hours; drops and edge drags snap to the hour. A task may start right when its prerequisite ends. Stored dates are converted once (start 00:00, end 00:00 after the last day).
**Why:** GPU bookings are planned in hours, so a day-based plan could not be kept in step with them, and two short jobs on one day could not be ordered. This is the first step towards keeping a task's planned time and its GPU bookings in sync.

## 2026-12-18 — A task's planned time and its GPU bookings stay in step
**What:** A scheduled task always covers its planned and running GPU bookings. Booking or moving GPU time for a task stretches the task's planned time to cover it (a Task Pool task with an owner gets the booking's time). Moving a task on the Timeline with the same length moves its planned bookings by the same amount. When the other side can't follow (a schedule conflict, an overlapping booking, the past, a running job left outside), the whole change is refused with the reason and nothing is saved.
**Why:** The GPU schedule and the Timeline showed different times for the same task, so the team could not trust either. Keeping them in one transaction means a change is either reflected on both or on neither.
**Alternative rejected:** Moving other tasks or bookings out of the way. The board never reschedules other work on its own; it reports the conflict and the user decides.

## 2026-12-18 — Tasks move with their bookings, and the Timeline shows free GPU time
**What:** Moving or resizing a booking now moves the task's start and end by the same amount, instead of only stretching the task. If the schedule rules don't allow that, the task is stretched, or stays when it still covers the booking. A GPU task dropped from the Task Pool gets the length of its GPU run instead of a day, and a suggested booking starts at the task's planned time when a GPU is free then. The Timeline colours free GPU time on the day axis, and across the columns while a GPU task is dragged or resized.
**Why:** Stretching left the old time behind, so after a few moves a 4-hour run sat inside a task of several days. Users also could not see when a GPU was free until a drop was refused.
**Alternative rejected:** Creating a booking automatically when a task is dropped. Planned times still never create bookings; the user books on the GPU schedule.

## 2026-12-18 — Transfer code steward
**What:** Handed over the code steward role from YinXuan1223 to wachsu.
**Why:** Routine role rotation / workload balancing.

## 2026-12-18 — AI Assistant suggests up to 20 tasks
**What:** The AI Assistant returns 1 to 20 tasks (was 8). If the message asks for a number, it returns that many, up to 20.
**Why:** A whole ML project needs more than 8 steps. Every model request now also sets a reply-length limit of 4096 tokens, because Groq's default of 2048 cut off replies of about 12 tasks or more.
**Alternative rejected:** A limit of 50 (free models cut off or rate-limit replies that long), and leaving the GPU and work estimates out of the preview to shorten replies (the estimates are a key feature).

## 2026-12-18 — Transfer code steward
**What:** Handed over the code steward role from wachsu to MiniSnow0613.
**Why:** Routine role rotation / workload balancing.

## 2026-12-19 — Transfer code steward
**What:** Handed over the code steward role from MiniSnow0613 to GalahadJr-1214.
**Why:** Routine role rotation / workload balancing.

## 2026-12-20 — Timeline cards are drawn at their real time
**What:** A card's height on the Timeline is now its real planned time, instead of at least 6 hours. A card too low for text is a thin bar; its title is in the tooltip, and clicking it opens the details.
**Why:** With the 6-hour minimum, a 1-hour task looked like 6 hours, tasks that did not overlap were split into lanes, and dragging the top edge of a short card moved the whole card.
**Alternative rejected:** Keeping the minimum and only fixing the drag. The drag felt right, but the times on screen were still wrong.

## 2026-12-20 — Completed tasks can be placed on past times
**What:** The "no planning in the past" rule now applies only to open tasks. A task already marked completed can be moved or resized onto past times, so it can show when the work really happened. Mark it completed first, then move it.
**Why:** A completed task is a record of work done, not a plan. Blocking it from the past meant a task finished yesterday, or earlier than planned, could not show its real time.
**Alternative rejected:** Dropping the past rule for all tasks. Open tasks are plans, and a plan that starts in the past is a mistake the board should catch.

## 2026-12-21 — The AI key can also be written in backend/.env by hand (changes the 2026-12-11 decision)
**What:** Besides the AI settings dialog, the host can copy `backend/env.example` to `backend/.env`, fill in the key and restart the server. `backend/.env` is still the only place the server reads the provider, model and keys from; variables set in the shell are still ignored.
**Why:** New engineers following the README can set up AI without opening the web page first, and `env.example` lists every setting in one place.
