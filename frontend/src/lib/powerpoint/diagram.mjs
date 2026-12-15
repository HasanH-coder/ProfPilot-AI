// Both renderers use the same inches and point sizes so labels have the same
// room in the editor, in thumbnails, and in the exported presentation.
export function diagramGeometry(nodes, edges, { width, height, size }) {
  const columns = Math.max(...nodes.map((node) => node.column)) + 1;
  const rows = Math.max(...nodes.map((node) => node.row)) + 1;

  // `across` and `down` are the shares of its column and row a box takes; the rest is room for connectors and
  // their captions. Keep in step with preview.py.
  function layout(graphHeight, across, down) {
    const w = across * width / columns;
    const h = Math.min(0.97, down * graphHeight / rows);
    // Every box shares one size, small enough for the longest label, so a diagram reads as one unit.
    const fontSize = Math.min(...nodes.map((node) => fitText(node.label, w - 0.16, h - 0.09, size, BOLD)));
    const boxes = nodes.map((node) => {
      const highlight = /^affected(?: component| boundary)?\s*:/i.test(node.label);
      return {
        ...node, x: (node.column + 0.5) * width / columns - w / 2,
        y: (node.row + 0.5) * graphHeight / rows - h / 2, width: w, height: h, fontSize, highlight,
      };
    });
    const byId = new Map(boxes.map((node) => [node.id, node]));
    const lines = edges.map((edge) => {
      const start = byId.get(edge.source);
      const end = byId.get(edge.target);
      const x = start.x + start.width / 2;
      const y = start.y + start.height / 2;
      const dx = end.x - start.x;
      const dy = end.y - start.y;
      const ratio = Math.max(Math.abs(dx) * 2 / start.width, Math.abs(dy) * 2 / start.height);
      return { ...edge, x1: x + dx / ratio, y1: y + dy / ratio, x2: x + dx - dx / ratio, y2: y + dy - dy / ratio };
    });
    const labels = [];
    const deferred = [];
    for (const [index, edge] of lines.entries()) {
      if (!edge.label.trim()) continue;
      const fontSize = Math.min(13, size);
      const w = Math.min(width, 2.55, Math.max(0.44, textWidth(edge.label, fontSize) + 0.16));
      const h = Math.max(0.27, wrappedLines(edge.label, w - 0.1, fontSize) * fontSize * 1.25 / 72 + 0.06);
      const mx = (edge.x1 + edge.x2) / 2;
      const my = (edge.y1 + edge.y2) / 2;
      const horizontal = Math.abs(edge.y2 - edge.y1) <= Math.abs(edge.x2 - edge.x1);
      const position = (x, y) => ({ x: Math.max(0, Math.min(width - w, x)), y, width: w, height: h });
      const above = position(mx - w / 2, my - h - 0.06);
      const below = position(mx - w / 2, my + 0.07);
      const right = position(mx + 0.13, my - h / 2);
      const left = position(mx - w - 0.13, my - h / 2);
      const sameRow = byId.get(edge.source).row === byId.get(edge.target).row;
      const sourceTop = byId.get(edge.source).y;
      const sourceBottom = sourceTop + byId.get(edge.source).height;
      const candidates = sameRow
        ? [above, position(mx - w / 2, sourceTop - h - 0.10), below,
          position(mx - w / 2, sourceBottom + 0.10), right, left]
        : horizontal ? [above, below, right, left] : [right, left, above, below];
      const place = candidates.find((rect) => rect.y >= 0 && rect.y + h <= graphHeight
        && !boxes.some((box) => overlaps(box, rect, 0.08))
        && !labels.some((label) => overlaps(label, rect, 0.05)));
      if (place) labels.push({ ...place, text: edge.label, fontSize });
      else deferred.push({ edge, index, mx, my });
    }
    return { boxes, lines, labels, deferred, graphHeight };
  }

  function build(across, down) {
    let graph = layout(height, across, down);
    if (!graph.deferred.length) return graph;
    // Reserve a strip for the captions that cannot fit near a connector: as many rows as they need, not one per
    // captioned connector, which took a third of a short diagram's height for two one-word captions.
    const legendColumns = Math.max(1, Math.floor(width / 2));
    const legendHeight = Math.min(height * 0.46, Math.max(0.42, Math.ceil(graph.deferred.length / legendColumns) * 0.34));
    const graphHeight = height - legendHeight;
    graph = layout(graphHeight, across, down);
    const cellWidth = width / legendColumns;
    const cellHeight = (legendHeight - 0.04) / Math.max(1, Math.ceil(graph.deferred.length / legendColumns));
    // Captions are numbered 1, 2, 3 in the order they are listed, not by their connector's position among all the
    // connectors: a lone "3" on an arrow reads as a stray mark.
    graph.deferred.forEach(({ edge, mx }, slot) => {
      const number = String(slot + 1);
      const text = `${number}. ${edge.label}`;
      graph.labels.push({
        text, fontSize: fitText(text, cellWidth - 0.14, cellHeight - 0.02, Math.min(12, size)),
        x: (slot % legendColumns) * cellWidth, y: graphHeight + 0.04 + Math.floor(slot / legendColumns) * cellHeight,
        width: cellWidth - 0.06, height: cellHeight, legend: true,
      });
      // A marker fits within a straight connector's gap; on a slanted one it sits across the line at full size.
      const level = Math.abs(edge.y2 - edge.y1) < 0.01;
      const upright = Math.abs(edge.x2 - edge.x1) < 0.01;
      const markerWidth = level ? Math.min(0.22, 0.9 * Math.abs(edge.x2 - edge.x1) || 0.22) : 0.22;
      const markerHeight = upright ? Math.min(0.19, 0.9 * Math.abs(edge.y2 - edge.y1) || 0.19) : 0.19;
      // Slide the marker along its connector until it clears the captions placed beside other connectors.
      const spots = [0.5, 0.35, 0.65, 0.25, 0.75].map((t) => {
        const x = edge.x1 + (edge.x2 - edge.x1) * t;
        const y = edge.y1 + (edge.y2 - edge.y1) * t;
        return {
          x: Math.max(0, Math.min(width - markerWidth, x - markerWidth / 2)),
          y: Math.max(0, y - markerHeight / 2), width: markerWidth, height: markerHeight,
        };
      });
      const spot = spots.find((rect) => !graph.labels.some((label) => !label.legend && overlaps(label, rect, 0.03)))
        ?? { ...spots[0], x: Math.max(0, Math.min(width - markerWidth, mx - markerWidth / 2)) };
      graph.labels.push({
        text: number, fontSize: Math.min(9, markerWidth * 48, markerHeight * 55), ...spot, marker: true,
      });
    });
    return graph;
  }

  // Boxes start at 78% of their column and 58% of their row. When the labels would be small, wider, taller or
  // narrower boxes are tried, and the arrangement with the largest label wins, as long as it moves no more captions
  // into the legend and keeps a visible length of connector between boxes. A narrower box can leave a caption room
  // beside its connector, which saves the legend's strip for the boxes. A gap needs that length only where a
  // connector runs straight across it; elsewhere it just keeps the boxes apart.
  const boxSize = (graph) => graph.boxes[0].fontSize;
  const byNode = new Map(nodes.map((node) => [node.id, node]));
  const straight = (same, other) => edges.some((edge) => {
    const start = byNode.get(edge.source);
    const end = byNode.get(edge.target);
    return start && end && start[same] === end[same] && start[other] !== end[other];
  });
  const acrossGap = straight("row", "column") ? 0.3 : 0.12;
  const downGap = straight("column", "row") ? 0.14 : 0.08;
  const base = build(0.78, 0.58);
  let best = base;
  for (const across of [0.66, 0.78, 0.86]) {
    if (columns > 1 && (1 - across) * width / columns < acrossGap) continue;
    for (const down of [0.58, 0.66, 0.74, 0.82]) {
      const graph = build(across, down);
      if (rows > 1 && (1 - down) * graph.graphHeight / rows < downGap) continue;
      if (graph.deferred.length > base.deferred.length) continue;
      if (boxSize(graph) > boxSize(best) || (boxSize(graph) === boxSize(best) && graph.deferred.length < best.deferred.length)) {
        best = graph;
      }
    }
  }
  return { boxes: best.boxes, lines: best.lines, labels: best.labels };
}

