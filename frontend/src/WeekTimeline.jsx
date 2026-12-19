import { useEffect, useMemo, useRef, useState } from "react";
import {
  addDays,
  addMinutes,
  clockOf,
  dayName,
  dayStart,
  formatPlanned,
  formatTime,
  minutesBetween,
  monthDay,
  parseDateStr,
  startOfWeek,
  toTimeStr,
} from "./dates.js";
import { cardIssueLevel, ISSUE_LABEL, issueKind, shownIssues } from "./scheduleIssues.js";
import { DAYS, dropLengthMinutes, layoutMember, PAGE_ROWS, ROWS_PER_DAY, rowOf } from "./timelineLayout.js";
import { dropVerdict, gpuBands } from "./gpuAvailability.js";
import DependencyGraph from "./DependencyGraph.jsx";
import { DIFFICULTY_LABEL, formatWorkHours, isAiHours, isAiStars, isAiWork, memberWeekWork, starText, workText } from "./workload.js";
import "./WeekTimeline.css";

/*
 * Hour-based Timeline: members as columns, the 7 days of one week (Monday
 * first) as rows, each split into half hours. The week always fits the height
 * above the Task Pool (no vertical scrolling): a smaller Task Pool gives the
 * days more room, a bigger one less.
 * A task appears when it has an assignee and planned times (plannedStart /
 * plannedEnd, "YYYY-MM-DDTHH:MM", end exclusive) that touch the visible days.
 * Time before now is shaded: open tasks can't be planned there, completed
 * ones can (the backend checks).
 * Tasks without times belong in the Task Pool, which is not part of this component.
 *
 * Interactions (the component only reports intent; the caller saves and the
 * backend validates, see backend/schedule.py):
 * - drag a card body or a Task Pool card onto a column -> onDropTask(taskId,
 *   memberId, start), start snapped to the hour. A Timeline card keeps the
 *   point where it was grabbed under the pointer; a preview shows where it lands.
 * - drag a card's top / bottom edge -> live preview snapped to the hour, then
 *   onResizeTask(taskId, start, end) once on release (Escape cancels). The
 *   resize starts only after the pointer moves a few pixels; a plain click on
 *   an edge selects the card. Handles shrink on low cards, and the lowest
 *   cards only have the bottom one, so their middle stays clickable.
 */

const SNAP_MINUTES = 60; // drops and edge drags land on whole hours
const MIN_LENGTH_MINUTES = 60; // shortest task an edge drag makes
const RESIZE_THRESHOLD_PX = 5; // pointer travel before an edge press becomes a resize
const HANDLE_MAX_PX = 7; // edge handle height on cards with room
const HANDLE_MIN_PX = 3;
const HANDLE_SHARE = 0.2; // each handle takes at most this share of a low card
const BAR_CARD_PX = 20; // lower cards (a short task, drawn at its real time) are a bar without text,
// with only the end handle, so the rest of the bar still moves the card
const LABEL_ROOM_PX = 28; // a drop preview closer than this to the top of the week shows its time below it
const FULL_CARD_PX = 120; // room for the time, workload, state and issue lines
const TWO_LINE_TITLE_PX = 64; // lower cards clamp the title to one line
const GUIDE_HOURS = [6, 12, 18]; // hour labels on the day axis
const GUIDE_MIN_DAY_PX = 72; // days lower than this hide the hour labels
const GUIDE_BELOW_DATE_PX = 42; // an hour label this close to the top of its day would cover the day name and date
const COLUMN_MIN_PX = 160; // one lane
const LANE_MIN_PX = 88; // per lane of the widest overlap group; the Timeline scrolls sideways instead
export const DRAG_TYPE = "text/plain"; // same as the Task Pool cards

function pageLabel(start) {
  const end = addDays(start, DAYS - 1);
  return `${monthDay(start)} – ${monthDay(end)}, ${parseDateStr(end).getFullYear()}`;
}

function cardKind(task) {
  if (task.status === "done") return "done";
  return task.blocked ? "waiting" : "ready";
}

