"""AI task suggestions. Every test uses its own temporary database and a mock
instead of OpenRouter or Groq, so no network access or API key is needed."""
import io
import json
import sqlite3
import urllib.error

import pytest

import ai_suggest
from ai_suggest import AiSuggester, SuggestionError
from app import create_app


class FakeSuggester:
    """Stands in for the AI provider: returns fixed tasks or raises a fixed error."""

    model = "openrouter/free"
    provider_name = "OpenRouter"

    def __init__(self, tasks=None, error=None, configured=True):
        self.tasks, self.error, self._configured = tasks, error, configured
        self.calls = []

    def configured(self):
        return self._configured

    def status(self):
        return {"configured": self._configured, "provider": "openrouter", "providerName": self.provider_name,
                "model": self.model, "keyEnv": "OPENROUTER_API_KEY"}

    def suggest(self, description, existing_tasks, members=None, hardware=None):
        self.calls.append((description, list(existing_tasks)))
        if self.error:
            raise self.error
        return {"tasks": ai_suggest.normalize_tasks(self.tasks), "reply": None}


SUGGESTED = [
    {"id": "T1", "title": "Collect new rollouts", "description": "Run the simulator.", "prerequisites": []},
    {"id": "T2", "title": "Train policy", "description": "Train on the rollouts.",
     "prerequisites": ["T1", "example-update-dataset"]},
    {"id": "T3", "title": "Evaluate checkpoint", "description": "", "prerequisites": ["T2"]},
]


def snapshot(db):
    conn = sqlite3.connect(db)
    tasks = conn.execute("SELECT * FROM tasks ORDER BY id").fetchall()
    deps = conn.execute("SELECT * FROM task_dependencies ORDER BY 1, 2").fetchall()
    conn.close()
    return tasks, deps


@pytest.fixture
def db(tmp_path):
    return tmp_path / "ai.db"


def client_for(db, suggester):
    return create_app(db, suggester=suggester).test_client()


def by_title(board, title):
    return next(t for t in board["tasks"] if t["title"] == title)


# ---------- suggest: preview only ----------

def test_suggest_returns_preview_and_writes_nothing(db):
    fake = FakeSuggester(SUGGESTED)
    client = client_for(db, fake)
    before = snapshot(db)

    resp = client.post("/api/suggestions", json={"description": "Plan the next policy experiment"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["model"] == "openrouter/free"
    assert [t["id"] for t in data["tasks"]] == ["T1", "T2", "T3"]
    t2 = data["tasks"][1]
    assert t2["prerequisites"] == ["T1", "example-update-dataset"]
    assert [(r["id"], r["kind"]) for r in t2["prerequisiteRefs"]] == [("T1", "new"), ("example-update-dataset", "existing")]
    assert t2["prerequisiteRefs"][1]["title"] == "Update dataset"
    assert data["tasks"][0]["unlocks"] == ["T2"]
    assert data["issues"] == []
    # The model was given the board so it can reference existing ids.
    assert {t["id"] for t in fake.calls[0][1]} == {"example-update-dataset", "example-train-model"}

    assert snapshot(db) == before  # nothing added before confirmation


def test_suggest_preview_flags_problems_but_still_writes_nothing(db):
    bad = [
        {"id": "A", "title": "Task A", "prerequisites": ["B"]},
        {"id": "B", "title": "Task B", "prerequisites": ["A", "missing-id"]},
    ]
    client = client_for(db, FakeSuggester(bad))
    before = snapshot(db)
    data = client.post("/api/suggestions", json={"description": "x"}).get_json()
    assert any("does not exist" in p for p in data["issues"])
    assert any("Circular dependency" in p for p in data["issues"])
    assert data["tasks"][1]["prerequisiteRefs"][1]["kind"] == "unknown"
    assert snapshot(db) == before


def test_suggest_rejects_empty_and_too_long_input(db):
    fake = FakeSuggester(SUGGESTED)
    client = client_for(db, fake)
    assert client.post("/api/suggestions", json={"description": "  "}).status_code == 400
    long = "x" * (ai_suggest.MAX_INPUT + 1)
    assert client.post("/api/suggestions", json={"description": long}).get_json()["code"] == "too_long"
    assert fake.calls == []


# ---------- accept: validate, then save everything together ----------

def test_accept_saves_batch_with_dependencies(db):
    client = client_for(db, FakeSuggester(SUGGESTED))
    preview = client.post("/api/suggestions", json={"description": "plan"}).get_json()

    resp = client.post("/api/suggestions/accept", json={"tasks": preview["tasks"]})
    assert resp.status_code == 200
    data = resp.get_json()
    created = data["createdIds"]
    assert len(created) == 3 and all(c.startswith("ai-") for c in created)
    assert set(data["idMap"]) == {"T1", "T2", "T3"}

    board = data["board"]
    collect, train, evaluate = (by_title(board, t) for t in ("Collect new rollouts", "Train policy", "Evaluate checkpoint"))
    assert [t["assigneeId"] for t in (collect, train, evaluate)] == [None, None, None]  # in the Task Pool
    assert {p["id"] for p in train["prerequisites"]} == {collect["id"], "example-update-dataset"}
    assert [p["id"] for p in evaluate["prerequisites"]] == [train["id"]]
    assert evaluate["description"] is None and collect["description"] == "Run the simulator."
    # Rows follow the saved dependencies: example-update-dataset is level 1.
    assert (collect["row"], train["row"], evaluate["row"]) == (1, 2, 3)
    assert train["stateText"] == "Waiting for 2 prerequisites"

    # Existing drag/assign flow works on the new cards, and the data survives a restart.
    assert client.patch(f"/api/tasks/{train['id']}", json={"assigneeId": "member-b"}).status_code == 200
    restarted = create_app(db, suggester=FakeSuggester()).test_client().get("/api/board").get_json()
    train_again = by_title(restarted, "Train policy")
    assert train_again["assigneeId"] == "member-b"
    assert {p["id"] for p in train_again["prerequisites"]} == {collect["id"], "example-update-dataset"}
    assert len(restarted["tasks"]) == 5


def test_accept_subset_with_edits_saves_only_those(db):
    """The preview lets users untick tasks and edit or add some; only what is sent is saved."""
    client = client_for(db, FakeSuggester(SUGGESTED))
    before = len(client.get("/api/board").get_json()["tasks"])
    chosen = [
        {"id": "T1", "title": "Collect rollouts (edited)", "description": "", "prerequisites": []},
        {"id": "T4", "title": "Clean rollouts", "description": "Added by the user.", "prerequisites": ["T1"]},
    ]
    resp = client.post("/api/suggestions/accept", json={"tasks": chosen})
    assert resp.status_code == 200
    board = resp.get_json()["board"]
    assert len(board["tasks"]) == before + 2
    collect = by_title(board, "Collect rollouts (edited)")
    clean = by_title(board, "Clean rollouts")
    assert [p["id"] for p in clean["prerequisites"]] == [collect["id"]]
    assert not any(t["title"] in ("Train policy", "Evaluate checkpoint") for t in board["tasks"])


def test_accept_subset_missing_prerequisite_is_rejected(db):
    client = client_for(db, FakeSuggester(SUGGESTED))
    before = snapshot(db)
    # T2 depends on T1, which is left out.
    resp = client.post("/api/suggestions/accept", json={"tasks": [SUGGESTED[1]]})
    assert resp.status_code == 422
    assert snapshot(db) == before


@pytest.mark.parametrize(
    "tasks, expected",
    [
        ([{"id": "T1", "title": "A", "prerequisites": ["nope"]}], 'Prerequisite "nope" of “A” does not exist.'),
        (
            [{"id": "T1", "title": "A", "prerequisites": ["T2"]}, {"id": "T2", "title": "B", "prerequisites": ["T1"]}],
            "Circular dependency",
        ),
        ([{"id": "T1", "title": "A", "prerequisites": ["T1"]}], "Circular dependency"),
        ([{"id": "example-train-model", "title": "A", "prerequisites": []}], "already used by the board task"),
    ],
)
def test_accept_rejects_bad_dependencies_and_keeps_board(db, tasks, expected):
    client = client_for(db, FakeSuggester())
    before = snapshot(db)
    resp = client.post("/api/suggestions/accept", json={"tasks": tasks})
    assert resp.status_code == 422
    body = resp.get_json()
    assert body["code"] == "invalid_dependencies"
    assert body["error"].startswith("Nothing was added.")
    assert any(expected in p for p in body["problems"])
    assert snapshot(db) == before


@pytest.mark.parametrize(
    "payload",
    [{}, {"tasks": []}, {"tasks": "T1"}, {"tasks": [{"id": "T1"}]},
     {"tasks": [{"id": "T1", "title": "A"}, {"id": "T1", "title": "B"}]}],
)
def test_accept_rejects_malformed_batch(db, payload):
    client = client_for(db, FakeSuggester())
    before = snapshot(db)
    resp = client.post("/api/suggestions/accept", json=payload)
    assert resp.status_code == 400 and resp.get_json()["code"] == "invalid_batch"
    assert snapshot(db) == before


# ---------- failures leave the board usable ----------

@pytest.mark.parametrize(
    "error, status, code",
    [
        (SuggestionError("rate_limited", "OpenRouter rate limit reached.", 429, 30), 429, "rate_limited"),
        (SuggestionError("bad_format", "The model's answer was not in the expected format.", 502), 502, "bad_format"),
    ],
)
def test_suggest_errors_are_reported_and_board_still_works(db, error, status, code):
    client = client_for(db, FakeSuggester(error=error))
    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == status and resp.get_json()["code"] == code
    assert snapshot(db) == before
    assert client.patch("/api/tasks/example-update-dataset", json={"assigneeId": "member-a"}).status_code == 200


def test_missing_key_with_real_suggester(db):
    suggester = AiSuggester(urlopen=lambda *a, **k: pytest.fail("must not call OpenRouter"), environ={})
    client = client_for(db, suggester)
    assert client.get("/api/ai/status").get_json() == {
        "configured": False, "provider": "openrouter", "providerName": "OpenRouter",
        "model": "openrouter/free", "keyEnv": "OPENROUTER_API_KEY", "canEdit": True,
        "providers": [
            {"key": "openrouter", "name": "OpenRouter", "model": "openrouter/free",
             "defaultModel": "openrouter/free", "hasKey": False},
            {"key": "groq", "name": "Groq", "model": "openai/gpt-oss-20b",
             "defaultModel": "openai/gpt-oss-20b", "hasKey": False},
            {"key": "gemini", "name": "Google Gemini", "model": "gemini-flash-latest",
             "defaultModel": "gemini-flash-latest", "hasKey": False},
        ],
    }
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 503
    assert resp.get_json()["code"] == "missing_key"
    assert "OPENROUTER_API_KEY" in resp.get_json()["error"]
    assert client.get("/api/board").status_code == 200


# ---------- the real OpenRouter client against a mocked HTTP layer ----------

class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def completion(content, finish_reason="stop"):
    return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]}).encode()


