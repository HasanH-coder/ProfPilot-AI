import { expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { RatingEditor } from "@/components/sources/rating-editor";
import { apiRequest } from "@/lib/api/client";
import type { RatedExam, RatedQuestion } from "@/lib/rated-exams/types";

function question(id: string, label: string, extra: Partial<RatedQuestion> = {}): RatedQuestion {
  return {
    id,
    position: Number(label),
    label,
    prompt: `Question ${label}`,
    questionType: "short_answer",
    marks: 2,
    topic: null,
    percentCorrect: null,
    difficulty: null,
    basis: null,
    predictedDifficulty: null,
    choices: null,
    choiceCounts: null,
    ...extra,
  };
}

const unrated: RatedExam = {
  id: "exam-1",
  courseId: "course-1",
  origin: "uploaded",
  documentId: "document-1",
  assessmentId: null,
  title: "Previous midterm",
  ratedCount: 1,
  predictedCount: 0,
  unratedCount: 2,
  questions: [
    question("q1", "1", { percentCorrect: 90, difficulty: "easy", basis: "measured" }),
    question("q2", "2"),
    question("q3", "3"),
  ],
};

const suggested: RatedExam = {
  ...unrated,
  predictedCount: 2,
  unratedCount: 0,
  questions: [
    unrated.questions[0],
    question("q2", "2", { difficulty: "hard", basis: "predicted", predictedDifficulty: "hard" }),
    question("q3", "3", { difficulty: "medium", basis: "predicted", predictedDifficulty: "medium" }),
  ],
};

test("suggesting levels asks ProfPilot only for the unrated questions", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce(suggested);
  const onSaved = vi.fn();
  await render(<RatingEditor exam={unrated} onSaved={onSaved} />);

  await page.getByRole("button", { name: "Suggest levels for 2 questions" }).click();

  expect(apiRequest).toHaveBeenCalledWith("/api/rated-exams/exam-1/suggestions", { method: "POST" });
  expect(onSaved).toHaveBeenCalledWith(suggested);
});

test("accepting all suggestions makes them ratings to save, and nothing is saved before", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce(suggested);
  await render(<RatingEditor exam={suggested} onSaved={vi.fn()} />);

  await expect.element(page.getByText("ProfPilot's suggestion: choose a level to accept it").first()).toBeVisible();
  await expect.element(page.getByRole("button", { name: /Suggest levels/ })).not.toBeInTheDocument();
  await expect.element(page.getByRole("button", { name: "Save ratings" })).toBeDisabled();

  await page.getByRole("button", { name: "Accept all 2 suggestions" }).click();

  expect(apiRequest).not.toHaveBeenCalled();
  await expect.element(page.getByRole("button", { name: /Accept all/ })).not.toBeInTheDocument();
  const q2 = page.getByRole("group", { name: "Level of question 2" });
  await expect.element(q2.getByRole("button", { name: "Hard" })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "Save 2 ratings" }).click();

  expect(apiRequest).toHaveBeenCalledWith("/api/rated-exams/exam-1/ratings", {
    method: "PUT",
    body: {
      ratings: [
        { questionId: "q2", percentCorrect: null, difficulty: "hard" },
        { questionId: "q3", percentCorrect: null, difficulty: "medium" },
      ],
    },
  });
});

test("a professor's own choice on one question is kept when they accept the rest", async () => {
  await render(<RatingEditor exam={suggested} onSaved={vi.fn()} />);

  await page.getByRole("group", { name: "Level of question 2" }).getByRole("button", { name: "Easy" }).click();
  await page.getByRole("button", { name: "Accept all 1 suggestion" }).click();

  await expect.element(page.getByRole("group", { name: "Level of question 2" }).getByRole("button", { name: "Easy" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect.element(page.getByRole("group", { name: "Level of question 3" }).getByRole("button", { name: "Medium" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("rating a multiple-choice question has no option inputs and leaves its saved counts untouched", async () => {
  const choice = (id: string) => ({ id, text: null, correct: null, error: null });
  const mcq = question("q2", "2", {
    questionType: "mcq",
    difficulty: "hard",
    basis: "predicted",
    predictedDifficulty: "hard",
    choices: [choice("A"), choice("B")],
    choiceCounts: { A: 30, B: 10 },
  });
  vi.mocked(apiRequest).mockResolvedValueOnce(suggested);
  await render(<RatingEditor exam={{ ...suggested, questions: [mcq] }} onSaved={vi.fn()} />);

  await expect.element(page.getByRole("spinbutton", { name: /students who picked choice/i })).not.toBeInTheDocument();
  await page.getByRole("button", { name: "Accept all 1 suggestion" }).click();
  await page.getByRole("button", { name: "Save 1 rating" }).click();

  expect(apiRequest).toHaveBeenCalledWith("/api/rated-exams/exam-1/ratings", {
    method: "PUT",
    body: { ratings: [{ questionId: "q2", percentCorrect: null, difficulty: "hard" }] },
  });
});

const written: RatedExam = {
  ...suggested,
  origin: "generated",
  documentId: null,
  assessmentId: "a-1",
};

test("ticking a level ProfPilot expected makes it the professor's rating to save", async () => {
  await render(<RatingEditor exam={written} onSaved={vi.fn()} />);

  await expect.element(page.getByRole("button", { name: "Save ratings" })).toBeDisabled();
  await page.getByRole("button", { name: "Confirm Hard for question 2" }).click();

  await expect.element(page.getByRole("group", { name: "Level of question 2" }).getByRole("button", { name: "Hard" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect.element(page.getByRole("button", { name: "Confirm Hard for question 2" })).not.toBeInTheDocument();
  await page.getByRole("button", { name: "Save 1 rating" }).click();

  expect(apiRequest).toHaveBeenCalledWith("/api/rated-exams/exam-1/ratings", {
    method: "PUT",
    body: { ratings: [{ questionId: "q2", percentCorrect: null, difficulty: "hard" }] },
  });
});

test("confirming all levels of an exam ProfPilot wrote leaves the ones with results alone", async () => {
  await render(<RatingEditor exam={written} onSaved={vi.fn()} />);

  await page.getByRole("button", { name: "Confirm all 2 levels" }).click();
  await page.getByRole("button", { name: "Save 2 ratings" }).click();

  expect(apiRequest).toHaveBeenCalledWith("/api/rated-exams/exam-1/ratings", {
    method: "PUT",
    body: {
      ratings: [
        { questionId: "q2", percentCorrect: null, difficulty: "hard" },
        { questionId: "q3", percentCorrect: null, difficulty: "medium" },
      ],
    },
  });
});

test("an exam ProfPilot wrote offers no suggestions", async () => {
  await render(<RatingEditor exam={{ ...unrated, origin: "generated", documentId: null, assessmentId: "a-1" }} onSaved={vi.fn()} />);

  await expect.element(page.getByRole("button", { name: "Save ratings" })).toBeVisible();
  await expect.element(page.getByRole("button", { name: /Suggest levels/ })).not.toBeInTheDocument();
});
