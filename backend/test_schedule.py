"""schedule.py: pure time rules for the hour-based Timeline (no database)."""
import copy
from datetime import date, datetime

import pytest

import schedule
from schedule import ScheduleError, board_issues, check_change, parse_date, parse_range, parse_time, store_range


def t(text):
    """'11-24 09:00' -> '2026-11-24T09:00'."""
    day, clock = text.split()
    return f"2026-{day}T{clock}"


def task(tid, title, start=None, end=None, prereqs=(), member=None, status="todo"):
    return {"id": tid, "title": title, "status": status, "assignee_id": member,
            "planned_start": t(start) if start else None, "planned_end": t(end) if end else None,
            "prerequisites": list(prereqs)}


@pytest.fixture
def board():
    """data -> train -> eval chain; report overlaps data for Member A."""
    tasks = [
        task("data", "Update dataset", "11-23 09:00", "11-24 18:00", member="member-a"),
        task("train", "Train model", "11-25 09:00", "11-27 18:00", ["data"], member="member-b"),
        task("eval", "Evaluate model", None, None, ["train"]),
        task("report", "Write report", "11-24 09:00", "11-25 12:00", member="member-a"),
        task("idea", "Unscheduled idea"),
    ]
    return {x["id"]: x for x in tasks}


def codes(issues):
    return sorted(i["code"] for i in issues)


# ---------- time input ----------

def test_parse_date_accepts_iso_and_empty():
    assert parse_date("2026-11-23") == date(2026, 11, 23)
    assert parse_date(" 2026-11-23 ") == date(2026, 11, 23)
    assert parse_date(None) is None and parse_date("") is None


@pytest.mark.parametrize("bad", ["2026/11/23", "20261123", "2026-W48-1", "23-11-2026", "2026-02-30", "soon", 20261123])
def test_parse_date_rejects_other_formats(bad):
    with pytest.raises(ScheduleError):
        parse_date(bad)


def test_parse_time_accepts_half_hours_and_plain_dates():
    assert parse_time("2026-11-23T09:30") == datetime(2026, 11, 23, 9, 30)
    assert parse_time(" 2026-11-23T00:00 ") == datetime(2026, 11, 23)
    # A plain date is the start of that day, or as an end the end of that day.
    assert parse_time("2026-11-23") == datetime(2026, 11, 23)
    assert parse_time("2026-11-23", end=True) == datetime(2026, 11, 24)
    assert parse_time(None) is None and parse_time("") is None


@pytest.mark.parametrize("bad", ["2026-11-23T09:15", "2026-11-23T25:00", "2026-11-23 09:00", "2026-11-23T9:00",
                                 "2026-11-23T09:00:00", "2026-02-30T09:00", "soon", 20261123])
def test_parse_time_rejects_other_formats(bad):
    with pytest.raises(ScheduleError):
        parse_time(bad)


def test_parse_range_rules():
    assert parse_range(t("11-23 09:00"), t("11-23 09:30")) == (datetime(2026, 11, 23, 9), datetime(2026, 11, 23, 9, 30))
    assert parse_range("2026-11-23", "2026-11-23") == (datetime(2026, 11, 23), datetime(2026, 11, 24))  # one whole day
    assert parse_range(None, None) == (None, None)
    assert store_range(t("11-23 09:00"), t("11-23 18:00")) == (t("11-23 09:00"), t("11-23 18:00"))
    with pytest.raises(ScheduleError, match="both"):
        parse_range(t("11-23 09:00"), None)
    with pytest.raises(ScheduleError, match="after the planned start"):
        parse_range(t("11-23 09:00"), t("11-23 09:00"))  # zero length
    with pytest.raises(ScheduleError, match="after the planned start"):
        parse_range(t("11-24 09:00"), t("11-23 18:00"))


# ---------- the task's own times (drag-and-drop or time edit) ----------

def test_start_must_not_be_before_prerequisite_end(board):
    early = check_change(board, "train", planned_start=t("11-24 17:00"), planned_end=t("11-26 18:00"))
    assert not early["ok"]
    [err] = early["errors"]
    assert err["code"] == "starts_before_prerequisite_ends"
    assert err["taskId"] == "train" and err["relatedIds"] == ["data"]
    assert "Start it at 2026-11-24 18:00 or later" in err["message"]

    # Starting right when the prerequisite ends is fine, also on the same day.
    same_time = check_change(board, "train", planned_start=t("11-24 18:00"), planned_end=t("11-26 18:00"))
    assert same_time["ok"] and same_time["errors"] == []


