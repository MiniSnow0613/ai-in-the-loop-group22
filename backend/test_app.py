import sqlite3

import pytest

import seed_demo
from app import DEFAULT_DB_PATH, compute_rows, create_app


def make_client(tmp_path):
    return create_app(tmp_path / "test.db").test_client()


def task(board, task_id):
    return next(t for t in board["tasks"] if t["id"] == task_id)


def ids(refs):
    return [r["id"] for r in refs]


def patch(client, task_id, **body):
    return client.patch(f"/api/tasks/{task_id}", json=body)


# ---------- example board (two cards) ----------

def test_seeds_example_tasks_with_dependency(tmp_path):
    board = make_client(tmp_path).get("/api/board").get_json()
    assert [m["id"] for m in board["members"]] == ["member-a", "member-b"]
    update = task(board, "example-update-dataset")
    train = task(board, "example-train-model")
    assert update["isExample"] and train["isExample"]
    assert update["assigneeId"] is None and train["assigneeId"] is None
    assert ids(train["prerequisites"]) == ["example-update-dataset"]
    assert ids(update["dependents"]) == ["example-train-model"]
    assert train["blocked"] is True and train["pendingCount"] == 1
    assert train["stateText"] == "Waiting for dataset update"


def test_assign_keeps_id_and_waiting_state(tmp_path):
    client = make_client(tmp_path)
    resp = patch(client, "example-train-model", assigneeId="member-b")
    assert resp.status_code == 200
    train = task(resp.get_json(), "example-train-model")
    assert train["assigneeId"] == "member-b"
    assert ids(train["prerequisites"]) == ["example-update-dataset"]
    assert train["stateText"] == "Waiting for dataset update"


def test_cannot_finish_blocked_task(tmp_path):
    assert patch(make_client(tmp_path), "example-train-model", status="done").status_code == 409


def test_completing_dataset_unblocks_training(tmp_path):
    client = make_client(tmp_path)
    patch(client, "example-update-dataset", status="done")
    board = client.get("/api/board").get_json()
    assert task(board, "example-update-dataset")["status"] == "done"
    train = task(board, "example-train-model")
    assert train["blocked"] is False
    assert train["stateText"] == "Ready"
    assert train["prerequisites"][0]["status"] == "done"


def test_state_survives_restart_and_seed_runs_once(tmp_path):
    db = tmp_path / "persist.db"
    patch(create_app(db).test_client(), "example-update-dataset", assigneeId="member-a", status="done")

    board = create_app(db).test_client().get("/api/board").get_json()  # simulate restart
    assert len(board["tasks"]) == 2
    update = task(board, "example-update-dataset")
    assert update["assigneeId"] == "member-a" and update["status"] == "done"
    assert ids(task(board, "example-train-model")["prerequisites"]) == ["example-update-dataset"]


def test_cannot_reopen_task_while_dependent_is_done(tmp_path):
    client = make_client(tmp_path)
    patch(client, "example-update-dataset", status="done")
    patch(client, "example-train-model", status="done")
    assert patch(client, "example-update-dataset", status="todo").status_code == 409
    # Reopening in dependency order works.
    assert patch(client, "example-train-model", status="todo").status_code == 200
    assert patch(client, "example-update-dataset", status="todo").status_code == 200


def test_example_tasks_have_description(tmp_path):
    board = make_client(tmp_path).get("/api/board").get_json()
    for t in board["tasks"]:
        assert t["description"]
        assert t["summary"] is None


def test_rows_follow_dependencies_not_assignment_or_status(tmp_path):
    client = make_client(tmp_path)
    rows = lambda b: {t["id"]: t["row"] for t in b["tasks"]}
    expected = {"example-update-dataset": 1, "example-train-model": 2}

    # Training assigned to B while the dataset task is still in the pool.
    board = patch(client, "example-train-model", assigneeId="member-b").get_json()
    assert rows(board) == expected
    assert task(board, "example-train-model")["stateText"] == "Waiting for dataset update"

    board = patch(client, "example-update-dataset", assigneeId="member-a").get_json()
    assert rows(board) == expected

    board = patch(client, "example-update-dataset", status="done").get_json()
    assert rows(board) == expected
    assert task(board, "example-train-model")["stateText"] == "Ready"


