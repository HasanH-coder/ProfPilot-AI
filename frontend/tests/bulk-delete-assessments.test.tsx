import { expect, test, vi } from "vitest";
import { page } from "vitest/browser";
import { render } from "vitest-browser-react";

import { AssessmentList } from "@/components/assessment/assessment-list";
import { deleteAssessments } from "@/lib/assessments/actions";
import { isLiveRun, mapLimited, RUN_STALE_AFTER_MS, RUNNING_JOB_ERROR } from "@/lib/assessments/bulk-delete";
import type { AssessmentListItem } from "@/lib/assessments/queries";

import { navigate, router } from "./mocks/navigation";

const UPDATED = new Date().toISOString();
function item(id: string, examName: string, fileCount: number): AssessmentListItem {
  return {
    id,
    examName,
    status: "draft",
    updatedAt: UPDATED,
    courseCode: "CMPS 262",
    durationMinutes: 60,
    numberOfVersions: 1,
    fileCount,
  };
}
const assessments = [item("a-1", "Midterm", 2), item("a-2", "Quiz 1", 1), item("a-3", "Final", 0)];

test("Select shows a checkbox on each row, a count, Select all and Cancel; rows stop being links", async () => {
  navigate("/workspace/assessments");
  const screen = await render(<AssessmentList assessments={assessments} selectable />);

  await expect.element(screen.getByRole("link", { name: "Midterm" })).toBeVisible();
  await expect.element(screen.getByRole("checkbox", { name: "Select Midterm" })).not.toBeInTheDocument();

  await screen.getByRole("button", { name: "Select" }).click();
  await expect.element(screen.getByRole("link", { name: "Midterm" })).not.toBeInTheDocument();
  await expect.element(screen.getByText("0 selected")).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Delete 0" })).toBeDisabled();

  // Clicking anywhere on a row toggles its checkbox.
  await screen.getByText("Quiz 1").click();
  await expect.element(screen.getByRole("checkbox", { name: "Select Quiz 1" })).toBeChecked();
  await expect.element(screen.getByText("1 selected")).toBeVisible();

  await screen.getByRole("checkbox", { name: "Select all" }).click();
  for (const name of ["Midterm", "Quiz 1", "Final"]) {
    await expect.element(screen.getByRole("checkbox", { name: `Select ${name}` })).toBeChecked();
  }
  await expect.element(screen.getByText("3 selected")).toBeVisible();
  await screen.getByRole("checkbox", { name: "Select all" }).click();
  await expect.element(screen.getByText("0 selected")).toBeVisible();

  await screen.getByRole("checkbox", { name: "Select Final" }).click();
  await screen.getByRole("button", { name: "Cancel" }).click();
  await expect.element(screen.getByRole("link", { name: "Final" })).toBeVisible();
  await expect.element(screen.getByRole("checkbox", { name: "Select Final" })).not.toBeInTheDocument();
  expect(deleteAssessments).not.toHaveBeenCalled();
});

