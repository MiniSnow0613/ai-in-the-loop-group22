"""AI task suggestions from an OpenAI-compatible chat API.

The provider is chosen by AI_PROVIDER (read on every request from the settings
saved in backend/.env by the AI settings dialog; see app.load_local_env()):
  openrouter (default)  model "openrouter/free",     key OPENROUTER_API_KEY, OPENROUTER_MODEL
  groq                  model "openai/gpt-oss-20b",  key GROQ_API_KEY,       GROQ_MODEL
  gemini                model "gemini-flash-latest", key GEMINI_API_KEY,     GEMINI_MODEL
<PROVIDER>_MODEL picks another model; only free models are offered.
Only the selected provider is called. Only the Flask server reads the keys;
the browser never sees them. The AI settings dialog can change the provider and
model and send a new key once (settings_updates()); app.py saves it to
backend/.env. list_models() asks the provider which models the key may use.

Flow:
  1. suggest():   ask the model for candidate tasks as JSON, parse and check the
                  shape. Nothing is written to the database. A message with no
                  work to plan ("how are you") gets no tasks and a fixed
                  introduction; work that is not a machine learning experiment
                  ("build a website") gets no tasks and the fixed NOT_ML_REPLIES.
                  A question about the board's tasks ("which tasks are completed?")
                  gets no tasks and an answer the server builds from the database
                  (board_status_reply). Fixed replies are in English or Chinese,
                  like the message.
  2. validate_batch(): run again when the user accepts the preview. Checks that
                  every prerequisite exists (in the batch or on the board) and
                  that there are no circular dependencies. app.py then saves the
                  whole batch in one transaction.

The JSON shape is requested in the prompt rather than through `response_format`
(`openrouter/free` routes to models that do not all support it), and the reply
is validated strictly here.
"""
import json
import math
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace

PROVIDER_ENV = "AI_PROVIDER"
DEFAULT_PROVIDER = "openrouter"
USER_AGENT = "group22-coordination-board/0.1"


@dataclass(frozen=True)
class Provider:
    key: str          # value of AI_PROVIDER
    name: str         # shown to users
    url: str
    model: str        # default model; <model_env> in the environment picks another
    key_env: str
    models_url: str = ""   # lists the models this key may use (AI settings dialog)
    model_env: str = ""
    extra_headers: dict = field(default_factory=dict)
    # Name of the reply-length limit in the request (MAX_OUTPUT_TOKENS). Groq calls
    # it max_completion_tokens; OpenRouter and Gemini's OpenAI endpoint take max_tokens.
    max_tokens_param: str = "max_tokens"


PROVIDERS = {
    "openrouter": Provider(
        key="openrouter",
        name="OpenRouter",
        url="https://openrouter.ai/api/v1/chat/completions",
        model="openrouter/free",
        key_env="OPENROUTER_API_KEY",
        models_url="https://openrouter.ai/api/v1/models",
        model_env="OPENROUTER_MODEL",
        extra_headers={
            "HTTP-Referer": "http://localhost",
            "X-Title": "Group 22 Experiment Coordination Board",
        },
    ),
    "groq": Provider(
        key="groq",
        name="Groq",
        url="https://api.groq.com/openai/v1/chat/completions",
        model="openai/gpt-oss-20b",
        key_env="GROQ_API_KEY",
        models_url="https://api.groq.com/openai/v1/models",
        model_env="GROQ_MODEL",
        max_tokens_param="max_completion_tokens",
    ),
    # Free tier: prompts may be used by Google to improve its products.
    "gemini": Provider(
        key="gemini",
        name="Google Gemini",
        url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        model="gemini-flash-latest",
        key_env="GEMINI_API_KEY",
        models_url="https://generativelanguage.googleapis.com/v1beta/openai/models",
        model_env="GEMINI_MODEL",
    ),
}

# Model IDs from the providers' lists: letters, digits and . _ - : /
MODEL_PATTERN = re.compile(r"[A-Za-z0-9._:/\-]{1,200}")
# Only free models are offered. OpenRouter bills anything else, so only its free
# router and ":free" models may be picked there. Groq and Gemini keys stay on their
# free tiers unless billing is added in their consoles.
OPENROUTER_FREE_ROUTER = "openrouter/free"
# Non-chat models in the Groq and Gemini lists (speech, embeddings, images, safety filters).
NON_CHAT_MODEL_WORDS = ("whisper", "tts", "guard", "embedding", "imagen", "veo", "image", "audio",
                        "live", "orpheus", "playai", "aqa", "learnlm")
# Gemini's list also holds music, image, robotics, agent and research models with
# no stable naming, so only its text chat families are offered: Gemini Flash,
# Flash-Lite and Pro (versioned, preview or -latest) and instruction-tuned Gemma.
GEMINI_CHAT_MODEL = re.compile(
    r"gemini-(?:\d+(?:\.\d+)?-)?(?:flash|flash-lite|pro)(?:-preview(?:-[0-9-]+)?)?(?:-latest)?"
    r"|gemma-\d+(?:\.\d+)?-[a-z0-9.-]+-it"
)


def is_free_model(provider, model):
    if provider.key == "openrouter":
        return model == OPENROUTER_FREE_ROUTER or model.endswith(":free")
    return True


def is_chat_model(provider, model):
    """False for models in the provider's list that cannot answer a chat prompt."""
    if provider.key == "gemini":
        return GEMINI_CHAT_MODEL.fullmatch(model) is not None
    if provider.key == "openrouter":
        return True
    return not any(w in model.lower() for w in NON_CHAT_MODEL_WORDS)


def with_model(provider, model):
    """The provider with another model picked in AI settings."""
    return replace(provider, model=model) if model and model != provider.model else provider

MAX_TASKS = 20          # candidate tasks in one reply, and tasks added from one preview
MAX_TITLE = 120
MAX_DESCRIPTION = 500
MAX_INPUT = 2000         # characters of work description accepted from the user
MAX_CONTEXT_TASKS = 50    # existing board tasks sent to the model as context
TIMEOUT_SECONDS = 120     # a reply with many tasks takes free models a while
MIN_GPU_HOURS = 0.5
MAX_GPU_HOURS = 336       # 14 days, the longest single GPU booking
MAX_GPU_REASON = 200
MIN_WORK_HOURS = 0.5
MAX_WORK_HOURS = 1000     # same limit as schedule.MAX_WORK_HOURS
MIN_DIFFICULTY, MAX_DIFFICULTY = 1, 5

