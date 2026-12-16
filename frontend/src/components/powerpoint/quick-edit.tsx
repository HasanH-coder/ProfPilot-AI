"use client";

import { Paperclip, Sparkles, X } from "lucide-react";
import { type Dispatch, type FormEvent, type SetStateAction, useEffect, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { errorMessage } from "@/lib/api/client";
import { ppt, streamProposal, upload } from "@/lib/powerpoint/api";
import type { Asset, Deck, LiveSlide } from "@/lib/powerpoint/types";

import { Busy, Problem } from "./shared";

type Props = {
  slideId: string;
  slideNumber: number;
  disabled: boolean;
  allowImages: boolean;
  onSave: () => Promise<Deck>;
  onInsert: (asset: Asset) => void;
  onApplied: (deck: Deck) => void;
  onWorking: (working: boolean) => void;
  onLive: Dispatch<SetStateAction<LiveSlide | null>>;
};

export function QuickSlideEdit({ slideId, slideNumber, disabled, allowImages, onSave, onInsert, onApplied, onWorking, onLive }: Props) {
  const inputId = useId();
  const picker = useRef<HTMLInputElement>(null);
  const active = useRef<AbortController>(null);
  const [prompt, setPrompt] = useState("");
  const [attachment, setAttachment] = useState<{ file: File; asset?: Asset } | null>(null);
  const [phase, setPhase] = useState("");
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");
  const locked = disabled || Boolean(phase);

  useEffect(() => () => active.current?.abort(), []);

  async function apply(event: FormEvent) {
    event.preventDefault();
    const instruction = prompt.trim();
    if (locked || active.current || (!instruction && !attachment)) return;

    const controller = new AbortController();
    const { signal } = controller;
    active.current = controller;
    onWorking(true);
    setProblem("");
    setNotice("");
    setPhase("Saving the current revision");
    try {
      const saved = await onSave();
      signal.throwIfAborted();
      let asset = attachment?.asset;
      if (attachment && !asset) {
        setPhase("Uploading the image");
        asset = await upload(attachment.file, "image", signal);
        setAttachment({ ...attachment, asset });
      }
      signal.throwIfAborted();
      if (!instruction && asset) {
        onInsert(asset);
        setNotice("Image added to this slide.");
      } else {
        setPhase("Editing this slide");
        const proposal: { id?: string; error?: string } = {};
        await streamProposal(saved.id, {
          revision: saved.revision, prompt: instruction, scope: "slide", slide_ids: [slideId], quick_edit: true,
          asset_ids: asset ? [asset.id] : [], insert_image_id: asset?.id, allow_images: allowImages && !asset,
        }, signal, (event) => {
          if (signal.aborted) return;
          switch (event.event) {
            case "stage": setPhase(event.message); break;
            case "preview":
              if (event.slide.id === slideId) onLive((current) => ({
                ...event, imageUrl: current?.image_id === event.image_id ? current?.imageUrl : undefined,
              }));
              break;
            case "image":
              onLive((current) => current?.image_id === event.image_id ? { ...current, imageUrl: event.url } : current);
              break;
            case "done": proposal.id = event.id; break;
            case "error": proposal.error = event.message; break;
          }
        });
        signal.throwIfAborted();
        if (proposal.error || !proposal.id) throw new Error(proposal.error || "The slide edit was interrupted. Try again.");
        setPhase("Applying the changes");
        const result = await ppt<{ accepted: boolean; deck?: Deck }>(`/proposals/${proposal.id}/accept`, { method: "POST", signal });
        if (!result.accepted || !result.deck) throw new Error("The changes could not be applied.");
        onApplied(result.deck);
        setNotice("Changes applied to this slide.");
      }
      setPrompt("");
      setAttachment(null);
    } catch (failure) {
      if (!signal.aborted) setProblem(errorMessage(failure, failure instanceof Error ? failure.message : "The slide could not be edited."));
    } finally {
      active.current = null;
      onLive(null);
      onWorking(false);
      setPhase("");
    }
  }

  return <form className="ppt-quick-edit" onSubmit={(event) => void apply(event)}>
    <label className="ppt-quick-edit-label" htmlFor={inputId}><Sparkles aria-hidden="true" />Edit slide {slideNumber} with AI</label>
    <div className="ppt-quick-edit-controls">
      <Input id={inputId} value={prompt} maxLength={5000} disabled={locked}
        placeholder="Shorten the title or move the diagram right…" onChange={(event) => setPrompt(event.target.value)} />
      <input ref={picker} type="file" hidden aria-label="Upload an image for this slide" accept=".png,.jpg,.jpeg,.webp,.svg"
        disabled={locked} onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) setAttachment({ file });
          event.target.value = "";
        }} />
      <Button type="button" size="sm" variant="outline" disabled={locked} onClick={() => picker.current?.click()}>
        <Paperclip />Attach image
      </Button>
      <Button type="submit" size="sm" disabled={locked || (!prompt.trim() && !attachment)}>
        {attachment && !prompt.trim() ? "Insert image" : "Apply to slide"}
      </Button>
    </div>
    {attachment && <div className="ppt-quick-edit-file">
      <span className="truncate" title={attachment.file.name}>{attachment.file.name}</span>
      <Button type="button" variant="ghost" size="icon-xs" aria-label="Remove attached image"
        disabled={locked} onClick={() => setAttachment(null)}><X /></Button>
    </div>}
    {phase && <Busy label={phase} />}
    <Problem message={problem} />
    {notice && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
  </form>;
}