def fake_urlopen(body=None, http_error=None, captured=None):
    def _open(req, timeout=None):
        if captured is not None:
            captured.append(req)
        if http_error:
            code, headers, payload = http_error
            raise urllib.error.HTTPError(req.full_url, code, "error", headers, io.BytesIO(payload))
        return FakeResponse(body)
    return _open


def real(db, **kw):
    return client_for(db, AiSuggester(environ={"OPENROUTER_API_KEY": "sk-test-key"}, **kw))


def test_openrouter_request_and_fenced_json(db):
    captured = []
    content = "```json\n" + json.dumps({"tasks": SUGGESTED}) + "\n```"
    client = real(db, urlopen=fake_urlopen(completion(content), captured=captured))
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 200 and len(resp.get_json()["tasks"]) == 3

    req = captured[0]
    assert req.full_url == "https://openrouter.ai/api/v1/chat/completions"
    assert req.get_header("Authorization") == "Bearer sk-test-key"
    sent = json.loads(req.data)
    assert sent["model"] == "openrouter/free"
    assert "Update dataset" in sent["messages"][1]["content"]  # board context
    assert "sk-test-key" not in resp.get_data(as_text=True)  # key never sent to the browser


def test_openrouter_rate_limit_http_429(db):
    payload = json.dumps({"error": {"code": 429, "message": "Rate limit exceeded"}}).encode()
    client = real(db, urlopen=fake_urlopen(http_error=(429, {"Retry-After": "20"}, payload)))
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 429
    body = resp.get_json()
    assert body["code"] == "rate_limited" and body["retryAfter"] == 20
    assert "Try again in 20 seconds" in body["error"]


