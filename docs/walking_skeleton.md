# Walking Skeleton: Team Worksheet
## One session, all four of you together | about 75 minutes | one worksheet per team

**What this is.** A single working session where your team gets the thinnest possible version of your tool running from input to output, together. It does not need to be good. It needs to **run**, and all four of you need to have had your hands on it.

**What this is not.** It is not a list of things to finish. If you only complete Parts 1 to 4, that is a good session. Your teamwork during these 75 minutes matters more than how much code you end up with.

**When.** First of the two team sessions, before merge day and before you submit CP2: by **[DATE]**. Pick a time when all four of you can be together, in the same room or on one call where you can share a screen.

**Already have something running?** Good. Part 2 has a route for you: you trace the path together, then build the next thin slice.

**What you hand in (for CP2).**
1. This worksheet, filled in and saved in your repo as `docs/walking_skeleton.md`
2. A link to the **merged pull request** from this session

*Companion pages: `team_sessions_guide.md` (what both team sessions are for) and `merge_day_worksheet.md` (the next session).*

**Before you start (5 minutes, everyone).** Each of you will build a piece, so make sure **everyone can clone the repo and run the project on their own machine**. You will also need **one shared screen** for connecting the pieces (Part 3b) and for the review (Part 4). API keys stay in environment variables. Never paste a key into the worksheet, the PR or a chat.

---

## How to use this worksheet

- **One person types** into this file while everyone talks. Swap the typist at each Part.
- Answers can be short. A sentence is fine.
- ★ marks the parts to protect if time runs short. Parts without a ★ can be shortened or skipped. Write "skipped, no time" and move on; that is a fine answer.
- If something blocks you, **do not hide it**. Write it in Part 5. A blocker found now is the point of this session.

---

## Part 1 ★ | Say what the tool does in one sentence (10 min)

Take turns: each person writes their own sentence **alone for 2 minutes**, then read all four aloud and agree on one.

> Our tool helps **[who]** to **[do what]** by **[how, in plain words]**.

| | Sentence |
|---|---|
| Person A | Our tool helps teams collaborate on AI training projects by providing an AI-assisted scheduling platform that simplifies GPU resource management and task assignment.|
| Person B | Our tool aims to streamline collaboration on AI training projects through AI-assisted GPU resource management and task scheduling.|
| Person C |Our tool helps ML research team to smooth thier experiment process by provide task suggestion according to their need, manage task dependency and also GPU scheduling.|
| Person D | Our tool helps AI training group to systematically assign and review tasks by letting members drag tasks onto a shared timeline and suggesting new tasks with AI chat bot.|
| **Agreed sentence** | Our tool helps ML research teams coordinate their projects by providing a shared scheduling platform with AI-assisted task suggestions, task management, and GPU resource scheduling. |


**Did all four sentences match?** ☐ Yes ☑ Mostly ☐ No

If they did not match, that is a useful finding. Write down the difference you had to settle:

> All four sentences shared the same goal of improving collaboration on AI training projects, but each member emphasized different features, including GPU resource management, task dependencies, AI-generated task suggestions, and the shared timeline. We agreed to describe the tool as an integrated AI-assisted scheduling platform rather than focusing on a single feature.

---

## Part 2 ★ | Draw the path and split the work (10 min)

**1. Draw the path (3 min).** On a whiteboard, paper or shared screen, draw the shortest path from **what the user gives the tool** to **what the tool gives back**. Three to five boxes is plenty.

![Walking skeleton path](images/walking_skeleton_path.jpg)


**2. Check where you are.** *Can we do our main task from start to finish today, on one machine, without faking anything?*

☐ **No (Route 1).** Decide the smallest piece of this path that would count as "it runs" (one example going through). Cut everything else. Today you build that.

☑**Yes (Route 2).** Your skeleton already walks. First **trace it (about 5 min):** for each box, someone **who did not write it** opens the code and explains it in a minute. Mark any box only its author could explain, and anything still hard-coded or faked. Then choose **the next thin slice** to build today, the first of these that applies:
1. something on the path that is still **faked or hard-coded**
2. **the second person:** CP2 needs a prototype "two people can use together"; if only one user can use it, connect the second
3. **one failure state** for the AI call (a time-out or a broken reply), with a test that uses a fake model (Week 11)

**Our goal for today** (one example, going in as ____, coming out as ____; or, Route 2: the slice we chose):

> Route 2. Our skeleton already runs end to end (describe work → review AI suggestions → add to Task Pool → schedule on the Timeline → book GPU time). Today's slices: (1) reply to messages that contain no work to plan, (2) show task dependencies as an editable graph, (3) estimate each task's work hours and difficulty, and (4) let users manage members and GPUs. Each piece is merged into skeleton one at a time.

**3. Split the building (with the hand-offs agreed).** Give each person, or each pair, **one building task**: usually one box, or one connection between boxes. Before anyone starts, agree **what each piece receives and returns** (for example "the model step receives the ticket text and returns `{category, summary}`"). This is what lets the pieces connect in Part 3.

