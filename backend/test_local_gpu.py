"""The server machine's own GPUs: nvidia-smi parsing, live use, and the
hardware line the AI estimate prompts get. No test runs the real nvidia-smi."""
import subprocess
from datetime import datetime, timedelta

import pytest

import ai_suggest
import gpu
from app import create_app

GPU_LIST = (
    "0, GPU-aaa, NVIDIA GeForce RTX 4090, 24564, 20100, 97\n"
    "1, GPU-bbb, NVIDIA GeForce RTX 4090, 24564, 300, 0\n"
    "2, GPU-ccc, NVIDIA GeForce RTX 2050, 4096, [N/A], [N/A]\n"
)
APPS = "GPU-aaa, 4242, C:\\Users\\lab\\miniconda3\\python.exe, 19800\n"


def fake_run(gpu_list=GPU_LIST, apps=APPS, apps_fail=False):
    def run(cmd, **kwargs):
        if any(a.startswith("--query-compute-apps") for a in cmd):
            if apps_fail:
                raise subprocess.CalledProcessError(1, cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=apps)
        return subprocess.CompletedProcess(cmd, 0, stdout=gpu_list)
    return run


@pytest.fixture
def smi(monkeypatch):
    monkeypatch.setattr(gpu.shutil, "which", lambda name: "nvidia-smi")


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 14, 10, 0)

    def __call__(self):
        return self.t


def monitor_with(gpus, clock=None):
    return gpu.LocalGpuMonitor(query=lambda: [dict(g, processes=list(g["processes"])) for g in gpus],
                               clock=clock or Clock(), host="lab")


def local(index, busy=False, mem_mb=24564, model="NVIDIA GeForce RTX 4090"):
    return {
        "index": index, "uuid": f"GPU-{index}", "model": model, "memoryTotalMb": mem_mb,
        "memoryUsedMb": 20000 if busy else 0, "utilization": 95 if busy else 0,
        "processes": [{"pid": 7, "name": "python.exe", "memoryMb": 20000}] if busy else [],
    }


# ---------- nvidia-smi parsing ----------

def test_query_parses_gpus_and_processes(smi):
    gpus = gpu.query_local_gpus(run=fake_run())
    assert [g["model"] for g in gpus] == ["NVIDIA GeForce RTX 4090"] * 2 + ["NVIDIA GeForce RTX 2050"]
    assert gpus[0]["memoryTotalMb"] == 24564 and gpus[0]["memoryUsedMb"] == 20100
    assert gpus[0]["utilization"] == 97
    # Only the program's file name, never the full path.
    assert gpus[0]["processes"] == [{"pid": 4242, "name": "python.exe", "memoryMb": 19800}]
    assert gpus[1]["processes"] == []
    # [N/A] (common on Windows laptops) becomes None instead of an error.
    assert gpus[2]["memoryUsedMb"] is None and gpus[2]["utilization"] is None


def test_query_keeps_gpus_when_process_list_fails(smi):
    gpus = gpu.query_local_gpus(run=fake_run(apps_fail=True))
    assert len(gpus) == 3 and all(g["processes"] == [] for g in gpus)


def test_query_without_nvidia_smi(monkeypatch):
    monkeypatch.setattr(gpu.shutil, "which", lambda name: None)
    with pytest.raises(gpu.GpuError) as e:
        gpu.query_local_gpus(run=fake_run())
    assert e.value.extra["code"] == "no_nvidia_smi"


def test_detect_returns_model(monkeypatch):
    monkeypatch.setattr(gpu, "query_local_gpus",
                        lambda: [local(0), local(1, mem_mb=4096, model="NVIDIA GeForce RTX 2050")])
    monkeypatch.setattr(gpu.socket, "gethostname", lambda: "lab")
    assert gpu.detect_local_gpus() == [
        ("lab / GPU 0", 24, "NVIDIA GeForce RTX 4090"),
        ("lab / GPU 1", 4, "NVIDIA GeForce RTX 2050"),
    ]