def test_gemini_list_wrapped_error_shows_message_and_404_points_to_settings(db):
    # Gemini's OpenAI-compatible endpoint wraps errors in a list.
    payload = json.dumps([{"error": {"code": 404, "message": "models/gemini-old is not found for API version v1beta",
                                     "status": "NOT_FOUND"}}]).encode()
    suggester = AiSuggester(
        environ={"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "gm-test-key", "GEMINI_MODEL": "gemini-2.5-flash-lite"},
        urlopen=fake_urlopen(http_error=(404, {}, payload)),
    )
    resp = client_for(db, suggester).post("/api/suggestions", json={"description": "train a model"})
    body = resp.get_json()
    assert resp.status_code == 502 and body["code"] == "model_not_found"
    assert '"gemini-2.5-flash-lite"' in body["error"]
    assert "is not found for API version v1beta" in body["error"]
    assert "AI settings" in body["error"]
    assert "gm-test-key" not in resp.get_data(as_text=True)


@pytest.mark.parametrize(
    "body, code",
    [
        (json.dumps({"error": {"code": 429, "message": "busy"}}).encode(), "rate_limited"),  # error with HTTP 200
        (json.dumps({"error": {"code": 401, "message": "No auth"}}).encode(), "invalid_key"),
        (completion("Sure! Here are some tasks: collect data, train."), "bad_format"),
        (completion(json.dumps({"tasks": [{"id": "T1"}]})), "bad_format"),
        (completion("", finish_reason="length"), "bad_format"),
        (b"<html>gateway</html>", "upstream_error"),
    ],
)
def test_openrouter_bad_answers_are_reported(db, body, code):
    client = real(db, urlopen=fake_urlopen(body))
    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.get_json()["code"] == code
    assert resp.status_code >= 400
    assert snapshot(db) == before


def test_parse_suggestions_tolerates_wrapped_json():
    text = 'Here you go: {"tasks": [{"id": 1, "title": " Do  it ", "prerequisites": null}]} Thanks!'
    assert ai_suggest.parse_suggestions(text) == {
        "tasks": [{"id": "1", "title": "Do it", "description": "", "prerequisites": []}],
        "reply": None,
    }


# ---------- messages that are not work to plan ("how are you") ----------

def test_off_topic_message_gets_the_fixed_reply_and_no_tasks(db):
    client = real(db, urlopen=fake_urlopen(completion(json.dumps({"tasks": []}))))
    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "how are you"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tasks"] == [] and data["issues"] == []
    assert data["reply"] == ai_suggest.OFF_TOPIC_REPLY
    assert snapshot(db) == before


def test_off_topic_reply_is_identical_every_time(db):
    """Whatever text the model adds, users always see the same English introduction."""
    answers = [{"tasks": []}, {"tasks": None}, {"tasks": [], "reply": "我很好，謝謝！"},
               {"tasks": [], "reply": "Sure! Ask me anything."},
               {"tasks": [], "reason": "no_work"}, {"tasks": [], "reason": "something else"}]
    replies = set()
    for answer in answers:
        client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
        replies.add(client.post("/api/suggestions", json={"description": "hi"}).get_json()["reply"])
    assert replies == {ai_suggest.OFF_TOPIC_REPLY}
    assert ai_suggest.OFF_TOPIC_REPLY.isascii()  # English only


# ---------- work that is not a machine learning experiment ("build a website") ----------

@pytest.mark.parametrize("message", ["Build a website for our student club.",
                                     "Find security vulnerabilities in our login page."])
def test_non_ml_work_gets_the_fixed_scope_reply_and_no_tasks(db, message):
    client = real(db, urlopen=fake_urlopen(completion(json.dumps({"tasks": [], "reason": "not_ml"}))))
    before = snapshot(db)
    data = client.post("/api/suggestions", json={"description": message}).get_json()
    assert data["tasks"] == [] and data["issues"] == []
    assert data["reply"] == "I only provide services for model experiments."
    assert snapshot(db) == before


@pytest.mark.parametrize("message", ["幫我設計社團的網站", "找出我們登入頁面的資安漏洞"])
def test_non_ml_work_in_chinese_gets_the_chinese_scope_reply(db, message):
    client = real(db, urlopen=fake_urlopen(completion(json.dumps({"tasks": [], "reason": "not_ml"}))))
    data = client.post("/api/suggestions", json={"description": message}).get_json()
    assert data["tasks"] == []
    assert data["reply"] == "我只提供模型實驗的服務"


def test_scope_reply_ignores_text_the_model_writes(db):
    answer = {"tasks": [], "reason": " NOT_ML ", "reply": "Sorry, I can't build websites, but here is how..."}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    data = client.post("/api/suggestions", json={"description": "design a web page"}).get_json()
    assert data["reply"] == ai_suggest.NOT_ML_REPLY


# ---------- questions about the board's tasks ("which tasks are completed?") ----------

def board_answer(status):
    return completion(json.dumps({"tasks": [], "reason": "board_status", "status": status}))


def test_prompt_asks_the_model_to_classify_board_questions():
    assert '"reason": "board_status"' in ai_suggest.SYSTEM_PROMPT
    assert '"status": "done"' in ai_suggest.SYSTEM_PROMPT


@pytest.mark.parametrize("message", ["tell me what are the completed tasks",
                                     "how many tasks have been completed"])
def test_completed_tasks_question_is_answered_from_the_board(db, message):
    client = real(db, urlopen=fake_urlopen(board_answer("done")))
    assert client.patch("/api/tasks/example-update-dataset", json={"status": "done"}).status_code == 200
    before = snapshot(db)
    data = client.post("/api/suggestions", json={"description": message}).get_json()
    assert data["tasks"] == [] and data["issues"] == []
    assert data["reply"] == "1 of 2 tasks are completed:\n• Update dataset"
    assert data["reply"] != ai_suggest.OFF_TOPIC_REPLY
    assert snapshot(db) == before


def test_completed_tasks_question_in_chinese(db):
    client = real(db, urlopen=fake_urlopen(board_answer("done")))
    client.patch("/api/tasks/example-update-dataset", json={"status": "done"})
    data = client.post("/api/suggestions", json={"description": "目前完成了哪些任務？"}).get_json()
    assert data["reply"] == "共 2 個任務，已完成 1 個：\n• Update dataset"


def test_board_question_ignores_counts_the_model_writes(db):
    answer = {"tasks": [], "reason": " Board_Status ", "status": "DONE", "reply": "You completed 7 tasks!"}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    data = client.post("/api/suggestions", json={"description": "how many tasks are done?"}).get_json()
    assert data["reply"] == "No tasks are completed yet (0 of 2)."


def board(*statuses):
    return [{"id": f"t{i}", "title": f"Task {i}", "status": s} for i, s in enumerate(statuses, 1)]


def test_board_status_reply_variants():
    tasks = board("done", "todo", "done")
    reply = ai_suggest.board_status_reply
    assert reply("done", tasks, "which are done") == "2 of 3 tasks are completed:\n• Task 1\n• Task 3"
    assert reply("todo", tasks, "what is left") == "1 of 3 tasks are not completed yet:\n• Task 2"
    assert reply("all", tasks, "list tasks") == (
        "The board has 3 tasks: 2 completed, 1 not completed yet.\n"
        "• Task 1 (completed)\n• Task 2 (not completed)\n• Task 3 (completed)"
    )
    assert reply("weird", tasks, "x") == reply("all", tasks, "x")
    assert reply("todo", board("done"), "left?") == "All 1 tasks are completed."
    assert reply("done", [], "done?") == "There are no tasks on the board yet."
    assert reply("done", [], "完成了嗎") == "看板上目前還沒有任務。"
    assert reply("all", tasks, "有哪些任務") == (
        "看板上共有 3 個任務：已完成 2 個，尚未完成 1 個。\n"
        "• Task 1（已完成）\n• Task 2（未完成）\n• Task 3（已完成）"
    )


def test_board_status_reply_counts_every_task_but_lists_at_most_the_limit():
    tasks = board(*["done"] * (ai_suggest.MAX_LISTED_TASKS + 5))
    lines = ai_suggest.board_status_reply("done", tasks, "done?").split("\n")
    assert lines[0] == f"{len(tasks)} of {len(tasks)} tasks are completed:"
    assert len(lines) == 1 + ai_suggest.MAX_LISTED_TASKS + 1
    assert lines[-1] == "…and 5 more."


def test_board_status_reply_for_one_member():
    tasks = board("done", "todo", "done", "todo")
    for t, who in zip(tasks, ["Alice", "Alice", "Bob", None]):
        t["assignee"] = who
    reply = ai_suggest.board_status_reply
    assert reply("done", tasks, "what did alice finish", " alice ") == (
        "Alice has completed 1 of 2 tasks:\n• Task 1")
    assert reply("todo", tasks, "what is left for Alice", "Alice") == (
        "Alice has 1 of 2 tasks not completed yet:\n• Task 2")
    assert reply("all", tasks, "Bob 有哪些任務", "Bob") == (
        "Bob 共有 1 個任務：已完成 1 個，尚未完成 0 個。\n• Task 3（已完成）")
    assert reply("todo", tasks, "Bob 還剩什麼", "Bob") == "Bob 的 1 個任務都已完成。"
    assert reply("done", tasks, "what did Carol finish", "Carol") == (
        "I couldn't find that member on the board. Current members: Alice, Bob.")
    # No assignee, or an empty one, still answers for the whole board.
    assert reply("done", tasks, "done?", "") == reply("done", tasks, "done?")


def test_member_question_is_answered_from_the_board(db):
    answer = {"tasks": [], "reason": "board_status", "status": "done", "assignee": "member a"}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    client.patch("/api/tasks/example-update-dataset", json={"status": "done", "assigneeId": "member-a"})
    data = client.post("/api/suggestions", json={"description": "Member A 完成了哪些任務？"}).get_json()
    assert data["tasks"] == []
    assert data["reply"] == "Member A 共有 1 個任務，已完成 1 個：\n• Update dataset"


def test_board_context_sent_to_the_model_names_the_assignee():
    messages = ai_suggest.build_messages("x", [
        {"id": "t1", "title": "Train", "status": "todo", "assignee": "Alice"},
        {"id": "t2", "title": "Eval", "status": "done", "assignee": None},
    ])
    assert "t1 | Train | todo | Alice\nt2 | Eval | done | -" in messages[1]["content"]
    assert '"assignee": "Alice"' in ai_suggest.SYSTEM_PROMPT


# ---------- which member a board question is about (PR #43 revision) ----------

def ask(client, message):
    return client.post("/api/suggestions", json={"description": message}).get_json()["reply"]


def rename_member_a_to_vicky(client):
    assert client.patch("/api/members/member-a", json={"name": "Vicky"}).status_code == 200
    client.patch("/api/tasks/example-update-dataset", json={"status": "done", "assigneeId": "member-a"})


def test_member_in_the_message_is_used_even_when_the_model_omits_it(db):
    # Seen on the demo board: "Vicky 完成了哪些工作" got the whole board because the
    # model left out "assignee". The server now finds the name in the message itself.
    client = real(db, urlopen=fake_urlopen(board_answer("done")))
    rename_member_a_to_vicky(client)
    assert ask(client, "Vicky 完成了哪些工作") == "Vicky 共有 1 個任務，已完成 1 個：\n• Update dataset"
    assert ask(client, "vicky完成了哪些工作") == "Vicky 共有 1 個任務，已完成 1 個：\n• Update dataset"


def test_message_name_wins_over_a_different_model_assignee(db):
    answer = {"tasks": [], "reason": "board_status", "status": "done", "assignee": "Member B"}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    rename_member_a_to_vicky(client)
    assert ask(client, "Vicky 完成了哪些工作").startswith("Vicky 共有 1 個任務")


def test_model_swapping_an_unknown_name_for_a_member_is_ignored(db):
    # Seen in prompt case Q12: asked about "Member A" (not a member), the model answered
    # "assignee": "Alice". The server must not answer for Alice.
    answer = {"tasks": [], "reason": "board_status", "status": "done", "assignee": "Vicky"}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    rename_member_a_to_vicky(client)
    assert ask(client, "Member A 完成了哪些工作") == "看板上找不到這位成員。目前的成員有：Vicky、Member B。"


def test_old_name_after_a_rename_lists_the_current_members(db):
    answer = {"tasks": [], "reason": "board_status", "status": "done", "assignee": "member A"}
    client = real(db, urlopen=fake_urlopen(completion(json.dumps(answer))))
    rename_member_a_to_vicky(client)
    assert ask(client, "member A 完成了哪些工作") == "看板上找不到這位成員。目前的成員有：Vicky、Member B。"
    assert ask(client, "What has member A completed?") == (
        "I couldn't find that member on the board. Current members: Vicky, Member B.")


def test_member_without_tasks_is_not_reported_as_unknown(db):
    client = real(db, urlopen=fake_urlopen(board_answer("done")))  # Member B has no tasks
    assert ask(client, "Member B 完成了哪些工作") == "Member B 目前沒有被指派任務。"
    assert ask(client, "what has member b finished?") == "Member B has no tasks assigned yet."


def test_unknown_person_on_a_board_without_members():
    assert ai_suggest.board_status_reply("done", [], "what did Carol do", "Carol", members=[]) == (
        "There are no team members on the board yet.")


def test_whole_board_question_without_a_name_is_unchanged(db):
    client = real(db, urlopen=fake_urlopen(board_answer("done")))
    rename_member_a_to_vicky(client)
    assert ask(client, "哪些工作已經被完成了") == "共 2 個任務，已完成 1 個：\n• Update dataset"


@pytest.mark.parametrize("text, found", [
    ("Vicky 完成了哪些工作", "Vicky"),
    ("vicky完成了幾個工作", "Vicky"),           # no space next to Chinese, any case
    ("what did member ab finish?", "Member AB"),  # longest name wins
    ("what did Member A finish?", "Member A"),
    ("what did Alice finish?", None),            # "Al" is not a separate word here
    ("Al 完成了什麼", "Al"),
    ("小明做完了哪些", "小明"),
    ("which tasks are done?", None),
])
def test_find_member_in_text(text, found):
    members = ["Vicky", "Member A", "Member AB", "Al", "小明"]
    assert ai_suggest.find_member_in_text(text, members) == found


def test_model_gets_the_member_list_and_board_question_examples():
    messages = ai_suggest.build_messages("x", [{"id": "t1", "title": "Train", "status": "todo", "assignee": "Vicky"}],
                                         members=["Vicky", "Hiii"])
    assert messages[1]["content"].startswith("Team members: Vicky, Hiii\n")
    assert ai_suggest.build_messages("x", [])[1]["content"].startswith("Team members: (none)\n")
    assert "「Alice 完成了幾個工作」" in ai_suggest.SYSTEM_PROMPT
    assert "never answer such a question with\n   shape 4" in ai_suggest.SYSTEM_PROMPT


def test_suggest_endpoint_sends_the_members_table(db):
    captured = []
    client = real(db, urlopen=fake_urlopen(board_answer("done"), captured=captured))
    client.patch("/api/members/member-b", json={"name": "Hiii"})
    ask(client, "done?")
    sent = json.loads(captured[-1].data)["messages"][1]["content"]
    assert sent.startswith("Team members: Member A, Hiii\n")


def test_board_status_texts_exist_in_both_languages():
    en, zh = ai_suggest.BOARD_STATUS_TEXTS["en"], ai_suggest.BOARD_STATUS_TEXTS["zh"]
    assert set(en) == set(zh)
    assert all(text.replace("…", "").isascii() for text in en.values())
    assert all(ai_suggest.reply_language(text) == "zh" for text in zh.values())


# ---------- fixed replies follow the language of the message ----------

def test_chinese_greeting_gets_the_chinese_introduction(db):
    client = real(db, urlopen=fake_urlopen(completion(json.dumps({"tasks": [], "reason": "no_work"}))))
    data = client.post("/api/suggestions", json={"description": "你好"}).get_json()
    assert data["reply"] == ai_suggest.OFF_TOPIC_REPLIES["zh"]


@pytest.mark.parametrize("message, language", [
    ("how are you", "en"),
    ("Build a website", "en"),
    ("", "en"),
    ("你好", "zh"),
    ("謝謝你的幫忙！", "zh"),
    ("幫我 build 一個 website", "zh"),  # any Chinese character makes it Chinese
])
def test_reply_language(message, language):
    assert ai_suggest.reply_language(message) == language


def test_fixed_replies_exist_in_both_languages_and_never_change():
    assert ai_suggest.NOT_ML_REPLIES == {"en": "I only provide services for model experiments.",
                                         "zh": "我只提供模型實驗的服務"}
    for replies in (ai_suggest.OFF_TOPIC_REPLIES, ai_suggest.NOT_ML_REPLIES):
        assert set(replies) == {"en", "zh"}
        assert replies["en"].isascii()
        assert ai_suggest.reply_language(replies["zh"]) == "zh"
    # Same message, same kind -> same words, whatever else the model says.
    assert ai_suggest.fixed_reply("not_ml", "架網站") == ai_suggest.fixed_reply("not_ml", "設計網頁")
    assert ai_suggest.fixed_reply(None, "hi") == ai_suggest.OFF_TOPIC_REPLY


def test_work_description_has_no_reply(db):
    client = real(db, urlopen=fake_urlopen(completion(json.dumps({"tasks": SUGGESTED}))))
    data = client.post("/api/suggestions", json={"description": "plan"}).get_json()
    assert len(data["tasks"]) == 3 and data["reply"] is None


def test_text_from_the_model_next_to_real_tasks_is_ignored():
    payload = {"tasks": [{"id": "T1", "title": "A"}], "reply": "Hi"}
    assert ai_suggest.parse_suggestions(json.dumps(payload)) == {
        "tasks": [{"id": "T1", "title": "A", "description": "", "prerequisites": []}],
        "reply": None,
    }


@pytest.mark.parametrize("payload", [{}, {"reply": "Hi"}, {"tasks": "none"}])
def test_answer_without_a_tasks_list_is_still_bad_format(payload):
    with pytest.raises(SuggestionError) as err:
        ai_suggest.parse_suggestions(json.dumps(payload))
    assert err.value.code == "bad_format"


def test_prompt_asks_for_an_empty_list_instead_of_invented_tasks():
    prompt = ai_suggest.SYSTEM_PROMPT
    assert '{"tasks": [], "reason": "no_work"}' in prompt
    assert '{"tasks": [], "reason": "not_ml"}' in prompt
    assert "Do not invent tasks" in prompt
    assert '"reply"' not in prompt  # the model no longer writes the answer itself


def test_prompt_allows_up_to_max_tasks_and_a_requested_number():
    assert ai_suggest.MAX_TASKS == 20
    prompt = ai_suggest.SYSTEM_PROMPT
    assert f"Return 1 to {ai_suggest.MAX_TASKS} tasks." in prompt
    assert "asks for a number of tasks" in prompt
    assert "1 to 8" not in prompt


def test_model_reply_with_max_tasks_is_accepted_and_one_more_is_bad_format():
    def reply(n):
        return json.dumps({"tasks": [{"id": f"T{i}", "title": f"Task {i}"} for i in range(n)]})

    assert len(ai_suggest.parse_suggestions(reply(ai_suggest.MAX_TASKS))["tasks"]) == ai_suggest.MAX_TASKS
    with pytest.raises(SuggestionError) as err:
        ai_suggest.parse_suggestions(reply(ai_suggest.MAX_TASKS + 1))
    assert err.value.code == "bad_format"


def test_full_preview_can_still_be_extended_and_checked(db):
    # A preview of MAX_TASKS suggestions plus tasks added with "+ Add a task" is still a preview.
    tasks = [{"id": f"T{i}", "title": f"Task {i}", "prerequisites": []} for i in range(ai_suggest.MAX_TASKS + 5)]
    body = check(client_for(db, FakeSuggester()), tasks, [f"T{i}" for i in range(ai_suggest.MAX_TASKS)]).get_json()
    assert body == {"issues": [], "warnings": []}


def test_prompt_limits_planning_to_machine_learning_experiments():
    prompt = ai_suggest.SYSTEM_PROMPT
    assert "only plan work that is part of a machine learning model experiment" in prompt
    for example in ("website", "security vulnerabilities"):
        assert example in prompt
    # The fixed replies are chosen by the server; the model never sees them.
    for text in (*ai_suggest.OFF_TOPIC_REPLIES.values(), *ai_suggest.NOT_ML_REPLIES.values()):
        assert text not in prompt


# ---------- provider selection: AI_PROVIDER=openrouter (default) or groq ----------

BOTH_KEYS = {"OPENROUTER_API_KEY": "sk-or-test", "GROQ_API_KEY": "gsk-test", "GEMINI_API_KEY": "gm-test"}


def provider_client(db, environ, urlopen):
    return client_for(db, AiSuggester(environ=environ, urlopen=urlopen))


@pytest.mark.parametrize(
    "provider_env, url, model, key, name",
    [
        (None, "https://openrouter.ai/api/v1/chat/completions", "openrouter/free", "sk-or-test", "OpenRouter"),
        ("openrouter", "https://openrouter.ai/api/v1/chat/completions", "openrouter/free", "sk-or-test", "OpenRouter"),
        ("groq", "https://api.groq.com/openai/v1/chat/completions", "openai/gpt-oss-20b", "gsk-test", "Groq"),
        (" Groq ", "https://api.groq.com/openai/v1/chat/completions", "openai/gpt-oss-20b", "gsk-test", "Groq"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
         "gemini-flash-latest", "gm-test", "Google Gemini"),
    ],
)
def test_provider_selects_api_model_and_key(db, provider_env, url, model, key, name):
    environ = dict(BOTH_KEYS, **({"AI_PROVIDER": provider_env} if provider_env is not None else {}))
    captured = []
    client = provider_client(db, environ, fake_urlopen(completion(json.dumps({"tasks": SUGGESTED})), captured=captured))

    status = client.get("/api/ai/status").get_json()
    assert (status["providerName"], status["model"], status["configured"]) == (name, model, True)

    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 200
    assert (resp.get_json()["provider"], resp.get_json()["model"]) == (name, model)
    assert snapshot(db) == before  # still preview only

    assert len(captured) == 1  # only the selected provider is called
    req = captured[0]
    assert req.full_url == url
    assert req.get_header("Authorization") == f"Bearer {key}"
    sent = json.loads(req.data)
    assert sent["model"] == model
    # Every request sets the reply-length limit, under the name this provider uses.
    limit_param = "max_completion_tokens" if name == "Groq" else "max_tokens"
    assert sent[limit_param] == ai_suggest.MAX_OUTPUT_TOKENS
    assert {"max_tokens", "max_completion_tokens"} & set(sent) == {limit_param}
    # OpenRouter-only attribution headers are not sent to Groq.
    assert (req.get_header("X-title") is not None) == (name == "OpenRouter")
    # Explicit User-Agent: Cloudflare in front of Groq blocks "Python-urllib/x.y" (403, error 1010).
    assert req.get_header("User-agent") == ai_suggest.USER_AGENT
    body = resp.get_data(as_text=True) + client.get("/api/ai/status").get_data(as_text=True)
    assert "sk-or-test" not in body and "gsk-test" not in body  # keys stay on the server


def test_groq_answer_with_reasoning_field_is_parsed(db):
    """gpt-oss on Groq returns its reasoning separately from the answer."""
    payload = json.dumps({"choices": [{"message": {
        "role": "assistant", "reasoning": "Thinking about the tasks...", "content": json.dumps({"tasks": SUGGESTED}),
    }, "finish_reason": "stop"}]}).encode()
    client = provider_client(db, {"AI_PROVIDER": "groq", "GROQ_API_KEY": "gsk-test"}, fake_urlopen(payload))
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 200 and len(resp.get_json()["tasks"]) == 3


def test_groq_missing_key_does_not_fall_back_to_openrouter(db):
    environ = {"AI_PROVIDER": "groq", "OPENROUTER_API_KEY": "sk-or-test"}
    client = provider_client(db, environ, lambda *a, **k: pytest.fail("no provider may be called"))
    status = client.get("/api/ai/status").get_json()
    providers = status.pop("providers")
    assert status == {"configured": False, "provider": "groq", "providerName": "Groq",
                      "model": "openai/gpt-oss-20b", "keyEnv": "GROQ_API_KEY", "canEdit": True}
    assert {p["key"]: p["hasKey"] for p in providers} == {"openrouter": True, "groq": False, "gemini": False}
    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 503
    body = resp.get_json()
    assert body["code"] == "missing_key"
    assert "GROQ_API_KEY" in body["error"] and "AI_PROVIDER=groq" in body["error"]
    assert snapshot(db) == before


def test_groq_rate_limit(db):
    payload = json.dumps({"error": {"message": "Rate limit reached for model openai/gpt-oss-20b",
                                    "type": "tokens", "code": "rate_limit_exceeded"}}).encode()
    client = provider_client(
        db, {"AI_PROVIDER": "groq", "GROQ_API_KEY": "gsk-test"},
        fake_urlopen(http_error=(429, {"Retry-After": "7"}, payload)),
    )
    before = snapshot(db)
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 429
    body = resp.get_json()
    assert body["code"] == "rate_limited" and body["retryAfter"] == 7
    assert body["error"].startswith("Groq rate limit reached") and "Try again in 7 seconds" in body["error"]
    assert snapshot(db) == before
    assert client.get("/api/board").status_code == 200  # board keeps working


def test_openrouter_rate_limit_names_openrouter(db):
    payload = json.dumps({"error": {"code": 429, "message": "Rate limit exceeded"}}).encode()
    client = provider_client(db, {"OPENROUTER_API_KEY": "sk-or-test"}, fake_urlopen(http_error=(429, {}, payload)))
    body = client.post("/api/suggestions", json={"description": "plan"}).get_json()
    assert body["code"] == "rate_limited" and body["error"].startswith("OpenRouter rate limit reached")


def test_unknown_provider_is_reported_and_nothing_is_called(db):
    client = provider_client(db, dict(BOTH_KEYS, AI_PROVIDER="claude"),
                             lambda *a, **k: pytest.fail("no provider may be called"))
    status = client.get("/api/ai/status").get_json()
    assert status["configured"] is False and 'Unknown AI_PROVIDER "claude"' in status["configError"]
    resp = client.post("/api/suggestions", json={"description": "plan"})
    assert resp.status_code == 503 and resp.get_json()["code"] == "invalid_provider"


def settings_client(db, env_file, environ, urlopen=None):
    suggester = AiSuggester(environ=environ, urlopen=urlopen or (lambda *a, **k: pytest.fail("no call")))
    return create_app(db, suggester=suggester, env_path=env_file).test_client()


def test_status_lists_providers_without_keys(db, tmp_path):
    client = settings_client(db, tmp_path / ".env", {"AI_PROVIDER": "groq", "GROQ_API_KEY": "gsk-secret-1234"})
    status = client.get("/api/ai/status").get_json()
    assert status["canEdit"] is True
    assert {p["key"]: p["hasKey"] for p in status["providers"]} == {
        "openrouter": False, "groq": True, "gemini": False}
    assert "gsk-secret-1234" not in json.dumps(status)


def test_settings_save_key_to_env_file_and_apply_at_once(db, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("BOARD_DB_PATH=keep-me\nOPENROUTER_API_KEY=sk-or-old\n", encoding="utf-8")
    environ = {}
    captured = []
    client = settings_client(db, env_file, environ, fake_urlopen(completion(json.dumps({"tasks": SUGGESTED})), captured=captured))

    resp = client.put("/api/ai/settings", json={"provider": "groq", "apiKey": "  gsk_new_key_5678  "})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["provider"] == "groq" and body["configured"] is True
    assert "gsk_new_key_5678" not in resp.get_data(as_text=True)

    # Saved next to the values already in the file, which stay as they were.
    from app import read_env_file
    assert read_env_file(env_file) == {
        "BOARD_DB_PATH": "keep-me",
        "OPENROUTER_API_KEY": "sk-or-old",
        "AI_PROVIDER": "groq",
        "GROQ_API_KEY": "gsk_new_key_5678",
    }

    # The next request already uses the new provider and key, without a restart.
    client.post("/api/suggestions", json={"description": "hello"})
    assert captured and "groq.com" in captured[0].full_url
    assert captured[0].get_header("Authorization") == "Bearer gsk_new_key_5678"


def test_settings_switch_provider_keeps_saved_key(db, tmp_path):
    env_file = tmp_path / ".env"
    environ = {"AI_PROVIDER": "groq", "GROQ_API_KEY": "gsk-test-1234", "OPENROUTER_API_KEY": "sk-or-test-1234"}
    client = settings_client(db, env_file, environ)
    body = client.put("/api/ai/settings", json={"provider": "openrouter", "apiKey": ""}).get_json()
    assert body["provider"] == "openrouter" and body["configured"] is True
    assert environ["GROQ_API_KEY"] == "gsk-test-1234"
    from app import read_env_file
    assert read_env_file(env_file) == {"AI_PROVIDER": "openrouter"}


@pytest.mark.parametrize(
    "payload, code",
    [
        ({"provider": "claude", "apiKey": "abcdefgh1234"}, "invalid_provider"),
        ({"apiKey": "abcdefgh1234"}, "invalid_provider"),
        ({"provider": "groq", "apiKey": "gsk_abc\nAI_PROVIDER=evil"}, "invalid_key_format"),
        ({"provider": "groq", "apiKey": "gsk abc def ghi"}, "invalid_key_format"),
        ({"provider": "groq", "apiKey": 'gsk_"quoted"_key'}, "invalid_key_format"),
        ({"provider": "groq", "apiKey": "short"}, "invalid_key_format"),
        ({"provider": "groq", "apiKey": 12345678}, "invalid_key_format"),
    ],
)
def test_settings_reject_bad_input_and_save_nothing(db, tmp_path, payload, code):
    env_file = tmp_path / ".env"
    environ = {"AI_PROVIDER": "openrouter"}
    client = settings_client(db, env_file, environ)
    resp = client.put("/api/ai/settings", json=payload)
    assert resp.status_code == 400 and resp.get_json()["code"] == code
    if isinstance(payload.get("apiKey"), str):
        assert payload["apiKey"] not in resp.get_data(as_text=True)
    assert not env_file.exists() and environ == {"AI_PROVIDER": "openrouter"}


def test_settings_only_from_the_server_machine(db, tmp_path):
    env_file = tmp_path / ".env"
    environ = {}
    client = settings_client(db, env_file, environ)
    lan = {"REMOTE_ADDR": "192.168.1.23"}
    assert client.get("/api/ai/status", environ_base=lan).get_json()["canEdit"] is False
    resp = client.put("/api/ai/settings", json={"provider": "groq", "apiKey": "gsk_lan_key_1234"}, environ_base=lan)
    assert resp.status_code == 403 and resp.get_json()["code"] == "local_only"
    assert not env_file.exists() and environ == {}
    # IPv6 loopback counts as the same machine.
    resp = client.put("/api/ai/settings", json={"provider": "groq", "apiKey": "gsk_ok_key_1234"},
                      environ_base={"REMOTE_ADDR": "::1"})
    assert resp.status_code == 200


def test_settings_save_chosen_model_and_use_it(db, tmp_path):
    env_file = tmp_path / ".env"
    environ = {"AI_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-test-1234"}
    captured = []
    client = settings_client(db, env_file, environ, fake_urlopen(completion(json.dumps({"tasks": SUGGESTED})),
                                                                  captured=captured))
    body = client.put("/api/ai/settings",
                      json={"provider": "openrouter", "model": "meta-llama/llama-4:free"}).get_json()
    assert body["model"] == "meta-llama/llama-4:free"
    assert next(p for p in body["providers"] if p["key"] == "openrouter")["model"] == "meta-llama/llama-4:free"
    from app import read_env_file
    assert read_env_file(env_file)["OPENROUTER_MODEL"] == "meta-llama/llama-4:free"

    client.post("/api/suggestions", json={"description": "plan"})
    assert json.loads(captured[0].data)["model"] == "meta-llama/llama-4:free"



# ---------- check: the preview's dependency check, done by the server ----------

PREVIEW = [
    {"id": "T1", "title": "Collect", "prerequisites": []},
    {"id": "T2", "title": "Train", "prerequisites": ["T1", "example-update-dataset"]},
    {"id": "T3", "title": "Evaluate", "prerequisites": ["T2"]},
]


def check(client, tasks, selected):
    return client.post("/api/suggestions/check", json={"tasks": tasks, "selected": selected})


def test_check_writes_nothing_and_accepts_good_selection(db):
    client = client_for(db, FakeSuggester())
    before = snapshot(db)
    resp = check(client, PREVIEW, ["T1", "T2", "T3"])
    assert resp.status_code == 200
    assert resp.get_json() == {"issues": [], "warnings": []}
    assert snapshot(db) == before


def test_check_warns_about_unselected_prerequisite(db):
    client = client_for(db, FakeSuggester())
    body = check(client, PREVIEW, ["T2", "T3"]).get_json()
    assert body["issues"] == []
    assert body["warnings"] == ["“Train” will be added without waiting for “Collect” (not selected)."]


@pytest.mark.parametrize(
    "tasks, selected, expected",
    [
        ([{"id": "T1", "title": "  ", "prerequisites": []}], ["T1"], "T1 needs a title."),
        ([{"id": "T1", "title": "A", "prerequisites": ["nope"]}], ["T1"], 'Prerequisite "nope" of “A” does not exist.'),
        (
            [{"id": "T1", "title": "A", "prerequisites": ["T2"]}, {"id": "T2", "title": "B", "prerequisites": ["T1"]}],
            ["T1", "T2"],
            "Circular dependency: “A” → “B” → “A”.",
        ),
        (
            [{"id": f"T{i}", "title": f"Task {i}", "prerequisites": []} for i in range(ai_suggest.MAX_TASKS + 1)],
            [f"T{i}" for i in range(ai_suggest.MAX_TASKS + 1)],
            f"At most {ai_suggest.MAX_TASKS} tasks can be added at once",
        ),
    ],
)
def test_check_reports_blocking_issues(db, tasks, selected, expected):
    body = check(client_for(db, FakeSuggester()), tasks, selected).get_json()
    assert any(p.startswith(expected) for p in body["issues"]), body


def test_check_ignores_problems_in_unselected_tasks(db):
    tasks = [
        {"id": "T1", "title": "A", "prerequisites": ["T2"]},
        {"id": "T2", "title": "", "prerequisites": ["T1", "nope"]},
    ]
    body = check(client_for(db, FakeSuggester()), tasks, ["T1"]).get_json()
    assert body["issues"] == []  # the cycle is broken by leaving T2 out
    assert len(body["warnings"]) == 1


@pytest.mark.parametrize("payload", [{}, {"tasks": PREVIEW}, {"tasks": PREVIEW, "selected": "T1"}, {"tasks": [], "selected": []}])
def test_check_rejects_malformed_body(db, payload):
    resp = client_for(db, FakeSuggester()).post("/api/suggestions/check", json=payload)
    assert resp.status_code == 400 and resp.get_json()["code"] == "invalid_batch"


def test_accept_with_selected_saves_only_selected_and_drops_their_prerequisites(db):
    client = client_for(db, FakeSuggester())
    resp = client.post("/api/suggestions/accept", json={"tasks": PREVIEW, "selected": ["T2", "T3"]})
    assert resp.status_code == 200
    data = resp.get_json()
    assert set(data["idMap"]) == {"T2", "T3"}
    train = by_title(data["board"], "Train")
    assert [p["id"] for p in train["prerequisites"]] == ["example-update-dataset"]
    assert not any(t["title"] == "Collect" for t in data["board"]["tasks"])


def test_accept_with_selected_rejects_what_check_reports(db):
    client = client_for(db, FakeSuggester())
    before = snapshot(db)
    tasks = [{"id": "T1", "title": "", "prerequisites": []}]
    issues = check(client, tasks, ["T1"]).get_json()["issues"]
    resp = client.post("/api/suggestions/accept", json={"tasks": tasks, "selected": ["T1"]})
    assert resp.status_code == 422 and resp.get_json()["problems"] == issues
    assert client.post("/api/suggestions/accept", json={"tasks": PREVIEW, "selected": []}).status_code == 400
    assert snapshot(db) == before
@pytest.mark.parametrize(
    "payload, code",
    [
        ({"provider": "openrouter", "model": "openai/gpt-5"}, "paid_model"),
        ({"provider": "openrouter", "model": "anthropic/claude-sonnet-5-5"}, "paid_model"),
        ({"provider": "groq", "model": "bad model\nAI_PROVIDER=x"}, "invalid_model"),
        ({"provider": "groq", "model": 42}, "invalid_model"),
    ],
)
def test_settings_reject_paid_or_bad_models(db, tmp_path, payload, code):
    env_file = tmp_path / ".env"
    client = settings_client(db, env_file, {})
    resp = client.put("/api/ai/settings", json=payload)
    assert resp.status_code == 400 and resp.get_json()["code"] == code
    assert not env_file.exists()


def test_paid_model_typed_into_env_is_ignored(db):
    environ = {"AI_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-test", "OPENROUTER_MODEL": "openai/gpt-5"}
    captured = []
    client = provider_client(db, environ, fake_urlopen(completion(json.dumps({"tasks": SUGGESTED})), captured=captured))
    assert client.get("/api/ai/status").get_json()["model"] == "openrouter/free"
    client.post("/api/suggestions", json={"description": "plan"})
    assert json.loads(captured[0].data)["model"] == "openrouter/free"


def test_parse_models_keeps_free_chat_models_default_first():
    openrouter = ai_suggest.PROVIDERS["openrouter"]
    data = {"data": [
        {"id": "openai/gpt-5", "name": "GPT-5", "pricing": {"prompt": "0.00001"}},
        {"id": "z-ai/glm:free", "name": "GLM (free)"},
        {"id": "meta-llama/llama-4:free", "name": "Llama 4 (free)"},
        {"id": "bad id with spaces:free"},
        "junk",
    ]}
    assert ai_suggest.parse_models(openrouter, data) == [
        {"id": "openrouter/free", "name": "openrouter/free"},
        {"id": "meta-llama/llama-4:free", "name": "Llama 4 (free)"},
        {"id": "z-ai/glm:free", "name": "GLM (free)"},
    ]

    groq = ai_suggest.PROVIDERS["groq"]
    data = {"data": [{"id": "whisper-large-v3"}, {"id": "openai/gpt-oss-120b"}, {"id": "meta-llama/llama-guard-4"},
                     {"id": "openai/gpt-oss-20b"}, {"id": "old-model", "active": False}]}
    assert [m["id"] for m in ai_suggest.parse_models(groq, data)] == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]

    gemini = ai_suggest.PROVIDERS["gemini"]
    data = {"data": [{"id": "models/gemini-3-flash"}, {"id": "models/text-embedding-004"},
                     {"id": "models/gemini-2.5-flash-image"}, {"id": "models/gemma-4-27b-it"}]}
    assert [m["id"] for m in ai_suggest.parse_models(gemini, data)] == [
        "gemini-flash-latest", "gemini-3-flash", "gemma-4-27b-it"]

    with pytest.raises(SuggestionError):
        ai_suggest.parse_models(groq, {"models": []})


# Model ids from a real Gemini /models answer (December 2026).
GEMINI_CHAT_IDS = [
    "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest", "gemini-2.5-flash",
    "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-3-flash-preview", "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview", "gemini-3.1-pro-preview", "gemini-3.5-flash", "gemini-3.5-flash-lite",
    "gemini-2.5-flash-preview-05-20", "gemma-4-26b-a4b-it", "gemma-4-31b-it",
]
GEMINI_OTHER_IDS = [
    "antigravity-preview-latest", "deep-research-preview-04-2026", "gemini-2.5-computer-use-preview-10-2025",
    "gemini-3.1-pro-preview-customtools", "gemini-3.5-transcribe", "gemini-4-argon", "gemini-decision-1",
    "gemini-nano-banana-2.1", "gemini-omni-1.1-flash", "gemini-robotics-er-2-preview", "genie-4",
    "lyria-3.5", "lyria-realtime-exp", "nano-banana-pro-preview", "text-embedding-004",
    "gemini-2.5-flash-image", "gemini-2.5-flash-preview-tts", "gemini-2.5-flash-native-audio-latest",
]


def test_gemini_list_keeps_only_text_chat_models():
    gemini = ai_suggest.PROVIDERS["gemini"]
    data = {"data": [{"id": f"models/{m}"} for m in GEMINI_OTHER_IDS + GEMINI_CHAT_IDS]}
    assert sorted(m["id"] for m in ai_suggest.parse_models(gemini, data)) == sorted(GEMINI_CHAT_IDS)


@pytest.mark.parametrize("model", ["gemini-decision-1", "lyria-3.5", "gemini-2.5-flash-image"])
def test_gemini_non_chat_model_is_refused_and_ignored(model):
    gemini = ai_suggest.PROVIDERS["gemini"]
    with pytest.raises(SuggestionError) as err:
        ai_suggest.settings_updates("gemini", "", model)
    assert err.value.code == "invalid_model"
    # One saved before this filter falls back to the default.
    assert ai_suggest.chosen_model(gemini, {"GEMINI_MODEL": model}) == gemini.model
    assert ai_suggest.chosen_model(gemini, {"GEMINI_MODEL": "gemini-2.5-flash"}) == "gemini-2.5-flash"


def test_models_endpoint_uses_saved_key_and_caches(db, tmp_path):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req)
        return FakeResponse(json.dumps({"data": [{"id": "openai/gpt-oss-120b"}]}).encode("utf-8"))

    client = settings_client(db, tmp_path / ".env", {"GROQ_API_KEY": "gsk-test-1234"}, urlopen)
    body = client.get("/api/ai/models?provider=groq").get_json()
    assert [m["id"] for m in body["models"]] == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    assert calls[0].full_url == "https://api.groq.com/openai/v1/models"
    assert calls[0].get_header("Authorization") == "Bearer gsk-test-1234"
    assert "gsk-test-1234" not in json.dumps(body)

    client.get("/api/ai/models?provider=groq")
    assert len(calls) == 1  # second call served from the cache

    # No key saved yet: say so, call nothing.
    resp = client.get("/api/ai/models?provider=gemini")
    assert resp.status_code == 400 and resp.get_json()["code"] == "missing_key" and len(calls) == 1
    # Unknown provider and other machines are refused.
    assert client.get("/api/ai/models?provider=nope").status_code == 400
    lan = client.get("/api/ai/models?provider=groq", environ_base={"REMOTE_ADDR": "10.0.0.7"})
    assert lan.status_code == 403


