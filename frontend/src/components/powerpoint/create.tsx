"use client";

import { useEffect, useState, type FormEvent } from "react";
import { FileText, Paperclip } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { deckPath, ppt, presentations, upload } from "@/lib/powerpoint/api";
import type { Asset, CourseSource, Deck, Job, Options } from "@/lib/powerpoint/types";

import { Busy, Field, Problem } from "./shared";

export type Mode = "blank" | "guided" | "generate";

export function CreatePresentation({ mode, options, onClose, onCreate }:
  { mode: Mode; options: Options; onClose: () => void; onCreate: (deck: Deck, job?: Job) => void }) {
  const [course, setCourse] = useState("");
  const [sources, setSources] = useState<CourseSource[]>([]);
  const [materials, setMaterials] = useState<File[]>([]);
  const [styleReference, setStyleReference] = useState<File>();
  const [busy, setBusy] = useState("");
  const [visuals, setVisuals] = useState("standard");
  const [topic, setTopic] = useState("");
  const [minutes, setMinutes] = useState("50");
  const [slideOverride, setSlideOverride] = useState<string | null>(null);
  const suggested = Math.max(4, Math.round(Number(minutes) / 2));
  const requested = Number(topic.match(/(?<![\d–-])(\d{1,3})[ -]+slides?\b/i)?.[1]);
  const suggestedSlides = visuals === "paired"
    ? Math.min(32, 2 * Math.floor(options.max_slides / 2), 2 * Math.ceil(suggested / 2))
    : Math.min(options.max_slides, requested || suggested);
  const [engine, setEngine] = useState("profpilot");
  const [error, setError] = useState("");
  const [created, setCreated] = useState<Deck | null>(null);
  const full = mode === "generate";
  const title = full ? "Generate a lecture" : mode === "guided" ? "Build slide by slide" : "Create a blank presentation";

  useEffect(() => {
    if (!course) return;
    const controller = new AbortController();
    void ppt<CourseSource[]>("/course-sources/" + course, { signal: controller.signal }).then(setSources).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [course]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (key: string) => String(data.get(key) ?? "").trim();
    const checked = (key: string) => data.has(key);
    const selected = options.courses.find((item) => item.id === course);
    const template = full && !checked("personalize") && value("template") === "profile" ? "academic" : value("template");
    const slides = Number(value("slides"));
    const paired = full && visuals === "paired";
    const gamma = Boolean(options.gamma) && engine === "gamma";
    setError("");
    if (paired && (slides % 2 || slides > 32)) {
      setError("An illustrated lecture needs an even slide count from 2 to 32.");
      return;
    }
    try {
      const assetIds: string[] = [];
      if (full && materials.length) {
        const assetKind = (file: File): Asset["kind"] => /\.(png|webp|jpe?g|svg)$/i.test(file.name) ? "image" : "material";
        for (const file of materials) {
          setBusy("Uploading " + file.name);
          assetIds.push((await upload(file, assetKind(file))).id);
        }
      }
      let styleAssetId: string | null = null;
      if (full && styleReference) {
        setBusy("Uploading style reference");
        styleAssetId = (await upload(styleReference, "style")).id;
      }
      setBusy("Creating presentation");
      const deck = created ?? await ppt<Deck>(presentations, { method: "POST", body: {
        title: value("title"), course_id: course || null,
        course: selected ? [selected.code, selected.name].filter(Boolean).join(" · ") : value("course_name"),
        mode, template,
      } });
      setCreated(deck);
      const job = full ? await ppt<Job>(deckPath(deck.id) + "/jobs", { method: "POST", freshSession: true, body: {
        topic: value("topic") || value("title"), slide_count: slides, duration: Number(value("duration")),
        level: value("level"), objectives: value("objectives"), instructions: value("instructions"), notes: value("notes"),
        style: value("style") || (template === "profile" ? "" : template),
        allow_images: visuals === "selective", paired_visuals: gamma ? false : paired, image_instructions: value("image_instructions"),
        review_outline: gamma ? false : checked("review"), personalize: checked("personalize"), quality_check: checked("quality"),
        engine: gamma ? "gamma" : "profpilot",
        course_sources: data.getAll("source"), asset_ids: assetIds, style_asset_id: styleAssetId,
      } }) : undefined;
      onCreate(deck, job);
    } catch (failure) { setError(errorMessage(failure, "The presentation could not be created.")); }
    finally { setBusy(""); }
  }

  return <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
    <DialogContent className="ppt-dialog sm:max-w-2xl">
      <DialogHeader><DialogTitle>{title}</DialogTitle>
        <DialogDescription>{full ? "Set the lecture requirements and attach course materials." : "Choose a course and template, then open the presentation studio."}</DialogDescription>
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
          <Field label="Slide template"><select name="template" defaultValue={full ? "profile" : "academic"}>
            <option value="academic">AUB Academic</option><option value="seminar">Seminar</option>
            <option value="high-contrast">High Contrast</option><option value="profile">My presentation profile</option>
          </select></Field>
        </div>
        {full && <>
          <div className="ppt-form-grid">
            <Field label="Lecture topic"><Input name="topic" value={topic} onChange={(event) => setTopic(event.target.value)} maxLength={600} placeholder="Defaults to the presentation title" /></Field>
            <Field label="Student level"><select name="level">
              <option>Undergraduate</option><option>Introductory</option><option>Advanced undergraduate</option><option>Graduate</option>
            </select></Field>
            <Field label="Slide count" help={visuals === "paired" || engine === "gamma" ? undefined :
              "The topic or duration suggests a count. You can change it. Answer reveals add slides."}>
              <Input type="number" name="slides" value={slideOverride ?? suggestedSlides}
              onChange={(event) => setSlideOverride(event.target.value)}
              min={visuals === "paired" ? 2 : 1} max={visuals === "paired" ? Math.min(32, options.max_slides) : options.max_slides} required /></Field>
            <Field label="Lecture duration (minutes)"><Input type="number" name="duration" value={minutes} onChange={(event) => setMinutes(event.target.value)} min={5} max={480} required /></Field>
          </div>
          <Field label="Learning objectives"><Textarea name="objectives" maxLength={6000} placeholder="What should students be able to do after the lecture?" /></Field>
          <Field label="Additional instructions"><Textarea name="instructions" maxLength={6000} placeholder="Use pages 12–30 only. Include a worked example." /></Field>
          <Field label="Speaker notes"><Input name="notes" maxLength={1000} defaultValue="Include teaching cues and discussion prompts." /></Field>
          <Field label="Presentation style instructions"><Input name="style" maxLength={1500} placeholder="e.g. Minimal text, detailed worked examples" /></Field>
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
          {options.image_generation && <Field label="Lecture visuals" help={visuals === "paired"
            ? "Two slides per topic. One high-quality AI illustration and one editable diagram. Supports up to 32 slides."
            : visuals === "selective"
              ? "ProfPilot can illustrate the topic and an example from the assigned material. Equations and charts stay separate."
              : "Use charts, equations, diagrams and supplied images. Choose up to two AI images to generate new artwork."}>
            <select value={visuals} onChange={(event) => setVisuals(event.target.value)}>
              <option value="standard">Standard visuals</option>
              <option value="selective">Up to two AI images</option>
              <option value="paired">Illustrated lecture</option>
            </select>
          </Field>}
          {options.gamma && <Field label="Generator" help={engine === "gamma"
            ? "Gamma designs the deck and returns an editable PowerPoint. Your selected course material is sent to Gamma."
            : undefined}>
            <select value={engine} onChange={(event) => setEngine(event.target.value)}>
              <option value="profpilot">ProfPilot</option>
              <option value="gamma">Gamma</option>
            </select>
          </Field>}
          {options.image_generation && visuals !== "standard" && <Field label="Image generation instructions">
            <Input name="image_instructions" maxLength={1000} placeholder="e.g. Illustrate the two classes and the instrument used in the lecture" />
          </Field>}
        </>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          {busy ? <Busy label={busy} /> : created ? <Button variant="ghost" onClick={() => onCreate(created)}>Open saved draft</Button> : <span />}
          <Button disabled={Boolean(busy)} type="submit">{full ? <><Paperclip />Start generation</> : "Open studio"}</Button>
        </div>
      </form>
    </DialogContent>
  </Dialog>;
}
