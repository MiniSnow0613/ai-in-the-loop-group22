// Run with: npm test (from frontend/). Uses Node's built-in test runner.
import assert from "node:assert/strict";
import { test } from "node:test";
import { addMinutes, formatDuration, formatPlanned, minutesBetween, parseTimeStr } from "./dates.js";

test("times move by minutes across days", () => {
  assert.equal(addMinutes("2026-11-23T23:30", 60), "2026-11-24T00:30");
  assert.equal(addMinutes("2026-11-24T00:30", -60), "2026-11-23T23:30");
  assert.equal(minutesBetween("2026-11-23T09:00", "2026-11-25T18:30"), 2 * 1440 + 9 * 60 + 30);
  assert.equal(parseTimeStr("2026-11-23").getHours(), 0); // a plain date is 00:00
});

test("planned ranges read naturally", () => {
  assert.equal(formatPlanned("2026-11-24T09:00", "2026-11-24T13:30"), "Nov 24, 09:00–13:30");
  assert.equal(formatPlanned("2026-11-24T00:00", "2026-11-25T00:00"), "Nov 24, 00:00–24:00"); // a whole day
  assert.equal(formatPlanned("2026-11-24T09:00", "2026-11-26T18:00"), "Nov 24 09:00 – Nov 26 18:00");
});

test("durations", () => {
  assert.equal(formatDuration(90), "1.5 h");
  assert.equal(formatDuration(24 * 60), "1 d");
  assert.equal(formatDuration(57 * 60), "2 d 9 h");
});
