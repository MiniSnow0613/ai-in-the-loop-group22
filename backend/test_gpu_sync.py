"""A task's planned time and its GPU bookings stay in step (gpu.cover_task,
gpu.follow_task): booking stretches the task, moving the task moves its
planned bookings, and when one side can't follow nothing is saved.

conftest.py fixes "now" at 2026-11-01 08:00, before every time used here.
"""
import pytest

from app import create_app


@pytest.fixture
def client(tmp_path):
    return create_app(tmp_path / "board.db", gpu_detector=lambda: []).test_client()


def add(client, title, prerequisites=()):
    resp = client.post("/api/tasks", json={"title": title, "prerequisites": list(prerequisites)})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["createdId"]


def patch(client, task_id, **body):
    return client.patch(f"/api/tasks/{task_id}", json=body)


def task(client, task_id):
    return next(t for t in client.get("/api/board").get_json()["tasks"] if t["id"] == task_id)


def times(client, task_id):
    t = task(client, task_id)
    return t["plannedStart"], t["plannedEnd"]


def book(client, task_id, start, end, gpu_id="gpu-0"):
    return client.post("/api/gpu-bookings", json={"gpuId": gpu_id, "taskId": task_id,
                                                  "startAt": f"2026-11-{start}", "endAt": f"2026-11-{end}"})


def bookings(client, task_id=None):
    return sorted(
        (b["startAt"], b["endAt"], b["status"])
        for b in client.get("/api/gpus").get_json()["bookings"]
        if task_id is None or b["taskId"] == task_id
    )


def scheduled(client, title, start, end, member="member-a", prerequisites=()):
    tid = add(client, title, prerequisites)
    resp = patch(client, tid, assigneeId=member, plannedStart=f"2026-11-{start}", plannedEnd=f"2026-11-{end}")
    assert resp.status_code == 200, resp.get_json()
    return tid


# ---------- booking -> task ----------

