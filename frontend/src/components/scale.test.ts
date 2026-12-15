import { describe, expect, it } from "vitest";
import { panWindow, snapStep, ticks, toT, toX, zoomWindow } from "./scale";

describe("time scale", () => {
  const scale = { t0: 3600, t1: 7200, x0: 100, x1: 460 };

  it("maps time to pixels and back", () => {
    expect(toX(scale, 3600)).toBe(100);
    expect(toX(scale, 5400)).toBe(280);
    expect(toT(scale, 280)).toBe(5400);
  });

  it("chooses round ticks", () => {
    expect(ticks(3600, 7200)).toEqual([3600, 4200, 4800, 5400, 6000, 6600, 7200]);
    expect(ticks(0, 86_400).every((t) => t % 10_800 === 0)).toBe(true);
  });

  it("snaps finer when zoomed in", () => {
    expect(snapStep(0.2)).toBe(1);
    expect(snapStep(2)).toBe(5);
    expect(snapStep(30)).toBe(60);
  });
});

describe("zoom and pan", () => {
  const limits: [number, number] = [0, 86_400];

  it("zooms around a point and keeps it fixed", () => {
    expect(zoomWindow([0, 4000], 1000, 0.5, limits)).toEqual([500, 2500]);
  });

  it("stays within the limits", () => {
    expect(panWindow([0, 3600], -600, limits)).toEqual([0, 3600]);
    expect(panWindow([82_800, 86_400], 600, limits)).toEqual([82_800, 86_400]);
    expect(zoomWindow([0, 3600], 1800, 1000, limits)).toEqual([0, 86_400]);
    const tiny = zoomWindow([0, 3600], 1800, 0.0001, limits);
    expect(tiny[1] - tiny[0]).toBe(120);
  });
});
