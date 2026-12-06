import { vi } from "vitest";

export interface Call {
  method: string;
  url: string;
  headers: Record<string, string>;
  body: unknown;
}

type Reply = { status?: number; body?: unknown };
type Handler = Reply | ((call: Call) => Reply);

/** Installs a fetch mock answering by "METHOD /path" (query string ignored); records every call. */
export function mockFetch(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const method = init.method ?? "GET";
    const call: Call = {
      method,
      url,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === "string" ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    const handler = routes[`${method} ${url.split("?")[0]}`];
    if (!handler) throw new Error(`Unexpected request ${method} ${url}`);
    const { status = 200, body } = typeof handler === "function" ? handler(call) : handler;
    return new Response(status === 204 || body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export const apiError = (status: number, code: string): Reply => ({
  status,
  body: { error: { code, message: code, request_id: "req-1" } },
});

export const ME = { admin_id: "a1", username: "admin", csrf_token: "csrf-123" };
