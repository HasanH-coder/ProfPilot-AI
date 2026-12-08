// Calls the ProfPilot AI API (FastAPI) from the browser.
//
// Every request carries the professor's Supabase access token, which the API
// verifies; the API then works as that professor, so Row Level Security
// applies. No AI key ever reaches the browser: the API holds it.

import { createClient } from "@/lib/supabase/client";

/** Where the AI API runs. Public: it's only an address. */
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

/** An error the API (or the network) reported, with a message safe to show. */
export class ApiError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const UNREACHABLE =
  "ProfPilot's AI service can't be reached right now. Check your connection, or try again in a moment.";
const TOO_SLOW = "ProfPilot took too long to answer. Check your connection, or try again in a moment.";
// How long a request may take before it's given up on, so a hung connection never leaves the page waiting
// forever. A read is quick; a request that does AI work (a revision, an answer key, a chat turn) can take
// minutes, as long as the API's own limit on an AI request, with its retries.
export const READ_TIMEOUT_MS = 60_000;
export const WORK_TIMEOUT_MS = 12 * 60_000;

/** The caller's signal (if any) and the request's time limit, together. */
function withTimeout(signal: AbortSignal | undefined, ms: number): AbortSignal {
  const timeout = AbortSignal.timeout(ms);
  if (!signal) return timeout;
  if (typeof AbortSignal.any === "function") return AbortSignal.any([signal, timeout]);
  return signal; // an older browser: the caller's signal still works
}

/** Whether an error is the request's time limit running out (not the caller cancelling it). */
function timedOut(error: unknown) {
  return error instanceof DOMException && error.name === "TimeoutError";
}
// Refresh the token when it has less than this left, so long requests don't outlive it.
const REFRESH_MARGIN_MS = 5 * 60 * 1000;

async function accessToken(fresh: boolean): Promise<string> {
  const supabase = createClient();
  const { data } = await supabase.auth.getSession();
  let session = data.session;
  const expiresSoon = session?.expires_at ? session.expires_at * 1000 - Date.now() < REFRESH_MARGIN_MS : true;
  if (session && (fresh || expiresSoon)) {
    const refreshed = await supabase.auth.refreshSession();
    session = refreshed.data.session ?? session;
  }
  if (!session) throw new ApiError("not_authenticated", "Your session has ended. Please log in again.", 401);
  return session.access_token;
}

type RequestOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  file?: File;
  signal?: AbortSignal;
  /** Start long jobs with a fresh token, so it stays valid while they run. */
  freshSession?: boolean;
  /** How long it may take (reading the reply included). Default: READ_TIMEOUT_MS for a GET, else WORK_TIMEOUT_MS. */
  timeoutMs?: number;
};

async function send(
  path: string,
  { method = "GET", body, file, signal, freshSession = false, timeoutMs }: RequestOptions,
  accept?: string,
) {
  const token = await accessToken(freshSession);
  try {
    return await fetch(`${API_URL}${path}`, {
      method,
      signal: withTimeout(signal, timeoutMs ?? (method === "GET" ? READ_TIMEOUT_MS : WORK_TIMEOUT_MS)),
      headers: {
        Authorization: `Bearer ${token}`,
        ...(file ? { "Content-Type": "application/octet-stream" } : body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(accept ? { Accept: accept } : {}),
      },
      body: file ?? (body === undefined ? undefined : JSON.stringify(body)),
    });
  } catch (error) {
    if (timedOut(error)) throw new ApiError("timeout", TOO_SLOW, 0);
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("network_error", UNREACHABLE, 0);
  }
}

/** Reads a reply's body, turning its time limit running out into an ApiError. */
async function readBody<T>(read: () => Promise<T>): Promise<T> {
  try {
    return await read();
  } catch (error) {
    if (timedOut(error)) throw new ApiError("timeout", TOO_SLOW, 0);
    throw error;
  }
}

async function errorFrom(response: Response): Promise<ApiError> {
  const data = await response.json().catch(() => null);
  const error = data?.error;
  return new ApiError(
    typeof error?.code === "string" ? error.code : "error",
    typeof error?.message === "string" ? error.message : "Something went wrong. Please try again.",
    response.status,
  );
}

/** A JSON request. Throws ApiError with a readable message when it fails. */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(path, options);
  if (!response.ok) throw await errorFrom(response);
  if (response.status === 204) return undefined as T;
  return (await readBody(() => response.json())) as T;
}

/** Loads a private file using the active professor's authorization. */
export async function apiBlob(path: string, options: RequestOptions = {}): Promise<Blob> {
  const response = await send(path, options);
  if (!response.ok) throw await errorFrom(response);
  return readBody(() => response.blob());
}

/**
 * A request whose reply streams as JSON lines (application/x-ndjson): each
 * line is passed to `onEvent` as soon as it arrives. A plain JSON reply is
 * passed on as a single `done` event.
 */
export async function apiStream<T extends { event: string }>(
  path: string,
  onEvent: (event: T) => void,
  options: RequestOptions = {},
): Promise<void> {
  const response = await send(path, options, "application/x-ndjson");
  if (!response.ok) throw await errorFrom(response);
  if (!response.body || !response.headers.get("Content-Type")?.includes("ndjson")) {
    onEvent({ event: "done", ...(await response.json()) } as T);
    return;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffered = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffered += value ?? "";
      const lines = buffered.split("\n");
      buffered = done ? "" : (lines.pop() ?? "");
      for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as T);
      if (done) return;
    }
  } catch (error) {
    if (timedOut(error)) throw new ApiError("timeout", TOO_SLOW, 0);
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    if (error instanceof SyntaxError) throw new ApiError("error", "ProfPilot's reply couldn't be read. Please try again.", 0);
    throw new ApiError("network_error", UNREACHABLE, 0);
  }
}

/** Downloads a file (e.g. an exam PDF) and saves it with the name the API gives it. */
export async function apiDownload(path: string): Promise<void> {
  // Making a long exam's PDFs takes a while: longer than a read.
  const response = await send(path, { timeoutMs: 5 * 60_000 });
  if (!response.ok) throw await errorFrom(response);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "exam.pdf";
  const url = URL.createObjectURL(await readBody(() => response.blob()));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Give the browser a moment to start the download before freeing the file.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** The message to show for any error. */
export function errorMessage(error: unknown, fallback = "Something went wrong. Please try again."): string {
  if (error instanceof ApiError) return error.message;
  return fallback;
}
