import { useEffect, useState } from "react";
import { addMinutes, formatDuration, formatPlanned, isScheduled, minutesBetween } from "./dates.js";
import DetailSection from "./DetailSection.jsx";
import { dateIssues, ISSUE_LABEL, issueKind } from "./scheduleIssues.js";
import "./WeekTimeline.css"; // the .schedule-* styles

/**
 * Scheduling part of the task details: owner and planned start and end times
 * (on the half hour, end exclusive). Estimated work hours and difficulty are in
 * the Workload section (WorkloadSection.jsx); they never decide the times. The
 * server checks every change against prerequisites and against the GPU time
 * free in that time
 * (backend/schedule.py) and rejects conflicts; its message is shown here and
 * nothing is saved.
 */
const HALF_HOURS = ["00", "30"];
const DEFAULT_MINUTES = 24 * 60;

export default function ScheduleSection({ task, members, onSaveTask }) {
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({ owner: "", start: "", end: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const scheduled = isScheduled(task);
  // Conflicts (dependencies, GPU time) and dependency warnings; same-member
  // overlaps are not shown, GPU needs the board can't meet are under GPU.
  const issues = dateIssues(task.scheduleIssues);

  useEffect(() => {
    setEditing(false);
    setError("");
  }, [task.id]);

  const startEdit = () => {
    setForm({
      owner: task.assigneeId || "",
      start: task.plannedStart || "",
      end: task.plannedEnd || "",
    });
    setError("");
    setEditing(true);
  };

  const run = async (changes) => {
    setBusy(true);
    setError("");
    try {
      await onSaveTask(task.id, changes);
      return true;
    } catch (err) {
      setError(err.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const save = async (e) => {
    e.preventDefault();
    const { owner, start, end } = form;
    if (Boolean(start) !== Boolean(end)) {
      setError("Set both the planned start and end times, or clear both.");
      return;
    }
    if (start && end <= start) {
      setError("The planned end must be after the planned start.");
      return;
    }
    if ([start, end].some((v) => v && !HALF_HOURS.includes(v.slice(14, 16)))) {
      setError("Pick times on the hour or half hour.");
      return;
    }
    const ok = await run({
      assigneeId: owner || null,
      plannedStart: start || null,
      plannedEnd: end || null,
    });
    if (ok) setEditing(false);
  };

  const set = (key) => (e) => {
    const value = e.target.value;
    // A new start moves the end along, keeping the length (a day by default).
    setForm((f) => {
      if (key !== "start" || !value) return { ...f, [key]: value };
      const length = f.start && f.end > f.start ? minutesBetween(f.start, f.end) : DEFAULT_MINUTES;
      return { ...f, start: value, end: addMinutes(value, length) };
    });
  };

  const length = scheduled ? formatDuration(minutesBetween(task.plannedStart, task.plannedEnd)) : "";
  const hasError = issues.some((i) => issueKind(i) === "error");
  const summary =
    issues.length > 0
      ? hasError
        ? "Conflict"
        : "Warning"
      : scheduled
        ? formatPlanned(task.plannedStart, task.plannedEnd)
        : "Not scheduled";
  const summaryTone =
    issues.length > 0 ? (hasError ? "danger" : "warn") : scheduled ? "mono" : "muted";

  return (
    <DetailSection
      title="Scheduling"
      summary={summary}
      summaryTone={summaryTone}
      forceOpen={issues.length > 0 || editing}
      resetKey={task.id}
      sectionClass="schedule-section"
      ariaLabel="Scheduling"
    >
      {!editing && (
        <>
          <p data-testid="schedule-summary">
            {scheduled
              ? `Planned ${formatPlanned(task.plannedStart, task.plannedEnd)} (${length})`
              : "Not scheduled · in the Task Pool"}
          </p>
        </>
      )}

      {issues.length > 0 && (
        <ul className="schedule-issues">
          {issues.map((i) => (
            <li key={`${i.code}-${i.relatedIds.join(",")}`} className={issueKind(i)}>
              <strong>{ISSUE_LABEL[issueKind(i)]}:</strong> {i.message}
            </li>
          ))}
        </ul>
      )}

      {editing && (
        <form className="schedule-form" onSubmit={save} aria-label="Edit schedule">
          <label htmlFor="schedule-owner">Owner</label>
          <select id="schedule-owner" value={form.owner} onChange={set("owner")}>
            <option value="">No owner</option>
            {members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <label htmlFor="schedule-start">Planned start</label>
          <input id="schedule-start" type="datetime-local" step={1800} value={form.start} onChange={set("start")} />
          <label htmlFor="schedule-end">Planned end</label>
          <input
            id="schedule-end"
            type="datetime-local"
            step={1800}
            value={form.end}
            min={form.start || undefined}
            onChange={set("end")}
          />
          <p className="hint schedule-hint">Times are on the hour or half hour; the end is when the task is over.</p>
          <div className="form-actions">
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => {
                setEditing(false);
                setError("");
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {error && (
        <p className="msg-error-inline" role="alert">
          {error}
        </p>
      )}

      {!editing && (
        <div className="detail-actions">
          <button type="button" className="btn" onClick={startEdit}>
            {scheduled ? "Edit schedule" : "Schedule…"}
          </button>
          {scheduled && (
            <button
              type="button"
              className="btn ghost"
              disabled={busy}
              onClick={() => run({ plannedStart: null, plannedEnd: null })}
              title="Clear the planned times. Owner, prerequisites, work hours and GPU information stay."
            >
              Clear schedule
            </button>
          )}
        </div>
      )}
    </DetailSection>
  );
}
