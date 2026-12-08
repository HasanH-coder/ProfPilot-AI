"use client";

import { Check, CheckCheck, LoaderCircle, Sparkles, TriangleAlert } from "lucide-react";
import { useMemo, useState } from "react";

import { RatedQuestionPreview } from "@/components/sources/rated-question-preview";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiRequest, errorMessage } from "@/lib/api/client";
import { RARELY_PICKED_PERCENT, choiceShares, formatShare, parseCount } from "@/lib/rated-exams/distractors";
import { LEVELS, LEVEL_LABELS, LEVEL_RANGES, levelForPercent, type Level } from "@/lib/rated-exams/scale";
import type { QuestionRating, RatedExam, RatedQuestion } from "@/lib/rated-exams/types";
import { cn } from "@/lib/utils";

/** What the professor has typed for one question, before it is saved: counts are by choice id. */
type Draft = { percent: string; level: Level | null; counts: Record<string, string> };

function draftOf(question: RatedQuestion): Draft {
  // A predicted level is only ProfPilot's guess: it becomes the professor's rating once they choose it.
  const own = question.basis === "measured" || question.basis === "rated";
  return {
    percent: question.percentCorrect !== null ? String(question.percentCorrect) : "",
    level: own ? question.difficulty : null,
    counts: Object.fromEntries(Object.entries(question.choiceCounts ?? {}).map(([id, value]) => [id, String(value)])),
  };
}

/** The counts typed for a question, as numbers (null where empty, NaN where invalid). */
function parsedCounts(draft: Draft): Record<string, number | null> {
  return Object.fromEntries(Object.entries(draft.counts).map(([id, text]) => [id, parseCount(text)]));
}

/** The counts to save: the valid ones typed, or null when none is. */
function countsToSave(draft: Draft): Record<string, number> | null {
  const entries = Object.entries(parsedCounts(draft)).filter((entry): entry is [string, number] => entry[1] !== null && !Number.isNaN(entry[1]));
  return entries.length ? Object.fromEntries(entries) : null;
}

function sameCounts(a: Record<string, string>, b: Record<string, string>): boolean {
  const ids = new Set([...Object.keys(a), ...Object.keys(b)]);
  return [...ids].every((id) => (a[id] ?? "").trim() === (b[id] ?? "").trim());
}

/** The share typed, as a number, or null when empty. NaN when it isn't a valid share. */
function parsePercent(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= 100 ? value : Number.NaN;
}

