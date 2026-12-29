"""seed_eval.py: the evaluation snapshot board and the group chat built from the same facts.

The board must answer all nine questions in docs/evaluation/README.md; the chat
must answer six of them and never the other three. Every test builds its board
in a temporary folder; no real database is written.
"""
from datetime import date, datetime

import pytest

import app
import seed_eval

TODAY = date(2026, 12, 16)  # a Wednesday; any day works


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BOARD_LOCAL_GPUS", "0")
    monkeypatch.setenv("BOARD_ESTIMATE_BACKLOG", "0")
    db = seed_eval.build(tmp_path / "board_eval.db", today=TODAY)
    return app.create_app(db_path=db).test_client()


def board(client):
    data = client.get("/api/board").get_json()
    return {t["id"]: t for t in data["tasks"]}, {m["id"]: m["name"] for m in data["members"]}


def chat_text():
    return "\n".join(text for _, _, _, text in seed_eval.CHAT)


def test_scenario_follows_board_rules_on_any_day():
    for day in (date(2026, 12, 14), date(2026, 12, 20), date(2027, 2, 28)):
        seed_eval.check_scenario(day)


def test_board_has_no_schedule_errors(client):
    tasks, _ = board(client)
    errors = [i for t in tasks.values() for i in t.get("scheduleIssues", []) if i["severity"] == "error"]
    assert errors == []


def test_board_answers_who_uses_gpu0_and_until_when(client):
    gpus = client.get("/api/gpus").get_json()
    assert [g["name"] for g in gpus["gpus"]] == ["GPU 0"]
    running = [b for b in gpus["bookings"] if b["status"] == "running"]
    assert len(running) == 1
    job = running[0]
    assert (job["assigneeName"], job["taskTitle"]) == ("Member B", "Train ACT policy on randomized dataset")
    assert (job["startAt"], job["endAt"]) == ("2026-12-16T08:00", "2026-12-16T22:00")


def test_board_answers_who_uses_gpu0_next(client):
    bookings = client.get("/api/gpus").get_json()["bookings"]
    after_act = [b for b in bookings if b["status"] == "planned" and b["startAt"] >= "2026-12-16T22:00"]
    nxt = min(after_act, key=lambda b: b["startAt"])
    assert (nxt["assigneeName"], nxt["taskTitle"]) == ("Member D", "Train Diffusion policy on randomized dataset")
    assert nxt["startAt"] == "2026-12-16T22:00"


def test_board_answers_dataset_questions(client):
    tasks, _ = board(client)
    assert tasks[seed_eval.DATA_RANDOM]["status"] == "done"
    noisy = tasks[seed_eval.DATA_NOISY]
    assert noisy["status"] == "todo" and noisy["plannedEnd"] == "2026-12-17T18:00"
    v2 = tasks[seed_eval.DATA_RANDOM_V2]
    assert (v2["assigneeId"], v2["plannedStart"]) == ("member-a", "2026-12-17T10:00")


def test_board_answers_participants_next_task(client):
    tasks, _ = board(client)
    mine = [t for t in tasks.values() if t["assigneeId"] == seed_eval.PARTICIPANT and t["status"] != "done"]
    assert [t["id"] for t in mine] == [seed_eval.TRAIN_DP_RANDOM]
    dp = mine[0]
    assert dp["blocked"] is False  # its dataset is collected: D can start once GPU 0 is free
    assert (dp["gpuHours"], dp["gpuCount"], dp["gpuMemoryGb"]) == (16, 1, 20)
    assert (dp["gpuBooking"]["startAt"], dp["gpuBooking"]["endAt"]) == ("2026-12-16T22:00", "2026-12-17T14:00")


def test_no_ai_estimate_is_left_to_fill(client):
    tasks, _ = board(client)
    assert all(t["gpuEstimate"]["status"] == "done" for t in tasks.values() if t["status"] != "done")


def test_chat_answers_the_six_chat_questions():
    text = chat_text()
    assert "我開始用 GPU0 跑 ACT 了，用隨機位置那份" in text          # who uses GPU 0, for what
    assert "等 B 跑完 GPU 再換我" in text                             # who uses GPU 0 next
    assert "隨機位置那份收好了" in text                               # dataset collected?
    assert "雜訊那批重新開始收了，明天傍晚應該會好" in text            # when it will be ready
    assert "D 用 Diffusion 訓練" in text                              # your next task
    assert "那我 Diffusion 也用這份，等 B 跑完 GPU 再換我" in text     # what you can do now