# Fixed replies shown instead of a task preview. The model never writes them: it only
# says which kind of message it got (see SYSTEM_PROMPT), and the server picks the text.
# Each reply exists in English and Traditional Chinese; the language follows the user's
# message (see reply_language), so the same message always gets the same words.
#
# OFF_TOPIC_REPLIES: no work to plan at all ("how are you", "thanks", "what can you do?").
OFF_TOPIC_REPLIES = {
    "en": (
        "Hi! I'm the planning assistant for this team board. I only help plan your team's "
        "machine learning experiments. Describe what's coming up, for example \"update the dataset, "
        "then retrain the model\", and I'll split it into candidate tasks with their prerequisites "
        "and estimated GPU hours. You review and edit them before anything is added to the Task Pool. "
        "Then drag cards onto the Timeline to give them an owner and dates, and book GPU time in the "
        "GPU schedule. You can also ask me which tasks on the board are completed or not completed yet."
    ),
    "zh": (
        "嗨！我是這個團隊看板的規劃助理，只協助規劃團隊的機器學習模型實驗。請描述接下來要做的工作，"
        "例如「更新資料集，再用新版資料重新訓練模型」，我會把它拆成候選任務，並列出前置任務和預估的 "
        "GPU 時數。你可以先檢查和修改，確認後才會加入 Task Pool。接著把卡片拖到 Timeline 上指定負責人"
        "和日期，並在 GPU schedule 預約 GPU 時間。你也可以問我看板上哪些任務已完成或尚未完成。"
    ),
}

# NOT_ML_REPLIES: real work, but not part of a machine learning model experiment
# (a website, a security audit, an app, an essay). Decision 2026-11-22 in docs/DECISIONS.md.
NOT_ML_REPLIES = {
    "en": "I only provide services for model experiments.",
    "zh": "我只提供模型實驗的服務",
}

# English names kept for code that shows the default (English) text.
OFF_TOPIC_REPLY = OFF_TOPIC_REPLIES["en"]
NOT_ML_REPLY = NOT_ML_REPLIES["en"]

# What the model puts in "reason" next to an empty task list.
REASON_NO_WORK = "no_work"
REASON_NOT_ML = "not_ml"
REASON_BOARD_STATUS = "board_status"   # a question about the board's tasks, see board_status_reply

# For REASON_BOARD_STATUS the model also says which tasks the question is about. The answer
# itself is counted from the database by the server, never written by the model.
STATUS_DONE, STATUS_TODO, STATUS_ALL = "done", "todo", "all"
MAX_LISTED_TASKS = 30    # titles listed in a board status reply; the count always covers all

# Templates for board_status_reply, in both languages like the other fixed replies.
BOARD_STATUS_TEXTS = {
    "en": {
        "empty": "There are no tasks on the board yet.",
        STATUS_DONE: "{n} of {total} tasks are completed:",
        STATUS_TODO: "{n} of {total} tasks are not completed yet:",
        STATUS_ALL: "The board has {total} tasks: {done} completed, {todo} not completed yet.",
        "none_" + STATUS_DONE: "No tasks are completed yet (0 of {total}).",
        "none_" + STATUS_TODO: "All {total} tasks are completed.",
        "more": "…and {n} more.",
        "mark_" + STATUS_DONE: " (completed)",
        "mark_" + STATUS_TODO: " (not completed)",
        "member_" + STATUS_DONE: "{name} has completed {n} of {total} tasks:",
        "member_" + STATUS_TODO: "{name} has {n} of {total} tasks not completed yet:",
        "member_" + STATUS_ALL: "{name} has {total} tasks: {done} completed, {todo} not completed yet.",
        "member_none_" + STATUS_DONE: "{name} has not completed any tasks yet (0 of {total}).",
        "member_none_" + STATUS_TODO: "{name} has completed all {total} tasks.",
        "member_no_tasks": "{name} has no tasks assigned yet.",
        "no_member": "I couldn't find that member on the board. Current members: {names}.",
        "no_members": "There are no team members on the board yet.",
    },
    "zh": {
        "empty": "看板上目前還沒有任務。",
        STATUS_DONE: "共 {total} 個任務，已完成 {n} 個：",
        STATUS_TODO: "共 {total} 個任務，尚未完成 {n} 個：",
        STATUS_ALL: "看板上共有 {total} 個任務：已完成 {done} 個，尚未完成 {todo} 個。",
        "none_" + STATUS_DONE: "目前還沒有已完成的任務（共 {total} 個任務）。",
        "none_" + STATUS_TODO: "{total} 個任務都已完成。",
        "more": "……還有 {n} 個。",
        "mark_" + STATUS_DONE: "（已完成）",
        "mark_" + STATUS_TODO: "（未完成）",
        "member_" + STATUS_DONE: "{name} 共有 {total} 個任務，已完成 {n} 個：",
        "member_" + STATUS_TODO: "{name} 共有 {total} 個任務，尚未完成 {n} 個：",
        "member_" + STATUS_ALL: "{name} 共有 {total} 個任務：已完成 {done} 個，尚未完成 {todo} 個。",
        "member_none_" + STATUS_DONE: "{name} 還沒有完成任何任務（共 {total} 個任務）。",
        "member_none_" + STATUS_TODO: "{name} 的 {total} 個任務都已完成。",
        "member_no_tasks": "{name} 目前沒有被指派任務。",
        "no_member": "看板上找不到這位成員。目前的成員有：{names}。",
        "no_members": "看板上目前還沒有成員。",
    },
}

# CJK ideographs (basic block and extension A). Any of them makes the reply Chinese.
_HAN = re.compile(r"[㐀-䶿一-鿿]")


def reply_language(text):
    """'zh' when the message contains Chinese characters, else 'en'.

    Decided by the server, not the model, so a message always gets the same
    fixed reply. A mixed message such as "train 模型" counts as Chinese.
    """
    return "zh" if isinstance(text, str) and _HAN.search(text) else "en"


def fixed_reply(reason, text):
    """The fixed reply for an empty task list, in the language of `text`."""
    replies = NOT_ML_REPLIES if reason == REASON_NOT_ML else OFF_TOPIC_REPLIES
    return replies[reply_language(text)]


