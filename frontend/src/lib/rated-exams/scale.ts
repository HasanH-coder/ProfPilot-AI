// What easy, medium and hard mean: the share of students who answer a question correctly.
// Mirrored in backend/app/domain/difficulty_scale.py, which decides the level that is saved;
// this copy only previews it while a professor types.

export const LEVELS = ["easy", "medium", "hard"] as const;
export type Level = (typeof LEVELS)[number];

/** 75% and above is easy; under 33% is hard; everything between is medium. */
export const EASY_AT_LEAST = 75;
export const HARD_BELOW = 33;

export const LEVEL_LABELS: Record<Level, string> = { easy: "Easy", medium: "Medium", hard: "Hard" };

export const LEVEL_RANGES: Record<Level, string> = {
  easy: `${EASY_AT_LEAST}% or more of students correct`,
  medium: `${HARD_BELOW}% to under ${EASY_AT_LEAST}% correct`,
  hard: `under ${HARD_BELOW}% correct`,
};

/** The level of a question that this share (0-100) of students answered correctly, or null if it isn't one. */
export function levelForPercent(percent: number | null): Level | null {
  if (percent === null || !Number.isFinite(percent) || percent < 0 || percent > 100) return null;
  if (percent >= EASY_AT_LEAST) return "easy";
  if (percent < HARD_BELOW) return "hard";
  return "medium";
}
