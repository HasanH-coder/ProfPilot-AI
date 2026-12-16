"use client";

import { Bot, Check, FilePlus2, Send, Sparkles, Square, X } from "lucide-react";
import { useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { ppt, streamProposal, upload } from "@/lib/powerpoint/api";
import { layouts } from "@/lib/powerpoint/editor";
import type { Deck, LiveSlide, Options, Proposal, Scope } from "@/lib/powerpoint/types";

import { Busy, Field, Problem } from "./shared";

const scopes: { value: Scope; label: string }[] = [
  { value: "new", label: "New slide" }, { value: "object", label: "Selected object" },
  { value: "slide", label: "Current slide" }, { value: "selected", label: "Selected slides" }, { value: "deck", label: "Entire presentation" },
];

export function StudioAssistant({
  deck, currentId, marked, selected, options, guided, onSave, onAccepted, onProposal, proposal, disabled, onLive, onGenerating,
}:
  { deck: Deck; currentId: string; marked: string[]; selected?: string; options: Options; guided: boolean;
    onSave: () => Promise<Deck>; onAccepted: (deck: Deck) => void; onProposal: (proposal: Proposal | null) => void;
    proposal: Proposal | null; disabled: boolean; onLive: Dispatch<SetStateAction<LiveSlide | null>>;
    onGenerating: (active: boolean) => void;
  }) {
  const [scope, setScope] = useState<Scope>(guided ? "new" : "slide");
  const [prompt, setPrompt] = useState("");
  const [layout, setLayout] = useState("Automatic");
  const [notes, setNotes] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [lastAssets, setLastAssets] = useState<string[]>([]);
  const [image, allowImage] = useState(false);
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const [chat, setChat] = useState<{ role: "user" | "assistant"; text: string }[]>([]);
  const activeRequest = useRef<AbortController | null>(null);
  const [streaming, setStreaming] = useState(false);
  useEffect(() => () => activeRequest.current?.abort(), []);
  const currentScope = scope === "object" && !selected || scope === "selected" && !marked.length ? "slide"
    : scope === "slide" && !currentId ? "new" : scope;

  async function send(text: string) {
    const content = text.trim();
    if (!content || disabled || busy || proposal || activeRequest.current) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    setBusy("Saving the current revision");
    setProblem("");
    try {
      const saved = await onSave();
      let assetIds = lastAssets;
      if (files.length) {
        assetIds = [];
        for (const file of files) {
          setBusy("Attaching " + file.name);
          const type = /\.(png|webp|jpe?g|svg)$/i.test(file.name) ? "image" : "material";
          assetIds.push((await upload(file, type)).id);
        }
        setFiles([]);
        setLastAssets(assetIds);
      }
      setChat((messages) => [...messages, { role: "user", text: content }]);
      controller.signal.throwIfAborted();
      setStreaming(true);
      onGenerating(true);
      setBusy("Starting slide generation");
      const ids = currentScope === "object" || currentScope === "slide" ? [currentId].filter(Boolean) : currentScope === "selected" ? marked : [];
      let finished = false;
      await streamProposal(deck.id, {
        revision: saved.revision, prompt: content, scope: currentScope, slide_ids: ids,
        element_id: currentScope === "object" ? selected : null, asset_ids: assetIds, layout, notes, allow_images: image,
        conversation: chat.slice(-6).map(({ role, text }) => `${role}: ${text.slice(0, 1100)}`),
      }, controller.signal, (event) => {
        if (controller.signal.aborted) return;
        switch (event.event) {
          case "stage": setBusy(event.message); break;
          case "preview":
            onLive((current) => ({
              ...event, imageUrl: current?.image_id === event.image_id ? current?.imageUrl : undefined,
            }));
            break;
          case "image":
            onLive((current) => current?.image_id === event.image_id ? { ...current, imageUrl: event.url } : current);
            break;
          case "done":
            finished = true;
            setChat((messages) => [...messages, { role: "assistant", text: event.summary || "I drafted a proposed change." }]);
            onProposal(event);
            break;
          case "error":
            finished = true;
            setProblem(event.message);
            break;
        }
      });
      if (!finished && !controller.signal.aborted) setProblem("Slide generation was interrupted. Try again.");
    } catch (failure) {
      if (!controller.signal.aborted) setProblem(errorMessage(failure, "The slide could not be generated."));
    } finally {
      activeRequest.current = null;
      onLive(null);
      onGenerating(false);
      setStreaming(false);
      setBusy("");
    }
  }

  async function resolve(decision: "accept" | "reject") {
    if (!proposal) return;
    setBusy(decision === "accept" ? "Applying the proposal" : "Discarding the proposal");
    setProblem("");
    try {
      if (decision === "accept") await onSave();
      const result = await ppt<{ accepted: boolean; deck?: Deck }>(`/proposals/${proposal.id}/${decision}`, { method: "POST" });
      if (result.deck) onAccepted(result.deck);
      onProposal(null);
      if (decision === "accept") { setPrompt(""); setLastAssets([]); }
      setChat((messages) => [...messages, { role: "assistant", text: decision === "accept" ? "Changes applied." : "Proposal discarded." }]);
    } catch (failure) { setProblem(errorMessage(failure, "The proposed changes could not be applied.")); }
    finally { setBusy(""); }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(prompt);
  }

  return <div className="ppt-panel-body ppt-assistant">
    <div className="ppt-assistant-thread" aria-label="AI conversation" aria-live="polite">
      {!chat.length ? <div className="ppt-assistant-intro">
        <span className="ppt-mode-icon"><Bot className="size-4" /></span>
        <p>{guided ? "Describe your first new slide. You can edit the result after reviewing it." : "Ask for a new slide or improve the selected content."}</p>
      </div> : chat.map((entry, index) => <div className={`ppt-chat-bubble ${entry.role}`} key={index}>{entry.text}</div>)}
    </div>
    {proposal && <div className="ppt-proposal space-y-2">
      <p className="font-medium">Proposed changes</p>
      <p className="text-muted-foreground">{proposal.operations.length} {proposal.operations.length === 1 ? "change" : "changes"} · previewed in the studio</p>
      {proposal.warnings.map((warning, i) => <p key={i} className="text-xs text-muted-foreground">{warning}</p>)}
      <div className="flex flex-wrap gap-2">
        <Button disabled={Boolean(busy)} onClick={() => void resolve("accept")}><Check />Apply</Button>
        <Button variant="outline" disabled={Boolean(busy)} onClick={() => void resolve("reject")}><X />Discard</Button>
      </div>
    </div>}
    <Problem message={problem} />
    <form className="space-y-3" onSubmit={submit}>
      <Field label="Editing scope"><select aria-label="Editing scope" value={currentScope} onChange={(event) => setScope(event.target.value as Scope)}>
        {scopes.map(({ value, label }) => <option key={value} value={value}
            disabled={value === "object" && !selected || value === "selected" && !marked.length || value === "slide" && !currentId}>
            {label}</option>)}
      </select></Field>
      <div className="flex flex-wrap gap-1">
        <Button size="xs" variant="outline" type="button" onClick={() => { setScope("new"); setPrompt("Create a new slide about "); }}><FilePlus2 />Draft a slide</Button>
        <Button size="xs" variant="outline" type="button" onClick={() => { setScope("slide"); setPrompt("Add presenter notes with a question for discussion."); }}><Sparkles />Add notes</Button>
      </div>
      <Field label="Your request"><Textarea value={prompt} maxLength={5000} required
        placeholder="Clarify the definition and add a short example…" onChange={(event) => setPrompt(event.target.value)} /></Field>
      <details className="ppt-assistant-details">
        <summary>Slide instructions and attachments</summary>
        <div className="mt-2 space-y-2">
          <Field label="Preferred layout"><select value={layout} onChange={(event) => setLayout(event.target.value)}>
            <option>Automatic</option>{layouts.map((item) => <option key={item}>{item}</option>)}
          </select></Field>
          <Field label="Speaker notes instructions"><Input value={notes} maxLength={1000} onChange={(event) => setNotes(event.target.value)} /></Field>
          <Field label="Attach a source or image">
            <input type="file" multiple accept=".pdf,.pptx,.docx,.txt,.md,.png,.jpg,.jpeg,.webp,.svg"
              onChange={(event) => setFiles(Array.from(event.target.files ?? []).slice(0, 8))} />
          </Field>
          {files.length > 0 && <p className="break-words text-xs text-muted-foreground">{files.map((file) => file.name).join(", ")}</p>}
          {lastAssets.length > 0 && <Button type="button" size="xs" variant="ghost" onClick={() => setLastAssets([])}>Clear previous attachments</Button>}
        </div>
      </details>
      {options.image_generation && <label className="ppt-check"><input type="checkbox" checked={image}
        onChange={(event) => allowImage(event.target.checked)} />Allow AI image generation</label>}
      <Button type="submit" disabled={disabled || Boolean(busy) || !prompt.trim() || Boolean(proposal)}><Send />
        {currentScope === "new" ? "Generate slide" : "Propose edit"}
      </Button>
      {streaming && <Button type="button" variant="outline" onClick={() => {
        activeRequest.current?.abort();
        setChat((messages) => [...messages, { role: "assistant", text: "Generation stopped." }]);
      }}><Square />Stop generation</Button>}
      {busy && <Busy label={busy} />}
    </form>
  </div>;
}
