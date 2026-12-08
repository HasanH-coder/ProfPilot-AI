"use client";

import { Image as ImageIcon, Search, Sparkles, Upload } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { assetBlob, ppt, upload } from "@/lib/powerpoint/api";
import type { Asset, OnlineImage, Options } from "@/lib/powerpoint/types";

import { Busy, Field, Problem } from "./shared";

function AssetPreview({ asset }: { asset: Asset }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let temporary = "";
    void assetBlob(asset.id, controller.signal).then((blob) => {
      if (controller.signal.aborted) return;
      temporary = URL.createObjectURL(blob);
      setUrl(temporary);
    }).catch(() => {});
    return () => { controller.abort(); if (temporary) URL.revokeObjectURL(temporary); };
  }, [asset.id]);
  // eslint-disable-next-line @next/next/no-img-element
  return url ? <img src={url} alt={asset.name} /> : <div className="ppt-image-empty"><ImageIcon className="size-5" /></div>;
}

type Tab = "library" | "generate" | "online";
export function ImageDialog({ options, replacing, onClose, onInsert }:
  { options: Options; replacing: boolean; onClose: () => void; onInsert: (assets: Asset[]) => void }) {
  const [tab, setTab] = useState<Tab>("library");
  const [library, setLibrary] = useState<Asset[]>([]);
  const [visible, setVisible] = useState(12);
  const [selected, setSelected] = useState<Asset[]>([]);
  const [generated, setGenerated] = useState<Asset>();
  const [online, setOnline] = useState<OnlineImage[] | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void ppt<Asset[]>("/assets?kind=image", { signal: controller.signal }).then(setLibrary).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, []);

  async function run(label: string, work: () => Promise<void>) {
    setBusy(label);
    setError("");
    try { await work(); } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(""); }
  }

  return <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
    <DialogContent className="ppt-dialog sm:max-w-2xl">
      <DialogHeader>
        <DialogTitle>{replacing ? "Replace image" : "Insert images"}</DialogTitle>
        <DialogDescription>Upload an image, reuse one from the library, or generate a new one.</DialogDescription>
      </DialogHeader>
      <div className="flex flex-wrap gap-1">
        <Button variant={tab === "library" ? "secondary" : "ghost"} onClick={() => setTab("library")}>My images</Button>
        {options.image_generation && <Button variant={tab === "generate" ? "secondary" : "ghost"} onClick={() => setTab("generate")}><Sparkles />Generate image</Button>}
        {options.image_search && <Button variant={tab === "online" ? "secondary" : "ghost"} onClick={() => setTab("online")}><Search />Wikimedia Commons</Button>}
      </div>
      <Problem message={error} />
      {busy && <Busy label={busy} />}
      {tab === "library" && <>
        <Field label="Upload images" help="PNG, JPEG, WebP, or supported SVG. Up to 12 MB per image.">
          <input type="file" multiple={!replacing} disabled={Boolean(busy)} accept=".png,.jpg,.jpeg,.webp,.svg" onChange={(event) => {
            const files = Array.from(event.target.files ?? []).slice(0, 12);
            event.target.value = "";
            if (!files.length) return;
            void run("Uploading images", async () => {
              for (const file of files) {
                const asset = await upload(file, "image");
                setLibrary((current) => [asset, ...current]);
                setSelected((current) => replacing ? [asset] : [asset, ...current].slice(0, 12));
              }
            });
          }} />
        </Field>
        {library.length ? <div className="ppt-image-grid">{library.slice(0, visible).map((asset) => <button type="button"
          className="ppt-image-choice" key={asset.id} aria-pressed={selected.some((item) => item.id === asset.id)} onClick={() => setSelected((current) => {
            if (current.some((item) => item.id === asset.id)) return current.filter((item) => item.id !== asset.id);
            return replacing ? [asset] : [...current, asset].slice(0, 12);
          })}>
            <AssetPreview asset={asset} /><span>{asset.name}</span>
          </button>)}</div> : <p className="text-muted-foreground">Your uploaded and generated images will appear here.</p>}
        {library.length > visible && <Button variant="outline" onClick={() => setVisible((count) => count + 12)}>Show more</Button>}
        <div className="flex justify-end">
          <Button disabled={!selected.length || Boolean(busy)} onClick={() => onInsert(selected)}><Upload />{replacing ? "Replace image" : "Insert selected images"}</Button>
        </div>
      </>}
      {tab === "generate" && <>
        <form className="space-y-3" onSubmit={(event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          void run("Generating image", async () => {
            const asset = await ppt<Asset>("/assets/generate-image", { method: "POST", body: {
              prompt: values.get("prompt"), aspect: values.get("aspect"),
            } });
            setGenerated(asset);
            setLibrary((current) => [asset, ...current]);
          });
        }}>
          <Field label="Describe the image"><Textarea name="prompt" placeholder="Illustrate a cloud data center in a clean editorial style…" required maxLength={3000} /></Field>
          <Field label="Aspect ratio"><select name="aspect"><option value="landscape">Landscape</option><option value="portrait">Portrait</option><option value="square">Square</option></select></Field>
          <Button disabled={Boolean(busy)} type="submit"><Sparkles />{generated ? "Regenerate" : "Generate image"}</Button>
        </form>
        {generated && <div className="ppt-generated-image"><AssetPreview asset={generated} />
          <Button onClick={() => onInsert([generated])}>{replacing ? "Replace with this image" : "Insert this image"}</Button>
        </div>}
      </>}
      {tab === "online" && <>
        <form className="flex gap-2" onSubmit={(event) => {
          event.preventDefault();
          const text = String(new FormData(event.currentTarget).get("query") || "").trim();
          if (text.length < 3) return;
          void run("Searching Wikimedia Commons", async () => setOnline(await ppt<OnlineImage[]>("/image-search?q=" + encodeURIComponent(text))));
        }}>
          <Input aria-label="Search Wikimedia Commons" name="query" placeholder="Search for reusable images" minLength={3} maxLength={200} required />
          <Button type="submit" disabled={Boolean(busy)}><Search />Search</Button>
        </form>
        {online && (!online.length ? <p className="text-muted-foreground">No supported licensed images were found.</p> :
          <div className="ppt-image-grid online">{online.map((item) => <div className="ppt-image-choice" key={item.page_id}>
            {/* The API only supplies images from Wikimedia's fixed media origin. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={item.image_url} alt={item.title} loading="lazy" referrerPolicy="no-referrer" />
            <span>{item.title}</span><span className="text-xs text-muted-foreground">{item.license} · {item.creator || "See source"}</span>
            <div className="flex flex-wrap justify-between gap-1">
              <a className="text-xs underline" href={item.source_url} target="_blank" rel="noreferrer">Source</a>
              <Button size="xs" variant="outline" disabled={Boolean(busy)} onClick={() => void run("Importing licensed image", async () => {
                const asset = await ppt<Asset>(`/image-search/${item.page_id}`, { method: "POST" });
                onInsert([asset]);
              })}>Insert</Button>
            </div>
          </div>)}</div>)}
      </>}
    </DialogContent>
  </Dialog>;
}
