// Mirrors the versioned API contract in backend/app/powerpoint/schema.py.
// Geometry is in inches. Text size is in points. Element array order is layer order.
export type Layout = "title" | "section" | "content" | "columns" | "example" | "exercise" | "summary" | "references";
export interface Theme {
  name: string;
  font: string;
  heading_size: number;
  body_size: number;
  background: string;
  ink: string;
  accent: string;
  slide_numbers: boolean;
  // "plain": the Clean template, with the title alone at the top left. Older decks lack it and use the band.
  frame?: "band" | "plain";
}
export interface Style {
  font: string;
  size: number;
  color: string;
  fill: string | null;
  stroke: string | null;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  align: "left" | "center" | "right";
}
export interface Geometry {
  x: number;
  y: number;
  width: number;
  height: number;
  rotation: number;
}
export interface SlideObject extends Geometry {
  id: string;
  locked: boolean;
  allow_overlap: boolean;
  style: Style;
}
export interface Run {
  text: string;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  color: string | null;
}
export interface Node {
  id: string;
  label: string;
  column: number;
  row: number;
}
export interface Edge {
  source: string;
  target: string;
  label: string;
}
export interface Series {
  name: string;
  values: number[];
}
export type SlideElement = SlideObject & (
  | { type: "text"; text: string; bullets: boolean }
  | { type: "rich_text"; runs: Run[] }
  | { type: "code"; text: string; language: string }
  | { type: "equation"; latex: string }
  | { type: "shape"; shape: "rect" | "roundRect" | "ellipse" | "diamond"; text: string }
  | { type: "line" | "connector"; arrow: boolean; flip_x: boolean; flip_y: boolean }
  | { type: "image"; asset_id: string; alt: string; fit: "contain" | "cover" | "stretch" }
  | { type: "table"; rows: string[][]; rules?: "grid" | "lines" }
  | { type: "chart"; chart: "bar" | "line" | "pie" | "threshold"; categories: string[]; series: Series[] }
  | { type: "diagram"; nodes: Node[]; edges: Edge[] }
);
export interface Source {
  id: string;
  title: string;
  kind: "material" | "style" | "image";
  origin: "asset" | "course";
  locations: string[];
}
export interface Slide {
  id: string;
  layout: Layout;
  title: string;
  background: string | null;
  elements: SlideElement[];
  notes: string;
  citations: { source_id: string; location: string }[];
}
export interface Deck {
  schema_version: 1;
  id: string;
  revision: number;
  title: string;
  course_id: string | null;
  course: string;
  width: number;
  height: number;
  theme: Theme;
  sources: Source[];
  slides: Slide[];
}
export interface Outline {
  objectives: string[];
  items: { title: string; objective: string; layout: Layout }[];
  // What every slide batch shares. Plans made before these existed lack them.
  notation?: string[];
  running_example?: string;
  // False for a talk or review, which has no worked examples. Passed back unchanged after the outline review.
  lecture?: boolean;
}
export interface Job {
  id: string;
  presentation_id: string;
  status: "queued" | "running" | "awaiting_outline" | "complete" | "failed" | "cancelled";
  stage: string;
  progress: number;
  error: string | null;
  warnings: string[];
  updated_at: string;
  outline?: Outline;
}
export interface DeckSummary {
  id: string;
  title: string;
  course: string;
  revision: number;
  slide_count: number;
  updated_at: string;
  job: Job | null;
}
export interface Course { id: string; code: string; name: string | null }
export interface CourseSource { id: string; original_name: string }
export interface Options {
  courses: Course[];
  max_slides: number;
  image_search: boolean;
  image_generation: boolean;
  visual_preview: boolean;
  /** The server has a Gamma API key, so lectures can be generated with Gamma. */
  gamma?: boolean;
}
export interface Profile {
  theme: Theme;
  teaching: string;
  density: "concise" | "balanced" | "detailed";
  examples: "theory" | "balanced" | "practical";
  enabled: boolean;
}
export interface StyleAnalysis {
  theme: Theme;
  dimensions: [number, number];
  suggested_density: Profile["density"];
  observations: {
    slides: number;
    median_text_paragraphs: number;
    slides_with_notes: number;
    images: number;
    layouts: Record<string, number>;
  };
}
export interface Asset {
  id: string;
  name: string;
  kind: "material" | "style" | "image";
  mime: string;
  width: number | null;
  height: number | null;
}
export interface OnlineImage {
  page_id: number;
  title: string;
  creator: string;
  license: string;
  source_url: string;
  image_url: string;
}
export type Scope = "new" | "object" | "slide" | "selected" | "deck";
export interface Proposal {
  id: string;
  summary: string;
  candidate: Deck;
  warnings: string[];
  operations: { op: string; slide_id: string; element_id?: string }[];
}
export interface LiveSlide {
  slide: Slide;
  slide_number: number;
  image_id: string | null;
  imageUrl?: string;
}
export type ProposalEvent =
  | ({ event: "preview" } & LiveSlide)
  | { event: "stage"; message: string }
  | { event: "image"; image_id: string; url: string }
  | { event: "heartbeat" }
  | { event: "error"; code: string; message: string }
  | ({ event: "done" } & Proposal);
export interface Issue {
  slide: number;
  element_id: string | null;
  message: string;
}
export interface Revision {
  revision: number;
  change_kind: string;
  created_at: string;
}