def _same_name(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.strip().casefold() == b.strip().casefold()


def members_of(board_tasks):
    """Member names that appear as an assignee, in board order (used when no member list is given)."""
    names = []
    for t in board_tasks or []:
        name = t.get("assignee")
        if isinstance(name, str) and name.strip() and name not in names:
            names.append(name)
    return names


def find_member_in_text(text, members):
    """The member whose name appears in the user's message, or None.

    Ignores case. The longest name wins, so "Member AB" is not read as "Member A".
    A name that starts or ends with a letter or digit must not run into another
    letter or digit ("Al" does not match "Alice"); Chinese text needs no spaces
    ("Vicky完成了哪些" matches Vicky). Done by the server so the member never
    depends on the model copying the name.
    """
    if not isinstance(text, str):
        return None
    folded = text.casefold()
    for name in sorted((m for m in members if isinstance(m, str) and m.strip()), key=len, reverse=True):
        key = re.escape(name.strip().casefold())
        if re.match(r"[A-Za-z0-9]", name.strip()[0]):
            key = r"(?<![A-Za-z0-9])" + key
        if re.match(r"[A-Za-z0-9]", name.strip()[-1]):
            key += r"(?![A-Za-z0-9])"
        if re.search(key, folded):
            return name
    return None


def board_status_reply(status, board_tasks, text, assignee=None, members=None):
    """Answer a question about the board's tasks ("which tasks are completed?").

    status: STATUS_DONE, STATUS_TODO or STATUS_ALL (anything else counts as all).
    board_tasks: every task on the board (dicts with title, status and assignee,
    the member's name or None), in board order. Counted here, not by the model, so
    the numbers are always right and cover the whole board, not only the tasks
    sent to the model as context.
    assignee: the person the model says the question is about, if any.
    members: every member name on the board (the members table), in board order.
    When None, the names that appear as an assignee are used.

    Which member the question is about is decided here, from the user's message only:
    1. a member name found in the message (find_member_in_text);
    2. else, if the model gave an assignee, the question is about a person who is not
       a member (an old name after a rename, a typo): say so and list the members.
       The model's name is never used to pick a member, because it sometimes swaps
       an unknown name for a similar member ("Member A" -> "Alice") and the reply
       would then answer for the wrong person;
    3. else the question is about the whole board.
    The reply shows the board's spelling of the name, never the model's text.
    """
    lang = reply_language(text)
    texts = BOARD_STATUS_TEXTS[lang]
    tasks = list(board_tasks or [])
    members = members_of(tasks) if members is None else [m for m in members if isinstance(m, str) and m.strip()]
    name = find_member_in_text(text, members)
    if name is None and isinstance(assignee, str) and assignee.strip():
        if not members:
            return texts["no_members"]
        return texts["no_member"].format(names=("、" if lang == "zh" else ", ").join(members))
    prefix = ""
    if name is not None:
        prefix, tasks = "member_", [t for t in tasks if _same_name(t.get("assignee"), name)]
        if not tasks:
            return texts["member_no_tasks"].format(name=name)
    elif not tasks:
        return texts["empty"]
    total = len(tasks)
    done = [t for t in tasks if t.get("status") == STATUS_DONE]
    todo = [t for t in tasks if t.get("status") != STATUS_DONE]
    if status == STATUS_DONE:
        picked = done
    elif status == STATUS_TODO:
        picked = todo
    else:
        status, picked = STATUS_ALL, tasks
    if not picked:
        return texts[prefix + "none_" + status].format(total=total, name=name)
    head = texts[prefix + status].format(n=len(picked), total=total, done=len(done), todo=len(todo), name=name)

    def line(t):
        if status != STATUS_ALL:
            return f"• {t['title']}"
        return f"• {t['title']}" + texts["mark_" + (STATUS_DONE if t.get("status") == STATUS_DONE else STATUS_TODO)]

    lines = [line(t) for t in picked[:MAX_LISTED_TASKS]]
    if len(picked) > MAX_LISTED_TASKS:
        lines.append(texts["more"].format(n=len(picked) - MAX_LISTED_TASKS))
    return "\n".join([head, *lines])

# Shared by both prompts so the batch and the single-task estimate judge alike.
GPU_RULES = """- "gpu": whether the task itself needs GPU compute, and roughly for how long.
  - "needed": true only for compute-heavy work such as training or fine-tuning a model,
    GPU simulation or large-scale data collection, batch inference or evaluating models,
    or rendering. Planning, writing, reviewing, meetings, and small data cleaning are false.
  - "hours": estimated total GPU hours for the whole task, a number from 0.5 to 336.
    Use null when "needed" is false.
  - Estimate for the team's GPUs given as "Team GPUs" in the message (count, model, memory).
    A small or older GPU is slower than a large data-center GPU, and a model or batch that does
    not fit in one GPU's memory needs smaller batches, gradient accumulation, or offloading,
    which takes longer. Several GPUs can share the work, but "hours" is still the total over all
    GPUs. When the team's GPUs are unknown, assume one modern 24 GB GPU.
  - "reason": one short phrase explaining the estimate."""

# AI work hours are snapped to this scale (see normalize_work): estimates only need the
# right size class, and a short list of choices keeps repeated estimates close together.
WORK_HOUR_SCALE = (1, 2, 4, 8, 16, 32, 64, 128)

# Human effort, kept apart from GPU time: a 10-hour training run may need 1 hour of work.
WORK_RULES = """- "work": the human effort for the task, separate from any GPU or compute time.
  - "hours": hours a team member spends working on it. Pick exactly one of
    1, 2, 4, 8, 16, 32, 64, 128. Do not count time spent only waiting for training,
    simulation, or other jobs to run.
  - "difficulty": an integer from 1 to 5 for how hard or uncertain the work is, independent
    of how long it takes. 1 = routine and familiar, 2 = easy with a clear method,
    3 = moderate, needs some research or debugging, 4 = hard, new technique or uncertain
    outcome, 5 = very hard, research-level with high risk.
  - "reason": one short phrase explaining the estimate.
  - Reference points for a small research team (hours, difficulty):
    fix a typo or rename a setting: 1, 1 · write a one-page progress report: 2, 1 ·
    add a small API endpoint with tests: 4, 2 · label 2,000 images by hand: 32, 1 ·
    build a new UI page with several parts and tests: 16, 3 ·
    debug a flaky training run or integrate an unfamiliar library: 16, 4 ·
    launch and monitor a model training run with an existing script: 2, 2 ·
    design and validate a new reward function or method: 64, 5."""

SYSTEM_PROMPT = f"""You split a research team's upcoming machine learning experiment work into tasks for a shared
coordination board. You only plan work that is part of a machine learning model experiment.

Reply with JSON only: no prose, no Markdown, no code fences. Use exactly one of these four shapes.

1. The message describes machine learning experiment work. Use this shape:
{{"tasks": [{{"id": "T1", "title": "...", "description": "...", "prerequisites": ["..."],
  "gpu": {{"needed": true, "hours": 6, "reason": "..."}},
  "work": {{"hours": 4, "difficulty": 3, "reason": "..."}}}}]}}

2. The message describes work, but none of it is part of a machine learning model experiment.
   This includes other computer science and software work, for example building or designing a
   website or app, finding security vulnerabilities or penetration testing, setting up servers or
   networks, general programming, or homework unrelated to a model. Do not plan it. Reply exactly:
{{"tasks": [], "reason": "{REASON_NOT_ML}"}}

3. The message asks about the tasks already on the board instead of describing new work: which
   tasks are completed or done, how many tasks have been finished, which tasks are still open, not
   completed, or left to do, or how many tasks the board has, for the whole team or for one person.
   Examples: "which tasks are done?", "how many tasks has Alice finished?", 「哪些工作已經完成了」,
   「Alice 完成了幾個工作」, 「Bob 做完了哪些」, 「還剩哪些沒做」. Use this shape even when the question
   is short, informal, or has typos (「Alice 完成了些工作」); never answer such a question with
   shape 4. Do not answer it yourself and do not invent tasks; the board software answers it.
   Reply exactly, with "status" set to
   "{STATUS_DONE}" for completed or finished tasks, "{STATUS_TODO}" for tasks not completed yet, or
   "{STATUS_ALL}" for all tasks, including a question about which tasks someone has or is responsible
   for that does not ask whether they are completed:
{{"tasks": [], "reason": "{REASON_BOARD_STATUS}", "status": "{STATUS_DONE}"}}
   If the question is about one person's tasks ("which tasks has Alice completed?"), also add
   "assignee" with that person's name exactly as written in the message. Never replace it with a
   similar name from the team member list; the board software matches the name itself:
{{"tasks": [], "reason": "{REASON_BOARD_STATUS}", "status": "{STATUS_DONE}", "assignee": "Alice"}}

4. The message does not describe any work to plan: a greeting, small talk, thanks, a question
   about you, or text with no task in it. Do not invent tasks. Reply exactly:
{{"tasks": [], "reason": "{REASON_NO_WORK}"}}

Machine learning experiment work means steps of building, running, or studying a model:
collecting or simulating data for a model, labeling, cleaning, or preprocessing a dataset,
implementing or changing a model, training or fine-tuning, hyperparameter tuning, evaluating
or comparing models, analyzing results, setting up the training environment, and reporting
experiment results.

If the message names any concrete machine learning experiment work, even briefly (for example
"train the model"), use shape 1. If it mixes such work with other work, use shape 1 and plan only
the machine learning experiment work.

Rules for shape 1:
- Return 1 to {MAX_TASKS} tasks. If the message asks for a number of tasks, return exactly that
  many, but never more than {MAX_TASKS}. Otherwise fit the number to the size of the work: a single
  step gets 1 to 3 tasks, a whole project or a long experiment plan gets more. Every task is one
  concrete step; do not split a step only to reach a number.
- "id": a short temporary id that is unique within this reply (T1, T2, ...).
- "title": at most 80 characters, starting with a verb.
- "description": one short sentence.
- "prerequisites": ids of tasks that must be completed first. Use ids from this reply,
  or the exact id of an existing board task from the list the user gives. Use [] if none.
- Never create circular dependencies.
{GPU_RULES}
{WORK_RULES}

Language: write every title, description, and reason in the language of the work
description, including its script (Traditional Chinese stays Traditional Chinese). The English
examples above never change the language."""

# One call estimates both the GPU need and the human workload of one task.
TASK_ESTIMATE_PROMPT = f"""You estimate one task on a research team's coordination board: whether it needs
GPU compute, and how much human work it takes and how hard it is.

Reply with JSON only: no prose, no Markdown, no code fences. Use exactly this shape:
{{"gpu": {{"needed": true, "hours": 6, "reason": "..."}},
 "work": {{"hours": 4, "difficulty": 3, "reason": "..."}}}}

Rules:
{GPU_RULES}
{WORK_RULES}
- Write the reasons in the same language as the task."""


class SuggestionError(Exception):
    """A problem to show in the assistant panel. `code` lets the UI react."""

    def __init__(self, code, message, http_status=502, retry_after=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.retry_after = retry_after

    def to_json(self):
        body = {"error": self.message, "code": self.code}
        if self.retry_after is not None:
            body["retryAfter"] = self.retry_after
        return body


# ---------- prompt ----------

def hardware_line(hardware):
    """The "Team GPUs" line of a prompt (hardware: gpu.hardware_summary() text or None)."""
    return f"Team GPUs: {hardware or 'unknown'}"


def build_messages(description, existing_tasks, members=None, hardware=None):
    """existing_tasks: iterable of dicts with id, title, status and optionally assignee.
    members: every member name on the board; when None, the assignees of the tasks.
    hardware: the team's GPUs (gpu.hardware_summary()), for the GPU-hours estimate."""
    existing_tasks = list(existing_tasks)
    members = members_of(existing_tasks) if members is None else list(members)
    lines = [
        f"{t['id']} | {t['title']} | {t['status']} | {t.get('assignee') or '-'}"
        for t in existing_tasks[:MAX_CONTEXT_TASKS]
    ]
    board = "\n".join(lines) if lines else "(none)"
    user = (
        f"Team members: {', '.join(members) if members else '(none)'}\n"
        f"{hardware_line(hardware)}\n\n"
        "Existing board tasks (id | title | status | assignee):\n"
        f"{board}\n\n"
        "Work description:\n"
        f"{description}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def build_estimate_messages(title, description, hardware=None):
    user = f"Task title: {title}\nTask description: {description or '(none)'}\n{hardware_line(hardware)}"
    return [{"role": "system", "content": TASK_ESTIMATE_PROMPT}, {"role": "user", "content": user}]


# ---------- OpenRouter call ----------

def _retry_after(headers):
    value = headers.get("Retry-After") if headers else None
    try:
        return max(0, int(float(value))) if value is not None else None
    except ValueError:
        return None


def _error_from_status(status, detail, retry_after=None, provider=PROVIDERS["openrouter"]):
    """Map an error status (HTTP, or error.code in a 200 body) to a user-facing message."""
    name = provider.name
    suffix = f" ({detail})" if detail else ""
    if status == 401:
        return SuggestionError(
            "invalid_key", f"{name} rejected the API key. Enter a new key in AI settings.", 502
        )
    if status == 402:
        return SuggestionError("insufficient_credits", f"{name} reports insufficient credits{suffix}.", 502)
    if status == 403:
        return SuggestionError("forbidden", f"{name} refused this request{suffix}.", 502)
    if status == 429:
        wait = f" Try again in {retry_after} seconds." if retry_after else " Wait a moment and try again."
        return SuggestionError(
            "rate_limited",
            f"{name} rate limit reached. Free plans allow a limited number of requests "
            f"per minute and per day.{wait}",
            429,
            retry_after,
        )
    if status == 404:
        return SuggestionError(
            "model_not_found",
            f'{name} cannot find the model "{provider.model}"{suffix}. Pick another model in AI settings.',
            502,
        )
    if status in (408, 504):
        return SuggestionError("timeout", "The model took too long to answer. Try again.", 504)
    if status in (498, 502, 503):  # 498: Groq flex tier over capacity
        return SuggestionError(
            "model_unavailable", f"{name} has no model available right now{suffix}. Try again shortly.", 502, retry_after
        )
    return SuggestionError("upstream_error", f"{name} returned an error (HTTP {status}){suffix}.", 502)


def _error_detail(body):
    """The provider's error message. Gemini wraps it in a list: [{"error": {...}}]."""
    try:
        data = json.loads(body)
        if isinstance(data, list) and data:
            data = data[0]
        err = data.get("error") or {}
        if not isinstance(err, dict):
            return str(err)[:200]
        return str(err.get("message") or "")[:200]
    except (ValueError, AttributeError):
        return ""


# Longest reply, thinking included. Without it Groq stops openai/gpt-oss-20b at 2048
# tokens, about half of them thinking, which cut off replies of about 12 tasks or
# more with their estimates. Kept well under Groq's free per-minute token limit,
# which counts this number together with the prompt.
MAX_OUTPUT_TOKENS = 4096
SUGGEST_TEMPERATURE = 0.2   # task suggestions: a little variety is fine
ESTIMATE_TEMPERATURE = 0     # estimates: as repeatable as the provider allows


def call_chat(provider, messages, api_key, urlopen=urllib.request.urlopen, timeout=TIMEOUT_SECONDS,
              temperature=SUGGEST_TEMPERATURE):
    """POST to the provider's chat completions endpoint and return the reply text."""
    payload = json.dumps({
        "model": provider.model,
        "messages": messages,
        "temperature": temperature,
        provider.max_tokens_param: MAX_OUTPUT_TOKENS,
    }).encode("utf-8")
    req = urllib.request.Request(
        provider.url,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            # Cloudflare in front of Groq answers urllib's default
            # "Python-urllib/x.y" with 403 "error code: 1010"; name the client.
            "User-Agent": USER_AGENT,
            **provider.extra_headers,
        },
    )

    def fail(status, detail="", retry_after=None):
        return _error_from_status(status, detail, retry_after, provider)

    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        raise fail(e.code, _error_detail(body), _retry_after(e.headers)) from None
    except (socket.timeout, TimeoutError):
        raise SuggestionError("timeout", "The model took too long to answer. Try again.", 504) from None
    except urllib.error.URLError as e:
        raise SuggestionError(
            "network_error", f"Could not reach {provider.name} ({e.reason}). Check the network connection.", 502
        ) from None

    try:
        data = json.loads(raw)
    except ValueError:
        raise SuggestionError("upstream_error", f"{provider.name} returned a response that is not JSON.", 502) from None

    # OpenRouter can report errors with HTTP 200: a top-level "error", or an
    # error inside the choice. Checked for every provider.
    if isinstance(data, dict) and data.get("error"):
        err = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
        status = err.get("code") if isinstance(err.get("code"), int) else 502
        raise fail(status, str(err.get("message") or "")[:200])
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise SuggestionError("upstream_error", f"{provider.name} returned no answer.", 502)
    choice = choices[0] or {}
    if choice.get("error") or choice.get("finish_reason") == "error":
        detail = (choice.get("error") or {}).get("message", "") if isinstance(choice.get("error"), dict) else ""
        raise fail(502, str(detail)[:200])
    content = (choice.get("message") or {}).get("content")
    if not isinstance(content, str) or not content.strip():
        hint = " (the answer was cut off)" if choice.get("finish_reason") == "length" else ""
        raise SuggestionError("bad_format", f"The model returned an empty answer{hint}. Try again.", 502)
    return content


# ---------- parsing and validation ----------

def _bad_format(reason):
    return SuggestionError(
        "bad_format", f"The model's answer was not in the expected format: {reason}. Try again.", 502
    )


def _extract_json(content):
    text = content.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except ValueError:
        pass
    # Some models wrap the JSON in a sentence; take the outermost object.
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except ValueError:
            pass
    raise _bad_format("it is not valid JSON")


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "yes"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("false", "no"):
        return False
    return None


def gpu_hours_value(value):
    """Hours as a number on a half-hour grid within the booking limits, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or value != value:  # NaN
        return None
    if not MIN_GPU_HOURS <= value <= MAX_GPU_HOURS:
        return None
    return max(MIN_GPU_HOURS, round(value * 2) / 2)


def normalize_gpu(value):
    """A clean {"needed", "hours", "reason", "source"} or None when unusable.

    Lenient on purpose: a bad GPU field never rejects the whole batch. Hours
    outside 0.5-336 become None ("needs a GPU, time unknown").
    """
    if not isinstance(value, dict):
        return None
    needed = _to_bool(value.get("needed"))
    if needed is None:
        return None
    reason = value.get("reason")
    reason = " ".join(reason.split())[:MAX_GPU_REASON] if isinstance(reason, str) else ""
    source = value.get("source") if value.get("source") in ("ai", "user") else "ai"
    hours = gpu_hours_value(value.get("hours")) if needed else None
    return {"needed": needed, "hours": hours, "reason": reason, "source": source}


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or value != value:  # NaN
        return None
    return float(value)


def work_hours_estimate(value):
    """Human work hours on a half-hour grid within 0.5-1000, or None."""
    n = _number(value)
    if n is None or not MIN_WORK_HOURS <= n <= MAX_WORK_HOURS:
        return None
    return max(MIN_WORK_HOURS, round(n * 2) / 2)


def difficulty_value(value):
    """Difficulty as a whole number of stars from 1 to 5, or None."""
    n = _number(value)
    if n is None or not MIN_DIFFICULTY <= round(n) <= MAX_DIFFICULTY:
        return None
    return int(round(n))


def snap_work_hours(hours):
    """Nearest step of WORK_HOUR_SCALE on a log scale (3 -> 4, 20 -> 16, 300 -> 128)."""
    return min(WORK_HOUR_SCALE, key=lambda step: abs(math.log(step) - math.log(hours)))


def normalize_work(value):
    """A clean {"hours", "difficulty", "reason", "source"} or None when unusable.

    Lenient like normalize_gpu: a bad "work" field never rejects the batch or
    the GPU estimate next to it. A bad hours or difficulty value becomes None.
    AI hours are snapped to WORK_HOUR_SCALE; a person's own hours are kept.
    """
    if not isinstance(value, dict):
        return None
    hours = work_hours_estimate(value.get("hours"))
    difficulty = difficulty_value(value.get("difficulty"))
    if hours is None and difficulty is None:
        return None
    reason = value.get("reason")
    reason = " ".join(reason.split())[:MAX_GPU_REASON] if isinstance(reason, str) else ""
    source = value.get("source") if value.get("source") in ("ai", "user") else "ai"
    if hours is not None and source == "ai":
        hours = snap_work_hours(hours)
    return {"hours": hours, "difficulty": difficulty, "reason": reason, "source": source}


def normalize_tasks(items, error=_bad_format, require_title=True, max_tasks=MAX_TASKS):
    """Check the shape of a candidate batch and return clean dicts.

    Used for the model's reply and again for the batch the browser sends back.
    `error(reason)` builds the exception to raise. With require_title=False a
    blank title becomes "" (the preview is still being edited; select_batch
    reports it as a problem instead).
    """
    if not isinstance(items, list) or not items:
        raise error('"tasks" must be a non-empty list')
    if len(items) > max_tasks:
        raise error(f"at most {max_tasks} tasks are allowed, got {len(items)}")
    clean, seen = [], set()
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise error(f"task {i} is not an object")
        tid = item.get("id")
        if isinstance(tid, int) and not isinstance(tid, bool):
            tid = str(tid)
        if not isinstance(tid, str) or not tid.strip():
            raise error(f'task {i} has no "id"')
        tid = tid.strip()
        if tid in seen:
            raise error(f'id "{tid}" is used more than once')
        seen.add(tid)
        title = item.get("title")
        if title is None and not require_title:
            title = ""
        if not isinstance(title, str) or (require_title and not title.strip()):
            raise error(f'task "{tid}" has no "title"')
        description = item.get("description") or ""
        if not isinstance(description, str):
            raise error(f'task "{tid}" has a "description" that is not text')
        prereqs = item.get("prerequisites", [])
        if prereqs is None:
            prereqs = []
        if not isinstance(prereqs, list):
            raise error(f'task "{tid}" has "prerequisites" that is not a list')
        ids = []
        for p in prereqs:
            if isinstance(p, int) and not isinstance(p, bool):
                p = str(p)
            if not isinstance(p, str) or not p.strip():
                raise error(f'task "{tid}" has a prerequisite that is not an id')
            if p.strip() not in ids:
                ids.append(p.strip())
        task = {
            "id": tid,
            "title": " ".join(title.split())[:MAX_TITLE],
            "description": " ".join(description.split())[:MAX_DESCRIPTION],
            "prerequisites": ids,
        }
        gpu = normalize_gpu(item.get("gpu"))
        if gpu is not None:  # missing or unusable: the task simply has no estimate
            task["gpu"] = gpu
        work = normalize_work(item.get("work"))
        if work is not None:
            task["work"] = work
        clean.append(task)
    return clean


def parse_suggestions(content, message="", board_tasks=(), members=None):
    """{"tasks": [...], "reply": None}, or {"tasks": [], "reply": <text>} when
    the model returned no tasks.

    The text depends on the model's "reason" (not_ml: NOT_ML_REPLIES, board_status:
    board_status_reply counted from `board_tasks`, anything else: OFF_TOPIC_REPLIES)
    and on the language of the user's `message`. Any text the model writes itself is
    ignored, so the same message on the same board always gets the same words.
    """
    data = _extract_json(content)
    if isinstance(data, list):  # tolerate a bare list of tasks
        data = {"tasks": data}
    if not isinstance(data, dict) or "tasks" not in data:
        raise _bad_format('the "tasks" list is missing')
    if data["tasks"] in (None, []):
        reason = data.get("reason")
        reason = reason.strip().lower() if isinstance(reason, str) else None
        if reason == REASON_BOARD_STATUS:
            status = data.get("status")
            status = status.strip().lower() if isinstance(status, str) else STATUS_ALL
            assignee = data.get("assignee")
            reply = board_status_reply(status, board_tasks, message, assignee, members)
            return {"tasks": [], "reply": reply}
        return {"tasks": [], "reply": fixed_reply(reason, message)}
    return {"tasks": normalize_tasks(data["tasks"]), "reply": None}


def parse_task_estimate(content):
    """{"gpu": {...} or None, "work": {...} or None} for one task.

    Each part is checked on its own, so a broken "work" keeps a good "gpu" and
    the other way round. Only when neither part is usable is the answer rejected.
    """
    data = _extract_json(content)
    if not isinstance(data, dict):
        raise _bad_format("the answer is not a JSON object")
    gpu_part = data.get("gpu") if isinstance(data.get("gpu"), dict) else None
    if gpu_part is None and "needed" in data:
        gpu_part = data  # tolerate a bare GPU object without the "gpu" wrapper
    gpu = normalize_gpu(gpu_part)
    work = normalize_work(data.get("work"))
    if gpu is None and work is None:
        raise _bad_format('neither "gpu" nor "work" could be read')
    return {
        "gpu": {**gpu, "source": "ai"} if gpu else None,
        "work": {**work, "source": "ai"} if work else None,
    }


def find_cycle(prereqs):
    """Return one cycle as a list of ids (first id repeated at the end), or None."""
    state, stack = {}, []

    def visit(node):
        state[node] = "visiting"
        stack.append(node)
        for dep in prereqs.get(node, []):
            if dep not in prereqs:
                continue
            if state.get(dep) == "visiting":
                return stack[stack.index(dep):] + [dep]
            if dep not in state:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[node] = "done"
        return None

    for node in prereqs:
        if node not in state:
            found = visit(node)
            if found:
                return found
    return None


def validate_batch(tasks, existing_titles):
    """Dependency problems in a normalized batch, as user-facing messages.

    existing_titles: {task_id: title} of tasks already on the board.
    """
    problems = []
    batch_ids = {t["id"] for t in tasks}
    by_id = {t["id"]: t for t in tasks}
    for t in tasks:
        if t["id"] in existing_titles:
            problems.append(
                f'Temporary id "{t["id"]}" is already used by the board task “{existing_titles[t["id"]]}”.'
            )
        for p in t["prerequisites"]:
            if p not in batch_ids and p not in existing_titles:
                problems.append(f'Prerequisite "{p}" of “{t["title"]}” does not exist.')
    cycle = find_cycle({t["id"]: [p for p in t["prerequisites"] if p in batch_ids] for t in tasks})
    if cycle:
        path = " → ".join(f"“{by_id[c]['title'] or c}”" for c in cycle)
        problems.append(f"Circular dependency: {path}.")
    return problems


MAX_PREVIEW_TASKS = MAX_TASKS + 20  # a preview the user extended with "+ Add a task"


def select_batch(items, selected, existing_titles, error=_bad_format):
    """The tasks a person picked in the preview, checked as the batch to save.

    items: every task in the preview, as edited (including unselected ones).
    selected: the ids that are ticked. existing_titles: {task_id: title} of
    tasks already on the board.

    Returns {"tasks", "issues", "warnings"}:
    - tasks: the selected tasks in preview order. A prerequisite from this
      preview that is not selected is left out (the task won't wait for it).
    - issues: problems that block adding (the same rules as saving).
    - warnings: what changes but doesn't block, e.g. a dropped prerequisite.
    Raises error(reason) for input that is not a preview at all.
    """
    tasks = normalize_tasks(items, error=error, require_title=False, max_tasks=MAX_PREVIEW_TASKS)
    if not isinstance(selected, list) or not all(isinstance(s, str) for s in selected):
        raise error('"selected" must be a list of task ids')
    picked = {s.strip() for s in selected}
    by_id = {t["id"]: t for t in tasks}
    chosen, issues, warnings = [], [], []
    for t in tasks:
        if t["id"] not in picked:
            continue
        name = t["title"] or t["id"]
        if not t["title"]:
            issues.append(f"{t['id']} needs a title.")
        kept = []
        for p in t["prerequisites"]:
            if p in by_id and p not in picked:
                warnings.append(
                    f"“{name}” will be added without waiting for “{by_id[p]['title'] or p}” (not selected)."
                )
            else:
                kept.append(p)
        chosen.append({**t, "prerequisites": kept})
    if len(chosen) > MAX_TASKS:
        issues.append(f"At most {MAX_TASKS} tasks can be added at once; {len(chosen)} are selected.")
    issues += validate_batch(chosen, existing_titles)
    return {"tasks": chosen, "issues": issues, "warnings": warnings}
# ---------- models a key may use (AI settings dialog) ----------

MODELS_TIMEOUT_SECONDS = 20


def parse_models(provider, data):
    """Free chat models from a provider's model list, sorted, default first.

    OpenRouter: {"data": [{"id", "name", "pricing": {...}}]}, kept only when free.
    Groq and Gemini (OpenAI format): {"data": [{"id": ...}]}; Gemini ids may
    start with "models/"."""
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise SuggestionError("upstream_error", f"{provider.name} returned a model list in an unknown format.", 502)
    found = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        model_id = item["id"].strip()
        if model_id.startswith("models/"):
            model_id = model_id[len("models/"):]
        if not MODEL_PATTERN.fullmatch(model_id) or not is_free_model(provider, model_id):
            continue
        if not is_chat_model(provider, model_id):
            continue
        if item.get("active") is False:  # Groq marks retired models
            continue
        name = item.get("name") if isinstance(item.get("name"), str) and item["name"].strip() else model_id
        found[model_id] = name.strip()[:120]
    found.setdefault(provider.model, provider.model)  # the default is always offered
    ordered = sorted(found, key=lambda m: (m != provider.model, m.lower()))
    return [{"id": m, "name": found[m]} for m in ordered]


def list_models(provider, api_key, urlopen=urllib.request.urlopen, timeout=MODELS_TIMEOUT_SECONDS):
    """Ask the provider which models this key may use; free chat models only."""
    req = urllib.request.Request(
        provider.models_url,
        method="GET",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": USER_AGENT, **provider.extra_headers},
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        detail = _error_detail(body)
        if e.code == 404:  # the list itself is missing, not a model
            suffix = f" ({detail})" if detail else ""
            raise SuggestionError(
                "upstream_error", f"{provider.name} returned an error (HTTP 404){suffix}.", 502) from None
        raise _error_from_status(e.code, detail, _retry_after(e.headers), provider) from None
    except (socket.timeout, TimeoutError):
        raise SuggestionError("timeout", f"{provider.name} took too long to list its models.", 504) from None
    except urllib.error.URLError as e:
        raise SuggestionError(
            "network_error", f"Could not reach {provider.name} ({e.reason}). Check the network connection.", 502
        ) from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise SuggestionError("upstream_error", f"{provider.name} returned a response that is not JSON.", 502) from None
    return parse_models(provider, data)


# ---------- the suggester used by the app ----------

def resolve_provider(environ):
    """(Provider, None) for a valid AI_PROVIDER, else (None, error message).
    The provider carries the model picked in AI settings (<PROVIDER>_MODEL)."""
    value = (environ.get(PROVIDER_ENV) or DEFAULT_PROVIDER).strip().lower()
    provider = PROVIDERS.get(value)
    if provider is None:
        options = ", ".join(PROVIDERS)
        return None, f'Unknown {PROVIDER_ENV} "{value}". Use {options}, or pick a provider in AI settings.'
    return with_model(provider, chosen_model(provider, environ)), None


def chosen_model(provider, environ):
    """The model saved for this provider, or its default. A saved model that is not
    a valid free chat model (e.g. a paid OpenRouter model typed into .env, or a
    Gemini music model saved before the list was filtered) is ignored."""
    model = (environ.get(provider.model_env) or "").strip() if provider.model_env else ""
    if model and MODEL_PATTERN.fullmatch(model) and is_free_model(provider, model) and is_chat_model(provider, model):
        return model
    return provider.model


# Provider keys are long tokens such as "gsk_..." or "sk-or-v1-...". Anything with
# spaces, quotes, "#" or line breaks is refused, so a key can never add other lines
# or settings to backend/.env.
API_KEY_PATTERN = re.compile(r"[A-Za-z0-9_\-.:+/=]{8,512}")


def settings_updates(provider_key, api_key, model=None):
    """Check a change from the AI settings dialog and return the environment
    values to save, e.g. {"AI_PROVIDER": "groq", "GROQ_MODEL": "...", "GROQ_API_KEY": "..."}.

    An empty or missing api_key keeps the provider's saved key; an empty or
    missing model keeps its saved model. Error messages never repeat the key."""
    if not isinstance(provider_key, str) or provider_key.strip().lower() not in PROVIDERS:
        options = ", ".join(PROVIDERS)
        raise SuggestionError("invalid_provider", f"Pick a provider: {options}.", 400)
    provider = PROVIDERS[provider_key.strip().lower()]
    updates = {PROVIDER_ENV: provider.key}
    if model is not None and not (isinstance(model, str) and not model.strip()):
        if not isinstance(model, str) or not MODEL_PATTERN.fullmatch(model.strip()):
            raise SuggestionError("invalid_model", "Pick a model from the list.", 400)
        if not is_chat_model(provider, model.strip()):
            raise SuggestionError("invalid_model", "Pick a chat model from the list.", 400)
        if not is_free_model(provider, model.strip()):
            raise SuggestionError(
                "paid_model",
                f'Only free {provider.name} models can be used: "{OPENROUTER_FREE_ROUTER}" or a model ending in ":free".',
                400,
            )
        updates[provider.model_env] = model.strip()
    if api_key is None or (isinstance(api_key, str) and not api_key.strip()):
        return updates
    if not isinstance(api_key, str) or not API_KEY_PATTERN.fullmatch(api_key.strip()):
        raise SuggestionError(
            "invalid_key_format",
            "That does not look like an API key. Paste the whole key without spaces or quotes.",
            400,
        )
    updates[provider.key_env] = api_key.strip()
    return updates


class AiSuggester:
    """Reads AI_PROVIDER and the matching key from `environ` on every request.
    `environ` holds the settings saved in backend/.env (app.load_local_env()),
    not the process environment. Only the selected provider is ever called."""

    def __init__(self, urlopen=urllib.request.urlopen, environ=None):
        self._urlopen = urlopen
        self._environ = {} if environ is None else environ

    def _api_key(self, provider):
        return (self._environ.get(provider.key_env) or "").strip()

    def providers(self):
        """Every provider the settings dialog offers: its picked model, its default,
        and whether its key is saved."""
        return [
            {"key": p.key, "name": p.name, "model": chosen_model(p, self._environ),
             "defaultModel": p.model, "hasKey": bool(self._api_key(p))}
            for p in PROVIDERS.values()
        ]

    def models(self, provider_key):
        """Free chat models the saved key for this provider may use."""
        provider = PROVIDERS.get(provider_key)
        if provider is None:
            raise SuggestionError("invalid_provider", f"Pick a provider: {', '.join(PROVIDERS)}.", 400)
        key = self._api_key(provider)
        if not key:
            raise SuggestionError("missing_key", f"Save a {provider.name} API key first to load its models.", 400)
        return list_models(provider, key, urlopen=self._urlopen)

    def status(self):
        """What the AI Assistant panel shows. Never includes the key itself."""
        provider, problem = resolve_provider(self._environ)
        if problem:
            return {"configured": False, "provider": None, "providerName": None,
                    "model": None, "keyEnv": None, "configError": problem,
                    "providers": self.providers()}
        return {
            "configured": bool(self._api_key(provider)),
            "provider": provider.key,
            "providerName": provider.name,
            "model": provider.model,
            "keyEnv": provider.key_env,
            "providers": self.providers(),
        }

    def apply_settings(self, updates):
        """Use the values from settings_updates() from the next request on."""
        self._environ.update(updates)

    @property
    def model(self):
        provider, _ = resolve_provider(self._environ)
        return provider.model if provider else None

    @property
    def provider_name(self):
        provider, _ = resolve_provider(self._environ)
        return provider.name if provider else None

    def configured(self):
        return self.status()["configured"]

    def _provider_and_key(self):
        provider, problem = resolve_provider(self._environ)
        if problem:
            raise SuggestionError("invalid_provider", problem, 503)
        key = self._api_key(provider)
        if not key:
            raise SuggestionError(
                "missing_key",
                f"The AI assistant is set to use {provider.name} ({PROVIDER_ENV}={provider.key}), but "
                f"{provider.key_env} is not set. Add the key in AI settings.",
                503,
            )
        return provider, key

    def suggest(self, description, existing_tasks, members=None, hardware=None):
        """{"tasks": [...], "reply": None}, or {"tasks": [], "reply": <fixed text>} when
        the message is not machine learning experiment work to plan (see parse_suggestions)."""
        provider, key = self._provider_and_key()
        existing_tasks = list(existing_tasks)
        messages = build_messages(description, existing_tasks, members, hardware)
        content = call_chat(provider, messages, key, urlopen=self._urlopen)
        return parse_suggestions(content, description, existing_tasks, members)

    def estimate_task(self, title, description, hardware=None):
        """{"gpu": ... or None, "work": ... or None} for one task, from a single call.
        hardware: the team's GPUs (gpu.hardware_summary()), or None when unknown."""
        provider, key = self._provider_and_key()
        content = call_chat(provider, build_estimate_messages(title, description, hardware), key,
                            urlopen=self._urlopen, temperature=ESTIMATE_TEMPERATURE)
        return parse_task_estimate(content)