/** One short line for cards that only have one day of height. */
function shortStatus(task) {
  if (task.status === "done") return "Completed";
  if (task.blocked) return `Waiting on ${task.pendingCount || 1}`;
  return "Ready";
}

/** Everything a card may not have room for, for the tooltip. */
function tooltipText(task, range, issues, gpu) {
  const lines = [task.title, range];
  if (task.stateText) lines.push(task.stateText);
  const work = workText(task);
  if (work) lines.push(`Workload: ${work}`);
  if (task.difficulty) lines.push(`Difficulty ${task.difficulty}/5: ${DIFFICULTY_LABEL[task.difficulty]}`);
  if (gpu) lines.push(gpu.text);
  for (const i of shownIssues(issues)) lines.push(`${ISSUE_LABEL[issueKind(i)]}: ${i.message}`);
  lines.push("Drag to move · drag the top or bottom edge to change the start or end time");
  return lines.join("\n");
}

function ScheduledCard({ item, issues, gpu, slotPx, selected, highlighted, resizing, canResize, onSelect, onResizeStart, guards }) {
  const { task } = item;
  const kind = cardKind(task);
  const level = cardIssueLevel(issues);
  const range = formatPlanned(task.plannedStart, task.plannedEnd);
  // A low card (the height follows the space for the week) has room for a title and one status line only.
  const height = (item.rowEnd - item.rowStart) * slotPx;
  const compact = height < FULL_CARD_PX;
  const tiny = height < TWO_LINE_TITLE_PX;
  const issueCount = shownIssues(issues).length;
  // Edge handles shrink with the card so a low card keeps a clickable middle.
  const handlePx = Math.max(HANDLE_MIN_PX, Math.min(HANDLE_MAX_PX, Math.round(height * HANDLE_SHARE)));
  const bar = height < BAR_CARD_PX;
  const showStartHandle = canResize.start && (resizing || !bar);

  return (
    <button
      type="button"
      className={[
        "wt-card",
        kind,
        compact ? "compact" : "full",
        tiny ? "tiny" : "",
        bar ? "bar" : "",
        level ? `has-${level}` : "",
        selected ? "selected" : "",
        highlighted ? "highlight" : "",
        resizing ? "resizing" : "",
      ].join(" ")}
      style={{
        gridRow: `${item.rowStart} / ${item.rowEnd}`,
        gridColumn: `${item.colStart} / span ${item.colSpan}`,
        "--wt-handle-px": `${handlePx}px`,
      }}
      draggable={!resizing}
      data-task-id={task.id}
      aria-haspopup="dialog"
      title={tooltipText(task, range, issues, gpu)}
      aria-label={`${task.title}, ${range}, ${task.stateText || shortStatus(task)}${issueCount ? `, ${issueCount} schedule issue(s)` : ""}`}
      onDragStart={(e) => {
        if (guards.resizePressed.current) {
          e.preventDefault(); // the edge handles resize instead of moving
          return;
        }
        e.dataTransfer.setData(DRAG_TYPE, task.id);
        e.dataTransfer.effectAllowed = "move";
      }}
      onClick={(e) => {
        if (guards.suppressClick.current) {
          guards.suppressClick.current = false; // the click that ends a resize
          return;
        }
        onSelect?.(task.id, e.currentTarget.getBoundingClientRect());
      }}
    >
      {showStartHandle && (
        <span
          className="wt-handle start"
          aria-hidden="true"
          title="Drag to change the planned start time"
          onPointerDown={(e) => onResizeStart(e, task, "start")}
        />
      )}
      {!compact && item.continuesBefore && <span className="wt-continues">↑ from {formatTime(task.plannedStart)}</span>}
      {!bar && <span className="wt-card-title">{task.title}</span>}

      {bar ? (
        // No room for text: the title is in the tooltip, and a resize shows its time beside the bar.
        resizing && <span className="wt-resize-label floating">{range}</span>
      ) : resizing ? (
        <span className="wt-resize-label">{range}</span>
      ) : compact ? (
        <>
        {!tiny && <span className="wt-card-meta">{range}</span>}
        <span className={`wt-compact-line status ${kind}`}>
          <i className="dot" aria-hidden="true" />
          {item.continuesBefore && <span aria-hidden="true">↑</span>}
          <span className="wt-compact-text">{shortStatus(task)}</span>
          {task.difficulty && (
            <span className={`wt-stars-mini ${isAiStars(task) ? "ai" : ""}`} aria-hidden="true">
              ★{task.difficulty}
            </span>
          )}
          {level && (
            <span className={`wt-mark ${level}`} aria-hidden="true">
              {level === "error" ? "!" : "⚠"}
            </span>
          )}
          {gpu && <span className={`wt-gpu-chip ${gpu.kind}`}>GPU</span>}
          {item.continuesAfter && <span aria-hidden="true">↓</span>}
        </span>
        </>
      ) : (
        <>
          <span className="wt-card-meta">{range}</span>
          {(task.workHours != null || task.difficulty) && (
            <span className={isAiWork(task) ? "wt-work ai" : "wt-work"}>
              {task.workHours != null && `${isAiHours(task) ? "~" : ""}${formatWorkHours(task.workHours)} work`}
              {task.workHours != null && task.difficulty ? " · " : ""}
              {task.difficulty && (
                <span className="wt-stars" aria-label={`difficulty ${task.difficulty} of 5`}>
                  {starText(task.difficulty)}
                </span>
              )}
            </span>
          )}
          {task.stateText && (
            <span className={`status ${kind} wt-state`}>
              <i className="dot" aria-hidden="true" />
              <span className="wt-state-text">{task.stateText}</span>
            </span>
          )}
          {level && (
            <span className={`wt-issue ${level}`}>
              {level === "error" ? "Schedule conflict" : "Warning"}
              {issueCount > 1 && ` (${issueCount})`}
            </span>
          )}
          {gpu && <span className={`wt-gpu-line gpu-band ${gpu.kind}`}>{gpu.text}</span>}
          {item.continuesAfter && <span className="wt-continues">↓ until {formatTime(task.plannedEnd)}</span>}
        </>
      )}
      {canResize.end && (
        <span
          className="wt-handle end"
          aria-hidden="true"
          title="Drag to change the planned end time"
          onPointerDown={(e) => onResizeStart(e, task, "end")}
        />
      )}
    </button>
  );
}

