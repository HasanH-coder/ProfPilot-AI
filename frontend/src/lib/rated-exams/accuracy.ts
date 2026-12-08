import { LEVELS, type Level } from "@/lib/rated-exams/scale";
import type { RatedExam } from "@/lib/rated-exams/types";

/** How ProfPilot's expected levels compare with what the professor's students showed, over a course's exams. */
export type PredictionAccuracy = {
  /** counts[predicted][actual]: questions ProfPilot expected at one level that students found at another. */
  counts: Record<Level, Record<Level, number>>;
  compared: number;
  matched: number;
  /** Students found these easier, or harder, than ProfPilot expected. */
  easier: number;
  harder: number;
};

const rank = (level: Level) => LEVELS.indexOf(level);

/**
 * Every question ProfPilot wrote that now carries the professor's evidence (a share of students or their own level),
 * set against the level ProfPilot expected for it. Null until there is one.
 */
export function predictionAccuracy(exams: RatedExam[]): PredictionAccuracy | null {
  const counts = Object.fromEntries(LEVELS.map((level) => [level, { easy: 0, medium: 0, hard: 0 }])) as PredictionAccuracy["counts"];
  let compared = 0;
  let easier = 0;
  let harder = 0;
  for (const question of exams.flatMap((exam) => exam.questions)) {
    const predicted = question.predictedDifficulty;
    const actual = question.basis === "measured" || question.basis === "rated" ? question.difficulty : null;
    if (!predicted || !actual) continue;
    counts[predicted][actual] += 1;
    compared += 1;
    if (rank(actual) < rank(predicted)) easier += 1;
    if (rank(actual) > rank(predicted)) harder += 1;
  }
  return compared ? { counts, compared, matched: compared - easier - harder, easier, harder } : null;
}
