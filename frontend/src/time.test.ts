import { describe, expect, it } from "vitest";
import { formatClockTime, formatTimetableTime } from "./time";

describe("formatTimetableTime", () => {
  it("formats times within the day", () => {
    expect(formatTimetableTime(0)).toBe("00:00:00");
    expect(formatTimetableTime(5 * 3600 + 7 * 60 + 9)).toBe("05:07:09");
    expect(formatTimetableTime(86_399)).toBe("23:59:59");
  });

  it("continues hours past midnight without wrapping", () => {
    expect(formatTimetableTime(86_400)).toBe("24:00:00");
    expect(formatTimetableTime(90_600)).toBe("25:10:00");
  });

  it("rejects negative and fractional values", () => {
    expect(() => formatTimetableTime(-1)).toThrow(RangeError);
    expect(() => formatTimetableTime(1.5)).toThrow(RangeError);
  });
});

describe("formatClockTime", () => {
  it("splits the day offset at exact midnight", () => {
    expect(formatClockTime(86_399)).toEqual({ clock: "23:59:59", dayOffset: 0 });
    expect(formatClockTime(86_400)).toEqual({ clock: "00:00:00", dayOffset: 1 });
    expect(formatClockTime(90_600)).toEqual({ clock: "01:10:00", dayOffset: 1 });
  });
});
