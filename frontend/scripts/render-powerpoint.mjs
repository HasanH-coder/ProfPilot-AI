import { readFile, writeFile } from "node:fs/promises";
import JSZip from "jszip";
import pptxgen from "pptxgenjs";
import mathjaxModule from "mathjax-full/js/mathjax.js";
import texModule from "mathjax-full/js/input/tex.js";
import svgModule from "mathjax-full/js/output/svg.js";
import adaptorModule from "mathjax-full/js/adaptors/liteAdaptor.js";
import htmlModule from "mathjax-full/js/handlers/html.js";
import "mathjax-full/js/input/tex/ams/AmsConfiguration.js";
import { diagramGeometry } from "../src/lib/powerpoint/diagram.mjs";

const hex = (color) => color?.slice(1);
const position = ({ x, y, width: w, height: h, rotation = 0 }) => ({ x, y, w, h, rotate: rotation });
const mime = { ".png": "png", ".jpg": "jpeg" };
const adaptor = adaptorModule.liteAdaptor();
htmlModule.RegisterHTMLHandler(adaptor);
const math = mathjaxModule.mathjax.document("", {
  InputJax: new texModule.TeX({ packages: ["base", "ams"], maxBuffer: 2000, maxMacros: 100 }),
  OutputJax: new svgModule.SVG({ fontCache: "none" }),
});

function textFormat(style) {
  return {
    fontFace: style.font, fontSize: style.size, color: hex(style.color),
    bold: style.bold, italic: style.italic, underline: style.underline, align: style.align,
    margin: 0, valign: "top", wrap: true, fill: style.fill ? { color: hex(style.fill) } : undefined,
  };
}

function lineName(connector, flipX, flipY, key) {
  return `prof-pilot-${connector ? "connector" : "line"}-${Number(flipX)}${Number(flipY)}-${key}`;
}

function addLine(slide, from, to, color, arrow, key) {
  slide.addShape("line", {
    x: Math.min(from.x, to.x), y: Math.min(from.y, to.y),
    w: Math.abs(to.x - from.x), h: Math.abs(to.y - from.y),
    objectName: lineName(true, to.x < from.x, to.y < from.y, key),
    line: { color, width: 1.5, endArrowType: arrow ? "triangle" : "none" },
  });
}

function drawDiagram(slide, element, options) {
  const { boxes, lines, labels } = diagramGeometry(element.nodes, element.edges, {
    width: options.w, height: options.h, size: element.style.size,
  });
  const point = (x, y) => ({ x: options.x + x, y: options.y + y });
  const rect = ({ x, y, width: w, height: h }) => ({ ...point(x, y), w, h });
  const lineColor = hex(element.style.stroke ?? element.style.color);
  const format = textFormat({ ...element.style, fill: null });
  for (const [index, line] of lines.entries()) {
    addLine(slide, point(line.x1, line.y1), point(line.x2, line.y2), lineColor, true, `${element.id}-${index}`);
  }
  for (const box of boxes) {
    const bounds = rect(box);
    slide.addShape("roundRect", {
      ...bounds, radius: 0.12, fill: { color: box.highlight ? "086C71" : hex(element.style.fill) ?? "F5EDF0" },
      line: { color: box.highlight ? "086C71" : lineColor, width: 0.9 },
    });
    slide.addText(box.label, {
      ...bounds, ...format, fontSize: box.fontSize, bold: true, color: box.highlight ? "FFFFFF" : format.color, align: "center", valign: "mid", margin: [0, 4, 0, 4],
    });
  }
  for (const label of labels) {
    slide.addText(label.text, {
      ...rect(label), ...format, fontSize: label.fontSize, align: label.legend ? "left" : "center", valign: "mid",
      ...(label.marker ? { bold: true, color: "17293B", fill: { color: "FFFFFF" } } : {}),
    });
  }
}

function renderEquation(slide, element, options, format) {
  const node = math.convert(element.latex, { display: true });
  const svg = adaptor.firstChild(node);
  const view = adaptor.getAttribute(svg, "viewBox")?.split(" ").map(Number);
  if (!view?.[2] || !view?.[3] || adaptor.outerHTML(svg).includes("data-mjx-error")) {
    slide.addText(element.latex, { ...options, ...format });
    return;
  }
  const ratio = view[2] / view[3];
  // A framed formula keeps a margin inside its accent frame, which hugs the formula rather than filling the block.
  const pad = element.style.stroke ? 0.18 : 0;
  const w = Math.max(0.2, Math.min(options.w - 2 * pad, (options.h - 2 * pad) * ratio));
  const h = w / ratio;
  if (pad) {
    slide.addShape("rect", {
      x: options.x + (options.w - w) / 2 - pad, y: options.y + (options.h - h) / 2 - pad, w: w + 2 * pad, h: h + 2 * pad,
      fill: { type: "none" }, line: { color: hex(element.style.stroke), width: 2 },
    });
  }
  adaptor.setAttribute(svg, "width", String(Math.max(1, Math.round(w * 144))));
  adaptor.setAttribute(svg, "height", String(Math.max(1, Math.round(h * 144))));
  const content = adaptor.outerHTML(svg).replaceAll("currentColor", element.style.color);
  const data = "image/svg+xml;base64," + Buffer.from(content).toString("base64");
  slide.addImage({
    ...options, x: options.x + (options.w - w) / 2, y: options.y + (options.h - h) / 2, w, h,
    data, altText: element.latex,
  });
}

