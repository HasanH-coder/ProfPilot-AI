import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { PredictionAccuracyTable } from "@/components/sources/prediction-accuracy";
import { predictionAccuracy } from "@/lib/rated-exams/accuracy";
import type { Level } from "@/lib/rated-exams/scale";
import type { Basis, RatedExam, RatedQuestion } from "@/lib/rated-exams/types";

function question(position: number, predicted: Level | null, difficulty: Level | null, basis: Basis | null): RatedQuestion {
  return {
    id: `q${position}`,
    position,
    label: String(position),
    prompt: `Question ${position}`,
    questionType: "mcq",
    marks: 1,
    topic: null,
    percentCorrect: basis === "measured" ? 50 : null,
    difficulty,
    basis,
    predictedDifficulty: predicted,
    choices: null,
    choiceCounts: null,
  };
}

function exam(questions: RatedQuestion[]): RatedExam {
  return {
    id: "e1",
    courseId: "c1",
    origin: "generated",
    documentId: null,
    assessmentId: "a1",
    title: "Midterm (written by ProfPilot)",
    questions,
    ratedCount: 0,
    predictedCount: 0,
    unratedCount: 0,
  };
}

const RESULTS = exam([
  question(1, "hard", "medium", "measured"), // easier than expected
  question(2, "hard", "hard", "rated"),
  question(3, "easy", "easy", "measured"),
  question(4, "easy", "medium", "rated"), // harder than expected
  question(5, "medium", "medium", "predicted"), // no results yet: not compared
  question(6, null, "hard", "rated"), // no prediction kept: not compared
]);

test("only questions with both ProfPilot's level and the professor's results are compared", () => {
  const accuracy = predictionAccuracy([RESULTS]);
  expect(accuracy).toMatchObject({ compared: 4, matched: 2, easier: 1, harder: 1 });
  expect(accuracy?.counts.hard).toEqual({ easy: 0, medium: 1, hard: 1 });
  expect(accuracy?.counts.easy).toEqual({ easy: 1, medium: 1, hard: 0 });
  expect(predictionAccuracy([exam([question(1, "hard", "hard", "predicted")])])).toBeNull();
});

test("the table says how often ProfPilot's level matched, and which way it missed", async () => {
  await render(<PredictionAccuracyTable exams={[RESULTS]} />);
  await expect.element(page.getByText("2 of 4", { exact: true })).toBeVisible();
  await expect.element(page.getByText("Harder than expected", { exact: true })).toBeVisible();
  await expect.element(page.getByText("Easier than expected", { exact: true })).toBeVisible();
  await expect.element(page.getByRole("row", { name: /^Hard Medium 1$/ })).toBeVisible();
  await expect.element(page.getByRole("row", { name: /^Hard Hard 1$/ })).toBeVisible();
  await expect.element(page.getByRole("row", { name: /^Hard Easy/ })).not.toBeInTheDocument();
});

test("nothing is shown before any question ProfPilot wrote has results", async () => {
  const { container } = await render(<PredictionAccuracyTable exams={[exam([question(1, "medium", "medium", "predicted")])]} />);
  expect(container.textContent).toBe("");
});
