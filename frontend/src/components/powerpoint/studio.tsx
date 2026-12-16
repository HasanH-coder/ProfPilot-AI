"use client";

import { ArrowLeft, ChevronLeft, ChevronRight, Download, Eye, History, Maximize2, Minimize2, Save, ScanLine, Sparkles, Star } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { deckPath, download, ppt, presentations, previewBlob, studioPath, upload } from "@/lib/powerpoint/api";
import { copySlide, imageElement, move, newElement, newSlide, updateObjects, updateSlide } from "@/lib/powerpoint/editor";
import type { Asset, Deck, Geometry, Issue, Job, LiveSlide, Options, Proposal, Revision, Slide, SlideElement } from "@/lib/powerpoint/types";
import { useDeck } from "@/lib/powerpoint/use-deck";
import { cn } from "@/lib/utils";

import { ImageDialog } from "./assets";
import { StudioAssistant } from "./assistant";
import { SlideCanvas, useSlideImages } from "./canvas";
import { Inspector } from "./inspector";
import { activeJob, GenerationStatus } from "./job";
import { SlideNavigator } from "./navigator";
import { QuickSlideEdit } from "./quick-edit";
import { Busy, Field, optionsDefaults, Problem } from "./shared";
import { EditorToolbar } from "./toolbar";
import "katex/dist/katex.min.css";
import "./powerpoint.css";

type IllustrationPlan = { revision: number; pairs: number; images: number };

export function PresentationStudio({ id, guided = false }: { id: string; guided?: boolean }) {
  const [initial, setInitial] = useState<Deck>();
  const [initialJob, setInitialJob] = useState<Job | null>(null);
  const [options, setOptions] = useState<Options>(optionsDefaults);
  const [problem, setProblem] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const request = { signal: controller.signal };
    void Promise.all([ppt<Job | null>(deckPath(id) + "/jobs/latest", request), ppt<Options>("/options", request)])
      .then(async ([job, next]) => ({ job, next, deck: await ppt<Deck>(deckPath(id), request) }))
      .then(({ deck, job, next }) => {
      if (controller.signal.aborted) return;
      setInitial(deck);
      setInitialJob(job);
      setOptions(next);
      setProblem("");
    }).catch((failure) => {
      if (!controller.signal.aborted) setProblem(errorMessage(failure, "The presentation could not be loaded."));
    });
    return () => controller.abort();
  }, [id, attempt]);

  if (!initial) return <section className="space-y-4">
    <Link className="workspace-back-link inline-flex items-center gap-2 text-sm" href={studioPath}><ArrowLeft className="size-4" />PowerPoint Generator</Link>
    <Problem message={problem} />
    {problem ? <Button variant="outline" onClick={() => setAttempt((value) => value + 1)}>Retry</Button> : <Busy label="Loading presentation studio" />}
  </section>;
  return <Studio initial={initial} initialJob={initialJob} options={options} guided={guided} />;
}

