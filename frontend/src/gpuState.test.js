// Run with: npm test (from frontend/).
import assert from "node:assert/strict";
import { test } from "node:test";
import { earliestEnd, earliestStart, pastProblem, toTimeString } from "./gpuState.js";

const now = new Date(2026, 11, 18, 14, 10);

test("new bookings start from the next half hour", () => {
  assert.equal(toTimeString(earliestStart(now)), "2026-12-18T14:30");
  assert.equal(toTimeString(earliestStart(new Date(2026, 11, 18, 14, 30))), "2026-12-18T14:30");
});

test("an end time is always later than now", () => {
  assert.equal(toTimeString(earliestEnd(now)), "2026-12-18T14:30");
  assert.equal(toTimeString(earliestEnd(new Date(2026, 11, 18, 14, 30))), "2026-12-18T15:00");
});

test("times before now can't be booked", () => {
  assert.match(pastProblem("2026-12-18T14:00", "2026-12-18T16:00", { now }), /Starts in the past/);
  assert.match(pastProblem("2026-12-17T09:00", "2026-12-17T10:00", { now }), /Starts in the past/);
  assert.equal(pastProblem("2026-12-18T14:10", "2026-12-18T16:00", { now }), null); // this minute is fine
  assert.equal(pastProblem("2026-12-18T14:30", "2026-12-18T16:00", { now }), null);
});

test("keeping a passed start is fine, but the end must be later than now", () => {
  const keep = { now, startChanged: false };
  assert.equal(pastProblem("2026-12-18T12:00", "2026-12-18T15:00", keep), null); // e.g. a running job
  assert.match(pastProblem("2026-12-18T12:00", "2026-12-18T14:00", keep), /Ends in the past/);
});
