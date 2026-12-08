import type { RatedChoice } from "@/lib/rated-exams/types";

/**
 * Under this share of the answers a wrong choice does no work: almost no student is drawn to it, so the question
 * has one fewer real option. 5% is the usual threshold in item analysis.
 */
export const RARELY_PICKED_PERCENT = 5;

/** The most students (or the largest share) one choice may be given. */
const MOST = 1_000_000;

export type ChoiceShare = {
  choice: RatedChoice;
  /** What was entered for it, or null. */
  value: number | null;
  /** Its share of the answers entered, in percent, or null when nothing was entered for it. */
  share: number | null;
  /**
   * rare_distractor: a wrong choice (or one whose role isn't known) under the threshold. rare_key: the choice marked
   * correct under it, which more often means a wrong key than a hard question.
   */
  flag: "rare_distractor" | "rare_key" | null;
};

/** A count typed for one choice, as a number, or null when empty. NaN when it isn't a valid count. */
export function parseCount(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 && value <= MOST ? value : Number.NaN;
}

/**
 * Each choice's share of the answers. Numbers of students and shares of them both work: a choice's share is its
 * value over the sum of what was entered. Nothing is flagged until at least two choices have a value, so one number
 * alone (always 100%) says nothing.
 */
export function choiceShares(choices: RatedChoice[], values: Record<string, number | null>): ChoiceShare[] {
  const entered = choices.map((choice) => {
    const value = values[choice.id];
    return value === undefined || value === null || Number.isNaN(value) ? null : value;
  });
  const total = entered.reduce<number>((sum, value) => sum + (value ?? 0), 0);
  const counted = entered.filter((value) => value !== null).length;
  return choices.map((choice, index) => {
    const value = entered[index];
    const share = value !== null && total > 0 ? (value / total) * 100 : null;
    const rare = counted >= 2 && share !== null && share < RARELY_PICKED_PERCENT;
    return { choice, value, share, flag: rare ? (choice.correct ? "rare_key" : "rare_distractor") : null };
  });
}

/** A share for display: whole percent, or one decimal under 10%. */
export function formatShare(share: number): string {
  return share < 10 && share !== 0 && !Number.isInteger(share) ? `${share.toFixed(1)}%` : `${Math.round(share)}%`;
}
