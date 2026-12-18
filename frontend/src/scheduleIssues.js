/*
 * How schedule issues from the backend (task.scheduleIssues, see
 * backend/schedule.py) are presented. The data is unchanged; only the display
 * differs:
 *   error                   -> "Conflict": red, the change would break a dependency,
 *                              or tasks planned in the same days need more GPU time
 *                              than the GPUs have (gpu_capacity, gpu_run_too_long)
 *   warning (dependency)    -> "Warning": amber, e.g. a prerequisite has no dates
 *   warning (GPU need)      -> "Warning": amber, shown in the task's GPU section, not
 *                              under Scheduling: no active GPU can meet the task's
 *                              memory or GPU-count need (gpu_memory_too_small,
 *                              gpu_count_too_high)
 *   warning member_overlap  -> not shown. Overlapping tasks for one member are
 *                              allowed (planned time is not continuous work)
 *                              and already appear side by side on the Timeline.
 *                              The backend still reports them, e.g. for a later
 *                              workload view.
 */

export const isOverlapNote = (issue) => issue.code === "member_overlap";

const GPU_NEED_CODES = new Set(["gpu_memory_too_small", "gpu_count_too_high"]);

/** A GPU need the board's GPUs can't meet; about the task, not its dates. */
export const isGpuNeedIssue = (issue) => GPU_NEED_CODES.has(issue.code);

/** "error" | "warning" | "note" for one issue. */
export function issueKind(issue) {
  if (issue.severity === "error") return "error";
  return isOverlapNote(issue) ? "note" : "warning";
}

export const ISSUE_LABEL = { error: "Conflict", warning: "Warning" };

/** The issues people need to see: conflicts, dependency and GPU warnings. */
export const shownIssues = (issues = []) => issues.filter((i) => !isOverlapNote(i));

/** Issues for the Scheduling section: about the dates (GPU needs are under GPU). */
export const dateIssues = (issues = []) => shownIssues(issues).filter((i) => !isGpuNeedIssue(i));

/** The most important styling for a card: "error", "warning" or null. */
export function cardIssueLevel(issues = []) {
  if (issues.some((i) => issueKind(i) === "error")) return "error";
  if (issues.some((i) => issueKind(i) === "warning")) return "warning";
  return null;
}
