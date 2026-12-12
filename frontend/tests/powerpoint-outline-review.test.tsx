import { expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";

import { GenerationStatus } from "@/components/powerpoint/job";
import { apiRequest } from "@/lib/api/client";
import type { Job } from "@/lib/powerpoint/types";

function awaiting(outline: Job["outline"]): Job {
  return {
    id: "job-1", presentation_id: "deck-1", status: "awaiting_outline", stage: "Ready for outline review", progress: 22,
    error: null, warnings: [], updated_at: "2026-12-12T00:00:00Z", outline,
  } as Job;
}

const items = [{ title: "k-means assigns each point to its nearest centroid", objective: "Run k-means", layout: "example" as const }];

test("the professor can edit the running example and notation every slide shares", async () => {
  vi.mocked(apiRequest).mockResolvedValue(awaiting(undefined));
  const job = awaiting({
    objectives: ["Run k-means"], items, notation: ["k: number of clusters"], running_example: "A(1,1), B(2,2); k = 2",
  });
  await render(<GenerationStatus job={job} onUpdate={() => {}} onComplete={() => {}} onExport={() => {}} />);
  const example = page.getByLabelText("Running example");
  await expect.element(example).toHaveValue("A(1,1), B(2,2); k = 2");
  await userEvent.clear(example);
  await userEvent.type(example, "A(1,1), B(2,2), C(6,5); k = 2");
  const notation = page.getByLabelText("Notation");
  await expect.element(notation).toHaveValue("k: number of clusters");
  await userEvent.clear(notation);
  await userEvent.type(notation, "k: number of clusters\n\n  μ_j: centroid of cluster j  ");
  await userEvent.click(page.getByRole("button", { name: "Approve outline and generate slides" }));
  await expect.poll(() => vi.mocked(apiRequest).mock.calls.at(-1)?.[0]).toBe("/api/powerpoint/jobs/job-1/continue");
  expect(vi.mocked(apiRequest).mock.calls.at(-1)?.[1]?.body).toEqual({
    objectives: ["Run k-means"], items,
    notation: ["k: number of clusters", "μ_j: centroid of cluster j"], running_example: "A(1,1), B(2,2), C(6,5); k = 2",
  });
});

test("an outline from before shared examples is sent back unchanged", async () => {
  vi.mocked(apiRequest).mockResolvedValue(awaiting(undefined));
  await render(<GenerationStatus job={awaiting({ objectives: ["o"], items })} onUpdate={() => {}} onComplete={() => {}} onExport={() => {}} />);
  await expect.element(page.getByLabelText("Running example")).not.toBeInTheDocument();
  await userEvent.click(page.getByRole("button", { name: "Approve outline and generate slides" }));
  await expect.poll(() => vi.mocked(apiRequest).mock.calls.at(-1)?.[1]?.body).toEqual({ objectives: ["o"], items });
});
