"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { ppt, upload } from "@/lib/powerpoint/api";
import { academic } from "@/lib/powerpoint/editor";
import type { Profile, StyleAnalysis, Theme } from "@/lib/powerpoint/types";

import { Field, Problem } from "./shared";

const defaults: Profile = { theme: academic, teaching: "", density: "balanced", examples: "balanced", enabled: true };
type Suggestion = { field: "font" | "text_size"; value: string | number; presentations: number };
type Usage = {
  id: string; operation: string; model: string; success: boolean; latency_ms: number;
  metrics: { input_tokens?: number; output_tokens?: number; cached_input_tokens?: number; estimated_usd?: number; calls?: number };
};

export function ProfileDialog({ onClose }: { onClose: () => void }) {
  const [profile, setProfile] = useState(defaults);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [analysis, setAnalysis] = useState<StyleAnalysis | null>(null);
  const [tab, setTab] = useState<"profile" | "usage">("profile");
  const [usage, setUsage] = useState<Usage[]>([]);
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([ppt<Profile>("/profile"), ppt<Suggestion[]>("/profile/suggestions"), ppt<Usage[]>("/usage")])
      .then(([saved, inferred, stats]) => { setProfile(saved); setSuggestions(inferred); setUsage(stats); })
      .catch((failure) => setError(errorMessage(failure, "Your presentation profile could not be loaded.")))
      .finally(() => setBusy(false));
  }, []);

  function theme<K extends keyof Theme>(key: K, value: Theme[K]) {
    setProfile((current) => ({ ...current, theme: { ...current.theme, [key]: value } }));
    setMessage("");
  }

  async function save() {
    setBusy(true);
    setError("");
    try {
      setProfile(await ppt<Profile>("/profile", { method: "PUT", body: profile }));
      setMessage("Presentation preferences saved.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function inspect(file: File) {
    setBusy(true);
    setError("");
    try {
      const asset = await upload(file, "style");
      setAnalysis(await ppt<StyleAnalysis>(`/assets/${asset.id}/style`));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function reset() {
    if (!window.confirm("Clear your presentation preferences and feedback history?")) return;
    setBusy(true);
    try {
      await ppt("/profile", { method: "DELETE" });
      setProfile(defaults);
      setSuggestions([]);
      setAnalysis(null);
      setMessage("Reset to academic defaults.");
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <Dialog open onOpenChange={(open) => !open && onClose()}>
    <DialogContent className="ppt-dialog sm:max-w-2xl">
      <DialogHeader><DialogTitle>Presentation settings</DialogTitle>
        <DialogDescription>Manage the teaching style ProfPilot uses for your lectures.</DialogDescription>
      </DialogHeader>
      <div className="flex gap-2">
        <Button variant={tab === "profile" ? "secondary" : "ghost"} onClick={() => setTab("profile")}>Style profile</Button>
        <Button variant={tab === "usage" ? "secondary" : "ghost"} onClick={() => setTab("usage")}>AI usage</Button>
      </div>
      <Problem message={error} />
      {tab === "profile" ? <>
        <label className="ppt-check"><input type="checkbox" checked={profile.enabled}
          onChange={(event) => setProfile({ ...profile, enabled: event.target.checked })} />Use my presentation preferences</label>
        <div className="ppt-form-grid">
          <Field label="Template name"><Input value={profile.theme.name} maxLength={200} onChange={(e) => theme("name", e.target.value)} /></Field>
          <Field label="Font family"><Input value={profile.theme.font} maxLength={200} onChange={(e) => theme("font", e.target.value)} /></Field>
          <Field label="Heading size (pt)"><Input type="number" min={16} max={56} value={profile.theme.heading_size}
            onChange={(e) => theme("heading_size", e.target.valueAsNumber)} /></Field>
          <Field label="Body size (pt)"><Input type="number" min={12} max={36} value={profile.theme.body_size}
            onChange={(e) => theme("body_size", e.target.valueAsNumber)} /></Field>
          <Field label="Content density"><select value={profile.density} onChange={(e) => setProfile({ ...profile, density: e.target.value as Profile["density"] })}>
            <option value="concise">Concise</option><option value="balanced">Balanced</option><option value="detailed">Detailed</option>
          </select></Field>
          <Field label="Teaching emphasis"><select value={profile.examples} onChange={(e) => setProfile({ ...profile, examples: e.target.value as Profile["examples"] })}>
            <option value="theory">Theory</option><option value="balanced">Balanced</option><option value="practical">Practical examples</option>
          </select></Field>
          <Field label="Accent"><input type="color" value={profile.theme.accent} onChange={(e) => theme("accent", e.target.value)} /></Field>
          <Field label="Slide background"><input type="color" value={profile.theme.background} onChange={(e) => theme("background", e.target.value)} /></Field>
        </div>
        <Field label="Teaching preferences"><Textarea value={profile.teaching} maxLength={6000}
          placeholder="Start with a motivating example, then introduce the formal definition…"
          onChange={(e) => setProfile({ ...profile, teaching: e.target.value })} /></Field>
        <Field label="Analyze a previous PowerPoint" help="Review the inferred style before applying it.">
          <input type="file" accept=".pptx" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; if (file) void inspect(file); }} />
        </Field>
        {analysis && <div className="ppt-inset space-y-2">
          <p className="font-medium">Inferred style</p>
          <p>{analysis.theme.font} · {analysis.theme.heading_size} pt titles · {analysis.theme.body_size} pt body · {analysis.suggested_density}</p>
          <p className="text-muted-foreground">Based on {analysis.observations.slides} slides, with {analysis.observations.images} images and {analysis.observations.slides_with_notes} slides with notes.</p>
          <Button variant="outline" onClick={() => setProfile({ ...profile, theme: analysis.theme, density: analysis.suggested_density })}>Use these preferences</Button>
        </div>}
        {suggestions.map((suggestion) => <div className="ppt-inset flex items-center justify-between gap-2" key={suggestion.field + suggestion.value}>
          <span>{suggestion.value}{suggestion.field === "text_size" ? " pt" : ""} used across {suggestion.presentations} presentations</span>
          <Button variant="outline" onClick={() => suggestion.field === "font" ? theme("font", String(suggestion.value))
            : theme("body_size", Math.min(36, Math.max(12, Number(suggestion.value))))}>Use preference</Button>
        </div>)}
        <div className="flex items-center justify-between gap-3">
          <Button variant="ghost" disabled={busy} onClick={() => void reset()}>Reset profile</Button>
          <Button disabled={busy} onClick={() => void save()}>Save preferences</Button>
        </div>
        {message && <p role="status" className="text-sm">{message}</p>}
      </> : <div className="overflow-auto">
        {usage.length ? <table className="ppt-data-table">
          <thead><tr><th>Operation</th><th>Model</th><th>Requests</th><th>Tokens in / out</th><th>Time</th><th>Est. USD</th></tr></thead>
          <tbody>{usage.map((row) => <tr key={row.id}>
            <td>{row.operation.replaceAll("_", " ")}{!row.success && " (failed)"}</td><td>{row.model}</td>
            <td>{row.metrics.calls ?? "—"}</td><td>{row.metrics.input_tokens ?? "—"} / {row.metrics.output_tokens ?? "—"}</td>
            <td>{(row.latency_ms / 1000).toFixed(1)} s</td><td>{row.metrics.estimated_usd?.toFixed(4) ?? "—"}</td>
          </tr>)}</tbody>
        </table> : <p className="text-muted-foreground">No PowerPoint AI usage recorded yet.</p>}
      </div>}
    </DialogContent>
  </Dialog>;
}
