"use client";

import katex from "katex";
import { LoaderCircle } from "lucide-react";
import { useEffect, useId, useRef, useState, type CSSProperties, type PointerEvent } from "react";

import { assetBlob } from "@/lib/powerpoint/api";
import { diagramGeometry, diagramGlyph } from "@/lib/powerpoint/diagram.mjs";
import { objectLabels } from "@/lib/powerpoint/editor";
import type { Deck, Geometry, Slide, SlideElement } from "@/lib/powerpoint/types";
import { cn } from "@/lib/utils";

type ImageMap = Record<string, string>;
type Gesture = {
  kind: "move" | "resize";
  startX: number; startY: number;
  objects: SlideElement[]; dimensions: Geometry[]; pointer: number;
};

const colors = ["#830029", "#486B8A", "#528078", "#BB742E", "#72609C", "#9A5364"];

export function useSlideImages(slide?: Slide, temporaryImage?: string | null): ImageMap {
  const ids = slide?.elements.flatMap((item) =>
    item.type === "image" && item.asset_id !== temporaryImage ? [item.asset_id] : [],
  ).sort().join(":") ?? "";
  const [urls, setUrls] = useState<ImageMap>({});
  const cached = useRef<ImageMap>({});

  useEffect(() => {
    let mounted = true;
    const requested = ids.split(":").filter(Boolean);
    const controller = new AbortController();
    const current = cached.current;
    for (const id of new Set(requested)) {
      if (current[id]) continue;
      void assetBlob(id, controller.signal).then((blob) => {
        if (!mounted) return;
        current[id] = URL.createObjectURL(blob);
        setUrls({ ...current });
      }).catch(() => {});
    }
    return () => { mounted = false; controller.abort(); };
  }, [ids]);

  useEffect(() => {
    const current = cached.current;
    return () => { for (const id of Object.keys(current)) { URL.revokeObjectURL(current[id]); delete current[id]; } };
  }, []);
  return urls;
}

function DiagramView({ item, bounds, scale }: {
  item: Extract<SlideElement, { type: "diagram" }>; bounds: Geometry; scale: number;
}) {
  const id = useId();
  const { width, height } = bounds;
  const { boxes, lines, labels, zones } = diagramGeometry(item.nodes, item.edges, { width, height, size: item.style.size });
  const stroke = item.style.stroke ?? item.style.color;
  const placement = (rect: Pick<Geometry, "x" | "y" | "width" | "height">) => ({
    left: rect.x * scale, top: rect.y * scale, width: rect.width * scale, height: rect.height * scale,
  });
  return <div className="ppt-diagram">
    {zones.map((zone, index) => <div key={index} className="ppt-diagram-zone" style={{
      ...placement(zone), backgroundColor: zone.depth ? "#E2F0F3" : "#F1F7FB",
    }} />)}
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label="Diagram connections">
      <defs><marker id={id} orient="auto" markerWidth="0.12" markerHeight="0.11" refX="0.11" refY="0.055" markerUnits="userSpaceOnUse"
        viewBox="0 0 5 4"><path d="M0 0 L5 2 L0 4 Z" fill={stroke} /></marker></defs>
      {lines.map((line, index) => <line key={index} x1={line.x1} x2={line.x2}
        y1={line.y1} y2={line.y2} stroke={stroke} strokeWidth="0.020"
        strokeDasharray={line.flow === "control" ? "0.083 0.045" : undefined} markerEnd={`url(#${id})`} />)}
    </svg>
    {zones.map(({ title }, index) => <div key={index} className="ppt-diagram-zone-title" style={{
      ...placement(title), fontSize: title.fontSize * scale / 72,
    }}>{title.text}</div>)}
    {boxes.map((node) => {
      const accent = node.highlight ? "#FFFFFF" : stroke;
      const fill = node.highlight ? "#086C71" : item.style.fill ?? (node.iconSpace ? "#EAF3F7" : "#F5EDF0");
      return <div key={node.id}>
        <div className="ppt-diagram-node" style={{
          ...placement(node), fontSize: node.fontSize * scale / 72,
          paddingInlineStart: (0.06 + node.iconSpace) * scale, paddingInlineEnd: 0.06 * scale,
          backgroundColor: fill, borderColor: node.highlight ? "#086C71" : stroke,
          color: node.highlight ? "#FFFFFF" : undefined,
        }}>{node.label}</div>
        {diagramGlyph(node).map((part, i) => <div aria-hidden="true" key={i} className="ppt-diagram-icon-part" style={{
          ...placement(part), backgroundColor: part.outline ? fill : accent,
          border: part.outline ? `${Math.max(0.4, 0.015 * scale)}px solid ${accent}` : undefined,
          borderRadius: part.shape === "ellipse" ? "50%" : part.shape === "roundRect" ? 0.024 * scale : undefined,
        }} />)}
      </div>;
    })}
    {labels.map((label, index) => <div className={cn("ppt-diagram-label", label.legend && "ppt-diagram-legend",
      label.marker && "ppt-diagram-marker")} key={index} style={{
      ...placement(label), fontSize: label.fontSize * scale / 72,
    }}>{label.text}</div>)}
  </div>;
}

