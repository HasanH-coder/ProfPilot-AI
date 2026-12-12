"use client";

import { useEffect, useEffectEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { ppt } from "@/lib/powerpoint/api";
import type { Job, Outline } from "@/lib/powerpoint/types";

import { Field, Problem } from "./shared";

export const activeJob = (job?: Job | null) => job?.status === "queued" || job?.status === "running" || job?.status === "awaiting_outline";

export function GenerationStatus({ job, onUpdate, onComplete, onExport }: {
  job: Job; onUpdate: (job: Job) => void; onComplete: () => void; onExport: () => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const report = useEffectEvent((next: Job) => {
    onUpdate(next);
    if (next.status === "complete") onComplete();
  });
  const polling = job.status === "queued" || job.status === "running";

  useEffect(() => {
    if (!polling) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await ppt<Job>("/jobs/" + job.id, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setError("");
          report(next);
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(errorMessage(failure, "Could not load generation progress."));
      }
      if (!controller.signal.aborted) timer = setTimeout(() => void poll(), 2200);
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [job.id, polling]);

  async function action(kind: "cancel" | "continue", outline?: Outline) {
    setBusy(true);
    setError("");
    try {
      const next = await ppt<Job>(`/jobs/${job.id}/${kind}`, { method: "POST", body: outline, freshSession: true });
      onUpdate(next);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <section className="ppt-job" aria-label="Generation progress">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><p className="font-semibold">{job.stage}</p><p className="text-xs text-muted-foreground">{job.progress}% of generation pipeline</p></div>
      <div className="flex gap-2">
        {activeJob(job) && <Button variant="outline" disabled={busy} onClick={() => void action("cancel")}>Cancel job</Button>}
        {job.status === "failed" && <Button variant="outline" disabled={busy} onClick={() => void action("continue")}>Resume generation</Button>}
        {job.status === "complete" && <Button onClick={onExport}>Download generated PowerPoint</Button>}
      </div>
    </div>
    <progress className="ppt-progress" max={100} value={job.progress} aria-label="Generation progress" />
    <Problem message={error || job.error || ""} />
    {job.status === "awaiting_outline" && job.outline && <form onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const titles = form.getAll("title").map(String);
      const shared = job.outline?.running_example === undefined ? {} : {
        notation: String(form.get("notation") ?? "").split("\n").map((line) => line.trim().slice(0, 250)).filter(Boolean),
        running_example: String(form.get("running_example") ?? "").trim(),
      };
      if (job.outline) void action("continue", { ...job.outline, ...shared, items: job.outline.items.map((item, index) => ({ ...item, title: titles[index] })) });
    }}>
      <div className="ppt-outline">
        <p className="mb-2 font-medium">Review the lecture outline</p>
        {job.outline.items.map((item, index) => <Field key={index} label={`Slide ${index + 1} · ${item.layout}`} help={item.objective}>
          <Input name="title" required maxLength={250} defaultValue={item.title} />
        </Field>)}
        {job.outline.running_example !== undefined && <>
          <Field label="Running example" help="The data every worked example and quick check reuses, so the steps stay consistent.">
            <Textarea name="running_example" maxLength={6000} rows={3} defaultValue={job.outline.running_example} />
          </Field>
          <Field label="Notation" help="One symbol or term per line, as the slides should write it.">
            <Textarea name="notation" rows={3} defaultValue={(job.outline.notation ?? []).join("\n")} />
          </Field>
        </>}
      </div>
      <Button type="submit" disabled={busy}>Approve outline and generate slides</Button>
    </form>}
    {job.warnings.length > 0 && <details className="ppt-assistant-details"><summary>Generation notes ({job.warnings.length})</summary>
      <ul className="mt-2 list-disc space-y-1 pl-4">{job.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
    </details>}
  </section>;
}
