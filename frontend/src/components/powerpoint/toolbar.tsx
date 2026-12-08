"use client";

import {
  AlignCenter, AlignLeft, AlignRight, Bold, ChevronDown, Code, FileText, GitBranch, Image as ImageIcon, Italic, Layers, Minus, Plus, Redo2,
  Shapes, Table2, Type, Underline, Undo2,
} from "lucide-react";
import type { Style, SlideElement } from "@/lib/powerpoint/types";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ToolButton } from "./shared";

const fonts = ["Arial", "Aptos", "Calibri", "Georgia", "Times New Roman", "Verdana", "Courier New"];
const insertTypes: { key: SlideElement["type"]; label: string }[] = [
  { key: "rich_text", label: "Rich text" }, { key: "shape", label: "Shape" }, { key: "line", label: "Line" },
  { key: "connector", label: "Arrow" }, { key: "table", label: "Table" }, { key: "chart", label: "Chart" },
  { key: "diagram", label: "Diagram" }, { key: "code", label: "Code" }, { key: "equation", label: "Equation" },
];

export function EditorToolbar({ selected, canInsert, canUndo, canRedo, onUndo, onRedo, onInsert, onStyle, zoom, onZoom }:
  { selected?: SlideElement; canInsert: boolean; canUndo: boolean; canRedo: boolean; onUndo: () => void; onRedo: () => void;
    onInsert: (type: SlideElement["type"]) => void; onStyle: (patch: Partial<Style>) => void; zoom: number; onZoom: (value: number) => void;
  }) {
  const style = selected?.style;
  const format = Boolean(style && !selected?.locked);
  const size = style?.size ?? 22;
  return <div className="ppt-toolbar" role="toolbar" aria-label="Presentation editor tools">
    <div className="ppt-toolbar-group">
      <ToolButton label="Undo" disabled={!canUndo} onClick={onUndo}><Undo2 /></ToolButton>
      <ToolButton label="Redo" disabled={!canRedo} onClick={onRedo}><Redo2 /></ToolButton>
    </div>
    <div className="ppt-toolbar-group">
      <Button size="sm" variant="ghost" disabled={!canInsert} onClick={() => onInsert("text")}><Type />Text</Button>
      <Button size="sm" variant="ghost" disabled={!canInsert} onClick={() => onInsert("image")}><ImageIcon />Image</Button>
      <DropdownMenu>
        <DropdownMenuTrigger disabled={!canInsert} render={<Button variant="ghost" size="sm" />}>
          <Layers />Insert<ChevronDown className="size-3" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {insertTypes.map(({ key, label }) => <DropdownMenuItem onClick={() => onInsert(key)} key={key}>
            {key === "shape" ? <Shapes /> : key === "code" ? <Code /> : key === "table" ? <Table2 />
              : key === "diagram" ? <GitBranch /> : <FileText />}{label}
          </DropdownMenuItem>)}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
    <div className="ppt-toolbar-group ppt-format">
      <select aria-label="Font family" disabled={!format} value={style?.font ?? "Arial"} onChange={(e) => onStyle({ font: e.target.value })}>
        {[...new Set([...fonts, style?.font ?? "Arial"])].map((font) => <option key={font}>{font}</option>)}
      </select>
      <input aria-label="Font size" key={size} disabled={!format} type="number" defaultValue={size} min={6} max={144}
        onBlur={(event) => {
          const value = event.target.valueAsNumber;
          if (Number.isFinite(value) && value !== size) onStyle({ size: Math.max(6, Math.min(144, value)) });
        }} onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
      <ToolButton label="Bold" disabled={!format} active={style?.bold} onClick={() => onStyle({ bold: !style?.bold })}><Bold /></ToolButton>
      <ToolButton label="Italic" disabled={!format} active={style?.italic} onClick={() => onStyle({ italic: !style?.italic })}><Italic /></ToolButton>
      <ToolButton label="Underline" disabled={!format} active={style?.underline} onClick={() => onStyle({ underline: !style?.underline })}><Underline /></ToolButton>
      <input type="color" aria-label="Text color" title="Text color" disabled={!format} value={style?.color ?? "#242125"}
        onChange={(event) => onStyle({ color: event.target.value })} />
      <ToolButton label="Align text left" disabled={!format} active={style?.align === "left"} onClick={() => onStyle({ align: "left" })}><AlignLeft /></ToolButton>
      <ToolButton label="Align text center" disabled={!format} active={style?.align === "center"} onClick={() => onStyle({ align: "center" })}><AlignCenter /></ToolButton>
      <ToolButton label="Align text right" disabled={!format} active={style?.align === "right"} onClick={() => onStyle({ align: "right" })}><AlignRight /></ToolButton>
    </div>
    <div className="ppt-toolbar-group ppt-zoom">
      <ToolButton label="Zoom out" disabled={zoom <= 0.5} onClick={() => onZoom(Math.max(0.5, zoom - 0.25))}><Minus /></ToolButton>
      <Button variant="ghost" size="xs" aria-label="Reset zoom" onClick={() => onZoom(1)}>{Math.round(zoom * 100)}%</Button>
      <ToolButton label="Zoom in" disabled={zoom >= 2} onClick={() => onZoom(Math.min(2, zoom + 0.25))}><Plus /></ToolButton>
    </div>
  </div>;
}
