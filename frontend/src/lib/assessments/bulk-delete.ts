// Helpers for deleting several assessments at once. Kept apart from the Server
// Actions (a "use server" file may only export async actions) so they can be tested.

/** The most assessments one request may delete. */
export const MAX_BULK_DELETE = 200;

/** How many assessments are deleted at the same time. */
export const BULK_DELETE_CONCURRENCY = 4;

/** An AI job whose heartbeat is older than this was interrupted (as on the server: jobs.STALE_AFTER). */
export const RUN_STALE_AFTER_MS = 3 * 60 * 1000;

export const RUNNING_JOB_ERROR =
  "An AI job is still running on this assessment. Wait until it finishes, then try again.";

/** True when a run that says it is running is really still working (its heartbeat is recent). */
export function isLiveRun(
  run: { status: string; heartbeat_at: string | null; started_at: string | null },
  now: number = Date.now(),
) {
  if (run.status !== "running") return false;
  const when = Date.parse(run.heartbeat_at ?? run.started_at ?? "");
  return Number.isFinite(when) && now - when <= RUN_STALE_AFTER_MS;
}

/** Runs `work` on every item, at most `limit` at a time, and returns the results in the items' order. */
export async function mapLimited<T, R>(
  items: readonly T[],
  limit: number,
  work: (item: T) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const index = next++;
      results[index] = await work(items[index]);
    }
  }
  await Promise.all(Array.from({ length: Math.min(Math.max(1, limit), items.length) }, worker));
  return results;
}
