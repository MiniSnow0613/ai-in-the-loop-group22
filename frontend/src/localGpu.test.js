// Run with: npm test (from frontend/).
import assert from "node:assert/strict";
import { test } from "node:test";
import { formatMb, liveByBoardGpu, liveDetail, liveLabel, liveState, liveSummary, missingFromBoard, shortModel } from "./localGpu.js";

const live = (over = {}) => ({
  index: 0,
  name: "lab / GPU 0",
  model: "NVIDIA GeForce RTX 4090",
  memoryTotalMb: 24564,
  memoryUsedMb: 20100,
  utilization: 97,
  processes: [{ pid: 4242, name: "python.exe", memoryMb: 19800 }],
  busy: true,
  busySince: "2026-12-14T10:00",
  boardGpuId: "gpu-1",
  booking: null,
  ...over,
});

test("short model names", () => {
  assert.equal(shortModel("NVIDIA GeForce RTX 4090"), "RTX 4090");
  assert.equal(shortModel("NVIDIA A100-SXM4-80GB"), "A100-SXM4-80GB");
  assert.equal(shortModel(null), null);
});

test("memory in GB", () => {
  assert.equal(formatMb(24564), "24 GB");
  assert.equal(formatMb(4096), "4 GB");
  assert.equal(formatMb(512), "0.5 GB");
  assert.equal(formatMb(null), null);
});

test("live use compared with the booking that covers now", () => {
  const planned = { label: "Other lab", status: "planned" };
  const running = { label: "Other lab", status: "running" };
  assert.equal(liveState(live()), "unbooked");
  assert.equal(liveState(live({ booking: planned })), "notStarted");
  assert.equal(liveState(live({ booking: running })), "busy");
  assert.equal(liveState(live({ busy: false, booking: running })), "idleRunning");
  assert.equal(liveState(live({ busy: false, booking: planned })), "idle");
  assert.equal(liveState(live({ busy: false })), "idle");
  assert.equal(liveState(undefined), "idle");
});

test("label warns when use and bookings disagree", () => {
  assert.equal(liveLabel(live()), "In use · not booked");
  assert.equal(liveLabel(live({ booking: { label: "x", status: "planned" } })), "In use · booking not started");
  assert.equal(liveLabel(live({ busy: false, booking: { label: "x", status: "running" } })), "Idle · job marked running");
  assert.equal(liveLabel(live({ booking: { label: "x", status: "running" } })), "In use · 97% · 19.6 / 24 GB");
});

test("summary leaves out what nvidia-smi can't read", () => {
  assert.equal(liveSummary(live()), "In use · 97% · 19.6 / 24 GB");
  assert.equal(liveSummary(live({ busy: false, utilization: null, memoryUsedMb: null, memoryTotalMb: 4096 })), "Idle · 4 GB");
});

test("detail lists processes and booking state", () => {
  const text = liveDetail(live());
  assert.match(text, /python\.exe \(PID 4242\) · 19\.3 GB/);
  assert.match(text, /No booking covers this time/);
  assert.match(liveDetail(live({ booking: { taskTitle: "Train policy", status: "running" } })), /Running: Train policy/);
  assert.match(liveDetail(live({ booking: { taskTitle: "Train policy", status: "planned" } })), /press Start job/);
});

test("links to board GPUs and finds missing ones", () => {
  const local = { gpus: [live(), live({ index: 1, name: "lab / GPU 1", boardGpuId: null })] };
  assert.deepEqual([...liveByBoardGpu(local).keys()], ["gpu-1"]);
  assert.deepEqual(missingFromBoard(local).map((g) => g.name), ["lab / GPU 1"]);
  assert.deepEqual(missingFromBoard(null), []);
});
