import { useCallback, useEffect, useRef, useState } from "react";
import { createMember, createTask, deleteMember, deleteTask, fetchAuthStatus, fetchBoard, fetchGpuSchedule, logoutPasscode, requestEstimate, requestGpuEstimate, updateMember, updateTask } from "./api.js";
import ChatPanel, { PanelRightIcon, clearSavedChat } from "./ChatPanel.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import GpuSchedule from "./GpuSchedule.jsx";
import ManageMembers from "./ManageMembers.jsx";
import NewTaskForm from "./NewTaskForm.jsx";
import PasscodeGate from "./PasscodeGate.jsx";
import SplitHandle, { loadPanelSizes, savePanelSizes } from "./SplitHandle.jsx";
import TaskDetail from "./TaskDetail.jsx";
import WeekTimeline from "./WeekTimeline.jsx";
import { addDays, addMinutes, dateOf, dayStart, isScheduled, startOfWeek, todayStr } from "./dates.js";
import { DAYS, dropLengthMinutes } from "./timelineLayout.js";
import { cardBand } from "./gpuState.js";
import { formatWorkHours, isAiHours, isAiWork, starText } from "./workload.js";
import { shownIssues } from "./scheduleIssues.js";
import { stateKind } from "./taskState.js";

const POOL = "__pool__";
const POLL_MS = 5000;
const ESTIMATE_POLL_MS = 1500;
const HIGHLIGHT_MS = 3000;
const WAKE_HINT_MS = 2500;
const WAKE_RETRY_MS = 3000;
const CHAT_MIN_W = 260;
const CHAT_COLLAPSE_THRESHOLD = 140;
const CHAT_DEFAULT_W = 320;
const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent || "");
const CHAT_SHORTCUT_LABEL = IS_MAC ? "⌘⌥B" : "Ctrl+Alt+B";

// Task Pool groups, in display order. "Completed" only shows when it has cards.
const POOL_GROUPS = [
  { kind: "ready", label: "Ready", alwaysShow: true },
  { kind: "waiting", label: "Waiting for prerequisites", alwaysShow: true },
  { kind: "done", label: "Completed", alwaysShow: false },
];

/** Strip at the bottom of a card: the task's GPU booking (details in the GPU schedule tab). */
function GpuBand({ task }) {
  const band = cardBand(task);
  if (!band) return null;
  return (
    <span className={`gpu-band ${band.kind}`} data-testid="gpu-band">
      {band.text}
    </span>
  );
}

/** Work hours and 1-5 star difficulty; AI estimates are marked until a person confirms them. */
function WorkLine({ task }) {
  if (task.workEstimate?.status === "pending" && task.workHours == null && !task.difficulty) {
    return <span className="card-work estimating">Estimating workload…</span>;
  }
  if (task.workHours == null && !task.difficulty) return null;
  const ai = isAiWork(task);
  return (
    <span className={`card-work ${ai ? "ai" : ""}`}>
      {task.workHours != null && `${isAiHours(task) ? "~" : ""}${formatWorkHours(task.workHours)} work`}
      {task.workHours != null && task.difficulty ? " · " : ""}
      {task.difficulty && (
        <span className="card-stars" aria-label={`difficulty ${task.difficulty} of 5`}>
          {starText(task.difficulty)}
        </span>
      )}
      {ai && <span className="ai-tag card-ai-tag">AI</span>}
    </span>
  );
}

function TaskCard({ task, selectedId, highlightId, onSelect, onDragStart, ownerName }) {
  const kind = stateKind(task);
  const selected = selectedId === task.id;
  const highlighted = highlightId === task.id;
  return (
    <button
      type="button"
      className={`card ${kind} ${selected ? "selected" : ""} ${highlighted ? "highlight" : ""}`}
      draggable
      data-task-id={task.id}
      aria-haspopup="dialog"
      onDragStart={(e) => {
        e.dataTransfer.setData("text/plain", task.id);
        e.dataTransfer.effectAllowed = "move";
        onDragStart(task.id);
      }}
      onClick={(e) => onSelect(task.id, e.currentTarget.getBoundingClientRect())}
    >
      <span className="card-title">
        {task.title}
        {task.isExample && <span className="badge">Example</span>}
      </span>
      <span className={`status ${kind}`} data-testid="task-state">
        <i className="dot" aria-hidden="true" />
        {task.stateText}
      </span>
      {ownerName !== undefined && (
        <span className="owner-badge">{ownerName ? `Owner: ${ownerName}` : "No owner"}</span>
      )}
      <WorkLine task={task} />
      <GpuBand task={task} />
    </button>
  );
}

