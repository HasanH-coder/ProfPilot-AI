import { expect, test } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { CoursesSection, PreferencesCard, ProfileCard, TasksCard } from "@/components/home/home-overview";
import { homeTasks, readLearned, type CourseOverview } from "@/lib/home/overview";

const definitions = {
  easy: "Recall of one definition.",
  medium: "Applying one method in a few steps.",
  hard: "Combining several ideas in a new setting.",
  source: "ai" as const,
  writtenFrom: "ratings" as const,
};

const cmps: CourseOverview = {
  id: "c1",
  code: "CMPS 262",
  name: "Data Science",
  definitions,
  evidence: { exams: 2, sourceExams: 1, questions: 32, easy: 11, medium: 18, hard: 3 },
};
const proba: CourseOverview = { id: "c2", code: "Proba", name: null, definitions: null, evidence: null };

test("tasks list what the professor still has to check, course by course", () => {
  const tasks = homeTasks(
    [cmps, proba],
    [
      { id: "e1", courseId: "c1", origin: "uploaded", documentId: "d1", title: "Spring midterm" },
      { id: "e2", courseId: "c1", origin: "generated", documentId: null, title: "Midterm (written by ProfPilot)" },
      { id: "e3", courseId: "c2", origin: "uploaded", documentId: "d3", title: "Quiz 1" },
    ],
    [
      // e1: every question rated by the professor: nothing to do.
      { examId: "e1", difficulty: "easy", basis: "rated" },
      { examId: "e1", difficulty: "hard", basis: "measured" },
      // e2: two levels ProfPilot expected, one with results.
      { examId: "e2", difficulty: "hard", basis: "predicted" },
      { examId: "e2", difficulty: "easy", basis: "predicted" },
      { examId: "e2", difficulty: "medium", basis: "measured" },
      // e3: one unrated question and one suggestion.
      { examId: "e3", difficulty: null, basis: null },
      { examId: "e3", difficulty: "medium", basis: "predicted" },
    ],
    [
      { id: "d1", courseId: "c1", name: "midterm.pdf" },
      { id: "d3", courseId: "c2", name: "quiz.pdf" },
      { id: "d4", courseId: "c2", name: "final 2024.pdf" },
    ],
  );

  expect(tasks.map((task) => task.text)).toEqual([
    "Proba: rate the questions of “final 2024.pdf”",
    "CMPS 262, “Midterm (written by ProfPilot)”: 2 levels ProfPilot expected, not checked by you",
    "Proba, “Quiz 1”: 1 question not rated, 1 suggestion to accept or change",
    "Proba: say what easy, medium and hard mean",
  ]);
  expect(tasks[0].href).toBe("/workspace/sources#course-c2");
});

test("learned preferences are read safely from whatever was stored", () => {
  expect(readLearned({ summary: ["Prefers scenario questions", 3], based_on: 2 })).toEqual({ lines: ["Prefers scenario questions"], basedOn: 2 });
  expect(readLearned(null)).toEqual({ lines: [], basedOn: 0 });
  expect(readLearned([1, 2])).toEqual({ lines: [], basedOn: 0 });
});

test("each course shows its ratings and what the levels mean, or a way to write them", async () => {
  await render(<CoursesSection courses={[cmps, proba]} />);

  const first = page.getByRole("article", { name: "CMPS 262" });
  await expect.element(first.getByText("32 rated questions from 2 exams")).toBeVisible();
  await expect.element(first.getByText("18 medium")).toBeVisible();
  await expect.element(first.getByText("Written by ProfPilot from your ratings")).toBeVisible();
  await expect.element(first.getByText("Combining several ideas in a new setting.")).toBeVisible();

  const second = page.getByRole("article", { name: "Proba" });
  await expect.element(second.getByText(/No rated questions yet/)).toBeVisible();
  await expect.element(second.getByRole("link", { name: "Write them in Sources" })).toHaveAttribute("href", "/workspace/sources#course-c2");
});

test("the profile shows who the professor is", async () => {
  await render(
    <ProfileCard professor={{ id: "p1", email: "prof@example.edu", fullName: "Mostafa Bd", institution: "AUB" }} courses={2} />,
  );

  await expect.element(page.getByText("Mostafa Bd")).toBeVisible();
  await expect.element(page.getByText("prof@example.edu")).toBeVisible();
  await expect.element(page.getByText("AUB")).toBeVisible();
  await expect.element(page.getByText("MB")).toBeInTheDocument();
});

test("with nothing waiting, the professor is told so", async () => {
  await render(<TasksCard tasks={[]} />);

  await expect.element(page.getByText(/Nothing waiting/)).toBeVisible();
});

test("the preferences card shows the notes and a few learned lines", async () => {
  const learned = ["One", "Two", "Three", "Four", "Five", "Six", "Seven"];
  await render(<PreferencesCard preferences={{ notes: "Avoid trick questions.", learningEnabled: true, learned, basedOn: 3 }} />);

  await expect.element(page.getByText("Avoid trick questions.")).toBeVisible();
  await expect.element(page.getByText("Learned from 3 finalized exams")).toBeVisible();
  await expect.element(page.getByText("Five")).toBeVisible();
  await expect.element(page.getByText("Six")).not.toBeInTheDocument();
  await expect.element(page.getByText("and 2 more in Preferences")).toBeVisible();
});
