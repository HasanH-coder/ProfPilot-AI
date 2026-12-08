import { useId } from "react";

import { predictionAccuracy } from "@/lib/rated-exams/accuracy";
import { LEVELS, LEVEL_LABELS } from "@/lib/rated-exams/scale";
import type { RatedExam } from "@/lib/rated-exams/types";

/**
 * Compares ProfPilot's expected levels with the professor's recorded levels for generated questions.
 */
export function PredictionAccuracyTable({ exams }: { exams: RatedExam[] }) {
  const titleId = useId();
  const accuracy = predictionAccuracy(exams);
  if (!accuracy) return null;
  const { counts, compared, matched, easier, harder } = accuracy;
  const outcomes = [
    { label: "Matched prediction", value: `${matched} of ${compared}` },
    { label: "Harder than expected", value: harder },
    { label: "Easier than expected", value: easier },
  ];
  const transitions = LEVELS.flatMap((expected) => LEVELS.filter((recorded) => counts[expected][recorded] > 0)
    .map((recorded) => ({ expected, recorded, count: counts[expected][recorded] })));

  return (
    <section aria-labelledby={titleId} className="space-y-3 rounded-xl border p-4">
      <div>
        <h4 id={titleId} className="text-sm font-semibold">Difficulty predictions vs. ratings</h4>
        <p className="mt-1 text-xs text-muted-foreground">
          Recorded levels come from student results or ratings you entered or confirmed.
        </p>
      </div>
      <dl className="grid grid-cols-3 gap-2">
        {outcomes.map(({ label, value }) => (
          <div key={label} className="flex flex-col-reverse justify-end gap-1 rounded-lg bg-muted/50 px-2 py-2 sm:px-3">
            <dt className="text-xs leading-snug text-muted-foreground">{label}</dt>
            <dd className="text-lg leading-tight font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <table className="w-full text-xs">
        <caption className="sr-only">Question counts by predicted and recorded difficulty</caption>
        <thead>
          <tr className="text-muted-foreground">
            <th scope="col" className="px-2 py-1.5 text-left font-medium">ProfPilot expected</th>
            <th scope="col" className="px-2 py-1.5 text-left font-medium">Recorded level</th>
            <th scope="col" className="px-2 py-1.5 text-right font-medium">Questions</th>
          </tr>
        </thead>
        <tbody>
          {transitions.map(({ expected, recorded, count }) => (
            <tr key={`${expected}-${recorded}`} className="border-t">
              <td className="px-2 py-1.5 font-medium">{LEVEL_LABELS[expected]}</td>
              <td className="px-2 py-1.5">{LEVEL_LABELS[recorded]}</td>
              <td className="px-2 py-1.5 text-right font-semibold tabular-nums">{count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
