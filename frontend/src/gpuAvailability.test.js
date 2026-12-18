// Run with: npm test (from frontend/).
import assert from "node:assert/strict";
import { test } from "node:test";
import { dropVerdict, gpuBands } from "./gpuAvailability.js";
import { bookingMinutesFor, suggestSlot } from "./gpuState.js";

const WEEK = "2026-12-21"; // a Monday
const NOW = "2026-12-21T08:10";
const gpus = [
  { id: "g0", name: "lab / GPU 0", active: true, memoryGb: 24 },
  { id: "g1", name: "lab / GPU 1", active: true, memoryGb: 8 },
  { id: "g2", name: "lab / GPU 2", active: false, memoryGb: 80 },
];
const booking = (id, gpuId, startAt, endAt, taskId = null, status = "planned") => ({
  id, gpuId, gpuName: gpus.find((g) => g.id === gpuId).name, taskId, status,
  startAt: `2026-12-${startAt}`, endAt: `2026-12-${endAt}`,
});
const train = { id: "t", needsGpu: true, gpuHours: 4 };
const short = (bands) => bands.map((b) => [b.from.slice(8), b.to.slice(8), b.state]);

test("bands start now and follow the bookings of active GPUs", () => {
  const bookings = [
    booking("a", "g0", "21T12:00", "21T18:00"),
    booking("b", "g1", "21T14:00", "21T16:00"),
    booking("c", "g0", "22T00:00", "23T00:00", null, "done"),
  ];
  assert.deepEqual(short(gpuBands({ gpus, bookings }, null, WEEK, NOW)), [
    ["21T08:00", "21T12:00", "free"],
    ["21T12:00", "21T14:00", "partial"],
    ["21T14:00", "21T16:00", "busy"],
    ["21T16:00", "21T18:00", "partial"],
    ["21T18:00", "28T00:00", "free"],
  ]);
  assert.deepEqual(gpuBands({ gpus, bookings: [] }, null, "2026-12-14", NOW), []); // a past week
});

test("bands for a task count only the GPUs it can use, and how many at once", () => {
  const bookings = [booking("a", "g0", "21T12:00", "21T18:00")];
  const states = (task) => gpuBands({ gpus, bookings }, { ...train, ...task }, WEEK, NOW).map((b) => b.state);
  assert.deepEqual(states({}), ["free", "partial", "free"]);
  assert.deepEqual(states({ gpuMemoryGb: 16 }), ["free", "busy", "free"]);
  assert.deepEqual(states({ gpuCount: 2 }), ["free", "busy", "free"]);
  assert.deepEqual(states({ gpuMemoryGb: 48 }), ["busy"]);
});

test("a drop is fine when the whole run fits on one GPU", () => {
  const schedule = {
    gpus,
    bookings: [booking("a", "g0", "21T12:00", "21T18:00"), booking("b", "g1", "21T09:00", "21T13:00")],
  };
  const ok = (start, end) => dropVerdict(schedule, train, `2026-12-${start}`, `2026-12-${end}`, NOW).ok;
  assert.equal(ok("21T13:00", "21T17:00"), true); // GPU 1
  assert.equal(ok("21T10:00", "21T14:00"), false); // each GPU is only free for a part of it
  assert.equal(ok("21T10:00", "21T18:00"), true); // a longer plan has room at 13:00
  assert.equal(ok("21T04:00", "21T08:00"), false); // past
});

test("a task with bookings is checked where they would move", () => {
  const task = { ...train, plannedStart: "2026-12-21T10:00", plannedEnd: "2026-12-21T14:00" };
  const schedule = {
    gpus,
    bookings: [booking("own", "g0", "21T10:00", "21T14:00", "t"), booking("x", "g0", "21T15:00", "21T18:00")],
  };
  assert.equal(dropVerdict(schedule, task, "2026-12-21T11:00", "2026-12-21T15:00", NOW).ok, true); // over itself
  assert.match(dropVerdict(schedule, task, "2026-12-21T12:00", "2026-12-21T16:00", NOW).text, /GPU 0 is booked/);
  assert.match(dropVerdict(schedule, task, "2026-12-21T07:00", "2026-12-21T11:00", NOW).text, /past/);
});

test("a booking the task did not cover lines up with the new start", () => {
  const task = { ...train, plannedStart: "2026-12-23T00:00", plannedEnd: "2026-12-24T00:00" };
  const schedule = {
    gpus,
    bookings: [booking("own", "g0", "22T08:00", "22T14:00", "t"), booking("x", "g0", "25T10:00", "25T12:00")],
  };
  assert.equal(dropVerdict(schedule, task, "2026-12-26T00:00", "2026-12-27T00:00", NOW).ok, true);
  assert.equal(dropVerdict(schedule, task, "2026-12-25T06:00", "2026-12-26T06:00", NOW).ok, false);
  assert.match(dropVerdict(schedule, task, "2026-12-26T00:00", "2026-12-26T04:00", NOW).text, /Too short/);
});

test("a suggested booking starts at the task's planned time when it is free", () => {
  const now = new Date(2026, 11, 21, 8, 10);
  const task = { ...train, plannedStart: "2026-12-22T09:00", plannedEnd: "2026-12-22T13:00" };
  assert.deepEqual(suggestSlot(task, { gpus, bookings: [] }, 120, now),
    { gpuId: "g0", startAt: "2026-12-22T09:00", endAt: "2026-12-22T13:00" });
  assert.equal(suggestSlot(train, { gpus, bookings: [] }, 120, now).startAt, "2026-12-21T08:30"); // not scheduled
});

test("a run on two GPUs gets the same time on both", () => {
  const now = new Date(2026, 11, 21, 8, 10);
  const task = { ...train, gpuHours: 8, gpuCount: 2, plannedStart: "2026-12-22T09:00", plannedEnd: "2026-12-22T13:00" };
  assert.equal(bookingMinutesFor(task, 120), 240);
  const first = booking("own", "g0", "22T09:00", "22T13:00", "t");
  assert.deepEqual(suggestSlot({ ...task, bookedGpuHours: 4 }, { gpus, bookings: [first] }, 120, now),
    { gpuId: "g1", startAt: "2026-12-22T09:00", endAt: "2026-12-22T13:00" });
});