# ---------- live use ----------

def test_busy_rule():
    assert gpu.is_busy(local(0, busy=True))
    assert not gpu.is_busy(local(0))
    assert gpu.is_busy({**local(0), "utilization": 40})  # working without a listed process
    assert not gpu.is_busy({**local(0), "utilization": None})


def test_monitor_remembers_busy_since_and_caches():
    clock = Clock()
    state = {"busy": True}
    calls = []

    def query():
        calls.append(1)
        return [local(0, busy=state["busy"])]

    m = gpu.LocalGpuMonitor(query=query, clock=clock, host="lab")
    first = m.snapshot()
    assert first["gpus"][0]["name"] == "lab / GPU 0"
    assert first["gpus"][0]["busySince"] == "2026-12-14T10:00"
    assert m.snapshot() is first and len(calls) == 1  # cached

    clock.t += timedelta(minutes=5)
    assert m.snapshot()["gpus"][0]["busySince"] == "2026-12-14T10:00"  # still the first sighting

    state["busy"] = False
    clock.t += timedelta(minutes=5)
    assert m.snapshot()["gpus"][0]["busySince"] is None

    state["busy"] = True
    clock.t += timedelta(minutes=5)
    assert m.snapshot()["gpus"][0]["busySince"] == "2026-12-14T10:15"  # a new run


def test_monitor_reports_unavailable():
    m = gpu.LocalGpuMonitor(query=gpu.no_local_gpus, host="lab")
    snap = m.snapshot()
    assert snap["available"] is False and snap["gpus"] == [] and snap["code"] == "disabled"


def test_local_endpoint_links_board_gpu_and_current_booking(tmp_path):
    now = datetime.now().replace(second=0, microsecond=0)
    clock = Clock()
    clock.t = now
    m = monitor_with([local(0, busy=True), local(1)], clock)
    c = create_app(tmp_path / "l.db", gpu_monitor=m,
                   gpu_detector=lambda: [("lab / GPU 0", 24, "NVIDIA GeForce RTX 4090")]).test_client()
    c.post("/api/gpus/detect")
    board_gpu = next(g for g in c.get("/api/gpus").get_json()["gpus"] if g["name"] == "lab / GPU 0")

    body = c.get("/api/gpus/local").get_json()
    assert body["available"] is True and body["host"] == "lab"
    g0, g1 = body["gpus"]
    assert g0["busy"] is True and g0["boardGpuId"] == board_gpu["id"] and g0["booking"] is None
    assert "uuid" not in g0
    assert g1["boardGpuId"] is None  # not on the board yet

    fmt = gpu.TIME_FORMAT
    c.post("/api/gpu-bookings", json={
        "gpuId": board_gpu["id"], "label": "Other lab",
        "startAt": (now - timedelta(hours=1)).strftime(fmt), "endAt": (now + timedelta(hours=1)).strftime(fmt),
    })
    g0 = c.get("/api/gpus/local").get_json()["gpus"][0]
    assert g0["booking"]["label"] == "Other lab"


def test_local_endpoint_never_creates_bookings(tmp_path):
    m = monitor_with([local(0, busy=True)])
    c = create_app(tmp_path / "n.db", gpu_monitor=m).test_client()
    c.get("/api/gpus/local")
    assert c.get("/api/gpus").get_json()["bookings"] == []


# ---------- detect: model and refresh ----------

def test_detect_stores_model_and_refreshes_existing(tmp_path):
    found = [("lab / GPU 0", 24, "NVIDIA GeForce RTX 4090")]
    c = create_app(tmp_path / "d.db", gpu_detector=lambda: list(found)).test_client()
    body = c.post("/api/gpus/detect").get_json()
    assert body["added"] == ["lab / GPU 0"] and body["updated"] == []
    g = next(g for g in body["schedule"]["gpus"] if g["name"] == "lab / GPU 0")
    assert g["model"] == "NVIDIA GeForce RTX 4090" and g["memoryGb"] == 24

    c.patch(f"/api/gpus/{g['id']}", json={"memoryGb": 12})
    body = c.post("/api/gpus/detect").get_json()
    assert body["added"] == [] and body["updated"] == ["lab / GPU 0"]
    g = next(x for x in body["schedule"]["gpus"] if x["id"] == g["id"])
    assert g["memoryGb"] == 24
    assert c.post("/api/gpus/detect").get_json()["updated"] == []  # nothing changed


