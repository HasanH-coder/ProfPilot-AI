"use client";

import { Copy, Download, FilePlus2, FolderOpen, Layers3, PanelTop, Pencil, Plus, Presentation, Search, Settings2, Sparkles, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { errorMessage } from "@/lib/api/client";
import { deckPath, download, ppt, presentations, studioPath, upload } from "@/lib/powerpoint/api";
import type { Deck, DeckSummary, Job, Options } from "@/lib/powerpoint/types";

import { SlideCanvas, useSlideImages } from "./canvas";
import { CreatePresentation, type Mode } from "./create";
import { ProfileDialog } from "./profile";
import { Busy, Field, optionsDefaults, Problem, ToolButton } from "./shared";
import "./powerpoint.css";

const modes = [
  { key: "generate", label: "Generate a lecture", description: "Turn a topic and course materials into a full presentation.", icon: Sparkles },
  { key: "blank", label: "Blank presentation", description: "Start with a slide and edit it by hand.", icon: FilePlus2 },
  { key: "guided", label: "Build slide by slide", description: "Guide the AI one slide at a time.", icon: Layers3 },
] as const;

const isActive = (status?: Job["status"]) => status === "queued" || status === "running";
const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });

function CoverPreview({ item }: { item: DeckSummary }) {
  const target = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState<Deck>();
  const slide = preview?.slides[0];
  const urls = useSlideImages(slide);

  useEffect(() => {
    if (!item.slide_count || !target.current) return;
    const controller = new AbortController();
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting || controller.signal.aborted) return;
      observer.disconnect();
      void ppt<Deck>(deckPath(item.id) + "/thumbnail", { signal: controller.signal }).then(setPreview).catch(() => {});
    }, { rootMargin: "80px" });
    observer.observe(target.current);
    return () => { controller.abort(); observer.disconnect(); };
  }, [item.id, item.slide_count]);

  return preview && slide ? <div className="ppt-card-thumbnail">
    <SlideCanvas deck={preview} slide={slide} slideNumber={1} urls={urls} />
  </div> : <div ref={target}><PanelTop className="size-5" /><span>{item.course || "Presentation"}</span><strong>{item.title}</strong></div>;
}

