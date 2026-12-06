// Saves the finished lines of a voice call to the conversation history, one at a time, in the order they
// were said. A save that fails (a dropped connection, a busy server) is tried again a few times before the
// next line is saved, so a passing problem doesn't leave a gap in the history or put lines out of order.
// A line that still couldn't be saved is reported, so the page can say so.

export type TranscriptSaver = {
  /** Queues one save; resolves once it is saved, or given up on. */
  add: (save: () => Promise<unknown>) => Promise<void>;
};

type Options = {
  /** Tries after the first. */
  retries?: number;
  /** The wait before the first retry; doubled before each next one. */
  delayMs?: number;
  /** Called once for each line that couldn't be saved. */
  onGiveUp?: () => void;
};

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function createTranscriptSaver({ retries = 3, delayMs = 1000, onGiveUp }: Options = {}): TranscriptSaver {
  let queue: Promise<void> = Promise.resolve();

  async function saveWithRetries(save: () => Promise<unknown>) {
    for (let attempt = 0; ; attempt++) {
      try {
        await save();
        return;
      } catch {
        if (attempt >= retries) {
          onGiveUp?.();
          return;
        }
        await wait(delayMs * 2 ** attempt);
      }
    }
  }

  return {
    add(save) {
      queue = queue.then(() => saveWithRetries(save));
      return queue;
    },
  };
}
