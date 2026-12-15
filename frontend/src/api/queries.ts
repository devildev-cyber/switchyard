import { QueryClient, useQuery } from "@tanstack/react-query";
import { ApiError, type Client, createClient, launchToken } from "./client";
import type { ResourceKind } from "./model";

let session: Client | null = null;

/** The client for this launch of the server, using the token embedded in the page. */
export function api(): Client {
  session ??= createClient(launchToken(document));
  return session;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Revision-addressed data never changes within one launch of the server,
      // so it is kept in memory and never refetched. The scenario list and
      // history are refetched explicitly after every change.
      staleTime: Number.POSITIVE_INFINITY,
      gcTime: 10 * 60 * 1000,
      refetchOnWindowFocus: false,
      retry: (count, error) =>
        !(error instanceof ApiError && error.problem.status < 500) && count < 2,
    },
  },
});

export const keys = {
  scenarios: ["scenarios"] as const,
  history: (sid: number) => ["history", sid] as const,
  document: (sid: number, rev: number) => ["document", sid, rev] as const,
  validation: (sid: number, rev: number) => ["validation", sid, rev] as const,
  timeDistance: (sid: number, rev: number, corridor: string) =>
    ["time-distance", sid, rev, corridor] as const,
  occupation: (sid: number, rev: number, kind: string, location: string) =>
    ["occupation", sid, rev, kind, location] as const,
  tracks: (sid: number, rev: number, train: string, call: string) =>
    ["tracks", sid, rev, train, call] as const,
  paths: (sid: number, rev: number, train: string, from: string, to: string) =>
    ["paths", sid, rev, train, from, to] as const,
  compare: (a: number, aRev: number, b: number, bRev: number) =>
    ["compare", a, aRev, b, bRev] as const,
};

export function useScenarios() {
  return useQuery({
    queryKey: keys.scenarios,
    queryFn: ({ signal }) => api().call("GET /api/scenarios", { signal }),
    staleTime: 0,
  });
}

export function useHistory(sid: number | null) {
  return useQuery({
    queryKey: keys.history(sid ?? -1),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions", {
        path: { scenario_id: sid ?? -1 },
        signal,
      }),
    enabled: sid !== null,
    staleTime: 0,
    // Notice changes made elsewhere, such as from the command line.
    refetchOnWindowFocus: true,
  });
}

export function useDocument(sid: number | null, rev: number | null) {
  return useQuery({
    queryKey: keys.document(sid ?? -1, rev ?? -1),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/document", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        signal,
      }),
    enabled: sid !== null && rev !== null,
  });
}

export function useValidation(sid: number | null, rev: number | null) {
  return useQuery({
    queryKey: keys.validation(sid ?? -1, rev ?? -1),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/validation", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        signal,
      }),
    enabled: sid !== null && rev !== null,
  });
}

export function useTimeDistance(sid: number | null, rev: number | null, corridor: string | null) {
  return useQuery({
    queryKey: keys.timeDistance(sid ?? -1, rev ?? -1, corridor ?? ""),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/views/time-distance", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        query: { corridor: corridor ?? "" },
        signal,
      }),
    enabled: sid !== null && rev !== null && corridor !== null,
  });
}

export function useOccupation(
  sid: number | null,
  rev: number | null,
  kind: ResourceKind | null,
  location: string | null,
) {
  return useQuery({
    queryKey: keys.occupation(sid ?? -1, rev ?? -1, kind ?? "", location ?? ""),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/views/occupation", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        query: { kind, location },
        signal,
      }),
    enabled: sid !== null && rev !== null,
  });
}

export function useTrackOptions(
  sid: number | null,
  rev: number | null,
  train: string | null,
  call: string | null,
) {
  return useQuery({
    queryKey: keys.tracks(sid ?? -1, rev ?? -1, train ?? "", call ?? ""),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/options/tracks", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        query: { train: train ?? "", call: call ?? "" },
        signal,
      }),
    enabled: sid !== null && rev !== null && train !== null && call !== null,
  });
}

export function usePathOptions(
  sid: number | null,
  rev: number | null,
  train: string | null,
  from: string | null,
  to: string | null,
) {
  return useQuery({
    queryKey: keys.paths(sid ?? -1, rev ?? -1, train ?? "", from ?? "", to ?? ""),
    queryFn: ({ signal }) =>
      api().call("GET /api/scenarios/{scenario_id}/revisions/{rev}/options/paths", {
        path: { scenario_id: sid ?? -1, rev: rev ?? -1 },
        query: { train: train ?? "", from_call: from ?? "", to_call: to ?? "" },
        signal,
      }),
    enabled: sid !== null && rev !== null && train !== null && from !== null && to !== null,
  });
}

export function useComparison(
  a: { sid: number; rev: number } | null,
  b: { sid: number; rev: number } | null,
) {
  return useQuery({
    queryKey: keys.compare(a?.sid ?? -1, a?.rev ?? -1, b?.sid ?? -1, b?.rev ?? -1),
    queryFn: ({ signal }) =>
      api().call("GET /api/compare", {
        query: { a: a?.sid ?? -1, a_rev: a?.rev ?? -1, b: b?.sid ?? -1, b_rev: b?.rev ?? -1 },
        signal,
      }),
    enabled: a !== null && b !== null,
  });
}
