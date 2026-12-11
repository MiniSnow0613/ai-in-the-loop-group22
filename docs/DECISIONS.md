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

## 2026-12-10 — Answer questions about completed tasks from the board
**What:** Questions about the tasks already on the board ("tell me what are the completed tasks", "how many tasks have been completed") no longer get the fixed introduction. The model returns no tasks with `"reason": "board_status"` and a `"status"` (`done`, `todo` or `all`), and the server counts and lists those tasks from the database in the user's language.
**Why:** The assistant could not answer these questions at all. Counting in the server, not the model, keeps the answer correct for the whole board (the model only sees 50 tasks) and keeps the "server picks the reply" rule.

## 2026-12-11 — Board questions can be about one member
**What:** A board question about one member ("which tasks has Alice completed?", 「Alice 還有哪些任務沒完成？」) now answers only for that member's tasks. The model adds `"assignee"` to the `board_status` answer, the task context sent to the model has an assignee column, and the server matches the name to the board (ignoring case) and counts that member's tasks with fixed templates. An unknown name gets "No tasks on the board are assigned to that member."
**Why:** Raised in the review of PR #43: before this, such a question listed every completed task on the board. The name in the reply comes from the board, not from the model, so the "server picks the reply" rule still holds.
