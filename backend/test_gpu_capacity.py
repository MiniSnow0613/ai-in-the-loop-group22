"""GPU resources on the Timeline: independent tasks that can't share the GPUs
in the same days must be planned one after another (schedule.py), and GPU
needs the board's GPUs can't meet are flagged."""
import pytest

from app import create_app
from schedule import ScheduleError, board_issues, check_change, gpu_count_value, gpu_memory_value


def task(tid, start=None, end=None, hours=None, count=None, memory=None, prereqs=(), status="todo", done=0):
    return {"id": tid, "title": tid.capitalize(), "status": status, "assignee_id": None,
            "planned_start": start, "planned_end": end, "prerequisites": list(prereqs),
            "needs_gpu": hours is not None, "gpu_hours": hours, "gpu_count": count,
            "gpu_memory_gb": memory, "gpu_done_hours": done}


def board(*tasks):
    return {t["id"]: t for t in tasks}


def gpus(*memory, bookings=()):
    return {"gpus": [{"id": f"g{i}", "memory_gb": m} for i, m in enumerate(memory)], "bookings": list(bookings)}


def codes(issues):
    return sorted(i["code"] for i in issues)


ONE_GPU = gpus(24)


# ---------- independent tasks competing for the same GPUs ----------

def test_two_independent_tasks_that_fit_alone_but_not_together():
    # 2 days on one GPU = 48 h; 30 h + 30 h does not fit.
    b = board(task("a", "2026-12-14", "2026-12-15", 30), task("b", "2026-12-14", "2026-12-15", 30))
    issues = board_issues(b, ONE_GPU)
    for tid, other in (("a", "b"), ("b", "a")):
        assert codes(issues[tid]) == ["gpu_capacity"]
        assert issues[tid][0]["severity"] == "error"
        assert issues[tid][0]["relatedIds"] == [other]
    message = issues["a"][0]["message"]
    assert "60 h" in message and "48 h" in message
    assert "one after another" in message and "start “A” at 2026-12-16 00:00 or later" in message


def test_planning_them_one_after_another_clears_the_conflict():
    b = board(task("a", "2026-12-14", "2026-12-15", 30), task("b", "2026-12-16", "2026-12-17", 30))
    assert all(v == [] for v in board_issues(b, ONE_GPU).values())


def test_enough_gpus_lets_them_run_at_the_same_time():
    b = board(task("a", "2026-12-14", "2026-12-15", 30), task("b", "2026-12-14", "2026-12-15", 30))
    assert all(v == [] for v in board_issues(b, gpus(24, 24)).values())


def test_a_short_task_inside_a_long_one_is_checked_over_the_shorter_range():
    # The long task alone fits in 5 days; with the short one inside, days 2-3 are short.
    long_task = task("long", "2026-12-14", "2026-12-18", 100)
    short = task("short", "2026-12-15", "2026-12-16", 30)
    issues = board_issues(board(long_task, short), ONE_GPU)
    assert codes(issues["long"]) == codes(issues["short"]) == ["gpu_capacity"]
    assert "from 2026-12-14 00:00 to 2026-12-19 00:00" in issues["short"][0]["message"]


def test_bookings_of_other_work_take_gpu_time_away():
    other = {"gpu_id": "g0", "task_id": None, "start_at": "2026-12-14T00:00", "end_at": "2026-12-14T20:00"}
    b = board(task("a", "2026-12-14", "2026-12-15", 30))
    issue = board_issues(b, gpus(24, bookings=[other]))["a"][0]
    assert issue["code"] == "gpu_capacity" and "20 h already booked by other work" in issue["message"]
    # The task's own bookings are part of its hours, not extra.
    own = dict(other, task_id="a")
    assert board_issues(b, gpus(24, bookings=[own]))["a"] == []


def test_finished_gpu_work_no_longer_counts():
    b = board(task("a", "2026-12-14", "2026-12-15", 30, done=20), task("b", "2026-12-14", "2026-12-15", 30))
    assert all(v == [] for v in board_issues(b, ONE_GPU).values())