test("Delete asks first, then deletes the selected assessments and shows the count", async () => {
  navigate("/workspace/assessments?search=quiz");
  const screen = await render(<AssessmentList assessments={assessments} selectable />);

  await screen.getByRole("button", { name: "Select" }).click();
  await screen.getByRole("checkbox", { name: "Select Midterm" }).click();
  await screen.getByRole("checkbox", { name: "Select Quiz 1" }).click();
  await screen.getByRole("button", { name: "Delete 2" }).click();

  const dialog = page.getByRole("alertdialog");
  await expect.element(dialog.getByText("Delete 2 assessments?")).toBeVisible();
  await expect
    .element(dialog.getByText(/permanently deletes 2 assessments and their uploaded files \(3 files\)\. This can't be undone\./))
    .toBeVisible();
  expect(deleteAssessments).not.toHaveBeenCalled();

  await dialog.getByRole("button", { name: "Delete 2 assessments" }).click();
  expect(deleteAssessments).toHaveBeenCalledWith(["a-1", "a-2"]);
  await expect.element(page.getByRole("alertdialog")).not.toBeInTheDocument();
  // The page shows the "2 assessments deleted" banner; the search is kept.
  await vi.waitFor(() => expect(router.replace).toHaveBeenCalledWith("/workspace/assessments?search=quiz&deleted=2", { scroll: false }));
  await expect.element(screen.getByRole("button", { name: "Select" })).toBeVisible();
});

test("assessments that can't be deleted are reported and stay selected; the others are deleted", async () => {
  navigate("/workspace/assessments");
  vi.mocked(deleteAssessments).mockResolvedValueOnce({
    deleted: ["a-1", "a-3"],
    failed: [{ id: "a-2", error: RUNNING_JOB_ERROR }],
  });
  const screen = await render(<AssessmentList assessments={assessments} selectable />);

  await screen.getByRole("button", { name: "Select" }).click();
  await screen.getByRole("checkbox", { name: "Select all" }).click();
  await screen.getByRole("button", { name: "Delete 3" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete 3 assessments" }).click();

  await expect.element(screen.getByText("1 assessment couldn't be deleted")).toBeVisible();
  await expect.element(screen.getByText(/AI job is still running/)).toBeVisible();
  await expect.element(screen.getByText("Quiz 1", { exact: true }).first()).toBeVisible();
  expect(router.replace).toHaveBeenCalledWith("/workspace/assessments?deleted=2", { scroll: false });

  // The page refreshes without the deleted ones: the one left is still selected.
  await screen.rerender(<AssessmentList assessments={[assessments[1]]} selectable />);
  await expect.element(screen.getByRole("checkbox", { name: "Select Quiz 1" })).toBeChecked();
  await expect.element(screen.getByText("1 selected")).toBeVisible();
});

test("a failure of the whole request is shown in the dialog and nothing changes", async () => {
  navigate("/workspace/assessments");
  vi.mocked(deleteAssessments).mockRejectedValueOnce(new Error("offline"));
  const screen = await render(<AssessmentList assessments={assessments} selectable />);

  await screen.getByRole("button", { name: "Select" }).click();
  await screen.getByRole("checkbox", { name: "Select Final" }).click();
  await screen.getByRole("button", { name: "Delete 1" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect.element(dialog.getByText("This permanently deletes the assessment and its uploaded files. This can't be undone.")).toBeVisible();
  await dialog.getByRole("button", { name: "Delete 1 assessment" }).click();

  await expect.element(dialog.getByText(/couldn't be deleted. Check your connection/)).toBeVisible();
  expect(router.replace).not.toHaveBeenCalled();
});

test("the workspace home's list has no Select button", async () => {
  const screen = await render(<AssessmentList assessments={assessments} />);
  await expect.element(screen.getByRole("link", { name: "Midterm" })).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Select" })).not.toBeInTheDocument();
});

test("only a running job with a recent heartbeat blocks a delete", () => {
  const now = Date.parse("2026-12-08T12:00:00Z");
  const ago = (ms: number) => new Date(now - ms).toISOString();
  expect(isLiveRun({ status: "running", heartbeat_at: ago(10_000), started_at: ago(60_000) }, now)).toBe(true);
  // Its heartbeat stopped: the job was interrupted.
  expect(isLiveRun({ status: "running", heartbeat_at: ago(RUN_STALE_AFTER_MS + 1000), started_at: ago(1e6) }, now)).toBe(false);
  expect(isLiveRun({ status: "succeeded", heartbeat_at: ago(1000), started_at: ago(1000) }, now)).toBe(false);
});

test("mapLimited keeps the order and never runs more than the limit at once", async () => {
  let running = 0;
  let most = 0;
  const results = await mapLimited([5, 1, 4, 2, 3, 0], 2, async (n) => {
    running++;
    most = Math.max(most, running);
    await new Promise((resolve) => setTimeout(resolve, n * 3));
    running--;
    return n * 10;
  });
  expect(results).toEqual([50, 10, 40, 20, 30, 0]);
  expect(most).toBe(2);
  expect(await mapLimited([], 4, async () => 1)).toEqual([]);
});