const sameDraft = (a: Draft, b: Draft) => a.percent.trim() === b.percent.trim() && a.level === b.level && sameCounts(a.counts, b.counts);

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
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const draft = (question: RatedQuestion): Draft =>
    drafts[question.id] ?? saved.get(question.id) ?? { percent: "", level: null, counts: {} };
  const changed = exam.questions.filter((question) => !sameDraft(draft(question), saved.get(question.id)!));
  const invalid = exam.questions.some(
    (question) =>
      Number.isNaN(parsePercent(draft(question).percent)) || Object.values(parsedCounts(draft(question))).some(Number.isNaN),
  );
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

  /** Makes every pending suggestion the professor's own choice, for them to review and save. */
  function acceptAll() {
    setMessage(null);
    setDrafts((current) => ({
      ...current,
      // Keeps any choice counts typed: accepting only sets the level.
      ...Object.fromEntries(pending.map((question) => [question.id, { ...draft(question), level: question.difficulty }])),
    }));
  }

  async function save() {
    setSaving(true);
    setMessage(null);
    try {
      const ratings: QuestionRating[] = changed.map((question) => {
        const current = draft(question);
        const share = parsePercent(current.percent);
        // The level shown is sent with the share: the one the share suggests, or the professor's own choice.
        const rating: QuestionRating = { questionId: question.id, percentCorrect: share, difficulty: current.level };
        return question.choices ? { ...rating, choiceCounts: countsToSave(current) } : rating;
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
          as a share of its marks) and ProfPilot fills in the level. You can still pick a different level if you know
          better, or pick one without a number.
        </p>
        <p className="mt-1">
          {LEVELS.map((level) => `${LEVEL_LABELS[level]}: ${LEVEL_RANGES[level]}`).join(" · ")}
        </p>
        <p className="mt-1">
          For a multiple-choice question you can also enter how many students picked each choice (or what share). A
          wrong choice picked by under {RARELY_PICKED_PERCENT}% of them is flagged: a distractor almost nobody picks
          does no work.
        </p>
        {!uploaded && pending.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" variant="outline" onClick={acceptAll} disabled={saving}>
              <CheckCheck /> Confirm all {pending.length} {pending.length === 1 ? "level" : "levels"}
            </Button>
            <span>
              Levels ProfPilot expected don&apos;t count until you check them. Tick a question when its level matches how
              your students found it; it then counts as your rating once you save.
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
              <Button type="button" size="sm" variant="outline" onClick={acceptAll} disabled={suggesting || saving}>
                <CheckCheck /> Accept all {pending.length} {pending.length === 1 ? "suggestion" : "suggestions"}
              </Button>
            )}
            <span>Suggestions are ProfPilot&apos;s guesses: they count as your ratings only once you accept and save them.</span>
          </div>
        )}
      </div>

      <ol className="divide-y rounded-xl border">
        {exam.questions.map((question) => {
          const current = draft(question);
          const share = parsePercent(current.percent);
          const computed = share !== null && !Number.isNaN(share) ? levelForPercent(share) : null;
          const shown = current.level;
          const predicted = question.basis === "predicted" && share === null && current.level === null ? question.difficulty : null;
          const overridden = computed !== null && shown !== null && shown !== computed;
          const basis = overridden ? "overridden" : computed && shown === computed ? "measured" : shown ? "rated" : predicted ? "predicted" : null;
          return (
            <li key={question.id} className="grid gap-3 p-3 sm:grid-cols-[minmax(0,1fr)_auto]">
              <div className="min-w-0">
                <RatedQuestionPreview question={question} />
                {question.choices && (
                  <ChoiceCounts
                    question={question}
                    counts={current.counts}
                    onChange={(counts) => setDraft(question, { ...current, counts })}
                  />
                )}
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
                      onClick={() => setDraft(question, { ...current, level: predicted })}
                    >
                      <Check /> Confirm
                    </Button>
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

type ChoiceCountsProps = {
  question: RatedQuestion;
  counts: Record<string, string>;
  onChange: (counts: Record<string, string>) => void;
};

/**
 * How many students picked each choice of one multiple-choice question, each choice's share of the answers, and a
 * flag on a wrong choice almost nobody picked. For a question ProfPilot wrote, each wrong choice shows the student
 * error its writer meant it to catch, so the professor sees which errors students really make.
 */
function ChoiceCounts({ question, counts, onChange }: ChoiceCountsProps) {
  const choices = question.choices ?? [];
  const shares = choiceShares(choices, Object.fromEntries(Object.entries(counts).map(([id, text]) => [id, parseCount(text)])));
  return (
    <fieldset className="mt-2 rounded-lg border p-2">
      <legend className="px-1 text-[11px] text-muted-foreground">Students who picked each choice (number or %)</legend>
      <ul className="space-y-1.5">
        {shares.map(({ choice, share, flag }) => {
          const text = counts[choice.id] ?? "";
          const bad = Number.isNaN(parseCount(text));
          return (
            <li key={choice.id} className="text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="w-5 shrink-0 font-medium">{choice.id}</span>
                {choice.text !== null && (
                  <span className="min-w-0 flex-1 truncate" title={choice.text}>
                    {choice.text}
                  </span>
                )}
                {choice.correct && (
                  <Badge variant="secondary" className="text-[10px]">
                    Correct
                  </Badge>
                )}
                <Input
                  type="number"
                  inputMode="decimal"
                  min={0}
                  step="any"
                  className="h-7 w-20"
                  value={text}
                  aria-label={`Students who picked choice ${choice.id} of question ${question.label}`}
                  aria-invalid={bad}
                  onChange={(event) => onChange({ ...counts, [choice.id]: event.target.value })}
                />
                <span className="w-12 text-right text-muted-foreground tabular-nums">{share !== null ? formatShare(share) : ""}</span>
              </div>
              {choice.error && (
                <p className="mt-0.5 pl-7 text-[11px] text-muted-foreground">Meant to catch: {choice.error}</p>
              )}
              {flag && (
                <p className="mt-0.5 inline-flex items-center gap-1 pl-7 text-[11px] text-amber-700 dark:text-amber-400">
                  <TriangleAlert className="size-3" />
                  {flag === "rare_key"
                    ? `Under ${RARELY_PICKED_PERCENT}% chose the answer marked correct: check the key.`
                    : `Rarely picked distractor: under ${RARELY_PICKED_PERCENT}% of students chose it, so it does little work.`}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {shares.some(({ choice }) => Number.isNaN(parseCount(counts[choice.id] ?? ""))) && (
        <p className="mt-1 text-[11px] text-destructive">Enter a number of students or a share, 0 or more.</p>
      )}
    </fieldset>
  );
}
