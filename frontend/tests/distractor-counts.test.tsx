import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { RatingEditor } from "@/components/sources/rating-editor";
import { choiceShares } from "@/lib/rated-exams/distractors";
import type { RatedChoice, RatedExam } from "@/lib/rated-exams/types";

const CHOICES: RatedChoice[] = [
  { id: "A", text: "0.5", correct: false, error: "Forgot to apply the sigmoid" },
  { id: "B", text: "0.73", correct: true, error: null },
  { id: "C", text: "1.0", correct: false, error: "Rounded the probability" },
];

test("a wrong choice under 5% of the answers is flagged; counts and shares both work", () => {
  const counts = choiceShares(CHOICES, { A: 1, B: 30, C: 9 });
  expect(counts.map((c) => c.flag)).toEqual(["rare_distractor", null, null]);
  expect(counts[0].share).toBeCloseTo(2.5);
  const shares = choiceShares(CHOICES, { A: 40, B: 3, C: 57 });
  expect(shares.map((c) => c.flag)).toEqual([null, "rare_key", null]);
  // One number alone says nothing.
  expect(choiceShares(CHOICES, { A: 0 }).every((c) => c.flag === null)).toBe(true);
});

test("the editor shows each wrong choice's error beside its count and flags a rarely picked distractor", async () => {
  const exam: RatedExam = {
    id: "e1",
    courseId: "c1",
    origin: "generated",
    documentId: null,
    assessmentId: "a1",
    title: "Quiz (written by ProfPilot)",
    questions: [
      {
        id: "q1",
        position: 1,
        label: "1",
        prompt: "What is sigmoid(1)?",
        questionType: "mcq",
        marks: 1,
        topic: null,
        percentCorrect: null,
        difficulty: "easy",
        basis: "predicted",
        predictedDifficulty: "easy",
        choices: [...CHOICES, { id: "D", text: null, correct: null, error: null }, { id: "E", text: null, correct: null, error: null }],
        choiceCounts: { A: 1, B: 30, C: 9 },
      },
    ],
    ratedCount: 0,
    predictedCount: 1,
    unratedCount: 0,
  };
  const { container } = await render(<RatingEditor exam={exam} onSaved={() => {}} />);
  await expect.element(page.getByText("Meant to catch: Forgot to apply the sigmoid")).toBeVisible();
  await expect.element(page.getByText(/Rarely picked distractor/)).toBeVisible();
  await expect.element(page.getByRole("spinbutton", { name: "Students who picked choice A of question 1" })).toHaveValue(1);

  const responseInputs = Array.from(container.querySelectorAll<HTMLInputElement>("fieldset input"));
  const rows = () => new Set(responseInputs.map((input) => input.getBoundingClientRect().top));
  expect(responseInputs).toHaveLength(5);
  expect(rows().size).toBe(1);

  try {
    await page.viewport(390, 844);
    expect(rows().size).toBeGreaterThan(1);
    expect(responseInputs.every((input) => input.getBoundingClientRect().right <= 390)).toBe(true);
  } finally {
    await page.viewport(1280, 900);
  }
});
