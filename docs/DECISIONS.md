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

## 2026-12-07 — AI settings dialog, key saved in backend/.env
**What:** An AI settings dialog lets the host pick the provider and model and paste an API key, which is saved in `backend/.env` and never sent back to the browser.
**Why:** No need to set environment variables by hand, and the key stays out of Git and the browser. Only the host can change it, so others on the network cannot replace the key.

## 2026-12-07 — Free models only; add Google Gemini
**What:** Add Google Gemini as a provider. The Model menu lists only free chat models (on OpenRouter, only `:free` models).
**Why:** The OpenRouter free router often gave wrong answers, and other OpenRouter models are billed.

## 2026-12-11 — AI settings is the only way to set the key
**What:** The server reads the AI provider, model and keys only from `backend/.env`, which the AI settings dialog writes. Environment variables such as `GROQ_API_KEY` and `AI_PROVIDER` are no longer read, and `create_app()` loads `.env`, so `flask run` (LAN mode) uses the saved settings too.
**Why:** With two sources, a variable left in the PowerShell window overwrote the provider and key saved in AI settings on every restart, and `flask run` did not read `.env` at all. One source means what the user saved is what the server uses.
**Alternatives considered:** Keep both and let `.env` win. Rejected: users still could not tell which value was in use, and the README had to explain two setups.
