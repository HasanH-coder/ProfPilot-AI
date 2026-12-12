"use client";

import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { arrangeSlide, layouts, objectLabels } from "@/lib/powerpoint/editor";
import type { Deck, Edge, Geometry, Layout, Node, Slide, SlideElement, Style } from "@/lib/powerpoint/types";

import { Field, Problem } from "./shared";

type Patch = (change: (item: SlideElement) => SlideElement) => void;

function NumberField({ label, value, min, max, step = 0.05, onChange }: {
  label: string; value: number; min: number; max: number; step?: number; onChange: (value: number) => void;
}) {
  const rounded = Math.round(value * 100) / 100;
  return <Field label={label}><Input key={rounded} type="number" defaultValue={rounded} min={min} max={max} step={step}
    onBlur={(event) => {
      const next = event.target.valueAsNumber;
      if (Number.isFinite(next) && next !== rounded) onChange(Math.min(max, Math.max(min, next)));
    }} onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} /></Field>;
}

function EditableText({ value, label, max, change, multiline = true }: {
  value: string; label: string; max: number; change: (value: string) => void; multiline?: boolean;
}) {
  const props = { defaultValue: value, maxLength: max, onBlur: (e: React.FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (e.target.value !== value) change(e.target.value);
  } };
  return <Field label={label}>{multiline ? <Textarea key={value} {...props} /> : <Input key={value} {...props} />}</Field>;
}

