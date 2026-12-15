import { describe, expect, it } from "vitest";
import { columnAligns } from "@/lib/powerpoint/table.mjs";

// The same rule as backend/app/powerpoint/preview.py column_aligns, which tests/test_ppt_clean_theme.py checks.
describe("ruled table columns", () => {
  it("sets number columns right and text columns left", () => {
    expect(columnAligns([
      ["Term", "Meaning", "Coefficient"],
      ["Intercept", "Known sender with no links", "−3.0"],
      ["x1", "Number of links", "+0.6"],
    ])).toEqual(["left", "left", "right"]);
    expect(columnAligns([["Cutoff", "Recall"], ["50%", "80%"], ["80%", "16/20"]])).toEqual(["right", "right"]);
  });

  it("keeps a header-only table left", () => {
    expect(columnAligns([["A", "B"]])).toEqual(["left", "left"]);
  });
});
