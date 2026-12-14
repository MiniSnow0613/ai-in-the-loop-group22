import { useRef, useState } from "react";

const STORAGE_KEY = "board.panelSizes.v1";
const KEY_STEP = 24;

function validSize(value) {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.round(value) : null;
}

/** Load persisted panel sizes (`chatWidth`, `poolHeight`, `chatCollapsed`), or defaults on failure. */
export function loadPanelSizes() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { chatWidth: null, poolHeight: null, chatCollapsed: false };
    const parsed = JSON.parse(raw);
    return {
      chatWidth: validSize(parsed?.chatWidth),
      poolHeight: validSize(parsed?.poolHeight),
      chatCollapsed: Boolean(parsed?.chatCollapsed),
    };
  } catch {
    return { chatWidth: null, poolHeight: null, chatCollapsed: false };
  }
}

/** Persist panel sizes to localStorage. */
export function savePanelSizes(sizes) {
  try {
    const next = {
      chatWidth: validSize(sizes?.chatWidth),
      poolHeight: validSize(sizes?.poolHeight),
      chatCollapsed: Boolean(sizes?.chatCollapsed),
    };
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage errors (private mode / quota).
  }
}

/**
 * Accessible drag-and-keyboard split handle for resizing adjacent panels.
 * Double-click or press Home / 0 to reset to default proportions.
 */
export default function SplitHandle({
  orientation = "vertical",
  label,
  title,
  collapsed = false,
  onDragStart,
  onDragMove,
  onDragEnd,
  onStep,
  onReset,
}) {
  const [active, setActive] = useState(false);
  const dragRef = useRef(null);
  const isVertical = orientation === "vertical";

  const onPointerDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const startSize = onDragStart?.();
    dragRef.current = {
      pointerId: e.pointerId,
      startPos: isVertical ? e.clientX : e.clientY,
      startSize,
      lastSize: startSize,
    };
    setActive(true);
  };

  const onPointerMove = (e) => {
    const drag = dragRef.current;
    if (!drag || e.pointerId !== drag.pointerId) return;
    const pos = isVertical ? e.clientX : e.clientY;
    const delta = pos - drag.startPos;
    drag.lastSize = onDragMove?.(drag.startSize, delta);
  };

  const finishDrag = (e) => {
    const drag = dragRef.current;
    if (!drag || e.pointerId !== drag.pointerId) return;
    dragRef.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setActive(false);
    onDragEnd?.(drag.lastSize);
  };

  const onKeyDown = (e) => {
    if (isVertical) {
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        onStep?.(-KEY_STEP);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        onStep?.(KEY_STEP);
      }
    } else {
      if (e.key === "ArrowUp") {
        e.preventDefault();
        onStep?.(-KEY_STEP);
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        onStep?.(KEY_STEP);
      }
    }
    if (e.key === "Home" || e.key === "0") {
      e.preventDefault();
      onReset?.();
    } else if (collapsed && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      onReset?.();
    }
  };

  return (
    <div
      role="separator"
      aria-orientation={orientation}
      aria-label={label}
      tabIndex={0}
      title={title || `${label} (double-click to reset)`}
      className={`split-handle ${orientation} ${active ? "active" : ""} ${collapsed ? "is-collapsed" : ""}`.trim()}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={finishDrag}
      onPointerCancel={finishDrag}
      onDoubleClick={() => onReset?.()}
      onKeyDown={onKeyDown}
    >
      <span className="split-grip" aria-hidden="true" />
    </div>
  );
}