def test_detect_replaces_the_untouched_placeholder(tmp_path):
    found = [("lab / GPU 0", 24, "RTX 4090"), ("lab / GPU 1", 24, "RTX 4090")]
    c = create_app(tmp_path / "p.db", gpu_detector=lambda: found).test_client()
    body = c.post("/api/gpus/detect").get_json()
    assert body["added"] == ["lab / GPU 0", "lab / GPU 1"]
    gpus = body["schedule"]["gpus"]
    assert [g["name"] for g in gpus] == ["lab / GPU 0", "lab / GPU 1"]
    assert gpus[0]["id"] == gpu.DEFAULT_GPU[0] and gpus[0]["model"] == "RTX 4090"


def test_detect_keeps_a_placeholder_that_is_in_use(tmp_path):
    c = create_app(tmp_path / "k.db", gpu_detector=lambda: [("lab / GPU 0", 24, "RTX 4090")]).test_client()
    c.post("/api/gpu-bookings", json={"gpuId": gpu.DEFAULT_GPU[0], "label": "Other lab",
                                      "startAt": "2026-12-20T10:00", "endAt": "2026-12-20T12:00"})
    names = [g["name"] for g in c.post("/api/gpus/detect").get_json()["schedule"]["gpus"]]
    assert names == ["GPU 0", "lab / GPU 0"]


# ---------- hardware line for the AI prompts ----------

def test_hardware_summary_from_board(tmp_path):
    found = [("lab / GPU 0", 24, "RTX 4090"), ("lab / GPU 1", 24, "RTX 4090"), ("lab / GPU 2", 80, "A100")]
    app = create_app(tmp_path / "h.db", gpu_detector=lambda: found)
    c = app.test_client()
    c.post("/api/gpus/detect")  # the first one takes the placeholder "GPU 0"'s place
    from app import connect
    conn = connect(app.config["DB_PATH"])
    try:
        assert gpu.hardware_summary(conn) == (
            "3 GPUs booked on the team board: 2 × RTX 4090 (24 GB memory each); 1 × A100 (80 GB memory)"
        )
    finally:
        conn.close()


def test_hardware_summary_falls_back_to_this_machine(tmp_path):
    # A fresh board only has the placeholder "GPU 0" (no model, no memory).
    app = create_app(tmp_path / "f.db")
    from app import connect
    conn = connect(app.config["DB_PATH"])
    try:
        assert gpu.hardware_summary(conn) == "1 GPU booked on the team board: 1 × unknown model (memory unknown)"
        m = monitor_with([local(0, mem_mb=4096, model="NVIDIA GeForce RTX 2050")])
        assert gpu.hardware_summary(conn, m) == (
            "1 GPU on the server machine: 1 × NVIDIA GeForce RTX 2050 (4 GB memory)"
        )
        off = gpu.LocalGpuMonitor(query=gpu.no_local_gpus)
        assert "unknown model" in gpu.hardware_summary(conn, off)
    finally:
        conn.close()


def test_prompts_carry_the_team_gpus():
    hw = "1 GPU on the server machine: 1 × NVIDIA GeForce RTX 2050 (4 GB memory)"
    est = ai_suggest.build_estimate_messages("Train", "20 epochs", hw)
    assert est[1]["content"].endswith(f"Team GPUs: {hw}")
    assert "Team GPUs: unknown" in ai_suggest.build_estimate_messages("Train", "")[1]["content"]
    batch = ai_suggest.build_messages("Train a model", [], [], hw)
    assert f"Team GPUs: {hw}" in batch[1]["content"]
    assert "Team GPUs" in ai_suggest.GPU_RULES


