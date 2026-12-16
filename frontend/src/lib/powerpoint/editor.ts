import type { Asset, Deck, Layout, Slide, SlideElement, Style, Theme } from "./types";

export const layouts = ["title", "section", "content", "columns", "example", "exercise", "summary", "references"] as const;

export const academic: Theme = {
  name: "AUB Academic", font: "Arial", heading_size: 32, body_size: 22,
  ink: "#242125", accent: "#830029", background: "#FFFFFF", slide_numbers: true,
};

export function styleFor(theme: Theme): Style {
  return { font: theme.font, size: theme.body_size, color: theme.ink, fill: null,
    stroke: null, bold: false, italic: false, underline: false, align: "left" };
}

export function newElement(type: SlideElement["type"], deck: Deck): SlideElement {
  const standard = {
    id: crypto.randomUUID(), x: deck.width * 0.13, y: deck.height * 0.30,
    width: deck.width * 0.44, height: deck.height * 0.25,
    rotation: 0, locked: false, allow_overlap: false, style: styleFor(deck.theme),
  };
  switch (type) {
    case "text":
      return { ...standard, type, text: "Enter text", bullets: false, height: 0.75 };
    case "rich_text":
      return { ...standard, type, runs: [{ text: "Enter text", bold: false, italic: false, underline: false, color: null }] };
    case "code":
      return { ...standard, type, text: "# Enter code", language: "python",
        style: { ...standard.style, font: "Courier New", fill: "#F2ECEF", size: 16 } };
    case "equation":
      return { ...standard, type, latex: "y = mx + b" };
    case "shape":
      return { ...standard, type, shape: "roundRect", text: "", style: { ...standard.style, fill: "#F2ECEF", stroke: deck.theme.accent } };
    case "line":
    case "connector":
      return { ...standard, type, arrow: type === "connector", flip_x: false, flip_y: false, height: 0.10 };
    case "table":
      return { ...standard, type, rows: [["Column A", "Column B"], ["", ""]], style: { ...standard.style, size: 15 } };
    case "chart":
      return { ...standard, type, chart: "bar", categories: ["Category A", "Category B"],
        series: [{ name: "Series 1", values: [0, 0] }], height: deck.height * 0.45, style: { ...standard.style, size: 12 } };
    case "diagram":
      return { ...standard, type, nodes: [
        { id: "input", label: "Input", row: 0, column: 0 },
        { id: "process", label: "Process", row: 0, column: 1 },
        { id: "output", label: "Output", row: 0, column: 2 },
      ], edges: [{ source: "input", target: "process", label: "" }, { source: "process", target: "output", label: "" }],
      style: { ...standard.style, size: 16, stroke: deck.theme.accent } };
    case "image":
      return { ...standard, type, asset_id: "", alt: "", fit: "contain" };
  }
}

export function imageElement(asset: Asset, deck: Deck): SlideElement {
  const element = newElement("image", deck);
  const width = deck.width * 0.44;
  const height = asset.height && asset.width ? Math.min(deck.height * 0.60, width * asset.height / asset.width) : deck.height * 0.42;
  return { ...element, type: "image", asset_id: asset.id, alt: asset.name.slice(0, 250), fit: "contain", width, height };
}

export function newSlide(deck: Deck, title = "Untitled slide"): Slide {
  const element = newElement("text", deck);
  return { id: crypto.randomUUID(), layout: "content", title, background: null, notes: "", citations: [],
    elements: [{ ...element, type: "text", text: title, bullets: false, x: deck.width * 0.055, y: deck.height * 0.075,
      width: deck.width * 0.88, height: deck.height * 0.14,
      style: { ...element.style, size: deck.theme.heading_size, color: deck.theme.accent, bold: true } }],
  };
}

export function copySlide(slide: Slide): Slide {
  return { ...slide, id: crypto.randomUUID(), elements: slide.elements.map((element) => ({ ...element, id: crypto.randomUUID() })) };
}

export function arrangeSlide(slide: Slide, deck: Deck, layout: Layout): Slide {
  if (slide.layout === layout) return slide;
  const cover = layout === "title" || layout === "section";
  const columns = layout === "columns" ? 2 : 1;
  const title = slide.elements[0]?.type === "text" && slide.elements[0].text === slide.title ? slide.elements[0] : null;
  const movable = slide.elements.filter((item) => item.id !== title?.id && !item.locked);
  const bounds = (x: number, y: number, width: number, height: number) => ({
    x: x * deck.width, y: y * deck.height, width: width * deck.width, height: height * deck.height,
  });
  return { ...slide, layout, elements: slide.elements.map((item) => {
    if (item.locked) return item;
    if (item.id === title?.id) return { ...item, ...bounds(0.06, cover ? 0.24 : 0.07, 0.88, cover ? 0.20 : 0.15) };
    const index = movable.indexOf(item);
    const rows = Math.ceil(movable.length / columns);
    const height = (cover ? 0.38 : 0.65) / rows;
    return { ...item, ...bounds(
      0.06 + (index % columns) * 0.45,
      (cover ? 0.49 : 0.24) + Math.floor(index / columns) * height,
      columns === 1 ? 0.88 : 0.43, height * 0.92,
    ) };
  }) };
}

export function move<T>(items: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items;
  const result = items.slice();
  result.splice(to, 0, ...result.splice(from, 1));
  return result;
}

export function updateSlide(deck: Deck, id: string, apply: (slide: Slide) => Slide): Deck {
  return { ...deck, slides: deck.slides.map((slide) => slide.id === id ? apply(slide) : slide) };
}

export function updateObjects(slide: Slide, ids: string[], change: (element: SlideElement) => SlideElement): Slide {
  return { ...slide, elements: slide.elements.map((object) => ids.includes(object.id) ? change(object) : object) };
}

export const objectLabels: Record<SlideElement["type"], string> = {
  text: "Text box", rich_text: "Rich text", code: "Code", equation: "Equation", shape: "Shape",
  image: "Image", line: "Line", connector: "Arrow", table: "Table", chart: "Chart", diagram: "Diagram",
};