function MemberHeader({ member, onRename }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(member.name);
  const cancelledRef = useRef(false);
  const inputRef = useRef(null);

  useEffect(() => {
    if (editing) inputRef.current?.select();
  }, [editing]);

  if (!onRename) return member.name;

  const commit = async () => {
    if (cancelledRef.current) {
      cancelledRef.current = false;
      return;
    }
    const next = draft.trim();
    setEditing(false);
    if (!next || next === member.name) return;
    await onRename(member.id, next);
  };

  if (editing) {
    return (
      <input
        ref={inputRef}
        className="wt-member-input"
        value={draft}
        maxLength={80}
        aria-label={`Rename ${member.name}`}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.currentTarget.blur();
          } else if (e.key === "Escape") {
            cancelledRef.current = true;
            setDraft(member.name);
            setEditing(false);
          }
        }}
      />
    );
  }

  return (
    <button
      type="button"
      className="wt-member-btn"
      title="Click to rename"
      onClick={() => {
        cancelledRef.current = false;
        setDraft(member.name);
        setEditing(true);
      }}
    >
      {member.name}
    </button>
  );
}

/**
 * Props
 *   members         [{ id, name }]
 *   tasks           [{ id, title, status, blocked, pendingCount, stateText, assigneeId, plannedStart, plannedEnd, workHours }]
 *   pageStart       "YYYY-MM-DD" (any day; shown from that week's Monday)
 *   today           "YYYY-MM-DD", highlighted when visible
 *   onPageChange    (newPageStart) => void
 *   onDropTask      (taskId, memberId, start "YYYY-MM-DDTHH:MM") => void
 *   onResizeTask    (taskId, plannedStart, plannedEnd) => void, once per resize
 *   now             "YYYY-MM-DDTHH:MM", drawn as a line when visible (default: the current time)
 *   onSelectTask    (taskId, cardRect) => void
 *   onRenameMember  (memberId, name) => Promise<void>
 *   onManageMembers () => void
 *   onChangePrerequisites  async (taskId, prerequisiteIds) => board data; enables editing in the
 *                   dependency graph (without it the graph is view-only)
 *   issuesByTask    { taskId: [{ severity, code, message }] }
 *   selectedId      task id to outline
 *   highlightId     task id to flash (e.g. "show this card")
 *   gpuInfo         (task) => { kind, text } | null, the task's GPU strip
 *   gpuSchedule     { gpus, bookings } | null: colours when GPUs are free (day axis; the
 *                   columns too while a GPU task is moved or resized)
 */