function renderObject(slide, element, assets, theme) {
  const bounds = { ...position(element), objectName: element.id };
  const format = textFormat(element.style);
  switch (element.type) {
    case "text":
      slide.addText(element.bullets ? element.text.split("\n").filter(Boolean).map((text) => ({
        text, options: { bullet: { indent: element.style.size }, breakLine: true },
      })) : element.text, {
        ...bounds, ...format,
        // A filled box is a band or panel (the title on its accent band): inset its text and center it vertically.
        ...(element.style.fill ? { valign: "mid", margin: 14 } : {}),
      });
      break;
    case "rich_text":
      slide.addText(element.runs.map((run) => ({
        text: run.text,
        options: { bold: run.bold, italic: run.italic, underline: run.underline, color: hex(run.color) },
      })), { ...bounds, ...format });
      break;
    case "code":
      slide.addText(element.text, {
        ...bounds, ...format, fontFace: "Courier New", margin: 6,
        line: element.style.stroke ? { color: hex(element.style.stroke), width: 2 } : undefined,
      });
      break;
    case "equation":
      renderEquation(slide, element, bounds, format);
      break;
    case "shape":
      slide.addShape(element.shape, {
        ...bounds, fill: { color: hex(element.style.fill) ?? "F5EDF0" },
        line: { color: hex(element.style.stroke ?? element.style.color), width: 1.2 },
      });
      if (element.text) slide.addText(element.text, {
        ...bounds, ...format, fill: undefined, margin: 8, valign: "mid",
      });
      break;
    case "line":
    case "connector":
      slide.addShape("line", {
        ...bounds, objectName: lineName(element.type === "connector", element.flip_x, element.flip_y, element.id),
        line: {
          color: hex(element.style.stroke ?? element.style.color), width: 1.5,
          endArrowType: element.arrow ? "triangle" : "none",
        },
      });
      break;
    case "diagram":
      drawDiagram(slide, element, bounds);
      break;
    case "table":
      // The template's table: an accent header row in white bold type, then white and light gray rows.
      slide.addTable(element.rows.map((row, index) => row.map((text) => ({
        text, options: index === 0
          ? { bold: true, color: "FFFFFF", fill: { color: hex(element.style.stroke ?? theme.accent) } }
          : { fill: { color: index % 2 ? "FFFFFF" : "E4E4E4" } },
      }))), {
        ...bounds, ...format, margin: 4, border: { color: "8C8C8C", pt: 0.75 }, autoPage: false,
        // Table cells take PptxGenJS's documented "middle": "mid" is written through as anchor="mid", which
        // Office rejects, and desktop PowerPoint then refuses to open the whole file.
        rowH: bounds.h / element.rows.length, valign: "middle",
      });
      break;
    case "chart": {
      const palette = [hex(theme.accent), "486B8A", "528078", "BB742E", "72609C", "9A5364"];
      slide.addChart(element.chart, element.series.map(({ name, values }) => ({
        name, values, labels: element.categories,
      })), {
        ...bounds, barDir: "col", showLegend: element.chart === "pie" || element.series.length > 1,
        catAxisLabelFontFace: element.style.font, valAxisLabelFontFace: element.style.font,
        catAxisLabelFontSize: element.style.size, valAxisLabelFontSize: element.style.size,
        legendFontSize: Math.min(element.style.size, 14), legendPos: "b",
        chartColors: element.chart === "pie" ? palette : palette.slice(0, element.series.length),
      });
      break;
    }
    case "image": {
      const { file, width, height } = assets[element.asset_id];
      if (!width || !height || !Object.keys(mime).some((ext) => file.endsWith(ext))) throw new Error("Invalid image");
      const ratio = width / height;
      let size = bounds;
      if (element.fit === "cover") {
        size = { ...bounds, h: bounds.w / ratio, sizing: { type: "cover", w: bounds.w, h: bounds.h } };
      } else if (element.fit === "contain") {
        const w = Math.min(bounds.w, bounds.h * ratio);
        const h = w / ratio;
        size = { ...bounds, w, h, x: bounds.x + (bounds.w - w) / 2, y: bounds.y + (bounds.h - h) / 2 };
      }
      slide.addImage({ ...bounds, ...size, path: file, altText: element.alt });
      break;
    }
  }
}

