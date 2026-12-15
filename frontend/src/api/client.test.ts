import { describe, expect, it } from "vitest";
import { ApiError, buildUrl, createClient, splitRoute } from "./client";
import type { CommitResult, Problem } from "./types";

describe("buildUrl", () => {
  it("fills path parameters and sorts the query", () => {
    expect(
      buildUrl(
        "/api/scenarios/{scenario_id}/revisions/{rev}/views/occupation",
        { scenario_id: 3, rev: 12 },
        { location: "KGB", kind: "station_track", missing: null },
      ),
    ).toBe("/api/scenarios/3/revisions/12/views/occupation?kind=station_track&location=KGB");
  });

  it("encodes values", () => {
    expect(buildUrl("/a/{x}", { x: "a/b c" }, { q: "1&2" })).toBe("/a/a%2Fb%20c?q=1%262");
  });

  it("refuses a missing path parameter", () => {
    expect(() => buildUrl("/a/{x}", {}, {})).toThrow("missing path parameter x");
  });
});

describe("createClient", () => {
  const commit: CommitResult = {
    committed: { scenario_id: 1, rev: 2, kind: "edit", document_hash: "ab" },
    validation: { status: "failed", detail: "RuntimeError: engine failure" },
  };

  it("sends the token and a JSON body", async () => {
    const seen: { url: string; init: RequestInit }[] = [];
    const fetcher = (async (url: string, init: RequestInit) => {
      seen.push({ url, init });
      return new Response(JSON.stringify(commit), { status: 201 });
    }) as typeof fetch;
    const { call } = createClient("secret", fetcher);
    const result = await call("POST /api/scenarios/{scenario_id}/edits", {
      path: { scenario_id: 1 },
      body: { base_rev: 1, label: "late", operations: [] },
    });
    expect(result).toEqual(commit);
    expect(seen[0]?.url).toBe("/api/scenarios/1/edits");
    expect(seen[0]?.init.method).toBe("POST");
    expect(seen[0]?.init.headers).toEqual({
      "X-Switchyard-Token": "secret",
      "Content-Type": "application/json",
    });
  });

  it("raises problems as ApiError", async () => {
    const problem: Problem = {
      type: "urn:switchyard:problem:stale-revision",
      title: "Stale revision",
      status: 409,
      detail: "scenario 1 is at revision 3, not 2",
      errors: [],
      head_rev: 3,
    };
    const fetcher = (async () =>
      new Response(JSON.stringify(problem), { status: 409 })) as unknown as typeof fetch;
    const { call } = createClient("secret", fetcher);
    const attempt = call("POST /api/scenarios/{scenario_id}/undo", {
      path: { scenario_id: 1 },
      body: { base_rev: 2 },
    });
    await expect(attempt).rejects.toBeInstanceOf(ApiError);
    await expect(attempt).rejects.toMatchObject({ problem: { head_rev: 3 } });
  });

  it("names the method of a route", () => {
    expect(splitRoute("GET /api/meta")).toEqual({ method: "GET", template: "/api/meta" });
  });
});