export default function WeekTimeline({
  members,
  tasks,
  pageStart,
  today,
  onPageChange,
  onDropTask,
  onResizeTask,
  onSelectTask,
  onRenameMember,
  onManageMembers,
  onChangePrerequisites,
  issuesByTask = {},
  selectedId = null,
  highlightId = null,
  gpuInfo,
  gpuSchedule = null,
  now: nowProp,
}) {
  const start = startOfWeek(pageStart);
  const weekEnd = addDays(start, DAYS - 1);
  const weekFrom = dayStart(start);
  const weekTo = dayStart(addDays(start, DAYS));
  const dates = useMemo(() => Array.from({ length: DAYS }, (_, i) => addDays(start, i)), [start]);
  // Where a dragged card would land: { memberId, start, minutes }.
  const [over, setOver] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [dragTaskId, setDragTaskId] = useState(null);
  // Edge resize in progress: { taskId, edge, start, end }.
  const [resize, setResize] = useState(null);
  const [graphOpen, setGraphOpen] = useState(false);
  const guards = { resizePressed: useRef(false), suppressClick: useRef(false) };
  const cleanupRef = useRef(null);
  // Height of one half-hour row in pixels: the week fills the space it gets.
  const scrollRef = useRef(null);
  const [slotPx, setSlotPx] = useState(4);
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const measure = () => {
      const column = el.querySelector(".wt-column");
      if (column) setSlotPx(column.getBoundingClientRect().height / PAGE_ROWS);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    measure();
    return () => observer.disconnect();
  }, [members.length]);
  // The card being dragged: { taskId, grabMinutes } (minutes from its start to the pointer).
  const dragRef = useRef(null);
  const [clock, setClock] = useState(() => toTimeStr(new Date()));
  useEffect(() => {
    if (nowProp) return undefined;
    const timer = setInterval(() => setClock(toTimeStr(new Date())), 60_000);
    return () => clearInterval(timer);
  }, [nowProp]);
  const now = nowProp || clock;

  // Any drag on the page (also from the Task Pool) lets drops reach the cells.
  useEffect(() => {
    const on = (e) => {
      setDragging(true);
      const card = e.target?.closest?.("[data-task-id]");
      const column = card?.closest(".wt-column");
      let grabMinutes = 0;
      if (card && column && card.classList.contains("wt-card")) {
        // Keep the grabbed point of a Timeline card under the pointer.
        const perMinute = column.getBoundingClientRect().height / (DAYS * 24 * 60);
        grabMinutes = Math.max(0, (e.clientY - card.getBoundingClientRect().top) / perMinute);
      }
      dragRef.current = card ? { taskId: card.dataset.taskId, grabMinutes } : null;
      setDragTaskId(card?.dataset.taskId ?? null);
    };
    const off = () => {
      setDragging(false);
      setDragTaskId(null);
      setOver(null);
      dragRef.current = null;
    };
    window.addEventListener("dragstart", on);
    window.addEventListener("dragend", off);
    window.addEventListener("drop", off);
    return () => {
      window.removeEventListener("dragstart", on);
      window.removeEventListener("dragend", off);
      window.removeEventListener("drop", off);
    };
  }, []);
  useEffect(() => () => cleanupRef.current?.(), []);

  // While resizing, lay out the task with its preview dates.
  const shown = useMemo(
    () =>
      resize
        ? tasks.map((t) => (t.id === resize.taskId ? { ...t, plannedStart: resize.start, plannedEnd: resize.end } : t))
        : tasks,
    [tasks, resize]
  );
  const layouts = useMemo(
    () => Object.fromEntries(members.map((m) => [m.id, layoutMember(shown.filter((t) => t.assigneeId === m.id), start)])),
    [members, shown, start]
  );

  /** Time at a pointer height in a member column, snapped to the hour ("round" or "floor"). */
  const timeAt = (column, clientY, mode, minus = 0) => {
    const rect = column.getBoundingClientRect();
    const minutes = ((clientY - rect.top) / rect.height) * DAYS * 24 * 60 - minus;
    const snapped = Math[mode](minutes / SNAP_MINUTES) * SNAP_MINUTES;
    return addMinutes(weekFrom, snapped);
  };

  /** Start dragging the top ("start") or bottom ("end") edge of a card. */
  const startResize = (e, task, edge) => {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const column = e.currentTarget.closest(".wt-column");
    if (!column) return;
    guards.resizePressed.current = true;
    const orig = { start: task.plannedStart, end: task.plannedEnd };
    let current = { ...orig };
    // The resize begins only once the pointer has moved a few pixels, so a
    // click on the edge of a card still selects it instead of nudging a time.
    const startY = e.clientY;
    let active = false;
    // The edge moves by as much time as the pointer does, so pressing a few
    // pixels off the exact edge doesn't change the time by itself.
    const pressedAt = timeAt(column, startY, "round");

    const move = (ev) => {
      if (!active) {
        if (Math.abs(ev.clientY - startY) < RESIZE_THRESHOLD_PX) return;
        active = true;
        setResize({ taskId: task.id, edge, ...orig });
      }
      const shift = minutesBetween(pressedAt, timeAt(column, ev.clientY, "round")); // may leave the page
      const time = addMinutes(edge === "start" ? orig.start : orig.end, shift);
      const latestStart = addMinutes(orig.end, -MIN_LENGTH_MINUTES);
      const earliestEnd = addMinutes(orig.start, MIN_LENGTH_MINUTES);
      current =
        edge === "start"
          ? { start: time > latestStart ? latestStart : time, end: orig.end }
          : { start: orig.start, end: time < earliestEnd ? earliestEnd : time };
      setResize((r) => (r && (r.start !== current.start || r.end !== current.end) ? { ...r, ...current } : r));
    };
    const finish = (commit) => {
      cleanup();
      guards.resizePressed.current = false;
      if (!active) return; // a plain click: let it select the card
      guards.suppressClick.current = true;
      setTimeout(() => (guards.suppressClick.current = false), 0);
      setResize(null);
      if (commit && (current.start !== orig.start || current.end !== orig.end)) {
        onResizeTask?.(task.id, current.start, current.end);
      }
    };
    const up = () => finish(true);
    const key = (ev) => ev.key === "Escape" && finish(false);
    const cleanup = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      window.removeEventListener("keydown", key);
      cleanupRef.current = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    window.addEventListener("keydown", key);
    cleanupRef.current = cleanup;
  };

  const original = useMemo(() => new Map(tasks.map((t) => [t.id, t])), [tasks]);

  /** Where the dragged card would start if dropped at this pointer height. */
  const dropStart = (e) => {
    const column = e.currentTarget.closest(".wt-column");
    return column ? timeAt(column, e.clientY, "round", dragRef.current?.grabMinutes || 0) : null;
  };

  const cellProps = (memberId) => ({
    onDragOver: (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      const at = dropStart(e);
      const task = original.get(dragRef.current?.taskId);
      const minutes = task ? dropLengthMinutes(task) : 24 * 60;
      if (at && (over?.memberId !== memberId || over.start !== at || over.minutes !== minutes)) {
        setOver({ memberId, start: at, minutes });
      }
    },
    onDragLeave: (e) => {
      const column = e.currentTarget.closest(".wt-column");
      if (!column?.contains(e.relatedTarget)) setOver((o) => (o?.memberId === memberId ? null : o));
    },
    onDrop: (e) => {
      e.preventDefault();
      const at = dropStart(e);
      setOver(null);
      setDragging(false);
      setDragTaskId(null);
      dragRef.current = null;
      const taskId = e.dataTransfer.getData(DRAG_TYPE);
      if (taskId && at) onDropTask?.(taskId, memberId, at);
    },
  });

  /** Grid rows (1-based, end exclusive) of a time range, clipped to the page; null when outside. */
  const rowsOf = (from, to) => {
    if (to <= weekFrom || from >= weekTo) return null;
    const a = Math.max(0, Math.floor(rowOf(start, from)));
    const b = Math.min(PAGE_ROWS, Math.max(a + 1, Math.ceil(rowOf(start, to))));
    return [a + 1, b + 1];
  };
  const nowRows = now >= weekFrom && now < weekTo ? Math.floor(rowOf(start, now)) + 1 : null;
  // Past time on this page (shaded; open tasks can't be planned to start there).
  const pastRows = now > weekFrom ? rowsOf(weekFrom, now < weekTo ? now : weekTo) : null;
  const preview = over && rowsOf(over.start, addMinutes(over.start, over.minutes));
  // The preview looks like the card it will become (its state colour).
  const draggedTask = original.get(dragTaskId);
  const dragKind = draggedTask ? cardKind(draggedTask) : "";
  // A completed task is a record, not a plan: it may go on past times (backend past_issues()).
  const previewPast = Boolean(over) && over.start < now && draggedTask?.status !== "done";
  // Free GPU time: for any GPU on the day axis, and for the GPUs the moved or
  // resized task can use across the columns.
  const axisBands = useMemo(
    () => (gpuSchedule ? gpuBands(gpuSchedule, null, start, now, DAYS) : []),
    [gpuSchedule, start, now]
  );
  const activeTask = original.get(resize?.taskId ?? dragTaskId);
  const gpuTask = activeTask?.needsGpu && activeTask.status !== "done" ? activeTask : null;
  const columnBands = useMemo(
    () => (gpuSchedule && gpuTask ? gpuBands(gpuSchedule, gpuTask, start, now, DAYS) : []),
    [gpuSchedule, gpuTask, start, now]
  );
  const verdict = previewPast
    ? { ok: false, text: "Can't start in the past" }
    : preview && gpuSchedule && gpuTask
      ? dropVerdict(gpuSchedule, gpuTask, over.start, addMinutes(over.start, over.minutes), now)
      : null;
  // Workload per member in the visible week (from the saved dates, not a resize preview).
  const workByMember = useMemo(
    () => Object.fromEntries(members.map((m) => [m.id, memberWeekWork(tasks, m.id, start, weekEnd)])),
    [members, tasks, start, weekEnd]
  );
  const maxWork = Math.max(0, ...Object.values(workByMember).map((w) => w.hours));

  return (
    <section
      className={`wt panel ${dragging ? "is-dragging" : ""} ${resize ? "is-resizing" : ""}`}
      aria-label="Timeline"
    >
      <div className="wt-head">
        <h2>Timeline</h2>
        <span className="hint">
          Drop a card on a member at a time to schedule (snaps to the hour); drag top/bottom edges to change its
          start or end. Checked against prerequisites and GPU time.
        </span>
        {gpuSchedule && (
          <span className="wt-gpu-legend" title="From now on. The day axis shows whether any GPU is free; while you drag a GPU task, the columns show when the GPUs it can use are free.">
            <i className="free" aria-hidden="true" /> GPU free
            <i className="partial" aria-hidden="true" /> Some in use
            <i className="busy" aria-hidden="true" /> {gpuTask ? "Not enough GPUs" : "GPU full"}
          </span>
        )}
        <div className="wt-nav">
          <button type="button" className="btn" onClick={() => onPageChange?.(addDays(start, -DAYS))}>
            ‹ Previous week
          </button>
          <button type="button" className="btn" onClick={() => onPageChange?.(addDays(start, DAYS))}>
            Next week ›
          </button>
          {start !== startOfWeek(today) && (
            <button type="button" className="btn" onClick={() => onPageChange?.(today)}>
              This week
            </button>
          )}
          <span className="wt-range" aria-live="polite">{pageLabel(start)}</span>
        </div>
        <button type="button" className="btn wt-graph-btn" aria-haspopup="dialog" onClick={() => setGraphOpen(true)}>
          Dependencies
        </button>
      </div>
      {graphOpen && (
        <DependencyGraph
          tasks={tasks}
          members={members}
          onClose={() => setGraphOpen(false)}
          onOpenTask={(id, rect) => {
            setGraphOpen(false);
            onSelectTask?.(id, rect);
          }}
          onChangePrerequisites={onChangePrerequisites}
        />
      )}

      <div className="wt-scroll" ref={scrollRef}>
        <div
          className="wt-grid"
          style={{
            gridTemplateRows: `auto repeat(${DAYS}, minmax(0, 1fr))`,
            gridTemplateColumns: `var(--wt-axis-w) ${members
              .map((m) => `minmax(${Math.max(COLUMN_MIN_PX, layouts[m.id].maxLanes * LANE_MIN_PX)}px, 1fr)`)
              .join(" ")}`,
          }}
        >
          <div className="wt-corner" style={{ gridRow: 1, gridColumn: 1 }} />
          {members.map((m, ci) => {
            const w = workByMember[m.id];
            return (
              <div key={m.id} className="wt-member" style={{ gridRow: 1, gridColumn: ci + 2 }}>
                <MemberHeader member={m} onRename={onRenameMember} />
                <span
                  className="wt-member-load"
                  title={
                    "Estimated work hours of this member's tasks in this week, completed ones included " +
                    `(${formatWorkHours(w.done)} done, ${formatWorkHours(w.ready)} ready, ` +
                    `${formatWorkHours(w.waiting)} waiting for prerequisites). ` +
                    "A task spanning several weeks counts the share of its time in this week." +
                    (w.missing ? ` ${w.missing} task(s) have no estimate yet.` : "")
                  }
                >
                  {w.counted
                    ? `${formatWorkHours(w.done)} / ${formatWorkHours(w.hours)} done this week`
                    : w.missing
                      ? "Not estimated"
                      : "No work this week"}
                  {w.missing > 0 && w.counted > 0 && <span className="wt-member-missing"> · {w.missing} not estimated</span>}
                </span>
                {maxWork > 0 && (
                  <span className="wt-load-bar" aria-hidden="true">
                    <i className="done" style={{ width: `${(w.done / maxWork) * 100}%` }} />
                    <i className="ready" style={{ width: `${(w.ready / maxWork) * 100}%` }} />
                    <i className="waiting" style={{ width: `${(w.waiting / maxWork) * 100}%` }} />
                  </span>
                )}
              </div>
            );
          })}

          {dates.map((d, ri) => (
            <div
              key={d}
              className={`wt-date ${d === today ? "today" : ""}`}
              style={{ gridRow: ri + 2, gridColumn: 1 }}
            >
              <span className="wt-dayname">{dayName(d)}</span>
              <span>{monthDay(d)}</span>
              {slotPx * ROWS_PER_DAY >= GUIDE_MIN_DAY_PX && GUIDE_HOURS.filter((h) => (h / 24) * slotPx * ROWS_PER_DAY >= GUIDE_BELOW_DATE_PX).map((h) => (
                <span key={h} className="wt-hour" style={{ top: `${(h / 24) * 100}%` }} aria-hidden="true">
                  {String(h).padStart(2, "0")}:00
                </span>
              ))}
            </div>
          ))}

          <div className="wt-gpu-axis" style={{ gridRow: `2 / ${DAYS + 2}`, gridColumn: 1 }}>
            {axisBands.map((b) => (
              <span
                key={b.from}
                className={`wt-gpu-band ${b.state}`}
                style={{ top: `${(b.row / PAGE_ROWS) * 100}%`, height: `${(b.rows / PAGE_ROWS) * 100}%` }}
                title={`${b.free} of ${b.total} GPUs free · ${formatPlanned(b.from, b.to)}`}
              />
            ))}
          </div>

          {members.map((m, ci) => {
            const { items, slots } = layouts[m.id];
            return (
              <div
                key={m.id}
                className="wt-column"
                style={{
                  gridRow: `2 / ${DAYS + 2}`,
                  gridColumn: ci + 2,
                  gridTemplateRows: `repeat(${PAGE_ROWS}, minmax(0, 1fr))`,
                  gridTemplateColumns: `repeat(${slots}, minmax(0, 1fr))`,
                }}
              >
                {dates.map((d, ri) => (
                  <div
                    key={d}
                    className={`wt-cell ${d === today ? "today" : ""}`}
                    style={{ gridRow: `${ri * ROWS_PER_DAY + 1} / span ${ROWS_PER_DAY}`, gridColumn: "1 / -1" }}
                    data-member={m.id}
                    data-date={d}
                    aria-label={`${m.name}, ${dayName(d)} ${monthDay(d)}`}
                    {...cellProps(m.id)}
                  />
                ))}
                {pastRows && (
                  <div
                    className="wt-past"
                    style={{ gridRow: `${pastRows[0]} / ${pastRows[1]}`, gridColumn: "1 / -1" }}
                    title="Past: tasks can't be planned to start here"
                    aria-hidden="true"
                  />
                )}
                {columnBands.map((b) => (
                  <div
                    key={b.from}
                    className={`wt-gpu-wash ${b.state}`}
                    style={{ gridRow: `${b.row + 1} / span ${b.rows}`, gridColumn: "1 / -1" }}
                    aria-hidden="true"
                  />
                ))}
                {nowRows && (
                  <div
                    className="wt-now"
                    style={{ gridRow: `${nowRows} / span 1`, gridColumn: "1 / -1" }}
                    title={`Now: ${clockOf(now)}`}
                    aria-hidden="true"
                  />
                )}
                {preview && over.memberId === m.id && (
                  <div
                    className={[
                      "wt-drop-preview",
                      dragKind,
                      verdict ? (verdict.ok ? "gpu-ok" : "gpu-bad") : "",
                      (preview[0] - 1) * slotPx < LABEL_ROOM_PX ? "label-below" : "",
                    ].join(" ")}
                    style={{ gridRow: `${preview[0]} / ${preview[1]}`, gridColumn: "1 / -1" }}
                    aria-hidden="true"
                  >
                    <span className="wt-drop-label">
                      {dayName(over.start)} {formatPlanned(over.start, addMinutes(over.start, over.minutes))}
                      {verdict && <span className="wt-drop-gpu">{verdict.text}</span>}
                    </span>
                  </div>
                )}
                {items.map((item) => {
                  // An edge can be dragged only when the real edge is in this week.
                  const real = original.get(item.task.id) || item.task;
                  const isResizing = resize?.taskId === item.task.id;
                  return (
                    <ScheduledCard
                      key={item.task.id}
                      item={item}
                      issues={issuesByTask[item.task.id] || []}
                      gpu={gpuInfo?.(item.task) || null}
                      slotPx={slotPx}
                      selected={selectedId === item.task.id}
                      highlighted={highlightId === item.task.id}
                      resizing={isResizing}
                      canResize={{
                        start: Boolean(onResizeTask) && (isResizing ? resize.edge === "start" : real.plannedStart >= weekFrom),
                        end: Boolean(onResizeTask) && (isResizing ? resize.edge === "end" : real.plannedEnd <= weekTo),
                      }}
                      onSelect={onSelectTask}
                      onResizeStart={startResize}
                      guards={guards}
                    />
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
      {onManageMembers && (
        <button
          type="button"
          className="wt-member-fab"
          aria-label="Manage members"
          title="Add or manage members"
          onClick={onManageMembers}
        >
          +
        </button>
      )}
    </section>
  );
}