def test_completed_and_unscheduled_and_non_gpu_tasks_are_ignored():
    b = board(task("a", "2026-12-14", "2026-12-15", 40),
              task("done", "2026-12-14", "2026-12-15", 40, status="done"),
              task("pool", None, None, 40),
              task("no_gpu", "2026-12-14", "2026-12-15"))
    assert all(v == [] for v in board_issues(b, ONE_GPU).values())


def test_big_memory_tasks_only_count_big_gpus():
    # Two GPUs, but only one has 40 GB: two 40 GB tasks must share it.
    res = gpus(80, 8)
    b = board(task("a", "2026-12-14", "2026-12-14", 20, memory=40), task("b", "2026-12-14", "2026-12-14", 20, memory=40))
    issue = board_issues(b, res)["a"][0]
    assert issue["code"] == "gpu_capacity" and "1 active GPU with at least 40 GB" in issue["message"]
    # A task that fits anywhere can use the small GPU.
    b = board(task("a", "2026-12-14", "2026-12-14", 20, memory=40), task("b", "2026-12-14", "2026-12-14", 20))
    assert all(v == [] for v in board_issues(b, res).values())


def test_without_resources_no_gpu_rules_run():
    b = board(task("a", "2026-12-14", "2026-12-15", 30), task("b", "2026-12-14", "2026-12-15", 30))
    assert all(v == [] for v in board_issues(b).values())


# ---------- one task's own needs ----------

def test_run_must_fit_in_its_own_days():
    b = board(task("a", "2026-12-14", "2026-12-14", 30))
    issues = board_issues(b, gpus(24, 24))  # enough GPUs in total, but the run uses one
    assert codes(issues["a"]) == ["gpu_run_too_long"]
    assert "takes at least 30 h, but it is planned for 24 h" in issues["a"][0]["message"]
    # With 2 GPUs at once it takes 15 h.
    b = board(task("a", "2026-12-14", "2026-12-14", 30, count=2))
    assert board_issues(b, gpus(24, 24))["a"] == []


def test_needs_the_board_cannot_meet_are_warnings():
    small = board(task("a", None, None, 10, memory=40))
    issue = board_issues(small, gpus(4, 8))["a"][0]
    assert (issue["code"], issue["severity"]) == ("gpu_memory_too_small", "warning")
    assert "largest active GPU has 8 GB" in issue["message"]
    many = board(task("a", "2026-12-14", "2026-12-14", 10, count=4))
    assert codes(board_issues(many, gpus(24, 24))["a"]) == ["gpu_count_too_high"]
    # GPUs of unknown size are not assumed too small.
    assert board_issues(small, gpus(None))["a"] == []


def test_moving_a_task_into_busy_days_is_an_error_for_that_change():
    b = board(task("a", "2026-12-14", "2026-12-15", 30), task("b", "2026-12-16", "2026-12-17", 30))
    # Overlapping by one day still fits: 14th-16th has 72 h for 60 h of work.
    assert check_change(b, "b", planned_start="2026-12-15", planned_end="2026-12-16", resources=ONE_GPU)["ok"]
    result = check_change(b, "b", planned_start="2026-12-14", planned_end="2026-12-15", resources=ONE_GPU)
    assert not result["ok"] and codes(result["errors"]) == ["gpu_capacity"]
    assert "start “B” at 2026-12-16 00:00 or later" in result["errors"][0]["message"]
    raised = check_change(b, "b", gpu={"gpu_hours": 80}, resources=ONE_GPU)
    assert codes(raised["errors"]) == ["gpu_run_too_long"]


@pytest.mark.parametrize("value, expected", [(None, None), ("", None), (2, 2), ("4", 4), (2.0, 2)])
def test_gpu_need_values(value, expected):
    assert gpu_count_value(value) == expected
    assert gpu_memory_value(value) == expected


@pytest.mark.parametrize("bad", [0, 1.5, "x", True, 65])
def test_bad_gpu_counts(bad):
    with pytest.raises(ScheduleError):
        gpu_count_value(bad)


# ---------- through the API ----------

@pytest.fixture
def client(tmp_path):
    c = create_app(tmp_path / "board.db").test_client()
    c.patch("/api/gpus/gpu-0", json={"memoryGb": 24})
    return c


