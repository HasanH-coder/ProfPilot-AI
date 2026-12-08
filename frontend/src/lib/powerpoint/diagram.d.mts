import type { Edge, Node } from "./types";
export function diagramGeometry(nodes: Node[], edges: Edge[]): {
  boxes: (Node & { x: number; y: number; width: number; height: number })[];
  lines: (Edge & { x1: number; y1: number; x2: number; y2: number })[];
};