def test_models_endpoint_reports_a_rejected_key(db, tmp_path):
    client = settings_client(db, tmp_path / ".env", {"GROQ_API_KEY": "gsk-wrong-1234"},
                             fake_urlopen(http_error=(401, {}, b'{"error": {"message": "bad key"}}')))
    resp = client.get("/api/ai/models?provider=groq")
    assert resp.status_code == 502 and resp.get_json()["code"] == "invalid_key"


def test_settings_unavailable_with_a_fake_suggester(db, tmp_path):
    client = create_app(db, suggester=FakeSuggester(), env_path=tmp_path / ".env").test_client()
    resp = client.put("/api/ai/settings", json={"provider": "groq", "apiKey": "gsk_key_12345"})
    assert resp.status_code == 503 and not (tmp_path / ".env").exists()


def test_app_reads_ai_settings_from_env_file(db, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("AI_PROVIDER=groq\nGROQ_API_KEY=gsk-saved-123\nBOARD_DB_PATH=ignored\n", encoding="utf-8")
    status = create_app(db, env_path=env_file).test_client().get("/api/ai/status").get_json()
    assert status["provider"] == "groq" and status["configured"] is True

    from app import load_local_env
    assert load_local_env(env_file) == {"AI_PROVIDER": "groq", "GROQ_API_KEY": "gsk-saved-123"}


def test_shell_environment_variables_are_not_read(db, tmp_path, monkeypatch):
    """Only AI settings (backend/.env) choose the provider and key: a value left in
    the shell must neither override the saved settings nor be written to .env."""
    env_file = tmp_path / ".env"
    env_file.write_text("AI_PROVIDER=gemini\nGEMINI_API_KEY=AIza-saved-123\n", encoding="utf-8")
    before = env_file.read_text(encoding="utf-8")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-from-shell-123")

    status = create_app(db, env_path=env_file).test_client().get("/api/ai/status").get_json()
    assert status["provider"] == "gemini" and status["configured"] is True
    assert {p["key"]: p["hasKey"] for p in status["providers"]}["groq"] is False
    assert env_file.read_text(encoding="utf-8") == before


def test_no_env_file_means_no_key_even_with_shell_keys(db, tmp_path, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-from-shell-123")
    status = create_app(db, env_path=tmp_path / ".env").test_client().get("/api/ai/status").get_json()
    assert status["configured"] is False
    assert not (tmp_path / ".env").exists()


def test_ai_settings_survive_a_restart(db, tmp_path, monkeypatch):
    """Save in AI settings, then start the server again (a new app on the same
    .env) in a shell that still has older values set: the saved settings win."""
    env_file = tmp_path / ".env"
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-old-key-123")
    first = create_app(db, env_path=env_file).test_client()
    resp = first.put("/api/ai/settings", json={"provider": "gemini", "apiKey": "AIza-new-key-456"})
    assert resp.status_code == 200 and resp.get_json()["provider"] == "gemini"

    restarted = create_app(db, env_path=env_file).test_client()
    status = restarted.get("/api/ai/status").get_json()
    assert status["provider"] == "gemini" and status["configured"] is True

    from app import read_env_file
    assert read_env_file(env_file) == {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "AIza-new-key-456"}