function overlaps(a, b, gap) {
  return a.x < b.x + b.width + gap && a.x + a.width + gap > b.x
    && a.y < b.y + b.height + gap && a.y + a.height + gap > b.y;
}

const BOLD = 1.1; // Box labels are bold, which sets wider than the regular-weight estimate.

function textWidth(text, size, weight = 1) {
  const units = Array.from(text, (letter) => {
    if (/[ilI.,:!' ]/.test(letter)) return 0.32;
    if (/[MW@%]/.test(letter) || letter.charCodeAt(0) > 255) return 0.92;
    return /[A-Z0-9]/.test(letter) ? 0.66 : 0.55;
  });
  return units.reduce((sum, unit) => sum + unit, 0) * size * weight / 72;
}

function wrappedLines(text, width, size, weight = 1) {
  const space = textWidth(" ", size, weight);
  return text.split("\n").reduce((total, paragraph) => {
    let lineWidth = 0;
    let lines = 1;
    for (const word of paragraph.split(/\s+/)) {
      const wordWidth = textWidth(word, size, weight);
      if (lineWidth && lineWidth + space + wordWidth > width) { lines++; lineWidth = 0; }
      if (wordWidth > width) {
        const extra = Math.ceil(wordWidth / width) - 1;
        lines += extra;
        lineWidth = wordWidth - extra * width;
      } else {
        lineWidth += (lineWidth ? space : 0) + wordWidth;
      }
    }
    return total + lines;
  }, 0);
}

// Largest size at which the text fits its box. Sizes that keep every word whole come first: a word broken
// across lines ("Reserv / e test") reads worse than a slightly smaller one, down to a legible 8 pt.
function fitText(text, width, height, maximum, weight = 1) {
  const room = Math.max(width, 0.05);
  const fits = (size) => wrappedLines(text, room, size, weight) * size * 1.22 / 72 <= height;
  const whole = (size) => text.split(/\s+/).every((word) => textWidth(word, size, weight) <= room);
  for (let size = maximum; size >= Math.min(8, maximum); size--) {
    if (fits(size) && whole(size)) return size;
  }
  for (let size = maximum; size > 6; size--) {
    if (fits(size)) return size;
  }
  return Math.min(6, maximum);
}
