import { expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { RatingEditor } from "@/components/sources/rating-editor";
import { apiRequest } from "@/lib/api/client";
import type { RatedExam } from "@/lib/rated-exams/types";

const exam: RatedExam = {
  id: "exam-1",
  courseId: "course-1",
  origin: "uploaded",
  documentId: "document-1",
  assessmentId: null,
  title: "Previous midterm",
  ratedCount: 0,
  predictedCount: 0,
  unratedCount: 1,
  questions: [{
    id: "q3",
    position: 1,
    label: "Q3",
    prompt: "In an ROC curve, what is plotted? (a) Precision versus recall (b) True positive rate versus false positive rate (c) Accuracy versus threshold (d) Specificity versus precision",
    questionType: "mcq",
    marks: 4,
    topic: "ROC curves",
    percentCorrect: null,
    difficulty: null,
    basis: null,
    predictedDifficulty: null,
    choices: null,
    choiceCounts: null,
  }],
};

test("the question preview shows the stored choices and preserves unsaved ratings", async () => {
  await render(<RatingEditor exam={exam} onSaved={vi.fn()} />);
  const rating = page.getByRole("spinbutton", { name: /question Q3/i });
  const trigger = page.getByRole("button", { name: "Preview question 3" });
  const preview = page.getByRole("dialog", { name: "Question 3" });

  await rating.fill("62");
  await expect.element(preview).not.toBeInTheDocument();
  await trigger.click();
  await expect.element(preview.getByText("Multiple choice · 4 marks · ROC curves")).toBeVisible();
  await expect.element(preview.getByRole("list", { name: "Answer choices" }).getByText("Specificity versus precision")).toBeVisible();
  await preview.getByRole("button", { name: "Done" }).click();
  await expect.element(preview).not.toBeInTheDocument();
  await expect.element(trigger).toHaveFocus();
  await expect.element(rating).toHaveValue(62);
  await expect.element(page.getByRole("button", { name: "Save 1 rating" })).toBeEnabled();
  expect(apiRequest).not.toHaveBeenCalled();
});

test("formula choices render inline next to their labels", async () => {
  const question = {
    ...exam.questions[0],
    prompt: "Which value of β should be used? (a) β < 1 (b) β = 1 (c) β > 1 (d) β = 0 (e) None of the above",
  };
  await render(<RatingEditor exam={{ ...exam, questions: [question] }} onSaved={vi.fn()} />);
  await page.getByRole("button", { name: "Preview question 3" }).click();
  const choices = page.getByRole("list", { name: "Answer choices" });

  await expect.element(choices.getByText("None of the above")).toBeVisible();
  expect(choices.element().querySelectorAll(".exam-inline-math")).toHaveLength(4);
  expect(choices.element().querySelectorAll(".exam-display-math")).toHaveLength(0);
});
