import type { Endpoints, Problem } from "./types";

export type Route = keyof Endpoints;
type Spec<R extends Route> = Endpoints[R];

/** The method and path template of a route, such as `GET /api/scenarios/{scenario_id}`. */
export function splitRoute(route: Route): { method: string; template: string } {
  const space = route.indexOf(" ");
  return { method: route.slice(0, space), template: route.slice(space + 1) };
}

/** Fill a path template and append the query parameters that are set. */
export function buildUrl(
  template: string,
  path: Record<string, string | number>,
  query: Record<string, string | number | boolean | null | undefined>,
): string {
  const filled = template.replace(/\{([a-z_]+)\}/g, (_, name: string) => {
    const value = path[name];
    if (value === undefined) {
      throw new Error(`missing path parameter ${name}`);
    }
    return encodeURIComponent(String(value));
  });
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(query).sort(([a], [b]) => a.localeCompare(b))) {
    if (value !== null && value !== undefined) {
      search.set(name, String(value));
    }
  }
  const text = search.toString();
  return text === "" ? filled : `${filled}?${text}`;
}

/** An error response: RFC 9457 problem details. */
export class ApiError extends Error {
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail);
    this.name = "ApiError";
    this.problem = problem;
  }
}

/** The launch token the server embeds in the page. */
export function launchToken(doc: Document): string {
  const meta = doc.querySelector('meta[name="switchyard-token"]');
  const token = meta?.getAttribute("content");
  if (token === null || token === undefined || token === "") {
    throw new Error("the page carries no API token");
  }
  return token;
}

type Args<R extends Route> = (Spec<R>["path"] extends Record<string, never>
  ? { path?: Record<string, never> }
  : { path: Spec<R>["path"] }) &
  (Spec<R>["query"] extends Record<string, never>
    ? { query?: Record<string, never> }
    : { query: Spec<R>["query"] }) &
  ([Spec<R>["body"]] extends [never] ? { body?: never } : { body: Spec<R>["body"] });

/** A client bound to one launch token. */
export function createClient(token: string, fetcher: typeof fetch = fetch) {
  return async function call<R extends Route>(
    route: R,
    args: Args<R>,
  ): Promise<Spec<R>["response"]> {
    const { method, template } = splitRoute(route);
    const url = buildUrl(
      template,
      (args.path ?? {}) as Record<string, string | number>,
      (args.query ?? {}) as Record<string, string | number | boolean | null | undefined>,
    );
    const headers: Record<string, string> = { "X-Switchyard-Token": token };
    const init: RequestInit = { method, headers };
    if (args.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(args.body);
    }
    const response = await fetcher(url, init);
    const payload: unknown = await response.json();
    if (!response.ok) {
      throw new ApiError(payload as Problem);
    }
    return payload as Spec<R>["response"];
  };
}
