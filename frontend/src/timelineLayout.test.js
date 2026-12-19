// Run with: npm test (from frontend/). Uses Node's built-in test runner.
import assert from "node:assert/strict";
import { test } from "node:test";
import { DAYS, layoutMember, overlapGroups, overlaps, PAGE_ROWS } from "./timelineLayout.js";

const WEEK = "2026-11-23"; // Monday; most layout tests use a 7-day range

/** "11-23 09:00" -> "2026-11-23T09:00". */
const t = (s) => (s ? `2026-${s.replace(" ", "T")}` : s);
const task = (id, start, end) => ({ id, plannedStart: t(start), plannedEnd: t(end) });

/** id -> [colStart, colSpan, slots] for compact assertions. */
function columns(tasks, week = WEEK) {
  const { items, slots } = layoutMember(tasks, week, 7);
  return Object.fromEntries(items.map((i) => [i.task.id, [i.colStart, i.colSpan, slots]]));
}

const rows = (tasks) =>
  Object.fromEntries(layoutMember(tasks, WEEK, 7).items.map((i) => [i.task.id, [i.rowStart, i.rowEnd]]));

test("end-exclusive times: back to back is not an overlap", () => {
  assert.equal(overlaps(task("a", "11-27 09:00", "11-27 13:00"), task("b", "11-27 13:00", "11-27 18:00")), false);
  assert.equal(overlaps(task("a", "11-27 09:00", "11-27 13:30"), task("b", "11-27 13:00", "11-27 18:00")), true);
});

test("rows are half hours from Monday 00:00", () => {
  // Monday 09:00 is row 18 (1-based 19); 2 days later 18:00 is row 2*48+36.
  assert.deepEqual(rows([task("a", "11-23 09:00", "11-25 18:00")]).a, [19, 133]);
  assert.equal(PAGE_ROWS, DAYS * 48);
});

test("a short task is drawn at its real time, and lanes follow the real time", () => {
  const r = rows([task("short", "11-24 09:00", "11-24 10:00"), task("half", "11-24 12:00", "11-24 12:30")]);
  assert.deepEqual(r.short, [67, 69]);
  assert.deepEqual(r.half, [73, 74]);
  // 10:00-12:00 starts when 09:00-10:00 ends: no overlap, so both get the full width.
  const cols = columns([task("short", "11-24 09:00", "11-24 10:00"), task("next", "11-24 10:00", "11-24 12:00")]);
  assert.deepEqual([cols.short, cols.next], [[1, 1, 1], [1, 1, 1]]);
});

test("a task that overlaps nothing gets the full width", () => {
  const cols = columns([
    task("build-api", "11-23 09:00", "11-25 18:00"),
    task("integrate", "11-27 09:00", "11-28 18:00"),
    task("gpu-tests", "11-28 09:00", "11-29 18:00"),
  ]);
  // 2 slots: the lone task spans both, the overlapping pair gets one each, side by side.
  assert.deepEqual(cols["build-api"], [1, 2, 2]);
  assert.deepEqual(cols.integrate, [1, 1, 2]);
  assert.deepEqual(cols["gpu-tests"], [2, 1, 2]);
});

test("non-overlapping tasks each use the full width", () => {
  const cols = columns([
    task("a", "11-23 00:00", "11-25 00:00"),
    task("b", "11-25 00:00", "11-26 00:00"),
    task("c", "11-26 09:00", "11-29 18:00"),
  ]);
  for (const id of ["a", "b", "c"]) assert.deepEqual(cols[id], [1, 1, 1]);
});

test("indirect chain: A-B and B-C form one group even though A and C do not overlap", () => {
  const tasks = [
    task("A", "11-23 00:00", "11-25 00:00"),
    task("B", "11-24 00:00", "11-27 00:00"),
    task("C", "11-26 00:00", "11-28 00:00"),
  ];
  assert.equal(overlaps(tasks[0], tasks[2]), false);
  const { items } = layoutMember(tasks, WEEK, 7);
  assert.equal(new Set(items.map((i) => i.group)).size, 1);
  const cols = columns(tasks);
  // Two lanes are enough: C reuses A's lane because A ends before C starts.
  assert.deepEqual(cols.A, [1, 1, 2]);
  assert.deepEqual(cols.B, [2, 1, 2]);
  assert.deepEqual(cols.C, [1, 1, 2]);
});

test("overlapGroups joins cards through chains", () => {
  const groups = overlapGroups([
    { id: "a", rowStart: 0, rowEnd: 10 },
    { id: "b", rowStart: 5, rowEnd: 20 },
    { id: "c", rowStart: 20, rowEnd: 30 },
  ]);
  assert.deepEqual(groups.map((g) => g.map((c) => c.id)), [["a", "b"], ["c"]]);
});

test("groups with different lane counts share one grid (least common multiple)", () => {
  const cols = columns([
    task("pair1", "11-23 09:00", "11-23 18:00"),
    task("pair2", "11-23 09:00", "11-23 18:00"),
    task("tri1", "11-26 09:00", "11-26 18:00"),
    task("tri2", "11-26 09:00", "11-26 18:00"),
    task("tri3", "11-26 09:00", "11-26 18:00"),
  ]);
  // slots = lcm(2, 3) = 6: the pair gets halves, the triple gets thirds.
  assert.deepEqual([cols.pair1, cols.pair2], [[1, 3, 6], [4, 3, 6]]);
  assert.deepEqual([cols.tri1, cols.tri2, cols.tri3], [[1, 2, 6], [3, 2, 6], [5, 2, 6]]);
});

test("lane assignment is deterministic, whatever the input order", () => {
  const tasks = [
    task("b", "11-24 09:00", "11-25 18:00"),
    task("a", "11-24 09:00", "11-25 18:00"),
    task("long", "11-24 09:00", "11-28 18:00"),
  ];
  const first = columns(tasks);
  const reversed = columns([...tasks].reverse());
  assert.deepEqual(first, reversed);
  // Same start: the longer card first, then by id.
  assert.deepEqual([first.long[0], first.a[0], first.b[0]], [1, 2, 3]);
});

test("rows clip at the week edges", () => {
  const { items } = layoutMember(
    [task("spans", "11-20 09:00", "11-24 00:00"), task("next", "11-29 12:00", "12-02 18:00")],
    WEEK,
    7
  );
  const byId = Object.fromEntries(items.map((i) => [i.task.id, i]));
  assert.deepEqual([byId.spans.rowStart, byId.spans.rowEnd, byId.spans.continuesBefore], [1, 49, true]);
  assert.deepEqual([byId.next.rowStart, byId.next.rowEnd, byId.next.continuesAfter], [313, 337, true]);
});

test("a short task at the end of the week stays inside it", () => {
  const r = rows([task("late", "11-29 23:00", "11-30 00:00")]);
  assert.deepEqual(r.late, [335, 337]);
});

test("unscheduled tasks are left out", () => {
  const { items } = layoutMember([task("pool", null, null), task("half", "11-24 09:00", null)], WEEK, 7);
  assert.equal(items.length, 0);
});

test("the default page is a week", () => {
  assert.equal(DAYS, 7);
  assert.equal(PAGE_ROWS, 336);
  // Without a day count, layoutMember lays out the whole week.
  assert.deepEqual(layoutMember([task("sun", "11-29 12:00", "11-29 18:00")], WEEK).items.map((i) => i.rowEnd), [325]);
});
