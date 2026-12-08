"use client";

import { AlertCircle, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

export function Field({ label, children, help }: { label: string; children: ReactNode; help?: string }) {
  return <label className="ppt-field"><span>{label}</span>{children}{help && <small>{help}</small>}</label>;
}

export function Problem({ message }: { message: string }) {
  return message ? <Alert variant="destructive" role="alert"><AlertCircle /><AlertDescription>{message}</AlertDescription></Alert> : null;
}

export function Busy({ label = "Loading presentations" }: { label?: string }) {
  return <div className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
    <LoaderCircle className="size-4 animate-spin" />{label}
  </div>;
}

export function ToolButton({ label, children, active, onClick, disabled }:
  { label: string; children: ReactNode; active?: boolean; onClick: () => void; disabled?: boolean }) {
  return <Button variant={active ? "secondary" : "ghost"} size="icon-sm" title={label}
    aria-label={label} aria-pressed={active} disabled={disabled} onClick={onClick}>{children}</Button>;
}

export const optionsDefaults = {
  courses: [], max_slides: 100, image_search: false, image_generation: true, visual_preview: false,
};
