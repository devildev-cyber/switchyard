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
  ([Spec<R>["body"]] extends [never]
    ? { body?: never }
    : { body: Spec<R>["body"] } | { rawBody: Uint8Array<ArrayBuffer> }) & {
    signal?: AbortSignal;
  };

export type Call = <R extends Route>(route: R, args: Args<R>) => Promise<Spec<R>["response"]>;

export interface Client {
  call: Call;
  /** Fetch a file, such as an export, with the token. */
  download: (url: string) => Promise<Blob>;
}

function isProblem(value: unknown): value is Problem {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as Problem).type === "string" &&
    typeof (value as Problem).status === "number"
  );
}

/** A problem for a response that carries none, such as a proxy's error page. */
function transportProblem(status: number, detail: string): Problem {
  return {
    type: "urn:switchyard:problem:transport",
    title: "Unexpected response",
    status,
    detail,
    errors: [],
  };
}

async function failure(response: Response): Promise<ApiError> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    // not JSON
  }
  return new ApiError(
    isProblem(payload) ? payload : transportProblem(response.status, response.statusText),
  );
}

/** A client bound to one launch token. */
export function createClient(token: string, fetcher: typeof fetch = fetch): Client {
  const headers = (): Record<string, string> => ({ "X-Switchyard-Token": token });

  const call: Call = async (route, args) => {
    const { method, template } = splitRoute(route);
    const url = buildUrl(
      template,
      (args.path ?? {}) as Record<string, string | number>,
      (args.query ?? {}) as Record<string, string | number | boolean | null | undefined>,
    );
    const sent = headers();
    const init: RequestInit = { method, headers: sent };
    if (args.signal !== undefined) {
      init.signal = args.signal;
    }
    if ("rawBody" in args && args.rawBody !== undefined) {
      sent["Content-Type"] = "application/json";
      init.body = args.rawBody;
    } else if ("body" in args && args.body !== undefined) {
      sent["Content-Type"] = "application/json";
      init.body = JSON.stringify(args.body);
    }
    const response = await fetcher(url, init);
    if (!response.ok) {
      throw await failure(response);
    }
    return (await response.json()) as never;
  };

  const download = async (url: string): Promise<Blob> => {
    const response = await fetcher(url, { headers: headers() });
    if (!response.ok) {
      throw await failure(response);
    }
    return response.blob();
  };

  return { call, download };
}

/**
 * The bytes of a JSON body that embeds a file's raw bytes as one value, so the
 * server's strict parser sees the file exactly as it is (duplicate keys,
 * number forms and all) rather than as re-serialized by the browser.
 */
export function embedRaw(before: string, raw: Uint8Array, after: string): Uint8Array<ArrayBuffer> {
  const encoder = new TextEncoder();
  const head = encoder.encode(before);
  const tail = encoder.encode(after);
  const body = new Uint8Array(head.length + raw.length + tail.length);
  body.set(head, 0);
  body.set(raw, head.length);
  body.set(tail, head.length + raw.length);
  return body;
}
