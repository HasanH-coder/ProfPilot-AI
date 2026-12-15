import { readFile, writeFile } from "node:fs/promises";
import { Resvg } from "@resvg/resvg-js";
import JSZip from "jszip";
import pptxgen from "pptxgenjs";
import mathjaxModule from "mathjax-full/js/mathjax.js";
import texModule from "mathjax-full/js/input/tex.js";
import svgModule from "mathjax-full/js/output/svg.js";
import adaptorModule from "mathjax-full/js/adaptors/liteAdaptor.js";
import htmlModule from "mathjax-full/js/handlers/html.js";
import "mathjax-full/js/input/tex/ams/AmsConfiguration.js";
import { diagramGeometry } from "../src/lib/powerpoint/diagram.mjs";
import { columnAligns } from "../src/lib/powerpoint/table.mjs";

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
      if (element.rules === "lines") {
        // A typeset table: rules above and under the header and under the last row, no fills, text left and
        // numeric columns right (the same rule as preview.py's column_aligns and the editor canvas).
        const aligns = columnAligns(element.rows);
        const rule = (pt) => ({ type: "solid", pt, color: hex(element.style.stroke ?? element.style.color) });
        const none = { type: "none" };
        const last = element.rows.length - 1;
        slide.addTable(element.rows.map((row, index) => row.map((text, column) => ({
          text, options: {
            bold: index === 0, align: aligns[column],
            border: [index === 0 ? rule(1.5) : none, none, index === 0 ? rule(0.75) : index === last ? rule(1.5) : none, none],
          },
        }))), {
          ...bounds, ...format, margin: 4, autoPage: false, rowH: bounds.h / element.rows.length, valign: "middle",
        });
        break;
      }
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
      const teaching = element.style.stroke && element.chart !== "pie";
      const probability = element.chart === "threshold" || (element.chart === "line" && teaching &&
        element.series.every((row) => row.values.every((v) => v >= 0 && v <= 1)));
      const chartStyle = {
        ...bounds, showLegend: true, legendPos: "b", legendFontSize: 14,
        catAxisLabelFontFace: element.style.font, valAxisLabelFontFace: element.style.font,
        catAxisLabelFontSize: 13, valAxisLabelFontSize: 13, catAxisLabelColor: "4C4445", valAxisLabelColor: "4C4445",
        catAxisLineShow: false, valAxisLineShow: false, valGridLine: { color: "D3DFE9", size: 0.7 },
        catAxisLabelPos: "low", catAxisMajorTickMark: "none", valAxisMajorTickMark: "none",
        ...(probability ? { valAxisMinVal: 0, valAxisMaxVal: 1, valAxisMajorUnit: 0.25,
          valAxisLabelFormatCode: "0.00" } : {}),
      };
      if (element.chart === "threshold") {
        const [scores, cutoff] = element.series;
        const data = (s) => [{ name: s.name, labels: element.categories, values: s.values }];
        slide.addChart([
          { type: "bar", data: data(scores), options: { barDir: "col", gapSizePct: 70,
            chartColors: scores.values.map(v => v >= cutoff.values[0] ? palette[0] : "A6B6C8"),
            showValue: true, dataLabelFormatCode: "0.00", dataLabelPosition: "outEnd",
            dataLabelColor: "36232A", dataLabelFormatFontSize: 14 } },
          { type: "line", data: data(cutoff), options: { chartColors: ["007C76"], lineSize: 3,
            lineDataSymbol: "none", lineDash: "dash", showValue: false } },
        ], { ...chartStyle, showLegend: false });
        break;
      }
      slide.addChart(element.chart, element.series.map(({ name, values }) => ({
        name, values, labels: element.categories,
      })), {
        ...(teaching ? { ...chartStyle, lineSize: 4, lineDataSymbol: "circle", lineDataSymbolSize: 6,
          lineDataSymbolLineColor: palette[0], lineDataSymbolLineSize: 1 } : {}),
        ...bounds, barDir: "col", showLegend: Boolean(teaching) || element.chart === "pie" || element.series.length > 1,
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

// PptxGenJS in Node emits the same placeholder PNG for every SVG. Readers
// without the Office SVG extension display that PNG, even when the SVG is valid.
// Resolve each picture's two relationships, including when a chart precedes it.
async function embedFormulaPreviews(zip, filename, xml) {
  if (!xml.includes("<asvg:svgBlip")) return;
  const rels = await zip.file(filename.replace("/slides/", "/slides/_rels/") + ".rels").async("string");
  const media = new Map();
  for (const [tag] of rels.matchAll(/<Relationship\b[^>]+>/g)) {
    const id = tag.match(/\bId="([^"]+)"/)?.[1];
    const path = tag.match(/\bTarget="(?:\.\.\/|\/ppt\/)media\/([\w.-]+)"/)?.[1];
    if (id && path) media.set(id, "ppt/media/" + path);
  }
  for (const [picture] of xml.matchAll(/<p:pic>[^]*?<\/p:pic>/g)) {
    const svgId = picture.match(/<asvg:svgBlip\b[^>]*r:embed="([^"]+)"/)?.[1];
    if (!svgId) continue;
    const pngId = picture.match(/<a:blip\b[^>]*r:embed="([^"]+)"/)?.[1];
    const source = media.get(svgId);
    const preview = media.get(pngId);
    if (!source?.endsWith(".svg") || !preview?.endsWith(".png")) throw new Error("Missing equation media pair");
    const svg = await zip.file(source).async("string");
    const renderer = new Resvg(svg, { fitTo: { mode: "zoom", value: 2 }, font: { loadSystemFonts: false } });
    zip.file(preview, renderer.render().asPng());
  }
}

// PptxGenJS represents lines as shapes. Promote diagram edges and arrows to
// native Open XML connectors and preserve direction when drawing right to left.
async function finalizeSlides(bytes) {
  const zip = await JSZip.loadAsync(bytes);
  for (const filename of Object.keys(zip.files).filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name))) {
    const xml = await zip.file(filename).async("string");
    await embedFormulaPreviews(zip, filename, xml);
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
      // On a left-bleed photograph, keep the credit on the unillustrated half.
      const photo = spec.elements.find(e => e.type === "image" && e.x === 0 && e.height === deck.height && e.width < deck.width / 2);
      const creditX = photo ? photo.width + 0.68 : 0.3;
      const pages = spec.citations.map(c => /^Page (\d+)$/.exec(c.location)?.[1]);
      const credit = pages.every(Boolean) && pages.length > 1 && new Set(spec.citations.map(c => c.source_id)).size === 1
        ? sources.get(spec.citations[0].source_id).title + ", pp. " + [...new Set(pages)].join(", ")
        : citations.join(", ");
      const maxChars = photo ? 88 : 220;
      slide.addText(credit.length > maxChars ? credit.slice(0, maxChars - 3) + "…" : credit, {
        x: creditX, y: deck.height - 0.30, w: deck.width - creditX - 0.7, h: 0.20,
        margin: 0, color: footerColor, fontFace: deck.theme.font, fontSize: 8,
      });
    }
    if (notes) slide.addNotes(notes);
  }
  const bytes = await pptx.write({ outputType: "nodebuffer", compression: true });
  await writeFile(output, await finalizeSlides(bytes));
}

if (process.argv.length === 4) {
  const { deck, assets } = JSON.parse(await readFile(process.argv[2], "utf8"));
  await writePresentation(deck, assets, process.argv[3]);
}
