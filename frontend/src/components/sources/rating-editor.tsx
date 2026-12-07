"use client";

import { Check, LoaderCircle, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiRequest, errorMessage } from "@/lib/api/client";
import { LEVELS, LEVEL_LABELS, LEVEL_RANGES, levelForPercent, type Level } from "@/lib/rated-exams/scale";
import type { QuestionRating, RatedExam, RatedQuestion } from "@/lib/rated-exams/types";
import { cn } from "@/lib/utils";

/** What the professor has typed for one question, before it is saved. */
type Draft = { percent: string; level: Level | null };

function draftOf(question: RatedQuestion): Draft {
  if (question.basis === "measured" && question.percentCorrect !== null) {
    return { percent: String(question.percentCorrect), level: null };
  }
  // A predicted level is only a suggestion: it becomes the professor's rating once they choose it.
  return { percent: "", level: question.basis === "rated" ? question.difficulty : null };
}

/** The share typed, as a number, or null when empty. NaN when it isn't a valid share. */
function parsePercent(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 100 ? value : Number.NaN;
}

const sameDraft = (a: Draft, b: Draft) => a.percent.trim() === b.percent.trim() && a.level === b.level;

const BASIS_TEXT = {
  measured: "From student results",
  rated: "Your rating",
  predicted: "ProfPilot's guess, not checked",
} as const;

type RatingEditorProps = {
  exam: RatedExam;
  onSaved: (exam: RatedExam) => void;
};

/**
 * Where a professor says how hard each question of an exam was for their students: the share of students
 * who answered it correctly (the level then follows by the shared scale), or just a level.
 */
export function RatingEditor({ exam, onSaved }: RatingEditorProps) {
  const saved = useMemo(() => new Map(exam.questions.map((question) => [question.id, draftOf(question)])), [exam]);
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() => Object.fromEntries(saved));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const draft = (question: RatedQuestion): Draft => drafts[question.id] ?? saved.get(question.id) ?? { percent: "", level: null };
  const changed = exam.questions.filter((question) => !sameDraft(draft(question), saved.get(question.id)!));
  const invalid = exam.questions.some((question) => Number.isNaN(parsePercent(draft(question).percent)));

  function setDraft(question: RatedQuestion, next: Draft) {
    setMessage(null);
    setDrafts((current) => ({ ...current, [question.id]: next }));
  }

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const ratings: QuestionRating[] = changed.map((question) => {
        const { percent, level } = draft(question);
        const share = parsePercent(percent);
        // A share decides the level; a level is only sent when there is no share.
        return { questionId: question.id, percentCorrect: share, difficulty: share === null ? level : null };
      });
      const reply = await apiRequest<RatedExam>(`/api/rated-exams/${exam.id}/ratings`, { method: "PUT", body: { ratings } });
      onSaved(reply);
      setDrafts(Object.fromEntries(reply.questions.map((question) => [question.id, draftOf(question)])));
      setMessage({ kind: "ok", text: "Saved." });
    } catch (error) {
      setMessage({ kind: "error", text: errorMessage(error, "The ratings couldn't be saved. Please try again.") });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="rounded-lg bg-muted/40 p-3 text-xs text-muted-foreground">
        <p className="font-medium text-foreground">How hard was each question for your students?</p>
        <p className="mt-1">
          Enter the share of students who answered it correctly (for a question with several marks, the class average
          as a share of its marks) and ProfPilot works out the level. Don&apos;t have the numbers? Pick a level from
          experience instead.
        </p>
        <p className="mt-1">
          {LEVELS.map((level) => `${LEVEL_LABELS[level]}: ${LEVEL_RANGES[level]}`).join(" · ")}
        </p>
      </div>

      <ol className="divide-y rounded-xl border">
        {exam.questions.map((question) => {
          const current = draft(question);
          const share = parsePercent(current.percent);
          const computed = share !== null && !Number.isNaN(share) ? levelForPercent(share) : null;
          const shown = computed ?? current.level;
          const predicted = question.basis === "predicted" && share === null && current.level === null ? question.difficulty : null;
          const basis = computed ? "measured" : current.level ? "rated" : predicted ? "predicted" : null;
          return (
            <li key={question.id} className="grid gap-3 p-3 sm:grid-cols-[minmax(0,1fr)_auto]">
              <div className="min-w-0">
                <p className="text-xs font-medium text-muted-foreground">
                  Question {question.label}
                  {question.questionType ? ` · ${question.questionType.replace("_", " ")}` : ""}
                  {question.marks !== null ? ` · ${question.marks} ${question.marks === 1 ? "mark" : "marks"}` : ""}
                  {question.topic ? ` · ${question.topic}` : ""}
                </p>
                <p className="mt-1 line-clamp-3 text-sm whitespace-pre-line" title={question.prompt}>{question.prompt}</p>
              </div>
              <div className="flex flex-col gap-2 sm:items-end">
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <span className="sr-only sm:not-sr-only">% correct</span>
                    <Input
                      type="number"
                      inputMode="decimal"
                      min={0}
                      max={100}
                      step="any"
                      className="w-20"
                      value={current.percent}
                      aria-label={`Percent of students who answered question ${question.label} correctly`}
                      aria-invalid={Number.isNaN(share)}
                      onChange={(event) => setDraft(question, { percent: event.target.value, level: null })}
                    />
                  </label>
                  <div role="group" aria-label={`Level of question ${question.label}`} className="inline-flex overflow-hidden rounded-lg border">
                    {LEVELS.map((level) => (
                      <button
                        key={level}
                        type="button"
                        aria-pressed={shown === level}
                        // With a share typed, the level follows it; clear the share to choose a level by hand.
                        disabled={computed !== null}
                        className={cn(
                          "px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-default",
                          shown === level ? "bg-primary text-primary-foreground" : "hover:bg-muted disabled:hover:bg-transparent",
                          predicted === level && shown === null && "bg-muted text-muted-foreground italic",
                        )}
                        onClick={() => setDraft(question, { percent: "", level: current.level === level ? null : level })}
                      >
                        {LEVEL_LABELS[level]}
                      </button>
                    ))}
                  </div>
                </div>
                <p className="text-[11px] text-muted-foreground" aria-live="polite">
                  {Number.isNaN(share) ? (
                    <span className="text-destructive">Enter a number from 0 to 100.</span>
                  ) : basis ? (
                    BASIS_TEXT[basis]
                  ) : (
                    "Not rated yet"
                  )}
                </p>
              </div>
            </li>
          );
        })}
      </ol>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" onClick={() => void save()} disabled={saving || changed.length === 0 || invalid}>
          {saving ? <LoaderCircle className="animate-spin" /> : <Check />}
          {changed.length > 0 ? `Save ${changed.length} ${changed.length === 1 ? "rating" : "ratings"}` : "Save ratings"}
        </Button>
        {message && (
          <p
            role="status"
            className={cn("inline-flex items-center gap-1 text-xs", message.kind === "error" ? "text-destructive" : "text-emerald-700 dark:text-emerald-400")}
          >
            {message.kind === "error" && <TriangleAlert className="size-3" />}
            {message.text}
          </p>
        )}
        <Badge variant="secondary" className="ml-auto">
          {exam.ratedCount} of {exam.questions.length} rated
        </Badge>
      </div>
    </div>
  );
}
