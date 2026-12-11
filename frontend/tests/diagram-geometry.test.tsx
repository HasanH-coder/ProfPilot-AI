import { describe, expect, it } from "vitest";
import { diagramGeometry } from "../src/lib/powerpoint/diagram.mjs";

const area = { width: 6.1, height: 4.95, size: 20 };

describe("diagram geometry", () => {
  it("gives every box one size that keeps each word whole", () => {
    const steps = ["Define consequential errors", "Reserve test data", "Fit and compare with validation or CV", "Finalize the model"];
    const { boxes } = diagramGeometry(
      steps.map((label, index) => ({ id: `n${index}`, label, row: 0, column: index })),
      steps.slice(1).map((_, index) => ({ source: `n${index}`, target: `n${index + 1}`, label: "" })),
      area,
    );
    expect(new Set(boxes.map((box) => box.fontSize)).size).toBe(1);
    const [{ fontSize, width }] = boxes;
    // "consequential" set in Arial Bold is 6.73 em wide; it must fit inside the box padding on one line.
    expect(6.73 * fontSize / 72).toBeLessThanOrEqual(width - 0.16);
  });

  it("keeps a numbered marker clear of the captions beside other connectors", () => {
    const { labels } = diagramGeometry(
      [
        { id: "a", label: "Instructional example: 1,000 loan applications", row: 0, column: 1 },
        { id: "b", label: "Training: 600 (60%) Fit parameters", row: 1, column: 0 },
        { id: "c", label: "Validation: 200 (20%) Choose tree depth", row: 1, column: 1 },
        { id: "d", label: "Test: 200 (20%) Final evaluation only", row: 1, column: 2 },
      ],
      ["b", "c", "d"].map((target) => ({ source: "a", target, label: "Separate subset" })),
      area,
    );
    const placed = labels.filter((label) => !label.legend);
    expect(placed.some((label) => label.marker)).toBe(true);
    const overlap = (a: (typeof placed)[number], b: (typeof placed)[number]) =>
      a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
    expect(placed.some((a, i) => placed.some((b, j) => i < j && overlap(a, b)))).toBe(false);
  });
});
