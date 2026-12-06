// Ending a voice call (or leaving the page) while it is still being set up stops it for good: a microphone
// or connection that arrives afterwards is let go, not left running unseen. And the call's finished lines are
// saved to the history in order, a failed save tried again before it is given up on.

import { afterEach, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { createTranscriptSaver } from "@/lib/realtime/transcript-saver";
import { useRealtimeCall } from "@/lib/realtime/use-realtime-call";

import { installFakeRealtime } from "./mocks/realtime";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

/** A real microphone-like stream (one live audio track), so a test can see whether it was stopped. */
function liveStream() {
  return new AudioContext().createMediaStreamDestination().stream;
}

/** Counts the connections a call opens. */
function countPeers() {
  const Fake = globalThis.RTCPeerConnection;
  const peers: { remoteSet: boolean }[] = [];
  class Counted extends Fake {
    remoteSet = false;
    constructor() {
      super();
      peers.push(this);
    }
    async setRemoteDescription(description: RTCSessionDescriptionInit) {
      this.remoteSet = true;
      return super.setRemoteDescription(description);
    }
  }
  vi.stubGlobal("RTCPeerConnection", Counted);
  return peers;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 50));

test("ending the call while the browser asks for the microphone lets the microphone go", async () => {
  installFakeRealtime();
  const peers = countPeers();
  const microphone = deferred<MediaStream>();
  vi.mocked(navigator.mediaDevices.getUserMedia).mockImplementation(() => microphone.promise);
  const getClientSecret = vi.fn(async () => "ek_test");
  const { result } = await renderHook(() => useRealtimeCall({ getClientSecret, onToolCall: async () => ({}) }));

  const starting = result.current.start();
  await vi.waitFor(() => expect(result.current.state).toBe("requesting_microphone"));
  result.current.end();
  const stream = liveStream();
  microphone.resolve(stream);
  await starting;
  await settle();

  expect(stream.getAudioTracks().every((track) => track.readyState === "ended")).toBe(true);
  expect(getClientSecret).not.toHaveBeenCalled();
  expect(peers).toHaveLength(0);
  expect(result.current.state).toBe("ended");
  expect(result.current.error).toBeNull();
});

test("leaving the page while the call's secret is fetched opens no connection", async () => {
  installFakeRealtime();
  const peers = countPeers();
  const stream = liveStream();
  vi.mocked(navigator.mediaDevices.getUserMedia).mockImplementation(async () => stream);
  const secret = deferred<string>();
  const { result, unmount } = await renderHook(() =>
    useRealtimeCall({ getClientSecret: () => secret.promise, onToolCall: async () => ({}) }),
  );

  const starting = result.current.start();
  await vi.waitFor(() => expect(result.current.state).toBe("connecting"));
  await unmount();
  secret.resolve("ek_test");
  await starting;
  await settle();

  expect(peers).toHaveLength(0);
  expect(stream.getAudioTracks().every((track) => track.readyState === "ended")).toBe(true);
});

test("ending the call while OpenAI answers leaves the connection closed and unanswered", async () => {
  const realtime = installFakeRealtime();
  const peers = countPeers();
  const answer = deferred<Response>();
  vi.stubGlobal("fetch", () => answer.promise);
  const { result } = await renderHook(() =>
    useRealtimeCall({ getClientSecret: async () => "ek_test", onToolCall: async () => ({}) }),
  );

  const starting = result.current.start();
  await vi.waitFor(() => expect(peers).toHaveLength(1));
  result.current.end();
  answer.resolve(new Response("v=0", { status: 201, headers: { "Content-Type": "application/sdp" } }));
  await starting;
  await settle();

  expect(peers[0].remoteSet).toBe(false);
  expect(realtime.connected()).toBe(false);
  expect(result.current.state).toBe("ended");
  expect(result.current.error).toBeNull();
});

test("a call can be started again after one ended while it was being set up", async () => {
  installFakeRealtime();
  const microphone = deferred<MediaStream>();
  vi.mocked(navigator.mediaDevices.getUserMedia).mockImplementationOnce(() => microphone.promise);
  const { result } = await renderHook(() =>
    useRealtimeCall({ getClientSecret: async () => "ek_test", onToolCall: async () => ({}) }),
  );
  const first = result.current.start();
  await vi.waitFor(() => expect(result.current.state).toBe("requesting_microphone"));
  result.current.end();
  await vi.waitFor(() => expect(result.current.state).toBe("ended"));

  await result.current.start();
  await vi.waitFor(() => expect(result.current.state).toBe("connected"));
  microphone.resolve(liveStream()); // the first start resumes late: it doesn't touch the new call
  await first;
  await settle();
  expect(result.current.state).toBe("connected");
});

test("call lines are saved in order, a failed save tried again before the next", async () => {
  const saved: string[] = [];
  let failures = 2;
  const saver = createTranscriptSaver({ delayMs: 1 });
  const first = saver.add(async () => {
    if (failures-- > 0) throw new Error("offline");
    saved.push("first");
  });
  const second = saver.add(async () => {
    saved.push("second");
  });
  await Promise.all([first, second]);
  expect(saved).toEqual(["first", "second"]);
});

test("a line that still can't be saved is reported, and the next lines are still saved", async () => {
  const onGiveUp = vi.fn();
  const saved: string[] = [];
  const saver = createTranscriptSaver({ delayMs: 1, retries: 2, onGiveUp });
  const attempts = vi.fn(async () => {
    throw new Error("offline");
  });
  await saver.add(attempts);
  await saver.add(async () => {
    saved.push("next");
  });
  expect(attempts).toHaveBeenCalledTimes(3);
  expect(onGiveUp).toHaveBeenCalledTimes(1);
  expect(saved).toEqual(["next"]);
});