// PptxGenJS represents lines as shapes. Promote diagram edges and arrows to
// native Open XML connectors and preserve direction when drawing right to left.
async function writeConnectors(bytes) {
  const zip = await JSZip.loadAsync(bytes);
  for (const filename of Object.keys(zip.files).filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name))) {
    const xml = await zip.file(filename).async("string");
    const replaced = xml.replace(/<p:sp>([\s\S]*?)<\/p:sp>/g, (shape, body) => {
      const marker = body.match(/<p:cNvPr\b[^>]*\bname="prof-pilot-(connector|line)-([01])([01])-[0-9a-f-]+"/);
      if (!marker) return shape;
      const [, kind, flipX, flipY] = marker;
      const transform = (name, flip) => flip === "1" ? ` ${name}="1"` : "";
      let updated = body.replace(/<a:xfrm(?=[ >])/, "<a:xfrm" + transform("flipH", flipX) + transform("flipV", flipY));
      if (kind === "line") return "<p:sp>" + updated + "</p:sp>";
      updated = updated.replace("<p:nvSpPr>", "<p:nvCxnSpPr>").replace("</p:nvSpPr>", "</p:nvCxnSpPr>")
        .replace(/<p:cNvSpPr(?:\/>|>[\s\S]*?<\/p:cNvSpPr>)/, "<p:cNvCxnSpPr/>")
        .replace(/<p:txBody>[\s\S]*?<\/p:txBody>/, "");
      return "<p:cxnSp>" + updated + "</p:cxnSp>";
    });
    if (replaced !== xml) zip.file(filename, replaced);
  }
  return zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" });
}

export async function writePresentation(deck, assets, output) {
  const pptx = new pptxgen();
  pptx.defineLayout({ name: "DeckSpec", width: deck.width, height: deck.height });
  pptx.layout = "DeckSpec";
  pptx.title = deck.title;
  pptx.author = "ProfPilot AI";
  pptx.subject = deck.course;
  pptx.theme = { headFontFace: deck.theme.font, bodyFontFace: deck.theme.font, lang: "en-US" };
  const sources = new Map(deck.sources.map((source) => [source.id, source]));
  for (const [index, spec] of deck.slides.entries()) {
    const slide = pptx.addSlide();
    const background = hex(spec.background ?? deck.theme.background);
    slide.background = { color: background };
    const [red, green, blue] = background.match(/../g).map((channel) => parseInt(channel, 16));
    const footerColor = 0.299 * red + 0.587 * green + 0.114 * blue < 108 ? "BBC9D9" : "655C64";
    for (const element of spec.elements) renderObject(slide, element, assets, deck.theme);
    const citations = spec.citations.map(({ source_id, location }) => [sources.get(source_id).title, location].filter(Boolean).join(", "));
    const attribution = [...new Set(spec.elements.flatMap((element) => {
      const origin = element.type === "image" && assets[element.asset_id].origin;
      return origin?.source_url ? [[origin.title, origin.creator, origin.license, origin.source_url, origin.license_url].filter(Boolean).join(" · ")] : [];
    }))];
    const notes = [
      spec.notes,
      ...spec.elements.filter((element) => element.type === "equation").map((element) => "LaTeX: " + element.latex),
      citations.length ? "Sources:\n" + citations.join("\n") : "",
      attribution.length ? "Image credits:\n" + attribution.join("\n") : "",
    ].filter(Boolean).join("\n\n");
    if (deck.theme.slide_numbers) {
      slide.addText(String(index + 1), {
        x: deck.width - 0.56, y: deck.height - 0.31, w: 0.35, h: 0.22,
        fontFace: deck.theme.font, fontSize: 9, margin: 0, color: footerColor, align: "right",
      });
    }
    if (citations.length) {
      const credit = citations.join(" · ");
      slide.addText(credit.length > 220 ? credit.slice(0, 217) + "…" : credit, {
        x: 0.3, y: deck.height - 0.30, w: deck.width - 1, h: 0.20,
        margin: 0, color: footerColor, fontFace: deck.theme.font, fontSize: 8,
      });
    }
    if (notes) slide.addNotes(notes);
  }
  const bytes = await pptx.write({ outputType: "nodebuffer", compression: true });
  await writeFile(output, await writeConnectors(bytes));
}

if (process.argv.length === 4) {
  const { deck, assets } = JSON.parse(await readFile(process.argv[2], "utf8"));
  await writePresentation(deck, assets, process.argv[3]);
}