@pytest.mark.parametrize("hint", ["22:00", "22 點", "晚上十點", "14:00", "16 小時", "20 GB", "20GB", "後天", "下週"])
def test_chat_never_gives_the_three_board_only_answers(hint):
    assert hint not in chat_text()


def test_chat_speakers_and_order():
    members = dict(seed_eval.MEMBERS)
    assert all(who in members for _, _, who, _ in seed_eval.CHAT)
    keys = [(day, hhmm) for day, hhmm, _, _ in seed_eval.CHAT]
    assert keys == sorted(keys)
    # Today's messages all come before the session starts, so none is "in the future".
    assert all(day < 0 or hhmm < seed_eval.SESSION_START for day, hhmm in keys)
    # B announces the ACT run after its booking started.
    act_start = next(b for b in seed_eval.BOOKINGS if b[1] == seed_eval.TRAIN_ACT_RANDOM)[3]
    said = next((d, h) for d, h, _, text in seed_eval.CHAT if "跑 ACT 了" in text)
    assert said >= act_start


def test_committed_chat_page_matches_chat_data():
    page = seed_eval.CHAT_HTML_PATH.read_text(encoding="utf-8")
    assert page == seed_eval.chat_html(), "Run: python backend/seed_eval.py --chat-html"


def test_chat_page_escapes_text(monkeypatch):
    monkeypatch.setattr(seed_eval, "CHAT", [(0, "09:00", "member-a", "<b>hi</b> & bye")])
    page = seed_eval.chat_html()
    assert "&lt;b&gt;hi&lt;/b&gt; &amp; bye" in page and "<b>hi</b>" not in page


def test_refuses_other_boards(tmp_path):
    for protected in seed_eval.PROTECTED:
        with pytest.raises(SystemExit):
            seed_eval.build(protected, today=TODAY)


def test_rebuild_resets_changes(tmp_path):
    db = tmp_path / "board_eval.db"
    seed_eval.build(db, today=TODAY)
    conn = app.connect(db)
    conn.execute("DELETE FROM gpu_bookings")
    conn.commit()
    conn.close()
    seed_eval.build(db, today=TODAY)
    conn = app.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM gpu_bookings").fetchone()[0] == len(seed_eval.BOOKINGS)
    conn.close()


def test_session_warning():
    assert seed_eval.session_warning(datetime(2026, 12, 16, 14, 0)) is None
    assert "09:00-22:00" in seed_eval.session_warning(datetime(2026, 12, 16, 23, 0))
    assert seed_eval.session_warning(datetime(2026, 12, 16, 8, 30)) is not None


def test_serve_starts_the_app_with_evaluation_settings(tmp_path, monkeypatch):
    for name in ("BOARD_DB_PATH", "BOARD_LOCAL_GPUS", "BOARD_ESTIMATE_BACKLOG"):
        monkeypatch.setenv(name, "unchanged")
    seen = {}

    class FakeApp:
        def run(self, **kwargs):
            seen["run"] = kwargs

    def fake_create_app(db_path):
        import os
        seen["db"] = db_path
        seen["env"] = {n: os.environ[n] for n in ("BOARD_DB_PATH", "BOARD_LOCAL_GPUS", "BOARD_ESTIMATE_BACKLOG")}
        return FakeApp()

    db = tmp_path / "board_eval.db"
    seed_eval.serve(db, port=5099, create_app=fake_create_app)
    assert seen["db"] == db
    assert seen["env"] == {"BOARD_DB_PATH": str(db), "BOARD_LOCAL_GPUS": "0", "BOARD_ESTIMATE_BACKLOG": "0"}
    assert seen["run"] == {"host": "127.0.0.1", "port": 5099, "debug": False}


def test_main_rebuilds_before_serving(tmp_path):
    db = tmp_path / "board_eval.db"
    calls = []

    def fake_serve(path, port):
        conn = app.connect(path)  # the board is already built when the server starts
        calls.append((path, port, conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]))
        conn.close()

    seed_eval.main(["--db", str(db), "--serve", "--port", "5099"], serve_fn=fake_serve)
    assert calls == [(db.resolve(), 5099, len(seed_eval.TASKS))]


def test_main_without_serve_only_rebuilds(tmp_path):
    def fail(*args):
        raise AssertionError("should not serve")

    seed_eval.main(["--db", str(tmp_path / "board_eval.db")], serve_fn=fail)
    assert (tmp_path / "board_eval.db").exists()
