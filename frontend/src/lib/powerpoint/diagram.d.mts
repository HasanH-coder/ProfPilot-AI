import type { Edge, Node } from "./types";
type Bounds = { x: number; y: number; width: number; height: number };

export function diagramGeometry(nodes: Node[], edges: Edge[], options: { width: number; height: number; size: number }): {
  boxes: (Node & Bounds & { fontSize: number; highlight: boolean })[];
  lines: (Edge & { x1: number; y1: number; x2: number; y2: number })[];
  labels: (Bounds & { text: string; fontSize: number; legend?: boolean; marker?: boolean })[];
};