export function PowerPointDashboard() {
  const router = useRouter();
  const [decks, setDecks] = useState<DeckSummary[] | null>(null);
  const [options, setOptions] = useState<Options>(optionsDefaults);
  const [mode, setMode] = useState<Mode>();
  const [settings, setSettings] = useState(false);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [rename, setRename] = useState<DeckSummary | null>(null);
  const [imported, setImported] = useState<{ deck: Deck; warnings: string[] } | null>(null);
  const importInput = useRef<HTMLInputElement>(null);

  const reload = useCallback(async (signal?: AbortSignal) => {
    try { setDecks(await ppt<DeckSummary[]>(presentations, { signal })); }
    catch (failure) {
      if (!signal?.aborted) setError(errorMessage(failure, "Your presentations could not be loaded."));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void ppt<DeckSummary[]>(presentations, { signal: controller.signal }).then(setDecks).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure, "Your presentations could not be loaded."));
    });
    void ppt<Options>("/options", { signal: controller.signal }).then(setOptions).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, []);

  const active = Boolean(decks?.some((deck) => isActive(deck.job?.status)));
  useEffect(() => {
    if (!active) return;
    const interval = window.setInterval(() => void reload(), 3500);
    return () => window.clearInterval(interval);
  }, [active, reload]);

  const courses = [...new Set(decks?.map((deck) => deck.course).filter(Boolean))].sort();
  const visible = decks?.filter((deck) => {
    const matches = (deck.title + " " + deck.course).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase());
    return matches && (!filter || deck.course === filter) && (!status || (deck.job?.status ?? "draft") === status);
  });

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError("");
    try { await fn(); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(""); }
  }

  function open(deck: Deck, job?: Job) {
    const params = new URLSearchParams();
    if (job) params.set("job", job.id);
    if (mode === "guided") params.set("guided", "true");
    router.push(`${studioPath}/${deck.id}${params.size ? "?" + params : ""}`);
  }

  return <section className="ppt-dashboard">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <PageHeader title="PowerPoint Generator" highlight="Generator"
        description="Create, edit, and export course presentations in your ProfPilot workspace." />
      <Button variant="outline" onClick={() => setSettings(true)}><Settings2 />Presentation settings</Button>
    </div>

    <div className="ppt-mode-grid">
      {modes.map(({ key, label, description, icon: Icon }) => <button type="button" className="ppt-mode" key={key} onClick={() => setMode(key)}>
        <span className="ppt-mode-icon"><Icon className="size-5" /></span>
        <span><strong>{label}</strong><small>{description}</small></span>
        <Plus className="ppt-mode-action size-4" />
      </button>)}
    </div>

    <div className="ppt-library">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div><h2 className="text-xl font-semibold tracking-tight">Your presentations</h2>
          <p className="mt-1 text-sm text-muted-foreground">{decks ? `${decks.length} saved ${decks.length === 1 ? "presentation" : "presentations"}` : "Lecture workspace"}</p></div>
        <Button variant="outline" onClick={() => importInput.current?.click()} disabled={Boolean(busy)}><FolderOpen />Import PowerPoint</Button>
        <input ref={importInput} className="sr-only" type="file" accept=".pptx" aria-label="Import PowerPoint file"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void run("Importing PowerPoint", async () => {
              const asset = await upload(file, "style");
              setImported(await ppt(`/assets/${asset.id}/import`, { method: "POST" }));
              await reload();
            });
          }} />
      </div>
      <div className="ppt-filters">
        <label className="relative min-w-0 flex-1"><Search className="absolute top-2 left-3 size-4 text-muted-foreground" />
          <Input className="pl-9" placeholder="Search by title or course" aria-label="Search presentations" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </label>
        <select aria-label="Filter by course" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">All courses</option>{courses.map((course) => <option key={course}>{course}</option>)}
        </select>
        <select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option><option value="draft">Draft</option><option value="complete">Generated</option>
          <option value="running">Generating</option><option value="queued">Queued</option><option value="awaiting_outline">Outline review</option>
          <option value="failed">Failed</option><option value="cancelled">Cancelled</option>
        </select>
      </div>
      <Problem message={error} />
      {busy && <Busy label={busy} />}
      {!visible ? (error ? <Button variant="outline" onClick={() => void reload()}>Retry</Button> : <Busy />)
        : !visible.length ? <div className="ppt-empty">
          <span className="ppt-mode-icon"><Presentation className="size-6" /></span>
          <h3 className="font-semibold">{decks?.length ? "No matching presentations" : "Create your first presentation"}</h3>
          <p className="text-sm text-muted-foreground">{decks?.length ? "Try a different search or filter." : "Start with a blank slide, course materials, or a previous PowerPoint."}</p>
          {!decks?.length && <Button onClick={() => setMode("blank")}><Plus />New presentation</Button>}
        </div> : <div className="ppt-deck-grid">
          {visible.map((deck) => <Card size="sm" key={deck.id} className="ppt-deck-card">
            <Link href={studioPath + "/" + deck.id} className="ppt-deck-cover" aria-label={`Open ${deck.title}`}>
              <CoverPreview key={deck.id + "-" + deck.revision} item={deck} />
            </Link>
            <CardContent className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs text-muted-foreground">{deck.slide_count} {deck.slide_count === 1 ? "slide" : "slides"} · {date.format(new Date(deck.updated_at))}</p>
                <Badge variant="secondary">{deck.job?.status === "complete" ? "Generated" : deck.job?.stage ?? "Draft"}</Badge>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-1">
                <Link href={studioPath + "/" + deck.id} className={buttonVariants({ variant: "outline", size: "sm" })}>Open studio</Link>
                <div className="flex gap-0.5">
                  <ToolButton label={`Rename ${deck.title}`} onClick={() => setRename(deck)} disabled={Boolean(busy)}><Pencil /></ToolButton>
                  <ToolButton label={`Duplicate ${deck.title}`} disabled={Boolean(busy)} onClick={() => void run("Duplicating presentation", async () => {
                    await ppt(deckPath(deck.id) + "/duplicate", { method: "POST" });
                    await reload();
                  })}><Copy /></ToolButton>
                  <ToolButton label={`Download ${deck.title}`} disabled={Boolean(busy) || !deck.slide_count}
                    onClick={() => void run("Preparing PowerPoint", () => download(deck.id))}><Download /></ToolButton>
                  <ToolButton label={`Delete ${deck.title}`} disabled={Boolean(busy)} onClick={() => {
                    if (window.confirm(`Delete “${deck.title}” and its revision history?`)) {
                      void run("Deleting presentation", async () => {
                        await ppt(deckPath(deck.id), { method: "DELETE" });
                        await reload();
                      });
                    }
                  }}><Trash2 /></ToolButton>
                </div>
              </div>
            </CardContent>
          </Card>)}
        </div>}
    </div>

    {mode && <CreatePresentation mode={mode} options={options} onClose={() => { setMode(undefined); void reload(); }} onCreate={open} />}
    {settings && <ProfileDialog onClose={() => setSettings(false)} />}
    {rename && <Dialog open onOpenChange={(value) => !value && setRename(null)}>
      <DialogContent><DialogHeader><DialogTitle>Rename presentation</DialogTitle></DialogHeader>
        <form className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          const title = new FormData(event.currentTarget).get("title");
          void run("Renaming presentation", async () => {
            await ppt(deckPath(rename.id), { method: "PATCH", body: { title } });
            setRename(null);
            await reload();
          });
        }}>
          <Problem message={error} />
          <Field label="Title"><Input name="title" defaultValue={rename.title} maxLength={200} required /></Field>
          <Button disabled={Boolean(busy)} type="submit">Save title</Button>
        </form>
      </DialogContent>
    </Dialog>}
    {imported && <Dialog open onOpenChange={(value) => !value && setImported(null)}>
      <DialogContent className="ppt-dialog sm:max-w-lg"><DialogHeader><DialogTitle>PowerPoint imported</DialogTitle></DialogHeader>
        <p>{imported.deck.title} · {imported.deck.slides.length} slides</p>
        <ul className="max-h-64 list-disc space-y-1 overflow-auto pl-5 text-muted-foreground">
          {imported.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
        </ul>
        <Button onClick={() => open(imported.deck)}>Open reconstructed presentation</Button>
      </DialogContent>
    </Dialog>}
  </section>;
}