function Studio({ initial, initialJob, options, guided }: { initial: Deck; initialJob: Job | null; options: Options; guided: boolean }) {
  const router = useRouter();
  const editor = useDeck(initial);
  const { deck, status, commit } = editor;
  const [job, setJob] = useState(initialJob);
  const [activeId, setActiveId] = useState(initial.slides[0]?.id ?? "");
  const [selected, setSelected] = useState<string[]>([]);
  const [marked, setMarked] = useState<string[]>([]);
  const [tab, setTab] = useState<"assistant" | "format">(guided ? "assistant" : "format");
  const [zoom, setZoom] = useState(1);
  const [focus, setFocus] = useState(false);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [generationActive, setGenerationActive] = useState(false);
  const [quickEditing, setQuickEditing] = useState(false);
  const [live, setLive] = useState<LiveSlide | null>(null);
  const [assetMode, setAssetMode] = useState<"insert" | "replace" | null>(null);
  const [preview, setPreview] = useState<number | null>(null);
  const [history, setHistory] = useState<Revision[] | null>(null);
  const [illustration, setIllustration] = useState<IllustrationPlan | null>(null);
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [rating, setRating] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const editorRoot = useRef<HTMLElement>(null);
  const current = deck.slides.find(({ id }) => id === activeId) ?? deck.slides[0];
  const index = current ? deck.slides.indexOf(current) : -1;
  const item = selected.length === 1 ? current?.elements.find(({ id }) => id === selected[0]) : undefined;
  const markedSlides = marked.filter((id) => deck.slides.some((slide) => slide.id === id));
  const addedSlide = proposal?.operations.some(({ op }) => op === "add_slide")
    ? proposal.candidate.slides.find((slide) => !deck.slides.some(({ id }) => id === slide.id))
    : undefined;
  const previewTarget = addedSlide ?? proposal?.candidate.slides.find((slide) => slide.id === current?.id) ?? proposal?.candidate.slides.at(-1);
  const shown = proposal ? previewTarget : live?.slide ?? current;
  const imageUrls = useSlideImages(shown, live?.image_id);
  const images = live?.image_id && live.imageUrl ? { ...imageUrls, [live.image_id]: live.imageUrl } : imageUrls;
  const readOnly = Boolean(activeJob(job) || proposal || busy || generationActive || quickEditing);
  const path = deckPath(deck.id);

  function selectSlide(id: string) { setActiveId(id); setSelected([]); }
  function alterSlide(fn: (slide: Slide) => Slide, slideId = current?.id) {
    if (slideId) commit((value) => updateSlide(value, slideId, fn));
  }
  function addSlide() {
    if (readOnly || deck.slides.length >= options.max_slides) return;
    const slide = newSlide(deck);
    commit((value) => {
      const slides = value.slides.slice();
      slides.splice(index + 1, 0, slide);
      return { ...value, slides };
    });
    selectSlide(slide.id);
  }
  function duplicateSlide() {
    if (!current || readOnly || deck.slides.length >= options.max_slides) return;
    const slide = copySlide(current);
    commit((value) => {
      const slides = value.slides.slice();
      slides.splice(index + 1, 0, slide);
      return { ...value, slides };
    });
    selectSlide(slide.id);
  }
  function deleteSlide() {
    if (!current || readOnly) return;
    commit((value) => ({ ...value, slides: value.slides.filter(({ id }) => id !== current.id) }));
    selectSlide(deck.slides[index + 1]?.id ?? deck.slides[index - 1]?.id ?? "");
  }
  function reorder(from: number, to: number) {
    if (!readOnly) commit((value) => ({ ...value, slides: move(value.slides, from, to) }));
  }
  function changeText(id: string, text: string) {
    if (readOnly) return;
    alterSlide((slide) => {
      const edited = slide.elements.find((obj) => obj.id === id);
      const editsTitle = edited && !edited.locked && (edited.type === "text" || edited.type === "shape") && edited.text === slide.title;
      const title = editsTitle ? text.slice(0, 250) : slide.title;
      return { ...updateObjects(slide, [id], (obj) => {
        if (obj.locked) return obj;
        if (obj.type === "equation") return { ...obj, latex: text.trim() || obj.latex };
        return "text" in obj ? { ...obj, text } : obj;
      }), title };
    });
  }
  function changeGeometry(changes: { id: string; bounds: Geometry }[]) {
    if (readOnly) return;
    const byId = new Map(changes.map(({ id, bounds }) => [id, bounds]));
    alterSlide((slide) => ({ ...slide, elements: slide.elements.map((obj) => {
      const adjusted = byId.get(obj.id);
      if (adjusted && !obj.locked) {
        const { x, y, width, height, rotation } = adjusted;
        return { ...obj, x, y, width, height, rotation };
      }
      return obj;
    }) }));
  }
  function insert(type: SlideElement["type"]) {
    if (readOnly || (current?.elements.length ?? 0) >= 80) return;
    if (type === "image") { setAssetMode("insert"); return; }
    const element = newElement(type, deck);
    alterSlide((slide) => ({ ...slide, elements: [...slide.elements, element] }));
    setSelected([element.id]);
    setTab("format");
  }
  function insertImages(assets: Asset[], replace = assetMode === "replace", slideId = current?.id) {
    if (!slideId || !assets.length) return;
    if (replace && item?.type === "image" && !item.locked) {
      alterSlide((slide) => updateObjects(slide, [item.id], (obj) =>
        obj.type === "image" ? { ...obj, asset_id: assets[0].id, alt: assets[0].name } : obj), slideId);
    } else {
      const base = deck.slides.find((slide) => slide.id === slideId);
      const elements = assets.slice(0, 80 - (base?.elements.length ?? 80)).map((asset, i) => {
        const next = imageElement(asset, deck);
        return { ...next, x: next.x + i * 0.14, y: next.y + i * 0.14 };
      });
      alterSlide((slide) => ({ ...slide, elements: [...slide.elements, ...elements].slice(0, 80) }), slideId);
      if (elements.length) setSelected([elements[0].id]);
    }
    setAssetMode(null);
    setTab("format");
  }
  function patchSelected(patch: (element: SlideElement) => SlideElement) {
    if (!readOnly) alterSlide((slide) => updateObjects(slide, selected, patch));
  }
  function removeObjects() {
    if (readOnly || !selected.length || !current?.elements.some((obj) => selected.includes(obj.id) && !obj.locked)) return;
    alterSlide((slide) => ({ ...slide, elements: slide.elements.filter((obj) => !selected.includes(obj.id) || obj.locked) }));
    setSelected([]);
  }
  function align(axis: "left" | "center" | "top" | "middle") {
    const objects = current?.elements.filter((obj) => selected.includes(obj.id) && !obj.locked) ?? [];
    if (objects.length < 2 || readOnly) return;
    const left = Math.min(...objects.map(({ x }) => x));
    const right = Math.max(...objects.map(({ x, width }) => x + width));
    const top = Math.min(...objects.map(({ y }) => y));
    const bottom = Math.max(...objects.map(({ y, height }) => y + height));
    changeGeometry(objects.map((obj) => ({ id: obj.id, bounds: { ...obj,
      x: axis === "left" ? left : axis === "center" ? (left + right - obj.width) / 2 : obj.x,
      y: axis === "top" ? top : axis === "middle" ? (top + bottom - obj.height) / 2 : obj.y,
    } })));
  }
  function distribute(axis: "x" | "y") {
    const items = current?.elements.filter((obj) => selected.includes(obj.id) && !obj.locked).sort((a, b) => a[axis] - b[axis]) ?? [];
    if (items.length < 3 || readOnly) return;
    const size = axis === "x" ? "width" : "height";
    const first = items[0];
    const last = items[items.length - 1];
    let cursor = first[axis];
    const gap = (last[axis] + last[size] - cursor - items.reduce((sum, obj) => sum + obj[size], 0)) / (items.length - 1);
    changeGeometry(items.map((obj) => {
      const bounds = { ...obj, [axis]: cursor };
      cursor += obj[size] + gap;
      return { id: obj.id, bounds };
    }));
  }

  async function run(label: string, callback: () => Promise<void>) {
    setBusy(label);
    setError("");
    setNotice("");
    try { await callback(); }
    catch (failure) { setError(errorMessage(failure, failure instanceof Error ? failure.message : "The action could not be completed.")); }
    finally { setBusy(""); }
  }
  function exportDeck() {
    void run("Preparing editable PowerPoint", async () => { await editor.saveAll(); await download(deck.id); });
  }
  function loadGenerated() {
    void run("Loading generated slides", async () => {
      const next = await ppt<Deck>(path);
      editor.useServer(next, deck.slides.length > 0);
      selectSlide(next.slides.find(({ id }) => id === activeId)?.id ?? next.slides[0]?.id ?? "");
    });
  }
  function planIllustrations() {
    void run("Finding definition and diagram slides", async () => {
      await editor.saveAll();
      setIllustration(await ppt<IllustrationPlan>(path + "/illustration-plan"));
    });
  }
  function applyIllustrations(plan: IllustrationPlan, direction: string) {
    setIllustration(null);
    void run("Starting illustration job", async () => {
      setJob(await ppt<Job>(path + "/jobs", { method: "POST", freshSession: true, body: {
        kind: "polish", revision: plan.revision, image_instructions: direction,
      } }));
    });
  }
  function openPdf() {
    void run("Rendering a PDF preview", async () => {
      await editor.saveAll();
      const blob = await previewBlob(deck.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 120_000);
    });
  }
  function saveConflictCopy() {
    void run("Saving a copy", async () => {
      const copy = await ppt<Deck>(presentations, { method: "POST", body: {
        title: (deck.title.slice(0, 180) + " (recovered copy)"), course: deck.course, course_id: deck.course_id,
        mode: "generate", template: "academic",
      } });
      await ppt<Deck>(deckPath(copy.id), { method: "PUT", body: { ...deck, id: copy.id, revision: 0, title: copy.title } });
      router.push(studioPath + "/" + copy.id);
    });
  }

  const statusLabel = { saved: "Saved", unsaved: "Unsaved changes", saving: "Saving", error: "Save failed", conflict: "Revision conflict" }[status];
  const previewSlide = preview !== null ? deck.slides[preview] : undefined;

  return <section ref={editorRoot} className={cn("ppt-studio", focus && "ppt-studio-focus")}
    onKeyDown={(event) => {
      if (!readOnly && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault(); void run("Saving", async () => { await editor.saveAll(); });
      }
      if ((event.target as HTMLElement).closest("input, textarea, select, [contenteditable]") || readOnly) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
        event.preventDefault(); if (event.shiftKey) editor.redo(); else editor.undo();
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "y") {
        event.preventDefault(); editor.redo();
      } else if (event.key === "Delete" && selected.length) {
        event.preventDefault(); removeObjects();
      } else if (event.key === "Escape" && focus) setFocus(false);
    }}>
    <header className="ppt-studio-header">
      <div className="min-w-0">
        <Link href={studioPath} className="workspace-back-link inline-flex items-center gap-1 text-xs font-medium"
          onClick={(event) => {
            if (status !== "saved") { event.preventDefault(); void run("Saving changes", async () => { await editor.saveAll(); router.push(studioPath); }); }
          }}><ArrowLeft className="size-3.5" />Presentations</Link>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <h1 className="sr-only">{deck.title}</h1>
          <input className="ppt-deck-title" aria-label="Presentation title" key={deck.title} defaultValue={deck.title}
            disabled={readOnly} maxLength={200} onBlur={(event) => {
              const title = event.target.value.trim();
              if (title && title !== deck.title) commit((value) => ({ ...value, title }));
              else event.target.value = deck.title;
            }} onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
          <Badge variant={status === "error" || status === "conflict" ? "destructive" : "secondary"} aria-live="polite">{statusLabel}</Badge>
        </div>
        {deck.course && <p className="mt-0.5 text-xs text-muted-foreground">{deck.course}</p>}
      </div>
      <div className="ppt-studio-actions">
        <Button size="icon-sm" variant="outline" title="Save presentation" aria-label="Save presentation" disabled={readOnly || status === "saved"}
          onClick={() => void run("Saving changes", async () => { await editor.saveAll(); })}><Save /></Button>
        <Button size="icon-sm" variant="outline" title={focus ? "Exit focus mode" : "Focus mode"} aria-label={focus ? "Exit focus mode" : "Focus mode"}
          onClick={() => setFocus(!focus)}>{focus ? <Minimize2 /> : <Maximize2 />}</Button>
        <Button size="icon-sm" variant="outline" title="Revision history" aria-label="Revision history" disabled={readOnly} onClick={() =>
          void run("Loading revision history", async () => { await editor.saveAll(); setHistory(await ppt<Revision[]>(path + "/revisions")); })}><History /></Button>
        {options.image_generation && deck.slides.length >= 2 && <Button variant="outline" disabled={readOnly}
          onClick={planIllustrations}><Sparkles />Illustrate lecture</Button>}
        <Button variant="outline" disabled={!current || Boolean(busy)} onClick={() => setPreview(Math.max(0, index))}><Eye />Preview</Button>
        <Button disabled={!current || readOnly} onClick={exportDeck}><Download />Export PowerPoint</Button>
      </div>
    </header>
    <Problem message={error || editor.problem} />
    {notice && <p role="status" className="text-sm text-muted-foreground">{notice}</p>}
    {busy && <Busy label={busy} />}
    {status === "conflict" && <div className="ppt-inset flex flex-wrap items-center gap-2">
      <Button variant="outline" onClick={saveConflictCopy}>Save my changes as a copy</Button>
      <Button variant="ghost" onClick={() => void run("Loading saved revision", async () => {
        if (!window.confirm("Discard your local changes and reload the saved revision?")) return;
        editor.useServer(await ppt<Deck>(path));
      })}>Reload server revision</Button>
    </div>}
    {job && <GenerationStatus job={job} onUpdate={setJob} onComplete={loadGenerated} onExport={exportDeck} />}
    <div className="ppt-studio-card">
      <EditorToolbar selected={item} canInsert={Boolean(current && !readOnly && current.elements.length < 80)}
        canUndo={editor.canUndo && !readOnly} canRedo={editor.canRedo && !readOnly} onUndo={editor.undo} onRedo={editor.redo}
        onInsert={insert} onStyle={(style) => patchSelected((obj) => obj.locked ? obj : { ...obj, style: { ...obj.style, ...style } })}
        zoom={zoom} onZoom={setZoom} />
      <div className="ppt-studio-grid">
        <SlideNavigator deck={deck} current={current?.id ?? ""} marked={markedSlides}
          onSelect={(id) => { if (!quickEditing) selectSlide(id); }}
          onMark={(id) => setMarked((values) => values.includes(id) ? values.filter((value) => value !== id) : [...values, id])}
          onAdd={addSlide} onDuplicate={duplicateSlide} onDelete={deleteSlide} onMove={reorder} readOnly={readOnly} limit={options.max_slides} />
        <div className="ppt-document-pane">
          {current && <QuickSlideEdit key={current.id} slideId={current.id} slideNumber={index + 1}
            disabled={readOnly || status === "conflict"} allowImages={options.image_generation} onSave={editor.saveAll}
            onWorking={setQuickEditing} onLive={setLive} onApplied={(next) => {
              editor.useServer(next, true);
              setSelected([]);
            }} onInsert={(asset) => {
              if (current.elements.length >= 80) throw new Error("This slide has reached its object limit.");
              insertImages([asset], false, current.id);
            }} />}
          <div className="ppt-stage-scroll" aria-label={generationActive || quickEditing ? "Live slide preview" : undefined}>
            {generationActive && <Badge className="ppt-preview-badge">Generating slide</Badge>}
            {quickEditing && <Badge className="ppt-preview-badge">Updating slide</Badge>}
            {proposal && <Badge className="ppt-preview-badge">AI proposal preview</Badge>}
            {shown ? <SlideCanvas key={shown.id} deck={proposal?.candidate ?? deck} slide={shown} slideNumber={
              proposal ? proposal.candidate.slides.indexOf(shown) + 1 : live?.slide_number ?? index + 1
            } urls={images} selected={selected} zoom={zoom}
              generatingImage={live?.image_id}
              onSelect={readOnly ? undefined : (id, append) => setSelected((values) => !id ? [] : append
                ? values.includes(id) ? values.filter((value) => value !== id) : [...values, id] : [id])}
              onGeometry={changeGeometry} onText={changeText}
              onDropFiles={readOnly ? undefined : (files) => void run("Uploading slide images", async () => {
                const assets = [];
                for (const file of files.slice(0, 12)) assets.push(await upload(file, "image"));
                insertImages(assets, false, current?.id);
              })} /> :
              <div className="ppt-empty ppt-studio-empty">
                <Sparkles className="size-6 text-primary" /><p>{generationActive ? "The draft will appear here as the AI writes."
                  : activeJob(job) ? "Your lecture is being prepared." : "Start with an empty slide or draft one with AI."}</p>
                {!activeJob(job) && !generationActive && <div className="flex flex-wrap justify-center gap-2">
                  <Button onClick={addSlide}>Add a slide</Button><Button variant="outline" onClick={() => setTab("assistant")}>Open AI Assistant</Button>
                </div>}
              </div>}
          </div>
          {live?.slide.notes ? <div className="ppt-notes text-sm">
            <p className="mb-1 text-xs font-semibold">Draft speaker notes</p>
            <p className="whitespace-pre-wrap break-words">{live.slide.notes}</p>
          </div> : current && <div className="ppt-notes">
            <Field label="Speaker notes">
              <Textarea key={current.id + current.notes} aria-label="Speaker notes" defaultValue={current.notes} rows={3}
                disabled={readOnly} maxLength={6000} placeholder="Click to add speaker notes"
                onBlur={(event) => {
                  const notes = event.target.value;
                  if (notes !== current.notes) alterSlide((slide) => ({ ...slide, notes }), current.id);
                }} />
            </Field>
          </div>}
          <div className="ppt-stage-status">
            <span>{current ? `Slide ${index + 1} of ${deck.slides.length}` : "No slides"}</span>
            <div className="flex flex-wrap items-center gap-1">
              <Button variant="ghost" size="xs" disabled={readOnly || !current} onClick={() => void run("Checking slides", async () => {
                await editor.saveAll();
                setIssues((await ppt<{ warnings: Issue[] }>(path + "/validate")).warnings);
              })}><ScanLine />Check slides</Button>
              {options.visual_preview && <Button variant="ghost" size="xs" disabled={readOnly || !current} onClick={openPdf}>Rendered PDF</Button>}
              <Button variant="ghost" size="xs" onClick={() => setRating(true)}><Star />Rate</Button>
            </div>
          </div>
        </div>
        <aside className="ppt-right-panel" aria-label="Presentation tools">
          <div className="ppt-panel-head ppt-panel-tabs">
            <button type="button" aria-pressed={tab === "format"} onClick={() => setTab("format")}>Format</button>
            <button type="button" aria-pressed={tab === "assistant"} onClick={() => setTab("assistant")}><Sparkles className="size-3.5" />AI Assistant</button>
          </div>
          <div hidden={tab !== "format"}><fieldset disabled={readOnly} className="min-w-0">
            <Inspector deck={deck} slide={current} selection={selected.length} element={item} patch={patchSelected}
              onSlide={alterSlide} onText={changeText} onReplaceImage={() => setAssetMode("replace")} onDelete={removeObjects}
              onLayer={(delta) => { if (item) alterSlide((slide) => {
                const from = slide.elements.findIndex((obj) => obj.id === item.id);
                return { ...slide, elements: move(slide.elements, from, from + delta) };
              }); }} onAlign={align} onDistribute={distribute} onDeck={commit} />
          </fieldset></div>
          <div hidden={tab !== "assistant"}><StudioAssistant deck={deck} currentId={current?.id ?? ""} marked={markedSlides}
            selected={item?.id} options={options} guided={guided} onSave={editor.saveAll}
            onAccepted={(next) => {
              const newSlide = next.slides.find((slide) => !deck.slides.some((old) => old.id === slide.id));
              editor.useServer(next, true);
              if (newSlide) selectSlide(newSlide.id);
            }} onProposal={(next) => {
              setProposal(next);
              const firstChange = next?.operations.find(({ slide_id }) => deck.slides.some((slide) => slide.id === slide_id));
              if (firstChange) selectSlide(firstChange.slide_id);
            }} proposal={proposal} disabled={Boolean(activeJob(job) || busy || quickEditing || status === "conflict")}
            onLive={setLive} onGenerating={setGenerationActive} /></div>
        </aside>
      </div>
    </div>

    {assetMode && <ImageDialog options={options} replacing={assetMode === "replace"} onClose={() => setAssetMode(null)} onInsert={insertImages} />}
    {previewSlide && <DeckPreview deck={deck} index={preview ?? 0} onIndex={setPreview} onClose={() => setPreview(null)} />}
    {illustration && <Dialog open onOpenChange={(open) => !open && setIllustration(null)}>
      <DialogContent className="ppt-dialog sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Illustrate lecture</DialogTitle>
          <DialogDescription>{illustration.pairs
            ? `Update ${illustration.pairs} definition and diagram pairs using the illustrated layout. You can restore the current version from Revision history.`
            : "This deck needs adjacent slides for the same topic with “Definition and example” and “Where and how it happens” in their titles. The second slide needs an editable diagram."}</DialogDescription>
        </DialogHeader>
        {illustration.pairs > 0 && <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          applyIllustrations(illustration, String(new FormData(event.currentTarget).get("direction") ?? "").trim());
        }}>
          {illustration.images > 0 && <>
            <p className="text-sm">{illustration.images} high-quality AI {illustration.images === 1 ? "image" : "images"} will be requested.</p>
            <Field label="Visual direction (optional)">
              <Input name="direction" maxLength={1000} placeholder="e.g. Cinematic 3D illustrations in navy and teal" />
            </Field>
          </>}
          <div className="flex justify-end">
            <Button type="submit">{illustration.images ? "Generate illustrations" : "Apply illustrated layout"}</Button>
          </div>
        </form>}
      </DialogContent>
    </Dialog>}
    {history && <Dialog open onOpenChange={(open) => !open && setHistory(null)}>
      <DialogContent className="ppt-dialog sm:max-w-lg"><DialogHeader><DialogTitle>Revision history</DialogTitle></DialogHeader>
        <Problem message={error} />
        <div className="space-y-2">{history.map((revision) => <div key={revision.revision} className="ppt-inset flex flex-wrap items-center justify-between gap-2">
          <span>Revision {revision.revision} · {revision.change_kind} · {new Date(revision.created_at).toLocaleString()}</span>
          <Button size="xs" variant="outline" disabled={Boolean(busy) || deck.revision === revision.revision} onClick={() =>
            void run("Restoring revision", async () => {
              const saved = await editor.saveAll();
              const restored = await ppt<Deck>(`${path}/revisions/${revision.revision}/restore`, { method: "POST", body: { revision: saved.revision } });
              editor.useServer(restored, true);
              selectSlide(restored.slides[0]?.id ?? "");
              setHistory(null);
            })}>Restore</Button>
        </div>)}</div>
      </DialogContent>
    </Dialog>}
    {issues && <Dialog open onOpenChange={(open) => !open && setIssues(null)}>
      <DialogContent className="ppt-dialog sm:max-w-lg"><DialogHeader><DialogTitle>Slide checks</DialogTitle></DialogHeader>
        {issues.length ? <ul className="space-y-1">{issues.map((issue, i) => <li key={i}>
          <button className="text-left underline decoration-border underline-offset-4" type="button" onClick={() => {
            const slide = deck.slides[issue.slide - 1];
            if (slide) selectSlide(slide.id);
            if (issue.element_id) setSelected([issue.element_id]);
            setIssues(null);
          }}>Slide {issue.slide} · {issue.message}</button>
        </li>)}</ul> : <p>No layout warnings were found.</p>}
      </DialogContent>
    </Dialog>}
    {rating && <Dialog open onOpenChange={(open) => !open && setRating(false)}>
      <DialogContent><DialogHeader><DialogTitle>Rate this presentation</DialogTitle></DialogHeader>
        <Problem message={error} />
        <form className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          void run("Saving feedback", async () => {
            await ppt(path + "/feedback", { method: "POST", body: { rating: Number(form.get("rating")), comment: form.get("comment") } });
            setRating(false);
            setNotice("Feedback recorded.");
          });
        }}>
          <Field label="Rating"><select name="rating" defaultValue="5">
            {[5, 4, 3, 2, 1].map((score) => <option key={score}>{score}</option>)}
          </select></Field>
          <Field label="Feedback"><Textarea name="comment" maxLength={2000} placeholder="Which parts worked for your lecture?" /></Field>
          <Button type="submit" disabled={Boolean(busy)}>Save feedback</Button>
        </form>
      </DialogContent>
    </Dialog>}
  </section>;
}