def test_a_booking_inside_the_planned_time_changes_nothing(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    resp = book(client, tid, "23T10:00", "23T14:00")
    assert resp.status_code == 200 and resp.get_json()["taskNotice"] is None
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T18:00")


def test_a_booking_outside_the_planned_time_stretches_the_task(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    resp = book(client, tid, "23T16:00", "24T02:00")
    assert resp.status_code == 200
    assert "now runs 2026-11-23 09:00 – 2026-11-24 02:00" in resp.get_json()["taskNotice"]
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-24T02:00")
    # The board in the response already shows it.
    board_task = next(t for t in resp.get_json()["board"]["tasks"] if t["id"] == tid)
    assert board_task["plannedEnd"] == "2026-11-24T02:00"


def test_a_task_pool_task_with_an_owner_gets_the_booking_time_on_the_half_hour_grid(client):
    tid = add(client, "Train")
    patch(client, tid, assigneeId="member-b")
    assert book(client, tid, "24T09:15", "24T11:40").status_code == 200
    assert times(client, tid) == ("2026-11-24T09:00", "2026-11-24T12:00")
    assert task(client, tid)["scheduled"] is True


def test_a_task_pool_task_without_an_owner_stays_in_the_pool(client):
    tid = add(client, "Train")
    assert book(client, tid, "24T09:00", "24T12:00").status_code == 200
    assert times(client, tid) == (None, None)


def test_a_booking_the_task_could_not_follow_is_not_saved(client):
    data = scheduled(client, "Data", "23T09:00", "23T18:00")
    train = scheduled(client, "Train", "23T18:00", "24T06:00", prerequisites=[data])
    # Booking at 17:00 would make Train start before Data ends.
    resp = book(client, train, "23T17:00", "23T20:00")
    assert resp.status_code == 409
    body = resp.get_json()
    assert body["code"] == "schedule_conflict" and body["error"].startswith("Not saved.")
    assert "starts at 2026-11-23 17:00" in body["error"]
    assert bookings(client) == [] and times(client, train) == ("2026-11-23T18:00", "2026-11-24T06:00")


def move(client, booking, start, end):
    return client.patch(f"/api/gpu-bookings/{booking}",
                        json={"startAt": f"2026-11-{start}", "endAt": f"2026-11-{end}"})


def test_moving_a_booking_moves_the_task_along(client):
    tid = scheduled(client, "Train", "23T09:00", "23T13:00")
    booking = book(client, tid, "23T09:00", "23T13:00").get_json()["bookingId"]
    resp = move(client, booking, "25T08:00", "25T12:00")
    assert resp.status_code == 200 and resp.get_json()["taskNotice"]
    assert times(client, tid) == ("2026-11-25T08:00", "2026-11-25T12:00")
    # Moving it to another GPU at the same time changes nothing.
    client.post("/api/gpus", json={"name": "GPU 1"})
    gpu1 = next(g["id"] for g in client.get("/api/gpus").get_json()["gpus"] if g["name"] == "GPU 1")
    resp = client.patch(f"/api/gpu-bookings/{booking}", json={"gpuId": gpu1})
    assert resp.status_code == 200 and resp.get_json()["taskNotice"] is None


def test_resizing_a_booking_resizes_the_task(client):
    tid = scheduled(client, "Train", "23T09:00", "23T13:00")
    booking = book(client, tid, "23T09:00", "23T13:00").get_json()["bookingId"]
    assert move(client, booking, "23T09:00", "23T17:00").status_code == 200
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T17:00")
    assert move(client, booking, "23T11:00", "23T15:00").status_code == 200
    assert times(client, tid) == ("2026-11-23T11:00", "2026-11-23T15:00")


def test_work_planned_around_the_run_keeps_its_length(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    booking = book(client, tid, "23T10:00", "23T16:00").get_json()["bookingId"]  # 1 h before, 2 h after
    assert move(client, booking, "24T12:00", "24T18:00").status_code == 200
    assert times(client, tid) == ("2026-11-24T11:00", "2026-11-24T20:00")


def test_moving_one_of_several_bookings_covers_them_all(client):
    tid = scheduled(client, "Train", "23T09:00", "23T15:00")
    book(client, tid, "23T09:00", "23T12:00")
    second = book(client, tid, "23T12:00", "23T15:00").get_json()["bookingId"]
    assert move(client, second, "23T20:00", "23T23:00").status_code == 200
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T23:00")


def test_a_booking_at_a_completely_different_time_moves_the_task_there(client):
    tid = scheduled(client, "Train", "23T09:00", "23T13:00")
    assert book(client, tid, "25T08:00", "25T11:00").status_code == 200
    assert times(client, tid) == ("2026-11-25T08:00", "2026-11-25T12:00")


def test_a_task_that_cannot_follow_stays_when_it_still_covers_the_booking(client):
    train = scheduled(client, "Train", "23T09:00", "23T18:00")
    scheduled(client, "Evaluate", "23T18:00", "23T20:00", prerequisites=[train])
    booking = book(client, train, "23T10:00", "23T12:00").get_json()["bookingId"]
    # Following would end Train after Evaluate starts; its planned time still covers the run.
    resp = move(client, booking, "23T14:00", "23T16:00")
    assert resp.status_code == 200 and resp.get_json()["taskNotice"] is None
    assert times(client, train) == ("2026-11-23T09:00", "2026-11-23T18:00")
    # Outside of it there is no allowed time: nothing is saved.
    resp = move(client, booking, "23T17:00", "23T19:00")
    assert resp.status_code == 409 and resp.get_json()["code"] == "schedule_conflict"
    assert bookings(client, train) == [("2026-11-23T14:00", "2026-11-23T16:00", "planned")]


def test_a_shorter_booking_does_not_shrink_the_task_below_its_gpu_hours(client):
    tid = scheduled(client, "Train", "23T09:00", "23T13:00")
    assert patch(client, tid, gpuHours=4).status_code == 200
    booking = book(client, tid, "23T09:00", "23T13:00").get_json()["bookingId"]
    assert move(client, booking, "23T09:00", "23T11:00").status_code == 200  # the rest is booked later
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T13:00")


# ---------- task -> bookings ----------

def test_moving_a_task_moves_its_planned_bookings(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    book(client, tid, "23T10:00", "23T12:00")
    book(client, tid, "23T13:00", "23T15:00")
    resp = patch(client, tid, plannedStart="2026-11-24T11:00", plannedEnd="2026-11-24T20:00")  # +1 day 2 h
    assert resp.status_code == 200 and resp.get_json()["movedBookings"] == 2
    assert bookings(client, tid) == [("2026-11-24T12:00", "2026-11-24T14:00", "planned"),
                                     ("2026-11-24T15:00", "2026-11-24T17:00", "planned")]


def test_moving_a_task_to_another_member_only_keeps_the_bookings(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    book(client, tid, "23T10:00", "23T12:00")
    resp = patch(client, tid, assigneeId="member-b")
    assert resp.status_code == 200 and resp.get_json()["movedBookings"] == 0
    assert bookings(client, tid) == [("2026-11-23T10:00", "2026-11-23T12:00", "planned")]


def test_a_moved_booking_that_would_overlap_another_one_stops_the_move(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    book(client, tid, "23T10:00", "23T12:00")
    other = client.post("/api/gpu-bookings", json={"gpuId": "gpu-0", "label": "Other lab",
                                                   "startAt": "2026-11-24T11:00", "endAt": "2026-11-24T13:00"})
    assert other.status_code == 200
    resp = patch(client, tid, plannedStart="2026-11-24T09:00", plannedEnd="2026-11-24T18:00")
    assert resp.status_code == 409
    body = resp.get_json()
    assert body["code"] == "overlap" and body["error"].startswith("Not saved. Moving “Train” moves its GPU bookings")
    assert "Other lab" in body["error"]
    # Nothing saved: neither the task nor its booking moved.
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T18:00")
    assert ("2026-11-23T10:00", "2026-11-23T12:00", "planned") in bookings(client, tid)


def test_a_moved_booking_cannot_go_into_the_past(client):
    # The task itself can't move into the past (schedule rule), so its bookings stay too.
    tid = scheduled(client, "Train", "02T09:00", "02T18:00")
    book(client, tid, "02T10:00", "02T12:00")
    resp = patch(client, tid, plannedStart="2026-10-31T09:00", plannedEnd="2026-10-31T18:00")
    assert resp.status_code == 409 and [c["code"] for c in resp.get_json()["conflicts"]] == ["past"]
    assert ("2026-11-02T10:00", "2026-11-02T12:00", "planned") in bookings(client, tid)
    assert times(client, tid) == ("2026-11-02T09:00", "2026-11-02T18:00")


def test_resizing_must_keep_covering_the_bookings(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    book(client, tid, "23T14:00", "23T16:00")
    resp = patch(client, tid, plannedStart="2026-11-23T09:00", plannedEnd="2026-11-23T15:00")
    assert resp.status_code == 409
    body = resp.get_json()
    assert body["code"] == "outside_bookings" and "2026-11-23 14:00–16:00" in body["error"]
    assert times(client, tid) == ("2026-11-23T09:00", "2026-11-23T18:00")
    # A resize that still covers them saves and moves nothing.
    resp = patch(client, tid, plannedStart="2026-11-23T12:00", plannedEnd="2026-11-23T16:00")
    assert resp.status_code == 200 and resp.get_json()["movedBookings"] == 0
    assert bookings(client, tid) == [("2026-11-23T14:00", "2026-11-23T16:00", "planned")]


def test_clearing_the_time_keeps_the_bookings_and_scheduling_again_must_cover_them(client):
    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    book(client, tid, "23T10:00", "23T12:00")
    assert patch(client, tid, plannedStart=None, plannedEnd=None).status_code == 200
    assert bookings(client, tid) == [("2026-11-23T10:00", "2026-11-23T12:00", "planned")]
    resp = patch(client, tid, plannedStart="2026-11-25T09:00", plannedEnd="2026-11-25T18:00")
    assert resp.status_code == 409 and resp.get_json()["code"] == "outside_bookings"
    assert patch(client, tid, plannedStart="2026-11-23T08:00", plannedEnd="2026-11-23T20:00").status_code == 200


def test_finished_bookings_stay_and_running_ones_must_stay_covered(client, monkeypatch):
    from datetime import datetime

    import gpu

    tid = scheduled(client, "Train", "23T09:00", "23T18:00")
    first = book(client, tid, "23T09:00", "23T10:00").get_json()["bookingId"]
    running = book(client, tid, "23T10:00", "23T12:00").get_json()["bookingId"]
    monkeypatch.setattr(gpu, "current_time", lambda: datetime(2026, 11, 23, 10, 30))
    client.patch(f"/api/gpu-bookings/{first}", json={"status": "running"})
    client.patch(f"/api/gpu-bookings/{first}", json={"status": "done"})
    client.patch(f"/api/gpu-bookings/{running}", json={"status": "running"})
    # Moving the task away from the running job is refused.
    resp = patch(client, tid, plannedStart="2026-11-24T09:00", plannedEnd="2026-11-24T18:00")
    assert resp.status_code == 409 and "a running job" in resp.get_json()["error"]
    # Stretching it is fine; nothing moves.
    resp = patch(client, tid, plannedStart="2026-11-23T09:00", plannedEnd="2026-11-23T20:00")
    assert resp.status_code == 200 and resp.get_json()["movedBookings"] == 0
    assert bookings(client, tid) == [("2026-11-23T09:00", "2026-11-23T10:00", "done"),
                                     ("2026-11-23T10:00", "2026-11-23T12:00", "running")]


def misaligned(client, tmp_path, start, end):
    """A task whose stored time doesn't cover its booking (saved before the two were kept in step)."""
    import sqlite3

    tid = scheduled(client, "Train", "18T08:00", "18T14:00")
    assert book(client, tid, "18T08:00", "18T14:00").status_code == 200
    conn = sqlite3.connect(tmp_path / "board.db")
    conn.execute("UPDATE tasks SET planned_start = ?, planned_end = ? WHERE id = ?",
                 (f"2026-11-{start}", f"2026-11-{end}", tid))
    conn.commit()
    conn.close()
    return tid


def test_moving_a_task_that_did_not_cover_its_booking_lines_them_up(client, tmp_path):
    tid = misaligned(client, tmp_path, "19T00:00", "20T00:00")
    # +4 days 4 h: the same shift would put the booking on the 22nd at 12:00, before the task.
    resp = patch(client, tid, plannedStart="2026-11-23T04:00", plannedEnd="2026-11-24T04:00")
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["movedBookings"] == 1
    assert bookings(client, tid) == [("2026-11-23T04:00", "2026-11-23T10:00", "planned")]


def test_a_refused_move_says_where_the_booking_is_now(client, tmp_path):
    tid = misaligned(client, tmp_path, "19T00:00", "19T04:00")  # shorter than its 6 h booking
    resp = patch(client, tid, plannedStart="2026-11-23T04:00", plannedEnd="2026-11-23T08:00")
    assert resp.status_code == 409 and resp.get_json()["code"] == "outside_bookings"
    assert "now 2026-11-18 08:00–14:00" in resp.get_json()["error"]
    assert bookings(client, tid) == [("2026-11-18T08:00", "2026-11-18T14:00", "planned")]