function ChartView({ item, accent }: { item: Extract<SlideElement, { type: "chart" }>; accent: string }) {
  const palette = [accent, ...colors.slice(1)];
  if (item.chart === "pie") {
    const total = item.series[0].values.reduce((sum, value) => sum + value, 0);
    let angle = 0;
    const slices = item.series[0].values.map((value, index) => {
      const start = angle;
      angle += (total ? value / total : 0) * 360;
      return `${palette[index % palette.length]} ${start}deg ${angle}deg`;
    });
    return <div className="ppt-chart-pie"><div style={{ background: total ? `conic-gradient(${slices.join(",")})` : "#ddd" }} />
      <ul>{item.categories.map((category, index) => <li key={index}><i style={{ background: palette[index % palette.length] }} />{category}</li>)}</ul>
    </div>;
  }
  if (item.chart === "threshold") {
    const [scores, rule] = item.series;
    const cutoff = rule.values[0];
    const w = 138 / scores.values.length;
    return <svg className="ppt-chart-svg" viewBox="0 0 160 86" role="img" aria-label={`Probabilities with cutoff ${cutoff}`}>
      {[0, 0.25, 0.5, 0.75, 1].map((v) => <g key={v}>
        <text x="1" y={73 - 62*v} fontSize="4">{v.toFixed(2)}</text>
        <path d={`M 16 ${72 - 62*v} H 154`} stroke="#D3DFE9" strokeWidth=".3" />
      </g>)}
      {scores.values.map((v,i) => <g key={i} fontSize="4.3" textAnchor="middle">
        <rect x={16+(i+.2)*w} y={72-62*v} width={.6*w} height={62*v} fill={v>=cutoff?accent:"#A6B6C8"}/>
        <text x={16+(i+.5)*w} y={69-62*v}>{v.toFixed(2)}</text>
        <text x={16+(i+.5)*w} y="79">{item.categories[i]}</text>
      </g>)}
      <path d={`M 16 ${72-62*cutoff} H 154`} stroke="#007C76" strokeWidth="1" strokeDasharray="3 2"/>
    </svg>;
  }
  const values = item.series.flatMap((series) => series.values);
  const minimum = Math.min(0, ...values);
  const maximum = Math.max(minimum + 1, ...values);
  const chartY = (value: number) => 64 - ((value - minimum) / (maximum - minimum)) * 56;
  const width = 132 / item.categories.length;
  return <svg className="ppt-chart-svg" viewBox="0 0 160 80" role="img" aria-label={item.chart === "bar" ? "Column chart" : "Line chart"}>
    <path d={`M 20 8 V 64 H 153 M 20 ${chartY(0)} H 153`} fill="none" stroke="#A89DA2" strokeWidth="0.4" />
    <g fill="#574B50" fontSize="4">
      {item.style.stroke && item.chart === "line" && minimum === 0 && maximum === 1 &&
        [0.25, 0.5, 0.75].map((value) => <g key={value}>
          <text x="1" y={chartY(value) + 1}>{value.toFixed(2)}</text>
          <path d={`M 20 ${chartY(value)} H 153`} stroke="#D3DFE9" strokeWidth="0.3" />
        </g>)}
      <text x="1" y="10">{Number(maximum.toPrecision(3))}</text>
      <text x="1" y="65">{Number(minimum.toPrecision(3))}</text>
      {item.categories.map((category, index) => <text key={index} textAnchor="middle" x={20 + (index + 0.5) * width} y="71">
        {category.length > 13 ? category.slice(0, 12) + "…" : category}
      </text>)}
    </g>
    {item.series.map((series, row) => item.chart === "line" ? <g key={row} fill={palette[row % palette.length]}>
      <polyline points={series.values.map((value, index) => `${20 + (index + 0.5) * width},${chartY(value)}`).join(" ")}
        fill="none" stroke={palette[row % palette.length]} strokeWidth="1" />
      {series.values.map((value, index) => <circle key={index} cx={20 + (index + 0.5) * width} cy={chartY(value)} r="1.3" />)}
    </g> : <g key={row} fill={palette[row % palette.length]}>
      {series.values.map((value, index) => <rect key={index} x={20 + (index + 0.11 + 0.78 * row / item.series.length) * width}
        y={Math.min(chartY(0), chartY(value))} width={0.73 * width / item.series.length} height={Math.abs(chartY(0) - chartY(value))}>
        <title>{series.name}, {item.categories[index]}: {value}</title>
      </rect>)}
    </g>)}
    {(item.series.length > 1 || item.style.stroke) && item.series.map((series, index) => <text fill={palette[index % palette.length]} fontSize="3.5"
      key={index} x={20 + index * 130 / item.series.length} y="78">{series.name.slice(0, 16)}</text>)}
  </svg>;
}

