import { type KeyboardEvent, useState } from "react";
import type { Verdict } from "../api/model";
import { formatTimetableTime, parseTimetableTime } from "../time";

export function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (verdict === null) {
    return <span className="verdict pending">…</span>;
  }
  return (
    <span className={`verdict ${verdict.toLowerCase()}`} data-testid="verdict">
      {verdict === "FEASIBLE" ? "Feasible" : verdict === "CONFLICTED" ? "Conflicted" : "Incomplete"}
    </span>
  );
}

/**
 * A timetable time field. The value is applied on Enter or when the field
 * loses focus; an unparsable entry is marked and not applied.
 */
export function TimeInput({
  value,
  onChange,
  disabled,
  label,
  changed,
}: {
  value: number | null;
  onChange: (value: number | null) => void;
  disabled?: boolean;
  label: string;
  changed?: boolean;
}) {
  const shown = value === null ? "" : formatTimetableTime(value);
  const [text, setText] = useState(shown);
  // A new value from outside replaces whatever was typed.
  const [lastShown, setLastShown] = useState(shown);
  if (shown !== lastShown) {
    setLastShown(shown);
    setText(shown);
  }
  const parsed = text.trim() === "" ? null : parseTimetableTime(text);
  const invalid = text.trim() !== "" && parsed === null;
  const commit = () => {
    if (!invalid && parsed !== value) {
      onChange(parsed);
    }
  };
  const onKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      commit();
    } else if (event.key === "Escape") {
      setText(shown);
    }
  };
  return (
    <input
      className={`time-input ${invalid ? "invalid" : ""} ${changed ? "changed" : ""}`}
      aria-label={label}
      aria-invalid={invalid}
      value={text}
      placeholder="—"
      disabled={disabled}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={onKey}
      spellCheck={false}
    />
  );
}

/** A short formatted delta in seconds, such as +4 min 10 s. */
export function formatDelta(seconds: number): string {
  if (seconds === 0) {
    return "0 s";
  }
  const sign = seconds > 0 ? "+" : "−";
  const abs = Math.abs(seconds);
  const minutes = Math.floor(abs / 60);
  const rest = abs % 60;
  if (minutes === 0) {
    return `${sign}${rest} s`;
  }
  return rest === 0 ? `${sign}${minutes} min` : `${sign}${minutes} min ${rest} s`;
}

/** Save a blob as a download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