def add(client, title, start, end, hours):
    tid = client.post("/api/tasks", json={"title": title}).get_json()["createdId"]
    assert client.patch(f"/api/tasks/{tid}", json={"gpuHours": hours}).status_code == 200
    r = client.patch(f"/api/tasks/{tid}", json={"plannedStart": start, "plannedEnd": end})
    return tid, r


def board_task(client, tid):
    return next(t for t in client.get("/api/board").get_json()["tasks"] if t["id"] == tid)


def test_api_refuses_dates_that_need_more_gpu_time_than_there_is(client):
    a, r = add(client, "Train A", "2026-12-14", "2026-12-15", 30)
    assert r.status_code == 200
    b, r = add(client, "Train B", "2026-12-14", "2026-12-15", 30)
    assert r.status_code == 409
    body = r.get_json()
    assert body["code"] == "schedule_conflict" and body["conflicts"][0]["code"] == "gpu_capacity"
    assert board_task(client, b)["plannedStart"] is None  # nothing saved
    # One after another is fine.
    r = client.patch(f"/api/tasks/{b}", json={"plannedStart": "2026-12-16", "plannedEnd": "2026-12-17"})
    assert r.status_code == 200


def test_api_saves_new_gpu_needs_and_reports_the_conflict(client):
    a, _ = add(client, "Train A", "2026-12-14", "2026-12-15", 20)
    b, r = add(client, "Train B", "2026-12-14", "2026-12-15", 20)
    assert r.status_code == 200
    r = client.patch(f"/api/tasks/{b}", json={"gpuHours": 40})  # the estimate grew: saved, but flagged
    assert r.status_code == 200
    assert [w["code"] for w in r.get_json()["warnings"]] == ["gpu_capacity"]
    assert board_task(client, a)["scheduleIssues"][0]["code"] == "gpu_capacity"


def test_api_gpu_count_and_memory(client):
    a, _ = add(client, "Train A", "2026-12-14", "2026-12-14", 10)
    r = client.patch(f"/api/tasks/{a}", json={"gpuCount": 2, "gpuMemoryGb": 48})
    assert r.status_code == 200
    t = board_task(client, a)
    assert (t["gpuCount"], t["gpuMemoryGb"]) == (2, 48)
    assert [i["code"] for i in t["scheduleIssues"]] == ["gpu_memory_too_small"]
    r = client.patch(f"/api/tasks/{a}", json={"gpuCount": 0})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_gpu_need"
    client.patch(f"/api/tasks/{a}", json={"gpuCount": None, "gpuMemoryGb": None})
    assert board_task(client, a)["scheduleIssues"] == []


def test_api_deactivating_a_gpu_shows_the_conflict_on_the_board(client):
    client.post("/api/gpus", json={"name": "GPU 1", "memoryGb": 24})
    a, _ = add(client, "Train A", "2026-12-14", "2026-12-15", 30)
    b, r = add(client, "Train B", "2026-12-14", "2026-12-15", 30)
    assert r.status_code == 200  # two GPUs: both fit
    assert client.patch("/api/gpus/gpu-0", json={"active": False}).status_code == 200
    assert board_task(client, a)["scheduleIssues"][0]["code"] == "gpu_capacity"


def test_gpu_time_is_counted_in_hours_within_a_day():
    # 09:00-19:00 is 10 h on one GPU: 6 h + 6 h don't fit, but back to back they do.
    same = board(task("a", "2026-12-14T09:00", "2026-12-14T19:00", 6),
                 task("b", "2026-12-14T09:00", "2026-12-14T19:00", 6))
    assert codes(board_issues(same, ONE_GPU)["a"]) == ["gpu_capacity"]
    one_after_another = board(task("a", "2026-12-14T09:00", "2026-12-14T15:00", 6),
                              task("b", "2026-12-14T15:00", "2026-12-14T21:00", 6))
    assert board_issues(one_after_another, ONE_GPU) == {"a": [], "b": []}
    # A 6 h run planned for 4 h is too long for its own time.
    short = board(task("a", "2026-12-14T09:00", "2026-12-14T13:00", 6))
    assert codes(board_issues(short, ONE_GPU)["a"]) == ["gpu_run_too_long"]
