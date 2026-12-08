"use client";

import { Check, CheckCheck, LoaderCircle, Sparkles, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";

import { RatedQuestionPreview } from "@/components/sources/rated-question-preview";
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
  // A predicted level is only ProfPilot's guess: it becomes the professor's rating once they choose it.
  const own = question.basis === "measured" || question.basis === "rated";
  return {
    percent: question.percentCorrect !== null ? String(question.percentCorrect) : "",
    level: own ? question.difficulty : null,
  };
}

/** The share typed, as a number, or null when empty. NaN when it isn't a valid share. */
function parsePercent(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 100 ? value : Number.NaN;
}

const sameDraft = (a: Draft, b: Draft) => a.percent.trim() === b.percent.trim() && a.level === b.level;

const BASIS_TEXT: Record<"measured" | "rated" | "overridden" | "predicted", string> = {
  measured: "From student results",
  rated: "Your rating",
  overridden: "Your rating",
  predicted: "ProfPilot's guess, not checked",
};
// On a previous exam, a predicted level is a suggestion ProfPilot made for the professor to accept or change.
const SUGGESTED_TEXT = "ProfPilot's suggestion: choose a level to accept it";

/**
 * The questions whose level is still only ProfPilot's (its suggestion for a previous exam, or the level it expected
 * for an exam it wrote) and that the professor hasn't rated in this editor yet. Confirming one makes that level the
 * professor's rating, so it counts like any other.
 */