class RecordingSuggester:
    model = "fake"
    provider_name = "Fake"

    def __init__(self):
        self.hardware = []

    def configured(self):
        return True

    def status(self):
        return {"configured": True, "provider": "fake", "providerName": "Fake", "model": "fake",
                "keyEnv": None, "providers": []}

    def suggest(self, description, existing_tasks, members=None, hardware=None):
        self.hardware.append(hardware)
        return {"tasks": [{"id": "T1", "title": "Train", "description": "", "prerequisites": []}], "reply": None}

    def estimate_task(self, title, description, hardware=None):
        self.hardware.append(hardware)
        return {"gpu": {"needed": True, "hours": 4, "reason": "fits", "source": "ai"}, "work": None}


def test_estimate_and_suggest_get_the_hardware(tmp_path):
    fake = RecordingSuggester()
    m = monitor_with([local(0, mem_mb=4096, model="NVIDIA GeForce RTX 2050")])
    c = create_app(tmp_path / "e.db", suggester=fake, gpu_monitor=m,
                   gpu_estimate_runner=lambda job: job()).test_client()
    expected = "1 GPU on the server machine: 1 × NVIDIA GeForce RTX 2050 (4 GB memory)"

    assert c.post("/api/suggestions", json={"description": "train a policy"}).status_code == 200
    assert fake.hardware[-1] == expected

    task_id = c.get("/api/board").get_json()["tasks"][0]["id"]
    assert c.post(f"/api/tasks/{task_id}/estimate", json={}).status_code in (200, 202)
    assert fake.hardware[-1] == expected


# ---------- only this machine's GPUs when it has any ----------

def test_schedule_shows_only_local_gpus_when_the_machine_has_some(tmp_path):
    m = monitor_with([local(0), local(1)])
    app = create_app(tmp_path / "s.db", gpu_monitor=m)
    from app import connect
    conn = connect(app.config["DB_PATH"])
    try:
        conn.execute("INSERT INTO gpus (id, name, memory_gb, active, position) "
                     "VALUES ('lab-0', 'lab-server / GPU 0', 24, 1, 5)")
        conn.commit()
        assert gpu.sync_local_gpus(conn, m) == ["lab / GPU 0", "lab / GPU 1"]
        assert gpu.sync_local_gpus(conn, m) == []  # already there
    finally:
        conn.close()
    c = app.test_client()
    c.post("/api/gpu-bookings", json={"gpuId": "lab-0", "label": "Other lab",
                                      "startAt": "2026-12-20T10:00", "endAt": "2026-12-20T12:00"})
    body = c.get("/api/gpus").get_json()
    assert [g["name"] for g in body["gpus"]] == ["lab / GPU 0", "lab / GPU 1"]
    assert body["bookings"] == []  # the booking on the lab server is not shown
    with app.app_context():
        conn = connect(app.config["DB_PATH"])
        try:
            assert "lab-0" not in {g["id"] for g in gpu.schedule_resources(conn)["gpus"]}
            assert gpu.schedule_resources(conn)["bookings"] == []
        finally:
            conn.close()


def test_schedule_keeps_the_default_gpus_without_local_gpus(tmp_path):
    m = gpu.LocalGpuMonitor(query=gpu.no_local_gpus, host="lab")
    app = create_app(tmp_path / "o.db", gpu_monitor=m)
    from app import connect
    conn = connect(app.config["DB_PATH"])
    try:
        conn.execute("INSERT INTO gpus (id, name, memory_gb, active, position) "
                     "VALUES ('lab-0', 'lab-server / GPU 0', 24, 1, 5)")
        conn.commit()
        assert gpu.sync_local_gpus(conn, m) == []
    finally:
        conn.close()
    names = [g["name"] for g in app.test_client().get("/api/gpus").get_json()["gpus"]]
    assert names == ["GPU 0", "lab-server / GPU 0"]
