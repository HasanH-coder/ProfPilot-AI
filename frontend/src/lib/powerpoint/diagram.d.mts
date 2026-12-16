import type { Edge, Node } from "./types";
type Bounds = { x: number; y: number; width: number; height: number };

export function diagramGeometry(nodes: Node[], edges: Edge[], options: { width: number; height: number; size: number }): {
  boxes: (Node & Bounds & { fontSize: number; highlight: boolean; iconSpace: number })[];
  zones: (Bounds & { depth: number; title: Bounds & { text: string; fontSize: number } })[];
  lines: (Edge & { x1: number; y1: number; x2: number; y2: number })[];
  labels: (Bounds & { text: string; fontSize: number; legend?: boolean; marker?: boolean })[];
};

export function diagramGlyph(box: Node & Bounds): (Bounds & {
  shape: "rect" | "roundRect" | "ellipse"; outline: boolean;
})[];
