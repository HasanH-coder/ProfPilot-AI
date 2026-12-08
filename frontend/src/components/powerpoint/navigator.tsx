"use client";

import { ArrowDown, ArrowUp, Copy, GripVertical, Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { SlideCanvas } from "./canvas";
import { ToolButton } from "./shared";
import type { Deck, Slide } from "@/lib/powerpoint/types";
import { cn } from "@/lib/utils";

function Thumbnail({ deck, slide, number }: { deck: Deck; slide: Slide; number: number }) {
  const area = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { rootMargin: "120px" });
    if (area.current) observer.observe(area.current);
    return () => observer.disconnect();
  }, []);
  return <div ref={area} className="ppt-thumbnail" aria-hidden="true" style={{ aspectRatio: deck.width / deck.height, background: slide.background ?? deck.theme.background }}>
    {visible && <SlideCanvas deck={deck} slide={slide} slideNumber={number} urls={{}} />}
  </div>;
}

export function SlideNavigator({ deck, current, marked, onSelect, onMark, onAdd, onDuplicate, onDelete, onMove, readOnly, limit }:
  { deck: Deck; current: string; marked: string[]; onSelect: (id: string) => void; onMark: (id: string) => void;
    onAdd: () => void; onDuplicate: () => void; onDelete: () => void; onMove: (from: number, to: number) => void;
    readOnly: boolean; limit: number;
  }) {
  const drag = useRef<number | null>(null);
  const index = deck.slides.findIndex((slide) => slide.id === current);
  return <aside className="ppt-navigator" aria-label="Slide navigator">
    <div className="ppt-panel-head"><h2>Slides <span>{deck.slides.length}</span></h2>
      <ToolButton label="Add slide" disabled={readOnly || deck.slides.length >= limit} onClick={onAdd}><Plus /></ToolButton></div>
    {deck.slides.length ? <ol className="ppt-slide-list">
      {deck.slides.map((slide, i) => <li key={slide.id}
        className={cn("ppt-slide-list-item", current === slide.id && "ppt-slide-current")}
        draggable={!readOnly}
        onDragStart={(event) => { drag.current = i; event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", slide.id); }}
        onDragEnd={() => { drag.current = null; }}
        onDragOver={(event) => { if (drag.current !== null) event.preventDefault(); }}
        onDrop={(event) => {
          if (drag.current === null) return;
          event.preventDefault();
          onMove(drag.current, i);
          drag.current = null;
        }}>
        <button type="button" aria-current={slide.id === current ? "true" : undefined} onClick={() => onSelect(slide.id)}
          className="ppt-slide-pick" aria-label={`Slide ${i + 1}: ${slide.title || "Untitled"}`}>
          <span className="ppt-slide-order">{i + 1}</span>
          <div className="min-w-0"><Thumbnail deck={deck} slide={slide} number={i + 1} />
            <span className="ppt-slide-label">{slide.title || "Untitled slide"}</span>
          </div>
        </button>
        <label className="ppt-slide-mark" title="Select slide for AI editing">
          <input type="checkbox" aria-label={`Include slide ${i + 1} in AI selection`} checked={marked.includes(slide.id)}
            onChange={() => onMark(slide.id)} />
        </label>
        <GripVertical className="ppt-slide-grip size-3" aria-hidden="true" />
      </li>)}
    </ol> : <p className="p-3 text-xs text-muted-foreground">Slides appear here when added.</p>}
    <div className="ppt-panel-foot">
      <ToolButton label="Move slide up" disabled={readOnly || index < 1} onClick={() => onMove(index, index - 1)}><ArrowUp /></ToolButton>
      <ToolButton label="Move slide down" disabled={readOnly || index < 0 || index >= deck.slides.length - 1} onClick={() => onMove(index, index + 1)}><ArrowDown /></ToolButton>
      <ToolButton label="Duplicate slide" disabled={readOnly || index < 0 || deck.slides.length >= limit} onClick={onDuplicate}><Copy /></ToolButton>
      <ToolButton label="Delete slide" disabled={readOnly || index < 0} onClick={onDelete}><Trash2 /></ToolButton>
    </div>
  </aside>;
}