function DataEdit({ element, patch }: { element: Extract<SlideElement, { type: "table" | "chart" | "diagram" }>; patch: Patch }) {
  const [error, setError] = useState("");
  function updateTable(row: number, column: number, value: string) {
    patch((item) => item.type === "table" ? { ...item, rows: item.rows.map((cells, y) => cells.map((text, x) => y === row && x === column ? value : text)) } : item);
  }
  if (element.type === "table") return <div className="space-y-2">
    <div className="overflow-auto">
      <table className="ppt-data-table"><tbody>{element.rows.map((row, y) => <tr key={y}>{row.map((value, x) => <td key={x}>
        <input aria-label={`Table row ${y + 1}, column ${x + 1}`} key={value} defaultValue={value} maxLength={250}
          onBlur={(event) => { if (event.target.value !== value) updateTable(y, x, event.target.value); }} />
      </td>)}</tr>)}</tbody></table>
    </div>
    <div className="flex flex-wrap gap-1">
      <Button size="xs" variant="outline" disabled={element.rows.length >= 20} onClick={() => patch((item) =>
        item.type === "table" ? { ...item, rows: [...item.rows, item.rows[0].map(() => "")] } : item)}>Add row</Button>
      <Button size="xs" variant="outline" disabled={element.rows[0].length >= 12} onClick={() => patch((item) =>
        item.type === "table" ? { ...item, rows: item.rows.map((row) => [...row, ""]) } : item)}>Add column</Button>
      <Button size="xs" variant="outline" disabled={element.rows.length <= 1} onClick={() => patch((item) =>
        item.type === "table" ? { ...item, rows: item.rows.slice(0, -1) } : item)}>Remove last row</Button>
      <Button size="xs" variant="outline" disabled={element.rows[0].length <= 1} onClick={() => patch((item) =>
        item.type === "table" ? { ...item, rows: item.rows.map((row) => row.slice(0, -1)) } : item)}>Remove last column</Button>
    </div>
  </div>;
  if (element.type === "chart") {
    const validCutoff = (rows: typeof element.series) => rows.length === 2 &&
      new Set(rows[1].values).size === 1 && rows.every(row => row.values.every(v => v >= 0 && v <= 1));
    const cutoffError = "Use two rows of values between 0 and 1. Repeat one cutoff across the second row.";
    const chartData = [element.categories.join(" | "), ...element.series.map((series) => [series.name, ...series.values].join(" | "))].join("\n");
    return <div className="space-y-2">
      <Problem message={error} />
      <Field label="Chart type"><select value={element.chart} onChange={(event) => {
        const chart = event.target.value as typeof element.chart;
        if (chart === "threshold" && !validCutoff(element.series)) { setError(cutoffError); return; }
        if (chart === "pie" && (element.series.length !== 1 || element.series[0].values.some((v) => v < 0) || !element.series[0].values.some((v) => v > 0))) {
          setError("Pie charts need one nonnegative series with a positive total.");
          return;
        }
        setError(""); patch((item) => item.type === "chart" ? { ...item, chart } : item);
      }}><option value="bar">Column</option><option value="line">Line</option><option value="pie">Pie</option><option value="threshold">Probability and cutoff</option></select></Field>
      <EditableText label="Chart data" max={12000} value={chartData} change={(value) => {
        const lines = value.trim().split("\n").map((line) => line.split("|").map((token) => token.trim()));
        const [categories, ...rows] = lines;
        if (!categories.length || categories.length > 40 || categories.some((label) => !label || label.length > 200) || !rows.length || rows.length > 6 ||
          rows.some(([name, ...data]) => !name || name.length > 200 || data.length !== categories.length ||
            data.some((x) => !x || !Number.isFinite(Number(x)) || Math.abs(Number(x)) > 1e15))) {
          setError("Enter categories on the first line. Each series needs a name and one numeric value per category.");
          return;
        }
        const series = rows.map(([name, ...data]) => ({ name, values: data.map(Number) }));
        if (element.chart === "threshold" && !validCutoff(series)) { setError(cutoffError); return; }
        if (element.chart === "pie" && (series.length !== 1 || series[0].values.some((v) => v < 0) || !series[0].values.some((v) => v > 0))) {
          setError("Pie charts need one nonnegative series with a positive total.");
          return;
        }
        setError(""); patch((item) => item.type === "chart" ? { ...item, categories, series } : item);
      }} />
      <small className="text-muted-foreground">Separate cells with |. Start each series row with its name.</small>
    </div>;
  }

  const nodes = element.nodes.map((node) => [node.id, node.label, node.column, node.row].join(" | ")).join("\n");
  const edges = element.edges.map((edge) => [edge.source, edge.target, edge.label].join(" | ")).join("\n");
  function graph(nextNodes: Node[], nextEdges: Edge[]) {
    if (!nextNodes.length || nextNodes.length > 24 || nextEdges.length > 36
      || new Set(nextNodes.map((node) => node.id)).size !== nextNodes.length
      || new Set(nextNodes.map((node) => node.column + ":" + node.row)).size !== nextNodes.length
      || nextNodes.some((node) => !node.id || !node.label || node.id.length > 200 || node.label.length > 200 ||
        [node.column, node.row].some((value) => !Number.isInteger(value) || value < 0 || value > 7))
      || nextEdges.some((edge) => edge.label.length > 250 || edge.source === edge.target ||
        !nextNodes.some((node) => node.id === edge.source) || !nextNodes.some((node) => node.id === edge.target))) {
      setError("Use unique node IDs and grid cells (0–7). Each connection must link two existing nodes.");
      return;
    }
    setError("");
    patch((item) => item.type === "diagram" ? { ...item, nodes: nextNodes, edges: nextEdges } : item);
  }
  return <div className="space-y-2"><Problem message={error} />
    <EditableText label="Nodes: ID | label | column | row" max={6500} value={nodes} change={(value) => graph(
      value.trim().split("\n").map((line) => {
        const [id = "", label = "", col = "", row = ""] = line.split("|").map((part) => part.trim());
        return { id, label, column: col ? Number(col) : NaN, row: row ? Number(row) : NaN };
      }), element.edges)} />
    <EditableText label="Connections: source ID | target ID | label" max={6500} value={edges} change={(value) => graph(
      element.nodes, value.trim() ? value.trim().split("\n").map((line) => {
        const [source = "", target = "", label = ""] = line.split("|").map((part) => part.trim());
        return { source, target, label };
      }) : [])} />
  </div>;
}

