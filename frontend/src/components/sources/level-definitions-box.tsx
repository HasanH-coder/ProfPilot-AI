"use client";

import { LoaderCircle, PencilLine, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { apiRequest, errorMessage } from "@/lib/api/client";
import { LEVELS, LEVEL_LABELS, LEVEL_RANGES, type Level } from "@/lib/rated-exams/scale";
import type { LevelDefinitions, RatedExam } from "@/lib/rated-exams/types";

const MAX_CHARACTERS = 1000;

type Words = Record<Level, string>;

const wordsOf = (definitions: LevelDefinitions): Words => ({
  easy: definitions.easy,
  medium: definitions.medium,
  hard: definitions.hard,
});

function origin(definitions: LevelDefinitions): string {
  if (definitions.source === "professor") return "Your definitions";
  if (definitions.writtenFrom === "ratings") return "Written by ProfPilot from your ratings";
  if (definitions.writtenFrom === "material") return "Written by ProfPilot from the course material";
  return "Written by ProfPilot";
}

type Props = {
  courseId: string;
  /** Whether the course has previous exams whose questions are listed, so ProfPilot can rate them again. */
  canRerate: boolean;
  /** The course's exams after ProfPilot rated them again. */
  onRerated: (exams: RatedExam[]) => void;
};

/**
 * What easy, medium and hard mean in one course, in a sentence or two each. ProfPilot writes them (from the
 * professor's ratings, else from the course material); the professor can rewrite them. They are used whenever
 * ProfPilot chooses a level: suggesting levels for previous exams, and planning and writing new exams.
 */
export function LevelDefinitionsBox({ courseId, canRerate, onRerated }: Props) {
  const [definitions, setDefinitions] = useState<LevelDefinitions | null | undefined>(undefined);
  const [editing, setEditing] = useState<Words | null>(null);
  const [working, setWorking] = useState<"draft" | "save" | "rerate" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const path = `/api/courses/${courseId}/level-definitions`;

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<LevelDefinitions | null>(path, { signal: controller.signal })
      .then(setDefinitions)
      .catch((error) => {
        if (controller.signal.aborted) return;
        setDefinitions(null);
        setMessage(errorMessage(error, "The definitions couldn't be loaded."));
      });
    return () => controller.abort();
  }, [path]);

  async function draft() {
    if (definitions?.source === "professor" && !window.confirm("Replace your definitions with new ones written by ProfPilot?")) return;
    setWorking("draft");
    setMessage("ProfPilot is writing the definitions…");
    try {
      const written = await apiRequest<LevelDefinitions>(`${path}/draft`, { method: "POST", freshSession: true });
      setDefinitions(written);
      setEditing(null);
      setMessage(canRerate ? "Written. Re-rate your previous exams to use them for ProfPilot's suggestions." : null);
    } catch (error) {
      setMessage(errorMessage(error, "The definitions couldn't be written. Please try again."));
    } finally {
      setWorking(null);
    }
  }

  async function save() {
    if (!editing) return;
    setWorking("save");
    setMessage(null);
    try {
      const saved = await apiRequest<LevelDefinitions>(path, { method: "PUT", body: editing });
      setDefinitions(saved);
      setEditing(null);
      setMessage(canRerate ? "Saved. Re-rate your previous exams to use them for ProfPilot's suggestions." : "Saved.");
    } catch (error) {
      setMessage(errorMessage(error, "The definitions couldn't be saved. Please try again."));
    } finally {
      setWorking(null);
    }
  }

  async function rerate() {
    setWorking("rerate");
    setMessage("ProfPilot is rating the questions again with these definitions…");
    try {
      const exams = await apiRequest<RatedExam[]>(`${path}/rerate`, { method: "POST", freshSession: true });
      onRerated(exams);
      setMessage("Done. ProfPilot's suggestions follow these definitions now; your own ratings didn't change.");
    } catch (error) {
      setMessage(errorMessage(error, "The questions couldn't be rated again. Please try again."));
    } finally {
      setWorking(null);
    }
  }

  const titleId = `level-definitions-${courseId}`;
  const blank = editing !== null && LEVELS.some((level) => editing[level].trim() === "");

  return (
    <section aria-labelledby={titleId} className="space-y-3 rounded-xl border bg-muted/30 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h4 id={titleId} className="text-sm font-semibold">What the levels mean</h4>
        {definitions && !editing && <Badge variant={definitions.source === "professor" ? "default" : "secondary"}>{origin(definitions)}</Badge>}
      </div>

      {definitions === undefined ? (
        <p className="inline-flex items-center gap-1 text-xs text-muted-foreground"><LoaderCircle className="size-3 animate-spin" /> Loading…</p>
      ) : editing ? (
        <div className="space-y-3">
          {LEVELS.map((level) => (
            <label key={level} className="block space-y-1">
              <span className="text-xs font-medium">{LEVEL_LABELS[level]} <span className="font-normal text-muted-foreground">({LEVEL_RANGES[level]})</span></span>
              <Textarea
                value={editing[level]}
                maxLength={MAX_CHARACTERS}
                rows={2}
                onChange={(event) => setEditing({ ...editing, [level]: event.target.value })}
              />
            </label>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={blank || working !== null} onClick={() => void save()}>
              {working === "save" && <LoaderCircle className="animate-spin" />} Save
            </Button>
            <Button size="sm" variant="ghost" disabled={working !== null} onClick={() => setEditing(null)}>Cancel</Button>
          </div>
        </div>
      ) : definitions ? (
        <>
          <dl className="space-y-2">
            {LEVELS.map((level) => (
              <div key={level}>
                <dt className="text-xs font-medium">{LEVEL_LABELS[level]} <span className="font-normal text-muted-foreground">({LEVEL_RANGES[level]})</span></dt>
                <dd className="text-sm">{definitions[level]}</dd>
              </div>
            ))}
          </dl>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={working !== null} onClick={() => setEditing(wordsOf(definitions))}>
              <PencilLine /> Edit
            </Button>
            <Button size="sm" variant="outline" disabled={working !== null} onClick={() => void draft()}>
              {working === "draft" ? <LoaderCircle className="animate-spin" /> : <Sparkles />} Rewrite with ProfPilot
            </Button>
            {canRerate && (
              <Button size="sm" variant="outline" disabled={working !== null} onClick={() => void rerate()}>
                {working === "rerate" ? <LoaderCircle className="animate-spin" /> : <RefreshCw />} Re-rate with these definitions
              </Button>
            )}
          </div>
        </>
      ) : (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">
            A sentence or two on what makes a question easy, medium or hard in this course. ProfPilot follows them when it
            suggests levels and when it writes exams. It writes them from your ratings, or from the course material if you
            haven&apos;t rated any questions yet.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" disabled={working !== null} onClick={() => void draft()}>
              {working === "draft" ? <LoaderCircle className="animate-spin" /> : <Sparkles />} Write with ProfPilot
            </Button>
            <Button size="sm" variant="ghost" disabled={working !== null} onClick={() => setEditing({ easy: "", medium: "", hard: "" })}>
              <PencilLine /> Write my own
            </Button>
          </div>
        </div>
      )}

      {message && <p className="text-xs text-muted-foreground" role="status">{message}</p>}
    </section>
  );
}
