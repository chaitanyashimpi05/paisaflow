/**
 * The one way the app talks to the backend.
 *
 * - Cookies: the session cookie is httpOnly, so JavaScript can't read or steal it. The browser sends it.
 * - CSRF: every POST/PATCH/DELETE copies the readable CSRF cookie into the X-CSRF-Token header.
 *   A malicious site can make the browser send our cookies, but it can't read them to copy into a header.
 * - Errors: the API always answers {"error": {code, message, details}}; we turn that into an ApiError.
 */

const CSRF_COOKIE = "__Host-pf_csrf";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;

  constructor(status: number, code: string, message: string, details: unknown, requestId: string | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }

  /** What "Copy error details" puts on the clipboard for support: no stack traces, no personal data. */
  supportText(): string {
    return JSON.stringify({ code: this.code, status: this.status, request_id: this.requestId, at: new Date().toISOString(), page: location.pathname });
  }
}

let csrfToken: string | null = null;

function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

async function freshCsrfToken(): Promise<string> {
  const res = await fetch("/api/auth/csrf", { credentials: "same-origin", headers: { Accept: "application/json" } });
  if (!res.ok) throw new ApiError(res.status, "CSRF_UNAVAILABLE", "We couldn't start a secure session. Reload the page and try again.", null, res.headers.get("X-Request-ID"));
  csrfToken = ((await res.json()) as { csrf_token: string }).csrf_token;
  return csrfToken;
}

async function csrf(): Promise<string> {
  return readCookie(CSRF_COOKIE) ?? csrfToken ?? freshCsrfToken();
}

let onUnauthorized: () => void = () => {};
/** The app registers what to do when the session has ended (clear the cached user, go to login). */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

interface RequestOptions {
  body?: unknown;
  idempotencyKey?: string;
  signal?: AbortSignal;
}

async function request<T>(method: string, path: string, opts: RequestOptions = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = await csrf();
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;

  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: opts.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "NETWORK", "We couldn't reach PaisaFlow. Check your connection and try again.", null, null);
  }

  const requestId = res.headers.get("X-Request-ID");
  if (res.status === 204) return undefined as T;
  const data: unknown = await res.json().catch(() => null);
  if (res.ok) return data as T;

  const err = (data as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error;
  const apiError = new ApiError(
    res.status,
    err?.code ?? `HTTP_${res.status}`,
    err?.message ?? "Something went wrong on our side. Try again in a moment.",
    err?.details ?? null,
    requestId,
  );

  // A stale CSRF token (e.g. cookie cleared in another tab): get a fresh one and retry exactly once.
  // Safe for money requests because they carry an Idempotency-Key: a retry can never pay twice.
  if (apiError.code === "CSRF_FAILED" && !retried) {
    await freshCsrfToken();
    return request<T>(method, path, opts, true);
  }
  if (res.status === 401 && path !== "/auth/me" && path !== "/auth/login") onUnauthorized();
  throw apiError;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, { signal }),
  post: <T>(path: string, body?: unknown, idempotencyKey?: string) => request<T>("POST", path, { body, idempotencyKey }),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, { body }),
};

/** A new key per payment attempt. Re-sending the same attempt reuses it, so the server pays at most once. */
export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}

export function toQuery(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}