function DeckPreview({ deck, index, onIndex, onClose }: { deck: Deck; index: number; onIndex: (index: number) => void; onClose: () => void }) {
  const slide = deck.slides[index];
  const urls = useSlideImages(slide);
  if (!slide) return null;
  return <Dialog open onOpenChange={(open) => !open && onClose()}>
    <DialogContent className="ppt-dialog sm:max-w-4xl" onKeyDown={(event) => {
      if (event.key === "ArrowRight" && index + 1 < deck.slides.length) onIndex(index + 1);
      if (event.key === "ArrowLeft" && index > 0) onIndex(index - 1);
    }}>
      <DialogHeader><DialogTitle>Presentation preview</DialogTitle></DialogHeader>
      <SlideCanvas deck={deck} slide={slide} slideNumber={index + 1} urls={urls} />
      <div className="flex items-center justify-between gap-4">
        <Button variant="outline" disabled={index === 0} onClick={() => onIndex(index - 1)}><ChevronLeft />Previous</Button>
        <span aria-live="polite">{index + 1} / {deck.slides.length}</span>
        <Button variant="outline" disabled={index + 1 >= deck.slides.length} onClick={() => onIndex(index + 1)}>Next<ChevronRight /></Button>
      </div>
    </DialogContent>
  </Dialog>;
}