function Equation({ latex, frame }: { latex: string; frame?: string | null }) {
  const content = katex.renderToString(latex, { throwOnError: false, trust: false, maxSize: 10, maxExpand: 500, displayMode: true });
  // A framed formula hugs its accent border, as the exported slide draws it.
  return <div className="ppt-equation">
    <span className={frame ? "ppt-equation-frame" : undefined} style={frame ? { borderColor: frame } : undefined}
      dangerouslySetInnerHTML={{ __html: content }} />
  </div>;
}

function SlideObjectView({ item, bounds, scale, urls, accent, generatingImage }: {
  item: SlideElement; bounds: Geometry; scale: number; urls: ImageMap; accent: string; generatingImage?: string | null;
}) {
  switch (item.type) {
    case "text": return item.bullets ? <ul className="ppt-slide-bullets">{item.text.split("\n").filter(Boolean)
      .map((line, i) => <li key={i}>{line}</li>)}</ul> : <span>{item.text}</span>;
    case "rich_text": return <span>{item.runs.map((run, i) => <span key={i} style={{
      fontWeight: run.bold ? 700 : undefined, fontStyle: run.italic ? "italic" : undefined,
      color: run.color ?? undefined, textDecoration: run.underline ? "underline" : undefined,
    }}>{run.text}</span>)}</span>;
    case "code": return <pre className="ppt-slide-code" style={item.style.stroke
      ? { border: `${2 * scale / 72}px solid ${item.style.stroke}` } : undefined}>{item.text}</pre>;
    case "shape": return <div className={`ppt-shape ppt-shape-${item.shape}`} style={{
      borderColor: item.style.stroke ?? item.style.color, background: item.style.fill ?? "#F5EDF0",
    }}>{item.text}</div>;
    case "equation": return <Equation latex={item.latex} frame={item.style.stroke} />;
    case "image": return urls[item.asset_id]
      // Blob URLs are authorized by the API and exist only for this editor session.
      // eslint-disable-next-line @next/next/no-img-element
      ? <img draggable={false} className="ppt-slide-image" src={urls[item.asset_id]} alt={item.alt}
        style={{ objectFit: item.fit === "stretch" ? "fill" : item.fit }} />
      : item.asset_id === generatingImage
        ? <div className="ppt-slide-image-placeholder ppt-live-image-placeholder" role="status">
          <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" />Generating image
        </div>
        : <div className="ppt-slide-image-placeholder" aria-label={item.alt}>{item.alt || "Image"}</div>;
    case "table": return <table className="ppt-slide-table">
      <thead><tr>{item.rows[0].map((value, index) => <th key={index}
        style={{ background: item.style.stroke ?? accent }}>{value}</th>)}</tr></thead>
      <tbody>{item.rows.slice(1).map((row, index) => <tr key={index}>{row.map((value, cell) => <td key={cell}>{value}</td>)}</tr>)}</tbody>
    </table>;
    case "chart": return <ChartView item={item} accent={accent} />;
    case "diagram": return <DiagramView item={item} bounds={bounds} scale={scale} />;
    case "line":
    case "connector": return <div className="ppt-line">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <line x1={item.flip_x ? 100 : 0} x2={item.flip_x ? 0 : 100} y1={item.flip_y ? 100 : 0} y2={item.flip_y ? 0 : 100}
          stroke={item.style.stroke ?? item.style.color} vectorEffect="non-scaling-stroke" strokeWidth="1.5" />
      </svg>
      {item.arrow && <span style={{ left: item.flip_x ? 0 : "100%", top: item.flip_y ? 0 : "100%", borderLeftColor: item.style.stroke ?? item.style.color,
        transform: `translate(-50%, -50%) rotate(${Math.atan2(item.height * (item.flip_y ? -1 : 1), item.width * (item.flip_x ? -1 : 1))}rad)` }} />}
    </div>;
  }
}