function pendingSuggestions(exam: RatedExam, draft: (question: RatedQuestion) => Draft): RatedQuestion[] {
  return exam.questions.filter((question) => {
    const current = draft(question);
    return question.basis === "predicted" && question.difficulty !== null && current.level === null && current.percent.trim() === "";
  });
}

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
  const [suggesting, setSuggesting] = useState(false);
  const [confirming, setConfirming] = useState<Set<string>>(() => new Set());
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const draft = (question: RatedQuestion): Draft =>
    drafts[question.id] ?? saved.get(question.id) ?? { percent: "", level: null };
  const changed = exam.questions.filter((question) => !sameDraft(draft(question), saved.get(question.id)!));
  const invalid = exam.questions.some((question) => Number.isNaN(parsePercent(draft(question).percent)));
  const uploaded = exam.origin === "uploaded";
  const unrated = exam.questions.filter((question) => question.difficulty === null).length;
  const pending = pendingSuggestions(exam, draft);

  function setDraft(question: RatedQuestion, next: Draft) {
    setMessage(null);
    setDrafts((current) => ({ ...current, [question.id]: next }));
  }

  async function suggest() {
    setSuggesting(true);
    setMessage(null);
    try {
      const reply = await apiRequest<RatedExam>(`/api/rated-exams/${exam.id}/suggestions`, { method: "POST" });
      onSaved(reply);
      setMessage({ kind: "ok", text: "ProfPilot suggested a level for each question. Check them, then accept or change them." });
    } catch (error) {
      setMessage({ kind: "error", text: errorMessage(error, "ProfPilot couldn't suggest levels. Please try again.") });
    } finally {
      setSuggesting(false);
    }
  }

  /**
   * Makes ProfPilot's level the professor's own rating for these questions and saves it at once, so a confirmed
   * level counts even if the editor is closed without pressing Save. Other unsaved changes stay as they are.
   */
  async function confirm(questions: RatedQuestion[]) {
    const ids = questions.map((question) => question.id);
    setMessage(null);
    setConfirming((current) => new Set([...current, ...ids]));
    // Shown as chosen straight away; if the save fails it stays as an unsaved change for Save to retry.
    setDrafts((current) => ({
      ...current,
      ...Object.fromEntries(questions.map((question) => [question.id, { ...draft(question), level: question.difficulty }])),
    }));
    try {
      const ratings: QuestionRating[] = questions.map((question) => ({
        questionId: question.id,
        percentCorrect: null,
        difficulty: question.difficulty,
      }));
      const reply = await apiRequest<RatedExam>(`/api/rated-exams/${exam.id}/ratings`, { method: "PUT", body: { ratings } });
      // The saved exam now holds these levels, so their drafts match it and are no longer unsaved changes.
      onSaved(reply);
      setMessage({ kind: "ok", text: questions.length === 1 ? "Level confirmed." : `${questions.length} levels confirmed.` });
    } catch (error) {
      setMessage({ kind: "error", text: errorMessage(error, "The level couldn't be saved. Press Save to try again.") });
    } finally {
      setConfirming((current) => new Set([...current].filter((id) => !ids.includes(id))));
    }
  }

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const ratings: QuestionRating[] = changed.map((question) => {
        const current = draft(question);
        const share = parsePercent(current.percent);
        // The level shown is sent with the share: the one the share suggests, or the professor's own choice.
        return { questionId: question.id, percentCorrect: share, difficulty: current.level };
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
          Enter the percentage correct, or pick a level. For questions with several marks, use the class average
          as a percentage of the available marks.
        </p>
        <p className="mt-1">
          {LEVELS.map((level) => `${LEVEL_LABELS[level]}: ${LEVEL_RANGES[level]}`).join(" · ")}
        </p>
        {!uploaded && pending.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" variant="outline" onClick={() => void confirm(pending)} disabled={saving || confirming.size > 0}>
              <CheckCheck /> Confirm all {pending.length} {pending.length === 1 ? "level" : "levels"}
            </Button>
            <span>
              Levels ProfPilot expected don&apos;t count until you check them. Confirm a question when its level matches how
              your students found it; it is saved as your rating straight away.
            </span>
          </div>
        )}
        {uploaded && (unrated > 0 || pending.length > 0) && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {unrated > 0 && (
              <Button type="button" size="sm" variant="outline" onClick={() => void suggest()} disabled={suggesting || saving}>
                {suggesting ? <LoaderCircle className="animate-spin" /> : <Sparkles />}
                {suggesting ? "Suggesting levels…" : `Suggest levels for ${unrated} ${unrated === 1 ? "question" : "questions"}`}
              </Button>
            )}
            {pending.length > 0 && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void confirm(pending)}
                disabled={suggesting || saving || confirming.size > 0}
              >
                <CheckCheck /> Accept all {pending.length} {pending.length === 1 ? "suggestion" : "suggestions"}
              </Button>
            )}
            <span>Suggestions are ProfPilot&apos;s guesses: they count as your ratings only once you accept them.</span>
          </div>
        )}
      </div>

      <ol className="space-y-3">
        {exam.questions.map((question) => {
          const current = draft(question);
          const share = parsePercent(current.percent);
          const computed = share !== null && !Number.isNaN(share) ? levelForPercent(share) : null;
          const shown = current.level;
          const predicted = question.basis === "predicted" && share === null && current.level === null ? question.difficulty : null;
          const overridden = computed !== null && shown !== null && shown !== computed;
          const basis = overridden ? "overridden" : computed && shown === computed ? "measured" : shown ? "rated" : predicted ? "predicted" : null;
          return (
            <li key={question.id} className="grid min-w-0 gap-3 rounded-xl border bg-card p-4 sm:gap-4 sm:p-5">
              <RatedQuestionPreview question={question} />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <span>% correct</span>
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
                      // Typing a share fills in the level it suggests (the professor may still change it).
                      onChange={(event) => {
                        const typed = parsePercent(event.target.value);
                        const suggested = typed !== null && !Number.isNaN(typed) ? levelForPercent(typed) : null;
                        setDraft(question, {
                          ...current,
                          percent: event.target.value,
                          level: suggested ?? (typed === null ? current.level : null),
                        });
                      }}
                    />
                  </label>
                  <div role="group" aria-label={`Level of question ${question.label}`} className="inline-flex overflow-hidden rounded-lg border">
                    {LEVELS.map((level) => (
                      <button
                        key={level}
                        type="button"
                        aria-pressed={shown === level}
                        className={cn(
                          "px-2.5 py-1 text-xs font-medium transition-colors",
                          shown === level ? "bg-primary text-primary-foreground" : "hover:bg-muted",
                          predicted === level && shown === null && "bg-muted text-muted-foreground italic",
                        )}
                        // Keeps the share: with one typed, choosing another level overrides what it suggests.
                        onClick={() => setDraft(question, { ...current, level: current.level === level && computed === null ? null : level })}
                      >
                        {LEVEL_LABELS[level]}
                      </button>
                    ))}
                  </div>
                  {predicted && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      aria-label={`Confirm ${LEVEL_LABELS[predicted]} for question ${question.label}`}
                      onClick={() => void confirm([question])}
                      disabled={saving || confirming.has(question.id)}
                    >
                      <Check /> Confirm
                    </Button>
                  )}
                  {confirming.has(question.id) && (
                    <LoaderCircle className="size-3.5 animate-spin text-muted-foreground" aria-label="Saving the level" />
                  )}
                </div>
                <p className="text-[11px] text-muted-foreground" aria-live="polite">
                  {Number.isNaN(share) ? (
                    <span className="text-destructive">Enter a number from 0 to 100.</span>
                  ) : basis === "overridden" && computed ? (
                    `${LEVEL_LABELS[computed]} by the share; you chose ${LEVEL_LABELS[shown!]}`
                  ) : basis === "predicted" && uploaded ? (
                    SUGGESTED_TEXT
                  ) : basis ? (
                    BASIS_TEXT[basis]
                  ) : (
                    "Not rated yet"
                  )}
                  {question.predictedDifficulty && basis !== "predicted" && ` · ProfPilot expected ${LEVEL_LABELS[question.predictedDifficulty]}`}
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
