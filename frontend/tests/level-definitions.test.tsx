import { expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { LevelDefinitionsBox } from "@/components/sources/level-definitions-box";
import { apiRequest } from "@/lib/api/client";
import type { LevelDefinitions, RatedExam } from "@/lib/rated-exams/types";

const written: LevelDefinitions = {
  courseId: "course-1",
  easy: "Recall of one definition.",
  medium: "Applying one method in a few steps.",
  hard: "Combining several ideas in a new setting.",
  source: "ai",
  writtenFrom: "material",
  updatedAt: null,
};

const PATH = "/api/courses/course-1/level-definitions";

test("with nothing written, ProfPilot writes the definitions on request", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce(null).mockResolvedValueOnce(written);
  await render(<LevelDefinitionsBox courseId="course-1" canRerate={false} onRerated={vi.fn()} />);

  await page.getByRole("button", { name: "Write with ProfPilot" }).click();

  expect(apiRequest).toHaveBeenCalledWith(`${PATH}/draft`, { method: "POST", freshSession: true });
  await expect.element(page.getByText("Combining several ideas in a new setting.")).toBeVisible();
  await expect.element(page.getByText("Written by ProfPilot from the course material")).toBeVisible();
  await expect.element(page.getByRole("button", { name: /Re-rate/ })).not.toBeInTheDocument();
});

test("the professor edits the definitions and saves their own words", async () => {
  const saved: LevelDefinitions = { ...written, hard: "A proof they haven't seen.", source: "professor" };
  vi.mocked(apiRequest).mockResolvedValueOnce(written).mockResolvedValueOnce(saved);
  await render(<LevelDefinitionsBox courseId="course-1" canRerate onRerated={vi.fn()} />);

  await page.getByRole("button", { name: "Edit" }).click();
  const hard = page.getByRole("textbox", { name: /Hard/ });
  await hard.fill("");
  await expect.element(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await hard.fill("A proof they haven't seen.");
  await page.getByRole("button", { name: "Save" }).click();

  expect(apiRequest).toHaveBeenCalledWith(PATH, {
    method: "PUT",
    body: { easy: written.easy, medium: written.medium, hard: "A proof they haven't seen." },
  });
  await expect.element(page.getByText("Your definitions")).toBeVisible();
  await expect.element(page.getByText(/Saved\. Re-rate your previous exams/)).toBeVisible();
});

test("re-rating hands the course's exams back to the list", async () => {
  const exams = [{ id: "exam-1" }] as RatedExam[];
  vi.mocked(apiRequest).mockResolvedValueOnce(written).mockResolvedValueOnce(exams);
  const onRerated = vi.fn();
  await render(<LevelDefinitionsBox courseId="course-1" canRerate onRerated={onRerated} />);

  await page.getByRole("button", { name: "Re-rate with these definitions" }).click();

  expect(apiRequest).toHaveBeenCalledWith(`${PATH}/rerate`, { method: "POST", freshSession: true });
  await vi.waitFor(() => expect(onRerated).toHaveBeenCalledWith(exams));
  await expect.element(page.getByText(/your own ratings didn't change/)).toBeVisible();
});

test("rewriting the professor's own definitions asks first", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce({ ...written, source: "professor" });
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  await render(<LevelDefinitionsBox courseId="course-1" canRerate={false} onRerated={vi.fn()} />);

  await page.getByRole("button", { name: "Rewrite with ProfPilot" }).click();

  expect(confirm).toHaveBeenCalled();
  expect(apiRequest).toHaveBeenCalledTimes(1);
  confirm.mockRestore();
});
