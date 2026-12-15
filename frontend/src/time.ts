// Timetable times are integer seconds since the scenario epoch (00:00 of the
// operating day). Values may exceed one day; the engine never wraps them.
// Wrapping happens only here, for display.

const DAY = 86_400;

function pad2(n: number): string {
  return n.toString().padStart(2, "0");
}

function assertTime(seconds: number): void {
  if (!Number.isSafeInteger(seconds) || seconds < 0) {
    throw new RangeError(`not a timetable time: ${seconds}`);
  }
}

/** Format as HH:MM:SS with hours continuing past 24 (e.g. 25:10:00). */
export function formatTimetableTime(seconds: number): string {
  assertTime(seconds);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}`;
}

/** Format as clock time plus a day offset, e.g. 25:10:00 -> { clock: "01:10:00", dayOffset: 1 }. */
export function formatClockTime(seconds: number): { clock: string; dayOffset: number } {
  assertTime(seconds);
  return {
    clock: formatTimetableTime(seconds % DAY),
    dayOffset: Math.floor(seconds / DAY),
  };
}