def test_rejects_unknown_member(tmp_path):
    assert patch(make_client(tmp_path), "example-train-model", assigneeId="nobody").status_code == 400


# ---------- upgrading databases from earlier CP2 versions ----------

LEGACY_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE members (id TEXT PRIMARY KEY, name TEXT NOT NULL, position INTEGER NOT NULL);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, is_example INTEGER NOT NULL DEFAULT 0,
    assignee_id TEXT REFERENCES members(id), status TEXT NOT NULL DEFAULT 'todo',
    depends_on TEXT REFERENCES tasks(id), waiting_text TEXT,
    position INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
INSERT INTO meta VALUES ('seeded', '2026-11-15T00:00:00+00:00');
INSERT INTO members VALUES ('member-a', 'Member A', 0), ('member-b', 'Member B', 1);
INSERT INTO tasks VALUES
  ('example-update-dataset', 'Update dataset', 1, 'member-a', 'done', NULL, NULL, 0, 't'),
  ('example-train-model', 'Train model', 1, 'member-b', 'todo', 'example-update-dataset', 'Waiting for dataset update', 1, 't');
"""


def make_legacy_db(path):
    """A database as written by the first CP2 version (depends_on, no description)."""
    conn = sqlite3.connect(path)
    conn.executescript(LEGACY_SCHEMA)
    conn.close()


def test_upgrades_legacy_database(tmp_path):
    db = tmp_path / "legacy.db"
    make_legacy_db(db)

    board = create_app(db).test_client().get("/api/board").get_json()
    assert len(board["tasks"]) == 2  # no example cards re-seeded
    update, train = task(board, "example-update-dataset"), task(board, "example-train-model")
    assert (update["assigneeId"], update["status"]) == ("member-a", "done")
    assert (train["assigneeId"], train["status"]) == ("member-b", "todo")
    assert ids(train["prerequisites"]) == ["example-update-dataset"]
    assert ids(update["dependents"]) == ["example-train-model"]
    assert train["description"]  # description column added and filled
    assert train["stateText"] == "Ready" and train["row"] == 2

    # Restart: still one dependency, nothing duplicated.
    board = create_app(db).test_client().get("/api/board").get_json()
    assert ids(task(board, "example-train-model")["prerequisites"]) == ["example-update-dataset"]
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM task_dependencies").fetchone()[0] == 1
    conn.close()


def test_legacy_migration_runs_only_once(tmp_path):
    db = tmp_path / "legacy.db"
    make_legacy_db(db)
    create_app(db)
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM task_dependencies")  # e.g. removed by a future editor
    conn.commit()
    conn.close()

    board = create_app(db).test_client().get("/api/board").get_json()
    assert task(board, "example-train-model")["prerequisites"] == []


# ---------- multiple prerequisites (demo scenario) ----------

@pytest.fixture
def demo(tmp_path):
    db = tmp_path / "demo.db"
    seed_demo.build(db)
    return create_app(db).test_client()


def test_demo_integration_waits_for_all_prerequisites(demo):
    board = demo.get("/api/board").get_json()
    integ = task(board, "demo-train-act")
    assert integ["assigneeId"] is None
    assert [(p["title"], p["assigneeName"], p["status"]) for p in integ["prerequisites"]] == [
        ("Collect dataset 1: fixed start, noisy trajectory", "Member A", "done"),
        ("Collect dataset 2: random start, clean trajectory", "Member B", "todo"),
        ("Collect dataset 3: random start, noisy trajectory", "Member C", "todo"),
    ]
    assert integ["pendingCount"] == 2 and integ["stateText"] == "Waiting for 2 prerequisites"
    assert patch(demo, "demo-train-act", status="done").status_code == 409

    # The two unfinished datasets can each start on their own.
    for tid in ("demo-dataset-2", "demo-dataset-3"):
        assert task(board, tid)["stateText"] == "Ready"
    assert "demo-train-act" in ids(task(board, "demo-dataset-3")["dependents"])

    board = patch(demo, "demo-dataset-2", status="done").get_json()
    integ = task(board, "demo-train-act")
    assert integ["pendingCount"] == 1
    assert integ["stateText"] == "Waiting for Member C: Collect dataset 3: random start, noisy trajectory"
    assert patch(demo, "demo-train-act", status="done").status_code == 409

    board = patch(demo, "demo-dataset-3", status="done").get_json()
    integ = task(board, "demo-train-act")
    assert integ["blocked"] is False and integ["stateText"] == "Ready"
    # D's pilot GPU run is unrelated and still unfinished.
    assert task(board, "demo-pilot-run")["status"] == "todo"
    assert patch(demo, "demo-train-act", status="done").status_code == 200


def test_demo_rows_use_latest_prerequisite_and_stay_put(demo):
    rows = lambda: {t["id"]: t["row"] for t in demo.get("/api/board").get_json()["tasks"]}
    before = rows()
    assert before["demo-train-act"] == 1 + max(
        before[p] for p in ("demo-dataset-1", "demo-dataset-2", "demo-dataset-3")
    )
    patch(demo, "demo-dataset-2", status="done")
    patch(demo, "demo-train-act", assigneeId="member-d")
    assert rows() == before


def test_reopen_blocked_by_any_done_dependent(demo):
    patch(demo, "demo-dataset-2", status="done")
    patch(demo, "demo-dataset-3", status="done")
    patch(demo, "demo-train-act", status="done")
    resp = patch(demo, "demo-dataset-1", status="todo")
    assert resp.status_code == 409 and "Train ACT policy" in resp.get_json()["error"]


def test_english_waiting_text_and_errors(demo):
    # Prerequisite in the Task Pool: no owner to name.
    board = demo.get("/api/board").get_json()
    assert task(board, "demo-analyze")["stateText"] == "Waiting for “Evaluate policies in Isaac Sim”"
    # Last unfinished prerequisite moved back to the pool: no owner to name.
    patch(demo, "demo-dataset-2", status="done")
    board = patch(demo, "demo-dataset-3", assigneeId=None).get_json()
    assert task(board, "demo-train-act")["stateText"] == (
        "Waiting for “Collect dataset 3: random start, noisy trajectory”")
    patch(demo, "demo-dataset-2", status="todo")

    resp = patch(demo, "demo-train-act", status="done")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == (
        "Cannot complete this task yet. Unfinished prerequisites: "
        "“Collect dataset 2: random start, clean trajectory”, “Collect dataset 3: random start, noisy trajectory”."
    )
    assert patch(demo, "demo-dataset-1", assigneeId="nobody").get_json()["error"] == "Unknown member."


def test_demo_seed_layout_and_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(seed_demo, "now_iso", lambda: "2026-12-14T00:00:00+00:00")
    db = tmp_path / "demo.db"
    seed_demo.build(db)
    client = create_app(db).test_client()
    board = client.get("/api/board").get_json()
    assert [m["name"] for m in board["members"]] == ["Member A", "Member B", "Member C", "Member D"]
    assert len(board["tasks"]) == 13  # no example cards added by init_db
    pool = {t["title"] for t in board["tasks"] if t["assigneeId"] is None}
    assert pool == {"Train ACT policy", "Train Diffusion Policy",
                    "Evaluate policies in Isaac Sim", "Analyze results and propose improvements"}

    # Change things, then reset: same starting point again.
    patch(client, "demo-dataset-2", status="done")
    patch(client, "demo-train-act", assigneeId="member-b")
    seed_demo.build(db)
    # updatedAt is the time of the rebuild, which may be a second later.
    def without_times(b):
        return {**b, "tasks": [{k: v for k, v in t.items() if k != "updatedAt"} for t in b["tasks"]]}

    assert without_times(create_app(db).test_client().get("/api/board").get_json()) == without_times(board)


def test_demo_seed_refuses_main_database():
    with pytest.raises(SystemExit):
        seed_demo.build(DEFAULT_DB_PATH)


# ---------- compute_rows ----------

def test_compute_rows_chain_and_independent():
    prereqs = {"a": [], "b": ["a"], "c": ["b"], "x": [], "y": ["a"]}
    assert compute_rows(prereqs) == {"a": 1, "b": 2, "c": 3, "x": 1, "y": 2}


def test_compute_rows_multiple_prerequisites_use_latest():
    prereqs = {"a": [], "b": ["a"], "c": ["b"], "x": [], "m": ["x", "c", "a"]}
    assert compute_rows(prereqs)["m"] == 4


def test_compute_rows_survives_cycle():
    rows = compute_rows({"a": ["b"], "b": ["a"]})
    assert set(rows) == {"a", "b"} and all(r >= 1 for r in rows.values())


# ---------- manual task creation (POST /api/tasks) ----------

def test_create_task_goes_to_pool_with_prerequisites(tmp_path):
    client = make_client(tmp_path)
    resp = client.post(
        "/api/tasks",
        json={"title": "  Clean   raw data ", "description": "By hand.", "prerequisites": ["example-update-dataset"]},
    )
    assert resp.status_code == 201
    data = resp.get_json()
    new = task(data["board"], data["createdId"])
    assert data["createdId"].startswith("task-")
    assert new["title"] == "Clean raw data"
    assert new["description"] == "By hand."
    assert new["assigneeId"] is None and new["status"] == "todo"
    assert ids(new["prerequisites"]) == ["example-update-dataset"]
    assert new["row"] == 2 and new["blocked"] is True
    # It survives a restart and can be assigned like any other card.
    assert patch(client, data["createdId"], assigneeId="member-a").status_code == 200
    again = create_app(tmp_path / "test.db").test_client().get("/api/board").get_json()
    assert task(again, data["createdId"])["assigneeId"] == "member-a"


def test_create_task_without_prerequisites(tmp_path):
    client = make_client(tmp_path)
    resp = client.post("/api/tasks", json={"title": "Write report"})
    assert resp.status_code == 201
    data = resp.get_json()
    new = task(data["board"], data["createdId"])
    assert new["prerequisites"] == [] and new["row"] == 1 and new["description"] is None


@pytest.mark.parametrize(
    "body, status",
    [
        ({}, 400),
        ({"title": "   "}, 400),
        ({"title": "A", "description": 5}, 400),
        ({"title": "A", "prerequisites": "example-update-dataset"}, 400),
        ({"title": "A", "prerequisites": ["nope"]}, 422),
    ],
)
def test_create_task_rejects_bad_input_and_keeps_board(tmp_path, body, status):
    client = make_client(tmp_path)
    before = client.get("/api/board").get_json()
    resp = client.post("/api/tasks", json=body)
    assert resp.status_code == status
    assert resp.get_json()["error"]
    assert client.get("/api/board").get_json() == before


# ---------- editing a task (PATCH title / description / prerequisites) ----------

def test_edit_title_description_and_prerequisites(tmp_path):
    client = make_client(tmp_path)
    new_id = client.post("/api/tasks", json={"title": "Write report"}).get_json()["createdId"]
    resp = patch(
        client,
        new_id,
        title="  Write   final report ",
        description="Summarise results.",
        prerequisites=["example-train-model"],
    )
    assert resp.status_code == 200
    t = task(resp.get_json(), new_id)
    assert t["title"] == "Write final report"
    assert t["description"] == "Summarise results."
    assert ids(t["prerequisites"]) == ["example-train-model"]
    assert t["row"] == 3
    assert new_id in ids(task(resp.get_json(), "example-train-model")["dependents"])

    # Clearing description and prerequisites.
    t = task(patch(client, new_id, description="", prerequisites=[]).get_json(), new_id)
    assert t["description"] is None and t["prerequisites"] == [] and t["row"] == 1


@pytest.mark.parametrize(
    "body, status",
    [
        ({"title": "  "}, 400),
        ({"description": 3}, 400),
        ({"prerequisites": "x"}, 400),
        ({"prerequisites": ["nope"]}, 422),
        ({"prerequisites": ["example-update-dataset"]}, 422),  # itself
    ],
)
def test_edit_rejects_bad_input(tmp_path, body, status):
    client = make_client(tmp_path)
    before = client.get("/api/board").get_json()
    resp = patch(client, "example-update-dataset", **body)
    assert resp.status_code == status
    assert client.get("/api/board").get_json() == before


def test_edit_rejects_circular_dependency(tmp_path):
    client = make_client(tmp_path)
    # train depends on update; making update depend on train would loop.
    resp = patch(client, "example-update-dataset", prerequisites=["example-train-model"])
    assert resp.status_code == 422
    assert "Circular" in resp.get_json()["error"]


def test_completed_task_cannot_get_unfinished_prerequisite(tmp_path):
    client = make_client(tmp_path)
    new_id = client.post("/api/tasks", json={"title": "Side task"}).get_json()["createdId"]
    assert patch(client, new_id, status="done").status_code == 200
    resp = patch(client, new_id, prerequisites=["example-train-model"])
    assert resp.status_code == 409
    assert task(client.get("/api/board").get_json(), new_id)["prerequisites"] == []


# ---------- deleting a task ----------

def test_delete_task_unlinks_dependents(tmp_path):
    client = make_client(tmp_path)
    resp = client.delete("/api/tasks/example-update-dataset")
    assert resp.status_code == 200
    board = resp.get_json()
    assert all(t["id"] != "example-update-dataset" for t in board["tasks"])
    train = task(board, "example-train-model")
    assert train["prerequisites"] == [] and train["blocked"] is False and train["row"] == 1
    assert client.delete("/api/tasks/example-update-dataset").status_code == 404


def test_delete_task_removes_its_gpu_booking(tmp_path):
    client = make_client(tmp_path)
    gpu_id = client.get("/api/gpus").get_json()["gpus"][0]["id"]
    resp = client.post(
        "/api/gpu-bookings",
        json={"gpuId": gpu_id, "taskId": "example-update-dataset", "startAt": "2026-11-16T10:00", "endAt": "2026-11-16T12:00"},
    )
    assert resp.status_code == 200, resp.get_json()
    assert client.delete("/api/tasks/example-update-dataset").status_code == 200
    assert client.get("/api/gpus").get_json()["bookings"] == []


# ---------- linkBlocks: the Dependency Graph's lookup of the save rules ----------

def link_board(tmp_path):
    """update -> train -> evaluate, plus a completed task with no prerequisites."""
    client = make_client(tmp_path)
    ev = client.post("/api/tasks", json={"title": "Evaluate", "prerequisites": ["example-train-model"]})
    done = client.post("/api/tasks", json={"title": "Finished"})
    ev_id, done_id = ev.get_json()["createdId"], done.get_json()["createdId"]
    assert patch(client, done_id, status="done").status_code == 200
    return client, ev_id, done_id


def test_link_blocks_list_what_saving_would_refuse(tmp_path):
    client, ev_id, done_id = link_board(tmp_path)
    board = client.get("/api/board").get_json()
    blocks = {t["id"]: t["linkBlocks"] for t in board["tasks"]}
    update, train = "example-update-dataset", "example-train-model"

    assert set(blocks[ev_id]) == {ev_id, train}  # update is a shortcut, done task is fine
    assert "itself" in blocks[ev_id][ev_id]
    assert "already depends" in blocks[ev_id][train]
    assert set(blocks[update]) == {update, train, ev_id}
    assert "Circular dependency" in blocks[update][ev_id]
    assert set(blocks[done_id]) == {done_id, update, train, ev_id}
    assert "completed" in blocks[done_id][update]

    # Every refusal except "already linked" is exactly what PATCH rejects.
    for t in board["tasks"]:
        for cand, reason in blocks[t["id"]].items():
            if "already depends" in reason:
                continue
            prereqs = [p["id"] for p in t["prerequisites"]] + [cand]
            resp = patch(client, t["id"], prerequisites=prereqs)
            assert resp.status_code in (409, 422)
            assert resp.get_json()["error"] == reason


def test_link_blocks_leave_out_allowed_links(tmp_path):
    client, ev_id, done_id = link_board(tmp_path)
    resp = patch(client, ev_id, prerequisites=["example-train-model", "example-update-dataset", done_id])
    assert resp.status_code == 200