export function Inspector({ deck, slide, selection, element, patch, onSlide, onText, onReplaceImage, onDelete, onLayer, onAlign, onDistribute, onDeck }:
  { deck: Deck; slide?: Slide; selection: number; element?: SlideElement; patch: Patch; onSlide: (change: (slide: Slide) => Slide) => void;
    onText: (id: string, value: string) => void; onReplaceImage: () => void; onDelete: () => void;
    onLayer: (delta: number) => void; onAlign: (axis: "left" | "center" | "top" | "middle") => void;
    onDistribute: (axis: "x" | "y") => void; onDeck: (change: (deck: Deck) => Deck) => void;
  }) {
  if (selection > 1) return <div className="ppt-panel-body">
    <h3 className="font-medium">{selection} objects selected</h3>
    <div className="flex flex-wrap gap-1">{(["left", "center", "top", "middle"] as const).map((axis) =>
      <Button key={axis} variant="outline" onClick={() => onAlign(axis)}>Align {axis}</Button>)}</div>
    {selection >= 3 && <div className="flex flex-wrap gap-1">
      <Button variant="outline" onClick={() => onDistribute("x")}>Distribute horizontally</Button>
      <Button variant="outline" onClick={() => onDistribute("y")}>Distribute vertically</Button>
    </div>}
    <Button variant="outline" onClick={onDelete}>Delete selected objects</Button>
  </div>;
  if (!element) return <div className="ppt-panel-body">
    {slide ? <>
      <EditableText label="Slide title" max={250} value={slide.title} multiline={false} change={(title) => onSlide((current) => ({
        ...current, title, elements: current.elements.map((item, index) =>
          index === 0 && item.type === "text" && item.text === current.title && !item.locked ? { ...item, text: title } : item),
      }))} />
      <Field label="Slide layout" help="Changing the layout rearranges unlocked objects.">
        <select value={slide.layout} onChange={(e) => onSlide((current) => arrangeSlide(current, deck, e.target.value as Layout))}>
        {layouts.map((value) => <option key={value}>{value}</option>)}
      </select></Field>
      <Field label="Slide background"><input type="color" value={slide.background ?? deck.theme.background}
        onChange={(e) => onSlide((current) => ({ ...current, background: e.target.value }))} /></Field>
    </> : <p className="text-muted-foreground">Add a slide to begin.</p>}
    <Field label="Slide dimensions"><select value={
      Math.abs(deck.width / deck.height - 16 / 9) < 0.01 ? "wide" : Math.abs(deck.width / deck.height - 4 / 3) < 0.01 ? "standard" : "custom"
    } onChange={(event) => {
      const width = event.target.value === "standard" ? 10 : 13.333333;
      onDeck((current) => ({ ...current, width, height: 7.5, slides: current.slides.map((item) => ({ ...item, elements: item.elements.map((obj) => ({
        ...obj, x: obj.x / current.width * width, width: obj.width / current.width * width,
        y: obj.y / current.height * 7.5, height: obj.height / current.height * 7.5,
      })) })) }));
    }}>
      <option value="wide">Widescreen 16:9</option><option value="standard">Standard 4:3</option>
      <option value="custom" disabled>Imported custom size</option>
    </select></Field>
    <label className="ppt-check"><input type="checkbox" checked={deck.theme.slide_numbers}
      onChange={(e) => onDeck((current) => ({ ...current, theme: { ...current.theme, slide_numbers: e.target.checked } }))} />Show slide numbers</label>
  </div>;

  const geometry = (key: keyof Geometry, value: number) => patch((item) => ({ ...item, [key]: value }));
  const appearance = (key: keyof Style, value: string) => patch((item) => ({ ...item, style: { ...item.style, [key]: value } }));
  let content: ReactNode = null;
  if (element.type === "text" || element.type === "code" || element.type === "shape") {
    content = <EditableText label={element.type === "code" ? "Code" : "Object text"} max={6000} value={element.text}
      change={(next) => onText(element.id, next)} />;
  } else if (element.type === "equation") {
    content = <EditableText label="LaTeX source" max={1000} value={element.latex} change={(next) => onText(element.id, next)} />;
  } else if (element.type === "table" || element.type === "chart" || element.type === "diagram") {
    content = <DataEdit key={element.id} element={element} patch={patch} />;
  } else if (element.type === "rich_text") {
    content = <div className="space-y-2">
      {element.runs.map((run, i) => <div key={i} className="ppt-inset space-y-1">
        <EditableText label={`Text run ${i + 1}`} max={6000} value={run.text} change={(text) => patch((obj) => obj.type === "rich_text"
          ? { ...obj, runs: obj.runs.map((item, index) => index === i ? { ...item, text } : item) } : obj)} />
        <div className="flex flex-wrap gap-2">{(["bold", "italic", "underline"] as const).map((mark) =>
          <label className="ppt-check capitalize" key={mark}><input type="checkbox" checked={run[mark]} onChange={(e) => patch((obj) =>
            obj.type === "rich_text" ? { ...obj, runs: obj.runs.map((item, index) => index === i ? { ...item, [mark]: e.target.checked } : item) } : obj)} />{mark}</label>)}</div>
      </div>)}
      <Button variant="outline" disabled={element.runs.length >= 100} onClick={() => patch((obj) => obj.type === "rich_text"
        ? { ...obj, runs: [...obj.runs, { text: "", bold: false, italic: false, underline: false, color: null }] } : obj)}>Add text run</Button>
    </div>;
  }
  return <div className="ppt-panel-body">
    <div className="flex items-center justify-between gap-2">
      <h3 className="font-medium">{objectLabels[element.type]}</h3>
      <label className="ppt-check"><input type="checkbox" checked={element.locked} onChange={(e) => patch((item) => ({ ...item, locked: e.target.checked }))} />Lock</label>
    </div>
    <fieldset disabled={element.locked} className="space-y-3">
      {content}
      {element.type === "text" && <label className="ppt-check"><input type="checkbox" checked={element.bullets} onChange={(event) => patch((item) =>
        item.type === "text" ? { ...item, bullets: event.target.checked } : item)} />Bullets</label>}
      {element.type === "shape" && <Field label="Shape"><select value={element.shape} onChange={(e) => patch((item) =>
        item.type === "shape" ? { ...item, shape: e.target.value as typeof item.shape } : item)}>
        <option value="rect">Rectangle</option><option value="roundRect">Rounded rectangle</option>
        <option value="ellipse">Ellipse</option><option value="diamond">Diamond</option>
      </select></Field>}
      {(element.type === "line" || element.type === "connector") && <div className="flex flex-wrap gap-2">
        {(["arrow", "flip_x", "flip_y"] as const).map((key, index) => <label className="ppt-check" key={key}>
          <input type="checkbox" checked={element[key]} onChange={(event) => patch((item) =>
            item.type === "line" || item.type === "connector" ? { ...item, [key]: event.target.checked } : item)} />
          {["Arrowhead", "Flip horizontally", "Flip vertically"][index]}</label>)}
      </div>}
      {element.type === "image" && <>
        <EditableText label="Alt text" max={250} value={element.alt} multiline={false} change={(alt) => patch((item) =>
          item.type === "image" ? { ...item, alt } : item)} />
        <Field label="Image fit"><select value={element.fit} onChange={(e) => patch((item) =>
          item.type === "image" ? { ...item, fit: e.target.value as typeof item.fit } : item)}>
          <option value="contain">Preserve full image</option><option value="cover">Crop to fill</option><option value="stretch">Stretch</option>
        </select></Field>
        <Button variant="outline" onClick={onReplaceImage}>Replace image</Button>
      </>}
      <div className="ppt-form-grid">
        <NumberField label="X (in)" value={element.x} min={-40} max={40} onChange={(value) => geometry("x", value)} />
        <NumberField label="Y (in)" value={element.y} min={-40} max={40} onChange={(value) => geometry("y", value)} />
        <NumberField label="Width (in)" value={element.width} min={0.05} max={40} onChange={(value) => geometry("width", value)} />
        <NumberField label="Height (in)" value={element.height} min={0.05} max={40} onChange={(value) => geometry("height", value)} />
        {!(["chart", "table", "diagram"].includes(element.type)) && <NumberField label="Rotation (°)" step={1} value={element.rotation}
          min={-360} max={360} onChange={(value) => geometry("rotation", value)} />}
        <Field label="Object fill"><input type="color" value={element.style.fill ?? "#FFFFFF"} onChange={(e) => appearance("fill", e.target.value)} /></Field>
        <Field label="Outline"><input type="color" value={element.style.stroke ?? element.style.color} onChange={(e) => appearance("stroke", e.target.value)} /></Field>
      </div>
      <label className="ppt-check"><input type="checkbox" checked={element.allow_overlap} onChange={(e) => patch((item) =>
        ({ ...item, allow_overlap: e.target.checked }))} />Allow overlap</label>
      <div className="flex flex-wrap gap-1">
        <Button size="xs" variant="outline" onClick={() => onLayer(1)}>Bring forward</Button>
        <Button size="xs" variant="outline" onClick={() => onLayer(-1)}>Send backward</Button>
        <Button size="xs" variant="destructive" onClick={onDelete}>Delete object</Button>
      </div>
    </fieldset>
  </div>;
}
