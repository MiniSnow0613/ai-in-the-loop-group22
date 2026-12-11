# Merge Day: Team Worksheet
## One session, all four of you together | about 60 minutes (plus ~15 minutes of steward prep) | one worksheet per team

**What this is.** A team session to get `main` clean and running before you submit CP2: every open pull request merged or closed, conflicts resolved together, and the prototype running from beginning to end on a fresh copy.

**What this is not.** It is not a sprint to add features. **Nothing new goes in today.** If someone finishes a feature during the session, it waits for the next pull request after merge day.

**When.** After the walking skeleton and **before you submit CP2** (Monday, November 23, end of day): by **[MERGE DATE]**. Leave time to fix what it uncovers. All four of you, in the same room or on one call with one shared screen.

**What you hand in (for CP2).**
1. The **merge plan entry in `DECISIONS.md`** (Part 0), with its **outcome** added at the end (Part 4)
2. This worksheet, saved in your repository as `docs/merge_day.md`

**How to use it.** One person types into this file while everyone talks; swap the typist at each part. ★ marks the parts to protect if time runs short. If you run out of time, write down what is left, and hand in what you have.

---

## Part 0 ★ | The steward's merge plan (before the session, ~15 min, the current code steward)

Write this as a new entry in `DECISIONS.md` **before** the session, so everyone can read it first.

**List every open branch and pull request:**

> Note: We merged these PRs on 2026-11-25 before reading this worksheet closely, so the steward did not write the plan in advance. The plan below was written afterwards from the actual merges, to record the order we used and our reasons. Next time, the steward will write the plan in DECISIONS.md before the session.
    
before merge day (2026-11-21)
| # | Branch / PR | What it does (one line) | Author | Ready? (yes / needs work / close it) | Touches the same files as… |
|---|---|---|---|---|---|
| 1 | feature/wachsu-cp2 / PR#12 | Add the shared task board prototype | wachsu | yes | |
| 2 | feature/yunan-cp2 / PR#14 | Add GPU booking schedule to manage bookings and flag conflicts | MiniSnow0613 | yes | |
| 3 | feature/yinxuan-cp2 / PR#19 | Edit, remove, add, and freely tick tasks on the board | YinXuan1223 | yes | |

merge day (2026-11-25)
| # | Branch / PR | What it does (one line) | Author | Ready? (yes / needs work / close it) | Touches the same files as… |
|---|---|---|---|---|---|
| 1 | feature/yinxuan-cp2 / PR#20 | Scope the application scenario down to ML experiments | YinXuan1223 | yes | #23, #25 |
| 2 | feature/wachsu-cp2 / PR#21 | Add a script that sets up an empty demo database | wachsu | yes | - |
| 3 | Gala_UX_improval / PR#22 | Keep AI_PROVIDER and API keys in a gitignored backend/.env | GalahadJr-1214 | yes | #23, #25 |
| 4 | feature/yunan-cp2 / PR#23 | Add AI GPU-hour estimates and draggable GPU bookings | MiniSnow0613 | yes | #20, #22, #25 |
| 5 | feature/wachsu-timeline / PR#25 | Add the date-based Timeline (members × weekdays) | wachsu | yes | #20, #22, #23 |
| 6 | docs/update-development-guidelines / PR#26 | Add development guidelines and a PR template | YinXuan1223 | yes | - |


**Merge order** (and why this order: for example "small and independent first", "the shared data model before the features that use it"):

> 1. #20 feature/yinxuan-cp2: scope the scenario to ML projects. Only 4 lines in docs/DECISIONS.md. Merged first because it is small and independent, and it sets the scope the rest of the work follows.
> 2. #21 feature/wachsu-cp2: empty demo database script. Only new files (backend/create_empty_demo.py and its test), so there was no overlap.
> 3. #22 Gala_UX_improval: keep AI_PROVIDER and API keys in a gitignored backend/.env. Small change to backend/app.py and .gitignore, merged before the larger PR.
> 4. #23 feature/yunan-cp2: AI GPU-hour estimates and draggable GPU bookings. Merged before the Timeline PR because #25 had already merged feature/yunan-cp2; with the GPU code on main first, #25 only needed its own changes reviewed.
> 5. #25 feature/wachsu-timeline: date-based Timeline. The largest PR, so it went after the smaller changes it could conflict with.
> 6. #26 docs/update-development-guidelines: PR template and development guidelines. Docs only, so it went last.

**Conflicts we expect** (which files, between which PRs):

> docs/DECISIONS.md: #20, #23 and #25 all add entries at the end of the log.
> backend/app.py: changed by #22 (.env loading), #23 (GPU endpoints) and #25 (schedule validation).
> frontend/src/App.jsx, frontend/src/TaskDetail.jsx, docs/CP2_DEMO.md: changed by both #23 and #25.

