"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileText, LoaderCircle, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { deckPath, ppt, presentations, upload } from "@/lib/powerpoint/api";
import type { Asset, CourseSource, Deck, Job, Options } from "@/lib/powerpoint/types";

import { Busy, Field, Problem } from "./shared";

const promptFields = [
  { key: "instructions", label: "Additional instructions", limit: 6000, placeholder: "Explain autoscaling with one worked example…" },
  { key: "notes", label: "Speaker notes", limit: 1000, placeholder: "Include teaching cues and discussion prompts…" },
  { key: "style", label: "Presentation style instructions", limit: 1500, placeholder: "Use large diagrams and short labels…" },
  { key: "image_instructions", label: "Image generation instructions", limit: 1000, placeholder: "Show realistic equipment on a clean background…" },
] as const;

type PromptField = (typeof promptFields)[number]["key"];

export function CreatePresentation({ options, onClose, onCreate }:
  { options: Options; onClose: () => void; onCreate: (deck: Deck, job?: Job) => void }) {
  const [course, setCourse] = useState("");
  const [sources, setSources] = useState<CourseSource[]>([]);
  const [materials, setMaterials] = useState<File[]>([]);
  const [styleReference, setStyleReference] = useState<File>();
  const [busy, setBusy] = useState("");
  const [prompts, setPrompts] = useState<Record<PromptField, string>>({
    instructions: "", notes: "Include teaching cues and discussion prompts.", style: "", image_instructions: "",
  });
  const [expanding, setExpanding] = useState<PromptField | null>(null);
  const expansion = useRef<AbortController | null>(null);
  const [topic, setTopic] = useState("");
  const [slideOverride, setSlideOverride] = useState<string | null>(null);
  const requested = Number(topic.match(/(?<![\d–-])(\d{1,3})[ -]+slides?\b/i)?.[1]);
  const suggestedSlides = Math.min(options.max_slides, requested || 12);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<Deck | null>(null);

  useEffect(() => {
    if (!course) return;
    const controller = new AbortController();
    void ppt<CourseSource[]>("/course-sources/" + course, { signal: controller.signal }).then(setSources).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [course]);

  useEffect(() => () => expansion.current?.abort(), []);

  async function expand(form: HTMLFormElement, field: PromptField) {
    const brief = prompts[field].trim();
    if (!brief || expansion.current || busy) return;
    const controller = new AbortController();
    expansion.current = controller;
    const data = new FormData(form);
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const slides = Number(value("slides"));
    setExpanding(field);
    setError("");
    try {
      const answer = await ppt<{ instructions: string }>("/instructions/expand", {
        method: "POST", signal: controller.signal,
        body: {
          brief, field, topic: value("topic") || value("title"),
          level: value("level"), objectives: value("objectives"),
          slide_count: slides >= 1 && slides <= 100 ? slides : null,
        },
      });
      if (!controller.signal.aborted) setPrompts((current) => ({ ...current, [field]: answer.instructions }));
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure, "The instructions could not be expanded. Try again."));
    } finally {
      expansion.current = null;
      if (!controller.signal.aborted) setExpanding(null);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (expansion.current || busy) return;
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const checked = (key: string) => data.has(key);
    const selected = options.courses.find((item) => item.id === course);
    const slides = Number(value("slides"));
    setError("");
    try {
      const assetIds: string[] = [];
      for (const file of materials) {
        const kind: Asset["kind"] = /\.(png|webp|jpe?g|svg)$/i.test(file.name) ? "image" : "material";
        setBusy("Uploading " + file.name);
        assetIds.push((await upload(file, kind)).id);
      }
      let styleAssetId: string | null = null;
      if (styleReference) {
        setBusy("Uploading style reference");
        styleAssetId = (await upload(styleReference, "style")).id;
      }
      setBusy("Creating presentation");
      const deck = created ?? await ppt<Deck>(presentations, { method: "POST", body: {
        title: value("title"), course_id: course || null,
        course: selected ? [selected.code, selected.name].filter(Boolean).join(" · ") : value("course_name"),
        mode: "generate", template: "academic",
      } });
      setCreated(deck);
      const job = await ppt<Job>(deckPath(deck.id) + "/jobs", { method: "POST", freshSession: true, body: {
        topic: value("topic") || value("title"), slide_count: slides, duration: Number(value("duration")),
        level: value("level"), objectives: value("objectives"), instructions: value("instructions"), notes: value("notes"),
        style: value("style") || "AUB Academic", auto_visuals: true, image_instructions: value("image_instructions"),
        review_outline: checked("review"), personalize: checked("personalize"), quality_check: checked("quality"),
        course_sources: data.getAll("source"), asset_ids: assetIds, style_asset_id: styleAssetId,
      } });
      onCreate(deck, job);
    } catch (failure) { setError(errorMessage(failure, "The presentation could not be created.")); }
    finally { setBusy(""); }
  }

  return <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
    <DialogContent className="ppt-dialog sm:max-w-2xl">
      <DialogHeader><DialogTitle>Generate a PowerPoint</DialogTitle>
        <DialogDescription>Set the lecture requirements and optionally attach course materials.</DialogDescription>
      </DialogHeader>
      <Problem message={error} />
      <form className="space-y-4" onSubmit={(event) => void submit(event)}>
        <div className="ppt-form-grid">
          <Field label="Presentation title"><Input name="title" required maxLength={200} placeholder="e.g. CPU Scheduling" /></Field>
          <Field label="Course"><select value={course} onChange={(event) => { setSources([]); setCourse(event.target.value); }}>
            <option value="">Enter a course manually</option>
            {options.courses.map((item) => <option value={item.id} key={item.id}>{item.code} {item.name}</option>)}
          </select></Field>
          {!course && <Field label="Course name and code"><Input name="course_name" maxLength={250} placeholder="e.g. CMPS 272 · Operating Systems" /></Field>}
        </div>
        <div className="ppt-form-grid">
          <Field label="Lecture topic"><Input name="topic" value={topic} onChange={(event) => setTopic(event.target.value)} maxLength={600} placeholder="Defaults to the presentation title" /></Field>
          <Field label="Student level"><select name="level">
            <option>Undergraduate</option><option>Introductory</option><option>Advanced undergraduate</option><option>Graduate</option>
          </select></Field>
          <Field label="Slide count" help="Each quick check may add an answer slide.">
            <Input type="number" name="slides" value={slideOverride ?? suggestedSlides}
            onChange={(event) => setSlideOverride(event.target.value)}
            min={1} max={options.max_slides} required /></Field>
          <Field label="Lecture duration (minutes)"><Input type="number" name="duration" defaultValue={50} min={5} max={480} required /></Field>
        </div>
        <Field label="Learning objectives"><Textarea name="objectives" maxLength={6000} placeholder="What should students be able to do after the lecture?" /></Field>
        {promptFields.map(({ key, label, limit, placeholder }) => <div key={key} className="space-y-1.5">
          <Field label={label}>
            <Textarea name={key} rows={key === "instructions" ? 3 : 2} value={prompts[key]} maxLength={limit}
              readOnly={expanding === key} placeholder={placeholder}
              onChange={(event) => {
                const value = event.target.value;
                setPrompts((current) => ({ ...current, [key]: value }));
              }} />
          </Field>
          <Button size="xs" variant="outline" type="button" aria-label={`Improve ${label.toLowerCase()} with AI`}
            disabled={!prompts[key].trim() || Boolean(expanding) || Boolean(busy)}
            onClick={(event) => { if (event.currentTarget.form) void expand(event.currentTarget.form, key); }}>
            {expanding === key ? <LoaderCircle className="animate-spin" /> : <Sparkles />}
            {expanding === key ? "Improving…" : "Improve with AI"}
          </Button>
        </div>)}
        {sources.length > 0 && <fieldset className="ppt-inset space-y-2">
          <legend className="font-medium">Course sources</legend>
          {sources.map((source) => <label className="ppt-check" key={source.id}>
            <input type="checkbox" name="source" value={source.id} />{source.original_name}
          </label>)}
        </fieldset>}
        <Field label="Upload course material or images" help="Attach up to eight source files for content grounding.">
          <input type="file" multiple accept=".pdf,.pptx,.docx,.txt,.md,.markdown,.jpg,.jpeg,.png,.webp,.svg"
            onChange={(e) => setMaterials(Array.from(e.target.files ?? []).slice(0, 8))} />
        </Field>
        <Field label="Previous lecture as a style reference" help="Use its theme and typography for this presentation.">
          <input type="file" accept=".pptx" onChange={(event) => setStyleReference(event.target.files?.[0])} />
        </Field>
        {materials.length > 0 && <ul className="text-xs text-muted-foreground space-y-1">
          {materials.map((file, index) => <li className="flex items-center gap-2" key={file.name + index}><FileText className="size-3" />{file.name}</li>)}
        </ul>}
        <div className="ppt-form-grid">
          <label className="ppt-check"><input name="review" type="checkbox" />Review outline first</label>
          <label className="ppt-check"><input name="personalize" type="checkbox" defaultChecked />Apply my teaching preferences</label>
          <label className="ppt-check"><input name="quality" type="checkbox" defaultChecked />Run quality review</label>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          {busy ? <Busy label={busy} /> : created ? <Button variant="ghost" onClick={() => onCreate(created)}>Open saved draft</Button> : <span />}
          <Button disabled={Boolean(busy) || Boolean(expanding)} type="submit"><Sparkles />Start generation</Button>
        </div>
      </form>
    </DialogContent>
  </Dialog>;
}