def test_every_unfinished_prerequisite_is_checked(board):
    result = check_change(board, "eval", planned_start=t("11-26 09:00"), planned_end=t("11-28 18:00"),
                          prerequisites=["train", "data"])
    assert not result["ok"]
    assert [e["relatedIds"] for e in result["errors"]] == [["train"]]  # data ends 11-24 18:00: fine


def test_clearing_times_is_always_allowed(board):
    result = check_change(board, "data", planned_start=None, planned_end=None)
    assert result["ok"]
    # The scheduled dependent is told its prerequisite has no time now.
    assert [(w["code"], w["taskId"]) for w in result["warnings"]] == [("prerequisite_unscheduled", "train")]


def test_unscheduled_prerequisite_is_only_a_warning(board):
    result = check_change(board, "idea", planned_start=t("11-30 09:00"), planned_end=t("11-30 12:00"),
                          prerequisites=["eval"])
    assert result["ok"]
    assert codes(result["warnings"]) == ["prerequisite_unscheduled"]


# ---------- dependency edits ----------

def test_adding_a_prerequisite_is_checked_against_existing_times(board):
    result = check_change(board, "report", prerequisites=["train"])  # report 11-24, train ends 11-27
    assert not result["ok"]
    assert result["errors"][0]["code"] == "starts_before_prerequisite_ends"

    assert check_change(board, "report", prerequisites=["data"])["ok"] is False  # report starts before data ends
    assert check_change(board, "report", prerequisites=[])["ok"] is True


@pytest.mark.parametrize("prereqs, message", [(["nope"], "Unknown prerequisite"), (["report"], "its own prerequisite")])
def test_invalid_prerequisite_lists_are_rejected(board, prereqs, message):
    with pytest.raises(ScheduleError, match=message):
        check_change(board, "report", prerequisites=prereqs)


# ---------- upstream time changes ----------

def test_moving_a_prerequisite_later_reports_broken_dependents(board):
    result = check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-25 10:00"))
    assert not result["ok"]
    [err] = result["errors"]
    assert err["code"] == "ends_after_dependent_starts"
    assert err["taskId"] == "train" and err["relatedIds"] == ["data"]
    assert "Move “Train model” later first" in err["message"]
    # Nothing is rescheduled.
    assert board["train"]["planned_start"] == t("11-25 09:00")
    # Ending exactly when the dependent starts is fine.
    assert check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-25 09:00"))["ok"]


def test_moving_a_prerequisite_earlier_is_fine(board):
    assert check_change(board, "data", planned_start=t("11-20 09:00"), planned_end=t("11-21 18:00"))["ok"]


def test_scheduling_an_unscheduled_prerequisite_checks_its_dependents(board):
    board["eval"].update(planned_start=t("12-01 09:00"), planned_end=t("12-02 18:00"))
    board["idea"]["prerequisites"] = []
    board["eval"]["prerequisites"] = ["train", "idea"]
    result = check_change(board, "idea", planned_start=t("11-30 09:00"), planned_end=t("12-01 12:00"))
    assert [(e["code"], e["taskId"]) for e in result["errors"]] == [("ends_after_dependent_starts", "eval")]


# ---------- completed tasks ----------

def test_completed_prerequisite_no_longer_constrains(board):
    board["data"]["status"] = "done"
    assert check_change(board, "train", planned_start=t("11-23 09:00"), planned_end=t("11-24 18:00"))["ok"]


def test_completed_dependent_is_not_broken_by_upstream_moves(board):
    board["train"]["status"] = "done"
    assert check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-30 18:00"))["ok"]


def test_completed_task_is_not_checked_against_its_prerequisites(board):
    board["train"]["status"] = "done"
    assert check_change(board, "train", planned_start=t("11-20 09:00"), planned_end=t("11-20 12:00"))["ok"]


# ---------- same-member overlaps: warnings only ----------

def test_overlap_with_same_member_is_a_warning(board):
    result = check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-24 12:00"))
    assert result["ok"]
    [w] = result["warnings"]
    assert w["code"] == "member_overlap" and w["relatedIds"] == ["report"]
    assert "2026-11-24 09:00 to 2026-11-24 12:00" in w["message"]
    # Back to back is not an overlap.
    assert check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-24 09:00"))["warnings"] == []


def test_reassigning_can_create_or_remove_overlaps(board):
    # report ends 11-25 12:00, train starts 11-25 09:00
    assert codes(check_change(board, "train", assignee_id="member-a")["warnings"]) == ["member_overlap"]
    board["train"]["planned_start"] = t("11-25 12:00")
    assert check_change(board, "train", assignee_id="member-a")["warnings"] == []
    assert check_change(board, "report", assignee_id="member-c")["warnings"] == []