**What "done" means today** (one sentence: what must run end to end?):

> main passes `python -m pytest backend` and `npm run build`, and on a fresh clone a user can describe their work, review the AI suggestions, add them to the Task Pool, drag a task onto a member and date on the Timeline, and book GPU time.

**PRs we will close without merging, and why:**

> None

---

## Part 1 | Agree the plan (5 min)

Read the steward's plan together. Change the order if someone sees a problem. Then decide who **drives** (types) for each merge: rotate so at least three of you drive.

> MiniSnow0613 drove and reviewed most merges on merge day; we did not rotate drivers as the worksheet asks. Earlier PRs were reviewed by other members
    
| Merge # | PR | Driver | Reviewer on screen |
|---|---|---|---|
| 1 | #20 | MiniSnow0613 | MiniSnow0613 |
| 2 | #23 | MiniSnow0613 | MiniSnow0613 |
| 3 | #21 | MiniSnow0613 | MiniSnow0613 |
| 4 | #22 | MiniSnow0613 | MiniSnow0613 |
| 5 | #25 | MiniSnow0613 | MiniSnow0613 |
| 6 | #26 | wachsu | wachsu |
---

## Part 2 ★ | Merge one at a time (about 35 min)

For **each** pull request, in plan order:

1. **Update it with `main`** (`git pull origin main` on the branch, or "Update branch" on GitHub)
2. **Conflicts? Resolve them together.** Read both sides out loud. If an AI tool proposes a resolution, the driver explains what it keeps and what it drops **before** you accept it. If nobody can explain it, resolve that part by hand
3. **Run the tests and the app** on the branch
4. **Review and merge** (the reviewer on screen approves, with at least one real comment if they have one)
5. **Run the tests and the app again on `main`**. Only then go to the next one

| # | PR | Conflicts? (where) | How we resolved them | Tests after merge (pass / fail) | App runs on `main`? |
|---|---|---|---|---|---|
| 1 | #20 feature/yinxuan-cp2 | No | | only docs | only docs |
| 2 | #23 feature/yunan-cp2 | No | | pass | yes |
| 3 | #21 feature/wachsu-cp2 | No | | pass | yes |
| 4 | #22 Gala_UX_improval | No | | pass | yes |
| 5 | #25 feature/wachsu-timeline | Yes: docs/DECISIONS.md | Kept all entries from both sides: #20's scope decision, #25's Timeline decision, and the steward transfer, in date order | pass | yes |
| 6 | #26 docs/update-development-guidelines | No | | only docs | only docs |


**If something breaks on `main`:** stop merging. Fix it now (one small PR), or revert the last merge (`git revert -m 1 <merge commit>`) and write down why. Do not stack more merges on a broken `main`.

---

## Part 3 ★ | The fresh-clone test (10 min)

Someone who is **not** the steward:

1. Clones the repository into a **new folder** (`git clone <repo> merge_day_check`)
2. Follows **only the README** to install and run it
3. Does the **main task** of your tool from start to finish
    
| | |
|---|---|
| Who did it | 劉維凡|
| Did the README work without help? (yes / partly / no) | yes|
| What was missing from the README? | None|
| Did the main task work end to end? | yes|
| Any API key or setup step that only one person knows? | no|

Fix small README gaps now. Anything bigger becomes an issue.

---

## Part 4 ★ | Record the outcome (5 min)

**Add the outcome under the steward's merge plan in `DECISIONS.md`:**

> **Outcome (2026-11-25):**  merged #20, #23, #21, #22, #25, #26, plus the steward-transfer PRs #27 and #28; closed none. One conflict in docs/DECISIONS.md (#25), resolved by keeping all entries in date order. main passed python -m pytest backend and npm run build after each merge. The merge plan was recorded after the session.

**Team check** (honestly, in a line each):

1. What made merging harder than it needed to be? (for example: long-lived branches, big PRs, two people editing the same file)
> #25 was a large, long-lived branch that already contained another member's branch, and several PRs edited docs/DECISIONS.md and backend/app.py.
2. One habit we will change for Phase 3:
> Write the merge plan before merging, start every feature branch from the latest shared branch, and rotate the driver so that the merges are not done by one person.
3. Could each of us run the prototype and do the main task without help? If not, who will practise with whom before CP2?
> We can all run the repository and successfully execute the main task following the introductions in README.md.
---

## Quick checklist (for you, not for grading)

☐ The merge plan was in `DECISIONS.md` before the session started
☐ All four of us were there
☐ Every open PR was merged or closed with a reason
☐ Tests and the app were run on `main` after each merge
☐ Someone other than the steward ran the fresh-clone test
☐ The outcome is written under the merge plan
☐ This worksheet is saved as `docs/merge_day.md`