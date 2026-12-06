import { afterEach, expect, test, vi } from "vitest";
import { render } from "vitest-browser-react";

import { usePolling } from "@/lib/use-polling";

// The real API client, signed in, with fetch replaced per test.
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    auth: {
      getSession: async () => ({ data: { session: { access_token: "token", expires_at: Date.now() / 1000 + 3600 } } }),
    },
  }),
}));
const client = await vi.importActual<typeof import("@/lib/api/client")>("@/lib/api/client");

afterEach(() => {
  vi.restoreAllMocks();
});

/** A fetch that never answers on its own: it ends only when its request is aborted. */
function hangingFetch() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(
    (_input, init) =>
      new Promise((_resolve, reject) => {
        const signal = init?.signal;
        if (signal?.aborted) reject(signal.reason); // as fetch does, given a request already cancelled
        signal?.addEventListener("abort", () => reject(signal.reason));
      }),
  );
}

test("a request that takes too long is given up on, with a message the professor can act on", async () => {
  hangingFetch();
  const failure = await client.apiRequest("/api/slow", { timeoutMs: 50 }).catch((error: unknown) => error);
  expect(failure).toBeInstanceOf(client.ApiError);
  expect(failure).toMatchObject({ code: "timeout", status: 0 });
  expect((failure as Error).message).toMatch(/took too long/);
});

test("a request the page cancels is still a cancellation, not a time-out", async () => {
  hangingFetch();
  const controller = new AbortController();
  const pending = client.apiRequest("/api/slow", { signal: controller.signal, timeoutMs: 60_000 }).catch((error: unknown) => error);
  controller.abort();
  const failure = await pending;
  expect(failure).toBeInstanceOf(DOMException);
  expect((failure as DOMException).name).toBe("AbortError");
});

function Poller({ poll, enabled = true }: { poll: (signal: AbortSignal) => Promise<unknown>; enabled?: boolean }) {
  usePolling(poll, 10, enabled, { immediate: true });
  return null;
}

test("polling never overlaps: the next check waits for the last one to finish", async () => {
  let finish: () => void = () => undefined;
  const poll = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
  await render(<Poller poll={poll} />);
  await expect.poll(() => poll.mock.calls.length).toBe(1);
  await new Promise((resolve) => setTimeout(resolve, 100)); // ten intervals, with the first check still running
  expect(poll).toHaveBeenCalledTimes(1);
  finish();
  await expect.poll(() => poll.mock.calls.length).toBe(2);
});

test("leaving the page cancels the check in flight and stops polling", async () => {
  const signals: AbortSignal[] = [];
  const poll = vi.fn(async (signal: AbortSignal) => {
    signals.push(signal);
  });
  const screen = await render(<Poller poll={poll} />);
  await expect.poll(() => poll.mock.calls.length).toBeGreaterThan(1);
  await screen.unmount();
  const calls = poll.mock.calls.length;
  expect(signals.at(-1)?.aborted).toBe(true);
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(poll).toHaveBeenCalledTimes(calls);
});

test("polling that isn't needed doesn't run", async () => {
  const poll = vi.fn(async () => undefined);
  await render(<Poller poll={poll} enabled={false} />);
  await new Promise((resolve) => setTimeout(resolve, 60));
  expect(poll).not.toHaveBeenCalled();
});