| Person or pair | Building task | Receives | Returns | Branch name |
|---|---|---|---|---|
|YinXuan|handle the off topic input|user query(in prompt)|an `OFF_TOPIC_REPLY` predefined by us|fix/off-topic-input|
|wachsu|represent task dependency using graph|board tasks from `GET /api/board { id, title, status, assigneeId, row, prerequisites: [{id}], dependents: [{id}] }`|a graph in Timeline tab|feature/dependency-graph|
|MiniSnow0613|task-workload-and-time-estimation|a task's `{ title, description }` (sent to the AI with `TASK_ESTIMATE_PROMPT`), or a person's edit via `PATCH /api/tasks/<id> { workHours, difficulty, confirmWork }`|each task in `GET /api/board` gains `{ workHours, difficulty (1–5), workSource, difficultySource, workEstimate: {status, reason} }`, shown on Timeline cards and as each member's weekly work-hours bar|feat/task-workload-and-time-estimation|
|Chris|Dynamically adjust the number of users, GPU configuration, specifications, and GPU count.|A user's edit in the Manage Members dialog or an inline rename, via POST/PATCH/DELETE /api/members/<id> | The updated members in GET /api/board; deleting a member unassigns their tasks and moves them back to the Task Pool | feat/adjust_member |

**Route 2 only: boxes only their author could explain** (these become a pairing or review task after today):

> None. Every box was explained by someone who did not write it.

**Things we are leaving out on purpose today:**

> None.

---

## Part 3 ★ | Build your piece, then connect them together (30 min)

**3a. Build (20 min, separately).** Each person or pair builds their task on their own branch, using the hand-offs from Part 2. AI tools are fine, but **you must be able to explain what you keep**. Stuck for about five minutes? **Fake it at your edge:** return a hard-coded answer in the agreed format so the others are not blocked, and write down what you faked.

**3b. Connect (10 min, together, one shared screen).** Bring the pieces into one branch (`skeleton`), **one piece at a time, in path order**. For each piece:
1. **Someone who did not write it** reads it and says in one or two sentences what it does. The author corrects them if needed
2. Merge it into `skeleton` and **run the example through**
3. If the connection fails, fix it together: usually the hand-off format did not match

| Piece | Built by | Explained by | Connected? (yes / with a fix / not yet) | What we had to fix at the connection |
|---|---|---|---|---|
| Off-topic input handling | YinXuan | wachsu | yes | none |
| Dependency graph | wachsu | MiniSnow0613 | yes | none |
| Task workload and time estimation | MiniSnow0613 | Chris | yes | none |
| GPU and user configuration | Chris | YinXuan | with a fix | It conflicted with skeleton in App.jsx, WeekTimeline.jsx and WeekTimeline.css. We kept both sides and merged it as PR #34 on 2026-11-29. |

**Where did it first run end to end?** (a time, or "not yet")

> 2026-11-25, around 18:00. Member/GPU configuration joined on 2026-11-29 after the conflict fix.

**What did we fake or stub?** (it is fine to fake things; write them down so you do not forget)

> None

---

## Part 4 ★ | Open the pull request together (15 min)

1. Open **one pull request** from your `skeleton` branch to `main` (it keeps everyone's commits, so all four of you show in the history), using your PR template. Fill in **"What this PR does"** in your own words, with the **author reading it aloud**.
2. The **current code steward** reviews it **on screen with everyone watching**. The steward leaves at least one real comment: a question, a concern, or a specific suggestion. "Looks good" on its own does not count.
3. The author responds to the comment (answers it or changes the code).
4. The steward approves and merges.

If your team is changing stewards, the incoming steward approves this one as their first action. If you are unsure whose turn it is, check `DECISIONS.md`.

| | |
|---|---|
| Link to the merged PR | (https://github.com/MiniSnow0613/ai-in-the-loop-group22/pull/35) |
| Steward who reviewed | MiniSnow0613 |
| Steward's comment (copy it here) | If the prompt is related to software engineering, but not ML research, what will the model response? |
| How the author answered | The model only returns no tasks when seeing Greetings, thanks and unrelated questions but missions like building a website still generate tasks. The author will fix it in the future. |

**Add one line to `DECISIONS.md`** about the biggest choice you made today (for example, what you cut, what you faked, or a hand-off format you agreed):

> When a message contains no work to plan, the model returns no tasks and the server shows one fixed reply (OFF_TOPIC_REPLY) instead of letting the model write its own answer.

---

## Part 5 | Team check (5 min)

Answer these together, honestly. Nobody is graded on how good the answers sound.

1. **What worked well in how we worked together today?**

   > Everyone completed their own feature, and we agreed beforehand on who was responsible for each part.

2. **What was hard or awkward?** (for example: one person doing most of the typing, long silences, disagreeing about direction, tool problems)

   > We ran into merge conflicts, and resolving them took a lot of time. The merged version ran afterwards, but the session took much longer than planned.

3. **Who had the least chance to contribute, and what would help next time?** (Route 2: was there a box only one person could explain? What will we do about it?)

   > Chris. His piece conflicted with skeleton, and wachsu fixed and merged it later. Next time, each person will fix their own conflicts with a partner.


4. **What is the one thing we will do differently in the next team session** (merge day)?

   > Take turns handling the merges instead of leaving them to one person.

5. **Blockers we found** (technical or otherwise) and who will follow up:

    > - Merge conflicts in shared frontend files. Follow-up: wachsu, Chris.
    > - Deleting a member keeps their GPU bookings. Follow-up: Chris.
    > - Off-topic scope is unclear (issue #24). Follow-up: YinXuan.

---

## Quick checklist (for you, not for grading)

☑ All four of us were present for the session
☑ All four of us built a piece, and each piece was explained by someone who did not write it
☑ We have one agreed sentence about what the tool does
☑ The pieces connected and something ran from input to output (Route 2: the new slice works), even if some parts were faked
☑ The PR was reviewed by the steward with at least one real comment, and merged
☑ We saved this worksheet as `docs/walking_skeleton.md` and added a line to `DECISIONS.md`

If you could not tick all of these, that is okay. Write what happened in Part 5 and submit what you have.
