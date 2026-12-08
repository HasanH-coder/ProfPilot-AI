import { useId } from "react";

import { predictionAccuracy } from "@/lib/rated-exams/accuracy";
import { LEVELS, LEVEL_LABELS } from "@/lib/rated-exams/scale";
import type { RatedExam } from "@/lib/rated-exams/types";
import { cn } from "@/lib/utils";

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

/**
 * The levels ProfPilot expected for the questions it wrote, against how the professor's students did on them: the
 * only real measure of whether its easy, medium and hard can be trusted. Shown once one such question has results.
 */
export function PredictionAccuracyTable({ exams }: { exams: RatedExam[] }) {
  const titleId = useId();
  const accuracy = predictionAccuracy(exams);
  if (!accuracy) return null;
  const { counts, compared, matched, easier, harder } = accuracy;
  return (
    <section aria-labelledby={titleId} className="space-y-2 rounded-xl border p-3">
      <h4 id={titleId} className="text-sm font-medium">ProfPilot&apos;s levels against your students&apos; results</h4>
      <p className="text-xs text-muted-foreground">
        {`ProfPilot's level matched your students' results for ${matched} of ${plural(compared, "question")}.`}
        {easier > 0 && ` ${plural(easier, "question")} turned out easier than expected.`}
        {harder > 0 && ` ${plural(harder, "question")} turned out harder than expected.`}
      </p>
      <table className="w-full text-center text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th scope="col" className="p-1.5 text-left font-medium">ProfPilot expected</th>
            {LEVELS.map((level) => (
              <th key={level} scope="col" className="p-1.5 font-medium">Students found it {LEVEL_LABELS[level].toLowerCase()}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {LEVELS.map((predicted) => (
            <tr key={predicted} className="border-t">
              <th scope="row" className="p-1.5 text-left font-medium">{LEVEL_LABELS[predicted]}</th>
              {LEVELS.map((actual) => (
                <td
                  key={actual}
                  className={cn("p-1.5 tabular-nums", predicted === actual ? "font-semibold text-emerald-700 dark:text-emerald-400" : counts[predicted][actual] > 0 && "text-amber-700 dark:text-amber-400")}
                >
                  {counts[predicted][actual]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