function measure(target: HTMLElement, setWidth: (width: number) => void) {
  const observer = new ResizeObserver(([rect]) => setWidth(rect.contentRect.width));
  observer.observe(target);
  return () => observer.disconnect();
}

function directText(item: SlideElement): string | null {
  if (item.type === "equation") return item.latex;
  return "text" in item ? item.text : null;
}

export function SlideCanvas({
  deck, slide, slideNumber, urls, selected = [], zoom = 1, onSelect, onGeometry, onText, onDropFiles, generatingImage,
}:
  { deck: Deck; slide: Slide; slideNumber: number; urls: ImageMap; selected?: string[]; zoom?: number;
    onSelect?: (id: string, append: boolean) => void;
    onGeometry?: (changes: { id: string; bounds: Geometry }[]) => void;
    onText?: (id: string, value: string) => void;
    onDropFiles?: (files: File[]) => void; generatingImage?: string | null;
  }) {
  const parent = useRef<HTMLDivElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const [fit, setFit] = useState(0);
  const [drag, setDrag] = useState<Record<string, Geometry>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const editable = Boolean(onSelect);
  const width = fit * zoom;
  const scale = width / deck.width;
  const background = slide.background ?? deck.theme.background;
  const leftPhoto = slide.elements.find(e => e.type === "image" && e.x === 0 && e.height === deck.height && e.width < deck.width / 2);
  const footerColor = parseInt(background.slice(1, 3), 16) * 0.299
    + parseInt(background.slice(3, 5), 16) * 0.587
    + parseInt(background.slice(5, 7), 16) * 0.114 < 108 ? "#BBC9D9" : "#655C64";
  useEffect(() => parent.current ? measure(parent.current, setFit) : undefined, []);

  function start(event: PointerEvent<HTMLDivElement>, item: SlideElement, kind: Gesture["kind"]) {
    if (!onSelect || editing === item.id || event.button !== 0) return;
    event.stopPropagation();
    if (event.shiftKey) { onSelect(item.id, true); return; }
    if (!selected.includes(item.id)) onSelect(item.id, false);
    if (item.locked) return;
    const objects = selected.includes(item.id) && kind === "move"
      ? slide.elements.filter((element) => selected.includes(element.id) && !element.locked) : [item];
    event.currentTarget.setPointerCapture(event.pointerId);
    gesture.current = { kind, objects, dimensions: [], startX: event.clientX, startY: event.clientY, pointer: event.pointerId };
  }

  function moveGesture(event: PointerEvent<HTMLDivElement>) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId || !scale) return;
    const dx = (event.clientX - active.startX) / scale;
    const dy = (event.clientY - active.startY) / scale;
    if (Math.abs(dx) * scale + Math.abs(dy) * scale < 3 && !active.dimensions.length) return;
    active.dimensions = active.objects.map((item) => {
      if (active.kind === "move") return { x: Math.min(deck.width - 0.05, Math.max(0.05 - item.width, item.x + dx)),
        y: Math.min(deck.height - 0.05, Math.max(0.05 - item.height, item.y + dy)), width: item.width, height: item.height, rotation: item.rotation };
      const radians = item.rotation * Math.PI / 180;
      const localX = dx * Math.cos(radians) + dy * Math.sin(radians);
      const localY = -dx * Math.sin(radians) + dy * Math.cos(radians);
      const w = Math.min(40, Math.max(0.15, item.width + localX));
      const preserve = item.type === "image" && !event.altKey;
      return { x: item.x, y: item.y, width: w, height: Math.min(40, Math.max(0.08, preserve ? item.height * w / item.width : item.height + localY)), rotation: item.rotation };
    });
    setDrag(Object.fromEntries(active.objects.map((item, index) => [item.id, active.dimensions[index]])));
  }

  function endGesture(event: PointerEvent<HTMLDivElement>, commit: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    gesture.current = null;
    setDrag({});
    if (commit && active.dimensions.length) onGeometry?.(active.objects.map((item, index) => ({ id: item.id, bounds: active.dimensions[index] })));
  }

  return <div ref={parent} className={cn("ppt-stage-width", editable && "ppt-stage-editable")}>
    <div className="ppt-stage" aria-label={editable ? `Slide ${slideNumber} canvas` : undefined} style={{
      width: width || "100%", height: width ? scale * deck.height : undefined, aspectRatio: deck.width / deck.height,
      background,
    }} onPointerDown={(event) => { if (event.target === event.currentTarget) onSelect?.("", false); }}
    onDragOver={(event) => { if (onDropFiles && event.dataTransfer.types.includes("Files")) event.preventDefault(); }}
    onDrop={(event) => { if (onDropFiles) { event.preventDefault(); onDropFiles(Array.from(event.dataTransfer.files)); } }}>
      {scale > 0 && slide.elements.map((item) => {
        const bounds = drag[item.id] ?? item;
        const active = editable && selected.includes(item.id);
        const text = directText(item);
        const itemStyle: CSSProperties = {
          left: bounds.x * scale, top: bounds.y * scale, width: bounds.width * scale, height: bounds.height * scale,
          transform: `rotate(${bounds.rotation}deg)`, color: item.style.color, background: item.type === "diagram" ? undefined : item.style.fill ?? undefined,
          fontFamily: item.style.font, fontSize: item.style.size * scale / 72, fontWeight: item.style.bold ? 700 : 400,
          fontStyle: item.style.italic ? "italic" : undefined, textDecoration: item.style.underline ? "underline" : undefined,
          textAlign: item.style.align, lineHeight: 1.16,
          // A filled text box is a title band or panel: its text sits inset and vertically centered, as exported.
          ...(item.type === "text" && item.style.fill ? {
            display: "flex", alignItems: "center", padding: 14 * scale / 72,
            justifyContent: item.style.align === "center" ? "center" : item.style.align === "right" ? "flex-end" : "flex-start",
          } : {}),
        };
        const textSample = text || (item.type === "image" ? item.alt : "");
        return <div key={item.id} className={cn("ppt-canvas-object", active && "ppt-object-selected", item.locked && "ppt-object-locked")}
          data-object-id={editable ? item.id : undefined} role={editable ? "group" : undefined} tabIndex={editable ? 0 : undefined}
          aria-label={editable ? `${objectLabels[item.type]}${textSample ? ": " + textSample.slice(0, 60) : ""}` : undefined}
          style={itemStyle}
          onPointerDown={(event) => start(event, item, "move")} onPointerMove={moveGesture}
          onPointerUp={(event) => endGesture(event, true)} onPointerCancel={(event) => endGesture(event, false)}
          onDoubleClick={() => { if (onText && !item.locked && text !== null) setEditing(item.id); }}
          onKeyDown={(event) => {
            if (!editable || event.target !== event.currentTarget) return;
            if (event.key === " ") { event.preventDefault(); onSelect?.(item.id, event.shiftKey); }
            if (event.key === "Enter" && !item.locked && text !== null) { onSelect?.(item.id, false); setEditing(item.id); }
            if (!item.locked && ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) {
              event.preventDefault();
              const amount = event.shiftKey ? 0.25 : 0.04;
              const x = item.x + (event.key === "ArrowLeft" ? -amount : event.key === "ArrowRight" ? amount : 0);
              const y = item.y + (event.key === "ArrowUp" ? -amount : event.key === "ArrowDown" ? amount : 0);
              onGeometry?.([{ id: item.id, bounds: { ...item, x, y } }]);
            }
          }}>
          {editing === item.id && text !== null ? <textarea aria-label="Edit slide text" className="ppt-canvas-textarea" autoFocus
            maxLength={item.type === "equation" ? 1000 : 6000} defaultValue={text}
            onPointerDown={(event) => event.stopPropagation()}
            onBlur={(event) => {
              if (event.target.value !== text) onText?.(item.id, event.target.value);
              setEditing(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Escape") { event.currentTarget.value = text; event.currentTarget.blur(); }
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) event.currentTarget.blur();
            }} /> : <div className="ppt-object-content">
            <SlideObjectView item={item} bounds={bounds} scale={scale} urls={urls} accent={deck.theme.accent} generatingImage={generatingImage} />
          </div>}
          {active && selected.length === 1 && !item.locked && editing !== item.id && <div role="presentation"
            data-testid="resize-object" className="ppt-resize-handle" onPointerDown={(event) => start(event, item, "resize")} />}
        </div>;
      })}
      {deck.theme.slide_numbers && <span className="ppt-slide-number" aria-hidden="true" style={{ fontSize: Math.max(4, scale / 8), color: footerColor }}>{slideNumber}</span>}
      {slide.citations.length > 0 && <span className="ppt-slide-credit" style={{ fontSize: scale / 10, color: footerColor, left: leftPhoto ? (leftPhoto.width + 0.68) * scale : undefined }}>{slide.citations.map((citation) => {
        const source = deck.sources.find(({ id }) => id === citation.source_id);
        return [source?.title, citation.location].filter(Boolean).join(", ");
      }).join(" · ")}</span>}
    </div>
  </div>;
}