@pytest.mark.parametrize("change", [{"assignee_id": None}, {"planned_start": None, "planned_end": None}])
def test_no_overlap_without_member_or_times(board, change):
    assert check_change(board, "report", **change)["warnings"] == []


def test_completed_tasks_do_not_overlap(board):
    board["report"]["status"] = "done"
    assert check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-24 18:00"))["warnings"] == []


# ---------- general ----------

def test_check_change_never_modifies_the_board(board):
    before = copy.deepcopy(board)
    check_change(board, "data", planned_start=t("11-23 09:00"), planned_end=t("11-30 18:00"),
                 prerequisites=["idea"], assignee_id="member-b")
    assert board == before


def test_unknown_task_is_rejected(board):
    with pytest.raises(ScheduleError, match="Unknown task"):
        check_change(board, "missing", planned_start=t("11-23 09:00"), planned_end=t("11-23 10:00"))


def test_keep_leaves_fields_alone(board):
    changed = schedule.apply_change(board, "train", planned_end=t("11-28 12:00"))
    assert changed["train"]["planned_start"] == t("11-25 09:00") and changed["train"]["prerequisites"] == ["data"]
    assert changed["train"]["planned_end"] == t("11-28 12:00")


def test_board_issues_reports_stored_conflicts_and_overlaps(board):
    # Stored data can conflict, e.g. after a completed prerequisite is reopened.
    board["train"]["planned_start"] = t("11-24 12:00")
    issues = board_issues(board)
    assert codes(issues["train"]) == ["starts_before_prerequisite_ends"]
    assert codes(issues["data"]) == ["member_overlap"] and codes(issues["report"]) == ["member_overlap"]
    assert codes(issues["eval"]) == [] and issues["idea"] == []  # eval itself is unscheduled


def test_old_date_only_values_still_read_as_whole_days(board):
    # Rows from the day-based Timeline are migrated, but plain dates are still understood.
    board["data"].update(planned_start="2026-11-23", planned_end="2026-11-24")  # ends 11-25 00:00
    assert codes(board_issues(board)["train"]) == []  # train starts 11-25 09:00
    board["train"]["planned_start"] = "2026-11-24"
    assert codes(board_issues(board)["train"]) == ["starts_before_prerequisite_ends"]


# ---------- range length and work hours ----------

def test_planned_range_has_a_maximum_length():
    assert parse_range("2026-01-01T00:00", "2027-01-02T00:00")  # 366 days
    with pytest.raises(ScheduleError, match="at most 366 days"):
        parse_range("2026-01-01T00:00", "2027-01-02T00:30")


@pytest.mark.parametrize("raw, expected", [(6, 6.0), (2.5, 2.5), ("4", 4.0), (0.333, 0.33), (None, None), ("", None)])
def test_work_hours_value_accepts_positive_numbers(raw, expected):
    assert schedule.work_hours_value(raw) == expected


@pytest.mark.parametrize("raw", [0, -1, 1001, True, "lots", float("nan"), [3]])
def test_work_hours_value_rejects_others(raw):
    with pytest.raises(ScheduleError):
        schedule.work_hours_value(raw)


# ---------- no planning in the past ----------

NOW = datetime(2026, 11, 24, 10, 10)


def test_new_start_before_now_is_an_error(board):
    result = check_change(board, "idea", planned_start=t("11-24 09:00"), planned_end=t("11-24 12:00"), now=NOW)
    assert not result["ok"] and codes(result["errors"]) == ["past"]
    assert "2026-11-24 10:10" in result["errors"][0]["message"]
    ok = check_change(board, "idea", planned_start=t("11-24 10:30"), planned_end=t("11-24 12:00"), now=NOW)
    assert codes(ok["errors"]) == []


def test_a_started_task_can_still_get_a_later_end(board):
    # "report" started 11-24 09:00 (before now); only its end changes.
    result = check_change(board, "report", planned_start=t("11-24 09:00"), planned_end=t("11-25 18:00"), now=NOW)
    assert "past" not in codes(result["errors"])
    early = check_change(board, "report", planned_start=t("11-24 09:00"), planned_end=t("11-24 10:00"), now=NOW)
    assert codes(early["errors"]) == ["past"]


def test_clearing_times_and_other_changes_ignore_now(board):
    assert "past" not in codes(check_change(board, "data", planned_start=None, planned_end=None, now=NOW)["errors"])
    assert "past" not in codes(check_change(board, "data", assignee_id="member-b", now=NOW)["errors"])
    # Without `now` (pure rule checks) the past is not checked.
    assert check_change(board, "idea", planned_start=t("11-01 09:00"), planned_end=t("11-01 12:00"))["ok"]
