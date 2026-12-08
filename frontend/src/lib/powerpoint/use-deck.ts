"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/lib/api/client";
import { deckPath, ppt } from "./api";
import type { Deck } from "./types";

type SaveStatus = "saved" | "unsaved" | "saving" | "error" | "conflict";
const delay = 850;

export function useDeck(initial: Deck) {
  const [deck, setDeck] = useState(initial);
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [problem, setProblem] = useState("");
  const [history, setHistory] = useState({ canUndo: false, canRedo: false });
  const live = useRef(initial);
  const saved = useRef(initial);
  const pending = useRef<Promise<Deck> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const conflict = useRef(false);
  const before = useRef<Deck[]>([]);
  const after = useRef<Deck[]>([]);

  const updateHistory = useCallback(() => {
    setHistory({ canUndo: before.current.length > 0, canRedo: after.current.length > 0 });
  }, []);

  const flush = useCallback(async (): Promise<Deck> => {
    if (timer.current) clearTimeout(timer.current);
    if (conflict.current) throw new Error("Resolve the revision conflict before saving.");
    if (pending.current) await pending.current;
    if (live.current === saved.current) return saved.current;
    if (pending.current) return pending.current;
    const snapshot = live.current;
    const save = async () => {
      setStatus("saving");
      try {
        const result = await ppt<Deck>(deckPath(initial.id), { method: "PUT", body: { ...snapshot, revision: saved.current.revision } });
        saved.current = result;
        const unchanged = live.current === snapshot;
        live.current = unchanged ? result : { ...live.current, revision: result.revision };
        setDeck(live.current);
        setStatus(unchanged ? "saved" : "unsaved");
        setProblem("");
        return result;
      } catch (failure) {
        conflict.current = failure instanceof ApiError && failure.status === 409;
        setStatus(conflict.current ? "conflict" : "error");
        setProblem(errorMessage(failure, "Your changes could not be saved."));
        throw failure;
      }
    };
    const request = save();
    pending.current = request;
    try { return await request; } finally { if (pending.current === request) pending.current = null; }
  }, [initial.id]);

  const schedule = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    if (!conflict.current) {
      setStatus("unsaved");
      timer.current = setTimeout(() => void flush().catch(() => {}), delay);
    }
  }, [flush]);

  const replace = useCallback((next: Deck) => {
    live.current = next;
    setDeck(next);
    schedule();
  }, [schedule]);

  const commit = useCallback((apply: (current: Deck) => Deck) => {
    const previous = live.current;
    const next = apply(previous);
    if (previous === next) return;
    before.current = [...before.current.slice(-39), previous];
    after.current = [];
    replace(next);
    updateHistory();
  }, [replace, updateHistory]);

  function step(direction: "undo" | "redo") {
    const [source, destination] = direction === "undo" ? [before, after] : [after, before];
    const next = source.current.pop();
    if (!next) return;
    destination.current.push(live.current);
    replace({ ...next, revision: saved.current.revision });
    updateHistory();
  }

  function useServer(next: Deck, keepUndo = false) {
    if (timer.current) clearTimeout(timer.current);
    before.current = keepUndo ? [...before.current.slice(-39), live.current] : [];
    after.current = [];
    live.current = next;
    saved.current = next;
    conflict.current = false;
    setDeck(next);
    setProblem("");
    setStatus("saved");
    updateHistory();
  }

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (live.current !== saved.current) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      if (timer.current) clearTimeout(timer.current);
      if (live.current !== saved.current && !conflict.current) void flush().catch(() => {});
    };
  }, [flush]);

  async function saveAll() {
    // A second save may be needed when the user changed the deck during a request.
    let result = await flush();
    while (live.current !== saved.current) result = await flush();
    return result;
  }

  return { deck, status, problem, commit, saveAll, useServer,
    undo: () => step("undo"), redo: () => step("redo"),
    ...history };
}