/** Shared drag-over handling for any drop target (member column or pool). */
function useDropTarget(zoneId, onDropTask) {
  const [over, setOver] = useState(false);
  return {
    over,
    handlers: {
      onDragOver: (e) => {
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        if (!over) setOver(true);
      },
      onDragLeave: (e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOver(false);
      },
      onDrop: (e) => {
        e.preventDefault();
        setOver(false);
        const taskId = e.dataTransfer.getData("text/plain");
        if (taskId) onDropTask(taskId, zoneId);
      },
    },
  };
}

function TaskPool({ tasks, allTasks, dragging, cardProps, onDropTask, onCreateTask, memberName }) {
  const { over, handlers } = useDropTarget(POOL, onDropTask);
  const [adding, setAdding] = useState(false);
  return (
    <section
      className={`panel pool-panel ${dragging ? "droppable" : ""} ${over ? "over" : ""}`}
      aria-label="Task Pool"
      data-zone={POOL}
      {...handlers}
    >
      <div className="panel-head">
        <h2>Task Pool</h2>
        <span className="hint">Unscheduled · drag a card onto the Timeline to schedule</span>
        <span className="head-spacer" />
        {!adding && (
          <button type="button" className="btn" onClick={() => setAdding(true)}>
            + New task
          </button>
        )}
      </div>
      <div className="pool-body">
        {adding && (
          <NewTaskForm boardTasks={allTasks} onCreate={onCreateTask} onClose={() => setAdding(false)} />
        )}
        {tasks.length === 0 ? (
          <div className="pool-row">
            <p className="empty">Every task is scheduled. Drag a card back here to clear its dates.</p>
          </div>
        ) : (
          <div className="pool-row">
            {POOL_GROUPS.map(({ kind, label, alwaysShow }) => {
              const group = tasks.filter((t) => stateKind(t) === kind);
              if (group.length === 0 && !alwaysShow) return null;
              return (
                <div className="pool-group" key={kind} data-pool-group={kind}>
                  <h3 className={`status ${kind}`}>
                    <i className="dot" aria-hidden="true" />
                    {label}
                    <span className="count">{group.length}</span>
                  </h3>
                  <div className="pool-cards">
                    {group.length === 0 ? (
                      <p className="empty">None</p>
                    ) : (
                      group.map((t) => (
                        <TaskCard key={t.id} task={t} {...cardProps} ownerName={memberName(t.assigneeId) || null} />
                      ))
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}

export default function App() {
  const [board, setBoard] = useState(null);
  const [authState, setAuthState] = useState("checking"); // "checking" | "locked" | "unlocked"
  const [authRequired, setAuthRequired] = useState(false);
  const [waking, setWaking] = useState(false);
  const [startupNonce, setStartupNonce] = useState(0);
  // `error`: the last action failed (stays until the next successful action or
  // until dismissed). `loadError`: the board could not be fetched; polling
  // clears only this one, so an action's error is not wiped 5 seconds later.
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [dragging, setDragging] = useState(null);
  const [selected, setSelected] = useState(null); // { id, rect }
  const [highlightId, setHighlightId] = useState(null);
  const highlightTimer = useRef(null);
  const [view, setView] = useState("tasks"); // "tasks" | "gpu"
  // What the GPU tab should show when opened from a task: { bookingId } or { bookTaskId }.
  const [gpuFocus, setGpuFocus] = useState(null);
  const [manageMembersOpen, setManageMembersOpen] = useState(false);
  // The day shown on the GPU schedule; the Timeline shows its week (shared, so
  // both tabs stay in step; today at first). Also warnings from the last saved change.
  const today = todayStr();
  const [pageStart, setPageStart] = useState(() => today);
  // After a save: { kind: "warning", messages } for dependency warnings, else null
  // (same-member overlaps are allowed and not announced).
  const [notice, setNotice] = useState(null);
  const [panelSizes, setPanelSizes] = useState(() => loadPanelSizes());
  const [resizingAxis, setResizingAxis] = useState(null); // "x" | "y" | null
  const [chatDragPreview, setChatDragPreview] = useState(null); // null | "warn" | "collapsed" | "reopen"
  const layoutRef = useRef(null);
  const workSplitRef = useRef(null);
  const toggleChatRef = useRef(null);

  const load = useCallback(async () => {
    try {
      setBoard(await fetchBoard());
      setLoadError("");
    } catch (err) {
      if (err.code === "auth_required") return;
      setLoadError(
        err.code === "offline"
          ? "Server is waking up or temporarily unreachable. Retrying…"
          : `Could not load the board: ${err.message}`,
      );
    }
  }, []);

  useEffect(() => {
    const onAuthRequired = () => {
      setAuthRequired(true);
      setAuthState("locked");
      setBoard(null);
      setSelected(null);
      setLoadError("");
    };
    window.addEventListener("board:auth-required", onAuthRequired);
    return () => window.removeEventListener("board:auth-required", onAuthRequired);
  }, []);

  useEffect(() => {
    if (authState !== "checking") return undefined;
    let cancelled = false;
    let retryTimer = null;
    const hintTimer = setTimeout(() => {
      if (!cancelled) setWaking(true);
    }, WAKE_HINT_MS);

    const probe = async () => {
      try {
        const status = await fetchAuthStatus();
        if (cancelled) return;
        setAuthRequired(Boolean(status.required));
        if (status.required && !status.authenticated) {
          setWaking(false);
          setLoadError("");
          setAuthState("locked");
          return;
        }
        const initialBoard = await fetchBoard();
        if (cancelled) return;
        setBoard(initialBoard);
        setLoadError("");
        setWaking(false);
        setAuthState("unlocked");
      } catch (err) {
        if (cancelled) return;
        if (err.code === "auth_required") {
          setAuthRequired(true);
          setWaking(false);
          setLoadError("");
          setAuthState("locked");
          return;
        }
        if (err.code === "offline") {
          setWaking(true);
          setLoadError("");
          retryTimer = setTimeout(probe, WAKE_RETRY_MS);
          return;
        }
        setWaking(false);
        setLoadError(`Could not load the board: ${err.message}`);
      }
    };

    probe();
    return () => {
      cancelled = true;
      clearTimeout(hintTimer);
      clearTimeout(retryTimer);
    };
  }, [authState, startupNonce]);

  useEffect(() => {
    if (authState !== "unlocked") return undefined;
    // Light polling so another browser's changes show up even without a refresh.
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [authState, load]);

  // GPUs and bookings for the Timeline's free GPU time, read again with every
  // board update. Only a hint: when it can't be loaded, the colours are left out.
  const [gpuSchedule, setGpuSchedule] = useState(null);
  useEffect(() => {
    if (!board || view !== "tasks") return undefined;
    let stale = false;
    fetchGpuSchedule()
      .then((data) => !stale && setGpuSchedule(data))
      .catch(() => !stale && setGpuSchedule(null));
    return () => {
      stale = true;
    };
  }, [board, view]);

  // While the AI is estimating a card's GPU need or workload, check back sooner than the normal poll.
  const estimating = Boolean(
    board?.tasks.some((t) => t.gpuEstimate?.status === "pending" || t.workEstimate?.status === "pending")
  );
  useEffect(() => {
    if (!estimating) return undefined;
    const timer = setInterval(load, ESTIMATE_POLL_MS);
    return () => clearInterval(timer);
  }, [estimating, load]);

  // The dragged card may re-mount in its new column, so clear drag state globally.
  useEffect(() => {
    const clear = () => setDragging(null);
    window.addEventListener("dragend", clear);
    window.addEventListener("drop", clear);
    return () => {
      window.removeEventListener("dragend", clear);
      window.removeEventListener("drop", clear);
    };
  }, []);

  const save = async (taskId, changes) => {
    try {
      setBoard(await updateTask(taskId, changes));
      setError("");
    } catch (err) {
      setError(err.message);
      load();
    }
  };

  // Same-member overlaps are allowed and not announced; other warnings are,
  // and so are GPU bookings that moved along with the task.
  const showWarnings = (data) => {
    const messages = shownIssues(data?.warnings).map((w) => w.message);
    const kind = messages.length ? "warning" : "info";
    const moved = data?.movedBookings || 0;
    if (moved) messages.push(`Moved ${moved} GPU booking${moved === 1 ? "" : "s"} along with the task.`);
    setNotice(messages.length ? { kind, messages } : null);
  };

  // One schedule change = one request. The card moves at once; if the server
  // rejects the change (e.g. it would start before a prerequisite ends), the
  // board goes back to what it was and the reason is shown.
  const saveSchedule = async (taskId, changes) => {
    const previous = board;
    setBoard((b) => ({ ...b, tasks: b.tasks.map((t) => (t.id === taskId ? { ...t, ...changes } : t)) }));
    try {
      const data = await updateTask(taskId, changes);
      setBoard(data);
      setError("");
      showWarnings(data);
    } catch (err) {
      setBoard(previous);
      setNotice(null);
      setError(err.message);
      load();
    }
  };

  // Dropped on a member column of the Timeline, at a start time.
  const handleTimelineDrop = (taskId, memberId, start) => {
    setDragging(null);
    const task = board?.tasks.find((t) => t.id === taskId);
    if (!task) return;
    if (isScheduled(task) && task.assigneeId === memberId && task.plannedStart === start) return;
    // A scheduled card moves with its length kept; a new one gets the length of
    // its GPU run, or a day without one (work hours don't decide the length).
    saveSchedule(taskId, { assigneeId: memberId, plannedStart: start, plannedEnd: addMinutes(start, dropLengthMinutes(task)) });
  };

  // A card's top or bottom edge was dragged on the Timeline (only times change).
  const handleTimelineResize = (taskId, plannedStart, plannedEnd) =>
    saveSchedule(taskId, { plannedStart, plannedEnd });

  // Dropped on the Task Pool: clear the dates only (owner, prerequisites,
  // status, work hours and GPU information stay).
  const handleDrop = (taskId, zoneId) => {
    setDragging(null);
    if (zoneId !== POOL) return;
    const task = board?.tasks.find((t) => t.id === taskId);
    if (!task || !isScheduled(task)) return;
    saveSchedule(taskId, { plannedStart: null, plannedEnd: null });
  };

  const handleToggleDone = (task) =>
    save(task.id, { status: task.status === "done" ? "todo" : "done" });

  // From the detail popover: close it, bring the related card into view and
  // outline it briefly (works for Timeline and Task Pool cards alike).
  const locateTask = (taskId) => {
    setSelected(null);
    const target = board?.tasks.find((t) => t.id === taskId);
    if (target && isScheduled(target)) {
      const week = startOfWeek(pageStart);
      if (target.plannedEnd <= dayStart(week) || target.plannedStart >= dayStart(addDays(week, DAYS))) {
        setPageStart(dateOf(target.plannedStart));
      }
    }
    setHighlightId(taskId);
    clearTimeout(highlightTimer.current);
    highlightTimer.current = setTimeout(() => setHighlightId(null), HIGHLIGHT_MS);
    requestAnimationFrame(() => {
      document
        .querySelector(`[data-task-id="${CSS.escape(taskId)}"]`)
        ?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    });
  };
  useEffect(() => () => clearTimeout(highlightTimer.current), []);

  const handleSetNeedsGpu = (task, needsGpu) => save(task.id, { needsGpu });

  // Errors are thrown back to the form so it can show them and stay open.
  const handleCreateTask = async (task) => {
    const data = await createTask(task);
    setBoard(data.board);
    setError("");
    locateTask(data.createdId);
  };

  // Errors are thrown back to the caller (edit form, Scheduling section).
  const handleSaveTask = async (taskId, changes) => {
    const data = await updateTask(taskId, changes);
    setBoard(data);
    setError("");
    showWarnings(data);
    return data;
  };

  // Errors go back to the GPU section so it can show them.
  const handleEstimateGpu = async (taskId) => {
    setBoard(await requestGpuEstimate(taskId));
    setError("");
  };

  // The Workload section asks again for its own part only.
  const handleEstimate = async (taskId, parts) => {
    setBoard(await requestEstimate(taskId, parts));
    setError("");
  };

  const handleDeleteTask = async (taskId) => {
    const newBoard = await deleteTask(taskId);
    setSelected(null);
    setBoard(newBoard);
    setError("");
  };

  const handleCreateMember = async (name) => {
    const resp = await createMember({ name });
    setBoard(resp.board);
    setError("");
  };

  const handleRenameMember = async (memberId, name) => {
    setBoard(await updateMember(memberId, { name }));
    setError("");
  };

  const handleInlineRenameMember = async (memberId, name) => {
    try {
      await handleRenameMember(memberId, name);
    } catch (err) {
      setError(err.message);
      load();
    }
  };

  const handleDeleteMember = async (memberId) => {
    setBoard(await deleteMember(memberId));
    setError("");
  };

  const openGpu = (focus) => {
    setSelected(null);
    setView("gpu");
    setGpuFocus({ ...focus, nonce: Date.now() });
  };

  const showTaskOnBoard = (taskId) => {
    setView("tasks");
    locateTask(taskId);
  };

  const handleLock = async () => {
    try {
      await logoutPasscode();
    } catch {
      // Lock locally even if the logout request fails.
    }
    setBoard(null);
    setSelected(null);
    setAuthState("locked");
  };

  useEffect(() => {
    if (!board) return undefined;
    const onKeyDown = (e) => {
      if (e.defaultPrevented || e.isComposing) return;
      if (e.code === "KeyB" && e.altKey && (e.ctrlKey || e.metaKey) && !e.shiftKey) {
        e.preventDefault();
        toggleChatRef.current?.();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [Boolean(board)]);

  if (authState === "locked") {
    return (
      <PasscodeGate
        onUnlocked={() => {
          setWaking(false);
          setLoadError("");
          setAuthState("checking");
          setStartupNonce((n) => n + 1);
        }}
      />
    );
  }

  if (!board) {
    if (waking) {
      return (
        <main className="passcode-gate">
          <section className="waking-card" role="status" aria-live="polite">
            <span className="waking-spinner" aria-hidden="true" />
            <h1>Waking up the server…</h1>
            <p className="passcode-subtitle">
              Free cloud hosting spins down after 15 minutes of inactivity and usually wakes in 30–50 seconds.
              This page will open automatically once it is ready.
            </p>
            <button
              type="button"
              className="btn"
              onClick={() => setStartupNonce((n) => n + 1)}
            >
              Retry now
            </button>
          </section>
        </main>
      );
    }
    return (
      <main className="loading">
        {loadError ? (
          <div className="waking-card">
            <p className="error">{loadError}</p>
            <button type="button" className="btn" onClick={() => setStartupNonce((n) => n + 1)}>
              Retry
            </button>
          </div>
        ) : (
          <p>Loading…</p>
        )}
      </main>
    );
  }

  const unscheduled = board.tasks.filter((t) => !isScheduled(t));
  const issuesByTask = Object.fromEntries(board.tasks.map((t) => [t.id, t.scheduleIssues || []]));
  const tasksById = new Map(board.tasks.map((t) => [t.id, t]));
  const selectedTask = selected && tasksById.get(selected.id);
  const memberName = (id) => board.members.find((m) => m.id === id)?.name;

  const cardProps = {
    onDragStart: (id) => {
      setSelected(null);
      setDragging(id);
    },
    onSelect: (id, rect) => setSelected((s) => (s?.id === id ? null : { id, rect })),
    selectedId: selected?.id,
    highlightId,
  };

  const clampChatWidth = (w) => {
    const total = layoutRef.current?.clientWidth || window.innerWidth;
    const max = Math.max(CHAT_MIN_W, total - 340);
    return Math.round(Math.min(max, Math.max(CHAT_MIN_W, w)));
  };

  const clampPoolHeight = (h) => {
    const total = workSplitRef.current?.clientHeight || window.innerHeight;
    // Keep 320px for the Timeline: its week always fits, without scrolling (styles.css).
    const max = Math.max(110, total - 320);
    return Math.round(Math.min(max, Math.max(110, h)));
  };

  const commitPanelSizes = (changes) => {
    setPanelSizes((prev) => {
      const next = { ...prev, ...changes };
      savePanelSizes(next);
      return next;
    });
  };

  const currentChatWidth = () => {
    const chatEl = layoutRef.current?.querySelector(".chat");
    return chatEl ? chatEl.getBoundingClientRect().width : panelSizes.chatWidth ?? CHAT_DEFAULT_W;
  };

  const currentPoolHeight = () => {
    const poolEl = workSplitRef.current?.querySelector(".pool-panel");
    return poolEl ? poolEl.getBoundingClientRect().height : panelSizes.poolHeight ?? 190;
  };

  const chatCollapsed = Boolean(panelSizes.chatCollapsed);
  const effectiveChatCollapsed =
    chatDragPreview === "collapsed" ? true : chatDragPreview === "reopen" ? false : chatCollapsed;

  const toggleChatPanel = () => {
    setChatDragPreview(null);
    if (chatCollapsed) {
      commitPanelSizes({ chatCollapsed: false });
    } else {
      commitPanelSizes({ chatWidth: clampChatWidth(currentChatWidth()), chatCollapsed: true });
    }
  };
  toggleChatRef.current = toggleChatPanel;

  return (
    <div
      ref={layoutRef}
      className={[
        "layout",
        resizingAxis ? `is-resizing-${resizingAxis}` : "",
        effectiveChatCollapsed ? "is-chat-collapsed" : "",
        chatDragPreview === "warn" ? "is-chat-collapse-warn" : "",
      ]
        .filter(Boolean)
        .join(" ")}
      style={!effectiveChatCollapsed && panelSizes.chatWidth != null ? { "--chat-w": `${panelSizes.chatWidth}px` } : undefined}
    >
      <main className="work">
        <header className="topbar">
          <h1>Experiment Coordination Board</h1>
          <nav className="view-tabs" role="tablist" aria-label="Views">
            {[
              ["tasks", "Tasks"],
              ["gpu", "GPU schedule"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={view === id}
                className={`view-tab ${view === id ? "on" : ""}`}
                onClick={() => {
                  setSelected(null);
                  setView(id);
                }}
              >
                {label}
              </button>
            ))}
          </nav>
          {loadError && (
            <p className="error" role="alert">
              {loadError}
            </p>
          )}
          {error && (
            <div className="error schedule-error" role="alert">
              <span>{error}</span>
              <button type="button" className="icon-btn" aria-label="Dismiss" onClick={() => setError("")}>
                ×
              </button>
            </div>
          )}
          {notice && !error && (
            <div className={`schedule-notice ${notice.kind}`} role="status">
              <span>{notice.kind === "info" ? "Saved:" : "Saved with warnings:"}</span>
              <ul>
                {notice.messages.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
              <button type="button" className="icon-btn" aria-label="Dismiss" onClick={() => setNotice(null)}>
                ×
              </button>
            </div>
          )}
          <div className="topbar-actions">
            {effectiveChatCollapsed && (
              <button
                type="button"
                className="btn topbar-chat-toggle"
                aria-expanded={false}
                title={`Toggle side panel (${CHAT_SHORTCUT_LABEL})`}
                onClick={toggleChatPanel}
              >
                <PanelRightIcon open={false} />
                <span>AI Assistant</span>
              </button>
            )}
            {authRequired && (
              <button type="button" className="btn topbar-lock-btn" onClick={handleLock}>
                Lock
              </button>
            )}
          </div>
        </header>

        {view === "tasks" ? (
          <div
            ref={workSplitRef}
            className={`work-split ${panelSizes.poolHeight != null ? "has-pool-height" : ""}`}
            style={panelSizes.poolHeight != null ? { "--pool-h": `${panelSizes.poolHeight}px` } : undefined}
          >
            <WeekTimeline
              members={board.members}
              tasks={board.tasks}
              pageStart={pageStart}
              today={today}
              onPageChange={setPageStart}
              onDropTask={handleTimelineDrop}
              onResizeTask={handleTimelineResize}
              onSelectTask={cardProps.onSelect}
              onRenameMember={handleInlineRenameMember}
              onManageMembers={() => setManageMembersOpen(true)}
              onChangePrerequisites={(taskId, prerequisites) => handleSaveTask(taskId, { prerequisites })}
              issuesByTask={issuesByTask}
              selectedId={selected?.id}
              highlightId={highlightId}
              gpuInfo={cardBand}
              gpuSchedule={gpuSchedule}
            />
            <SplitHandle
              orientation="horizontal"
              label="Resize Timeline and Task Pool"
              onDragStart={() => {
                setResizingAxis("y");
                const start = currentPoolHeight();
                workSplitRef.current?.classList.add("has-pool-height");
                workSplitRef.current?.style.setProperty("--pool-h", `${Math.round(start)}px`);
                return start;
              }}
              onDragMove={(startH, deltaY) => {
                const next = clampPoolHeight(startH - deltaY);
                workSplitRef.current?.style.setProperty("--pool-h", `${next}px`);
                return next;
              }}
              onDragEnd={(finalH) => {
                setResizingAxis(null);
                commitPanelSizes({ poolHeight: clampPoolHeight(finalH) });
              }}
              onStep={(deltaY) => {
                const next = clampPoolHeight(currentPoolHeight() - deltaY);
                commitPanelSizes({ poolHeight: next });
              }}
              onReset={() => {
                workSplitRef.current?.style.removeProperty("--pool-h");
                commitPanelSizes({ poolHeight: null });
              }}
            />
            <TaskPool
              tasks={unscheduled}
              allTasks={board.tasks}
              dragging={dragging}
              cardProps={cardProps}
              onDropTask={handleDrop}
              onCreateTask={handleCreateTask}
              memberName={memberName}
            />
          </div>
        ) : (
          <GpuSchedule
            board={board}
            focus={gpuFocus}
            day={pageStart}
            onDayChange={setPageStart}
            onBoard={(newBoard) => {
              setBoard(newBoard);
              setError("");
            }}
            onShowTask={showTaskOnBoard}
          />
        )}
      </main>

      <SplitHandle
        orientation="vertical"
        collapsed={effectiveChatCollapsed}
        label={effectiveChatCollapsed ? "Drag left to open AI Assistant" : "Resize Board and AI Assistant"}
        title={
          effectiveChatCollapsed
            ? `Drag left or double-click to open AI Assistant (${CHAT_SHORTCUT_LABEL})`
            : `Resize Board and AI Assistant (drag right to collapse, double-click to reset)`
        }
        onDragStart={() => {
          setResizingAxis("x");
          setChatDragPreview(null);
          if (chatCollapsed) {
            const restoreW = panelSizes.chatWidth ?? CHAT_DEFAULT_W;
            return { startedCollapsed: true, startW: 0, restoreW, collapsed: true, width: restoreW, moved: false };
          }
          const startW = currentChatWidth();
          layoutRef.current?.style.setProperty("--chat-w", `${Math.round(startW)}px`);
          return { startedCollapsed: false, startW, restoreW: startW, collapsed: false, width: startW, moved: false };
        }}
        onDragMove={(state, deltaX) => {
          if (state.startedCollapsed) {
            const raw = -deltaX;
            if (raw >= CHAT_COLLAPSE_THRESHOLD) {
              const next = clampChatWidth(Math.max(CHAT_MIN_W, raw));
              layoutRef.current?.style.setProperty("--chat-w", `${next}px`);
              setChatDragPreview("reopen");
              return { ...state, collapsed: false, width: next, moved: true };
            }
            setChatDragPreview(null);
            return { ...state, collapsed: true, width: state.restoreW, moved: true };
          }
          const raw = state.startW - deltaX;
          if (raw < CHAT_COLLAPSE_THRESHOLD) {
            setChatDragPreview("collapsed");
            return { ...state, collapsed: true, width: state.restoreW, moved: true };
          }
          if (raw < CHAT_MIN_W) {
            layoutRef.current?.style.setProperty("--chat-w", `${CHAT_MIN_W}px`);
            setChatDragPreview("warn");
            return { ...state, collapsed: false, width: CHAT_MIN_W, moved: true };
          }
          const next = clampChatWidth(raw);
          layoutRef.current?.style.setProperty("--chat-w", `${next}px`);
          setChatDragPreview(null);
          return { ...state, collapsed: false, width: next, moved: true };
        }}
        onDragEnd={(result) => {
          setResizingAxis(null);
          setChatDragPreview(null);
          if (!result || !result.moved) {
            if (panelSizes.chatWidth != null && !chatCollapsed) {
              layoutRef.current?.style.setProperty("--chat-w", `${panelSizes.chatWidth}px`);
            } else {
              layoutRef.current?.style.removeProperty("--chat-w");
            }
            return;
          }
          if (result.collapsed) {
            layoutRef.current?.style.removeProperty("--chat-w");
            commitPanelSizes({ chatWidth: clampChatWidth(result.restoreW), chatCollapsed: true });
          } else {
            const finalW = clampChatWidth(result.width);
            layoutRef.current?.style.setProperty("--chat-w", `${finalW}px`);
            commitPanelSizes({ chatWidth: finalW, chatCollapsed: false });
          }
        }}
        onStep={(deltaX) => {
          if (chatCollapsed) {
            if (deltaX < 0) commitPanelSizes({ chatCollapsed: false });
            return;
          }
          const raw = currentChatWidth() - deltaX;
          if (raw < CHAT_COLLAPSE_THRESHOLD) {
            commitPanelSizes({ chatWidth: clampChatWidth(currentChatWidth()), chatCollapsed: true });
          } else {
            commitPanelSizes({ chatWidth: clampChatWidth(raw), chatCollapsed: false });
          }
        }}
        onReset={() => {
          if (chatCollapsed) {
            commitPanelSizes({ chatCollapsed: false });
          } else {
            layoutRef.current?.style.removeProperty("--chat-w");
            commitPanelSizes({ chatWidth: null, chatCollapsed: false });
          }
        }}
      />

      <ErrorBoundary
        label="The AI Assistant"
        className="chat"
        resetLabel="Restart the AI Assistant"
        onReset={clearSavedChat}
      >
        <ChatPanel
          boardTasks={board.tasks}
          onToggleCollapse={toggleChatPanel}
          shortcutLabel={CHAT_SHORTCUT_LABEL}
          onTasksAdded={(newBoard, createdIds) => {
            setBoard(newBoard);
            setError("");
            if (createdIds.length > 0) locateTask(createdIds[0]);
          }}
        />
      </ErrorBoundary>

      {selectedTask && (
        <TaskDetail
          task={selectedTask}
          tasksById={tasksById}
          members={board.members}
          assigneeName={memberName(selectedTask.assigneeId)}
          anchor={selected.rect}
          onToggleDone={handleToggleDone}
          onLocate={locateTask}
          onClose={() => setSelected(null)}
          onOpenGpu={openGpu}
          onSetNeedsGpu={handleSetNeedsGpu}
          onSaveTask={handleSaveTask}
          onDeleteTask={handleDeleteTask}
          onEstimateGpu={handleEstimateGpu}
          onEstimate={handleEstimate}
        />
      )}

      {manageMembersOpen && (
        <ManageMembers
          members={board.members}
          tasks={board.tasks}
          onCreate={handleCreateMember}
          onRename={handleRenameMember}
          onDelete={handleDeleteMember}
          onClose={() => setManageMembersOpen(false)}
        />
      )}
    </div>
  );
}
