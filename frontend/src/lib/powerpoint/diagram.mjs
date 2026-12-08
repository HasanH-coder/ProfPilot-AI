// Diagram coordinates are relative to the diagram's editable bounding rectangle.
export function diagramGeometry(nodes, edges) {
  const columns = Math.max(...nodes.map((node) => node.column)) + 1;
  const rows = Math.max(...nodes.map((node) => node.row)) + 1;
  const boxes = nodes.map((node) => ({
    ...node,
    x: (node.column + 0.09) / columns,
    y: (node.row + 0.16) / rows,
    width: 0.82 / columns,
    height: 0.68 / rows,
  }));
  const byId = new Map(boxes.map((node) => [node.id, node]));
  return {
    boxes,
    lines: edges.map((edge) => {
      const start = byId.get(edge.source);
      const end = byId.get(edge.target);
      const x = start.x + start.width / 2;
      const y = start.y + start.height / 2;
      const dx = end.x - start.x;
      const dy = end.y - start.y;
      const ratio = Math.max(Math.abs(dx) * 2 / start.width, Math.abs(dy) * 2 / start.height);
      return {
        ...edge,
        x1: x + dx / ratio, y1: y + dy / ratio,
        x2: x + dx - dx / ratio, y2: y + dy - dy / ratio,
      };
    }),
  };
}
