import { useEffect, useState } from "react";

/**
 * Collapsible inspector section for TaskDetail.
 * Displays a compact one-line summary pill when collapsed so the popover stays
 * calm while keeping key telemetry visible at a glance.
 */
export default function DetailSection({
  title,
  summary,
  summaryTone = "muted",
  badge = null,
  defaultOpen = false,
  forceOpen = false,
  resetKey,
  sectionClass = "",
  ariaLabel,
  children,
}) {
  const [open, setOpen] = useState(Boolean(defaultOpen || forceOpen));

  useEffect(() => {
    setOpen(Boolean(defaultOpen || forceOpen));
  }, [resetKey]);

  useEffect(() => {
    if (forceOpen) setOpen(true);
  }, [forceOpen]);

  return (
    <section
      className={`detail-acc ${open ? "is-open" : ""} ${sectionClass}`.trim()}
      aria-label={ariaLabel || title}
    >
      <button
        type="button"
        className="detail-acc-trigger"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="detail-acc-left">
          <span className="detail-acc-chevron" aria-hidden="true">▸</span>
          <span className="detail-acc-title">{title}</span>
          {badge != null && <span className="count">{badge}</span>}
        </span>
        {!open && summary && (
          <span className={`detail-acc-summary tone-${summaryTone}`}>{summary}</span>
        )}
      </button>
      {open && <div className="detail-acc-body">{children}</div>}
    </section>
  );
}
