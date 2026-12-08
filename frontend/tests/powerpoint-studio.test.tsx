import { expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { render } from "vitest-browser-react";

import { PowerPointDashboard } from "@/components/powerpoint/dashboard";
import { PresentationStudio } from "@/components/powerpoint/studio";
import { ApiError, apiDownload, apiRequest, apiStream } from "@/lib/api/client";
import { academic, newSlide } from "@/lib/powerpoint/editor";
import type { Deck, Proposal, ProposalEvent } from "@/lib/powerpoint/types";

const route = "/api/powerpoint/presentations";

function fixture() {
  const deck: Deck = {
    id: crypto.randomUUID(), revision: 0, schema_version: 1, title: "OS lecture", course_id: null,
    course: "Operating Systems", width: 13.333333, height: 7.5, theme: academic, sources: [], slides: [],
  };
  deck.slides = [newSlide(deck, "CPU Scheduling"), newSlide(deck, "Response time")];
  return deck;
}

function mockApi(deck: Deck, extra?: (path: string, options: Parameters<typeof apiRequest>[1]) => unknown) {
  let stored = deck;
  vi.mocked(apiRequest).mockImplementation(async (path, options) => {
    const answer = extra?.(path, options);
    if (answer !== undefined) return answer;
    if (path.endsWith("/options")) return { courses: [], max_slides: 100, image_generation: true, image_search: false, visual_preview: false };
    if (path.endsWith("/jobs/latest")) return null;
    if (path === route + "/" + deck.id && options?.method === "PUT") {
      stored = { ...(options.body as Deck), revision: stored.revision + 1 };
      return stored;
    }
    if (path === route + "/" + deck.id) return stored;
    if (path === route) return [{
      id: deck.id, title: deck.title, course: deck.course, revision: deck.revision, slide_count: deck.slides.length,
      updated_at: "2026-12-08T00:00:00Z", job: null,
    }];
    throw new Error("Unexpected mocked API request");
  });
  return () => stored;
}

test("dashboard exposes creation modes and filters the professor's presentations", async () => {
  mockApi(fixture());
  const component = await render(<PowerPointDashboard />);
  await expect.element(component.getByRole("button", { name: "Generate a lecture" })).toBeVisible();
  await expect.element(component.getByRole("link", { name: "Open OS lecture" })).toBeVisible();
  const search = component.getByRole("textbox", { name: "Search presentations" });
  await search.fill("no matching title");
  await expect.element(component.getByText("No matching presentations")).toBeVisible();
  await search.fill("operating");
  await expect.element(component.getByRole("link", { name: "Open OS lecture" })).toBeVisible();
  await component.getByRole("button", { name: "Build slide by slide" }).click();
  await expect.element(page.getByRole("dialog", { name: "Build slide by slide" })).toBeVisible();
});

test("direct editing, undo, redo and autosave produce the revision that exports", async () => {
  const deck = fixture();
  const stored = mockApi(deck);
  const screen = await render(<PresentationStudio id={deck.id} />);
  const canvas = screen.getByLabelText("Slide 1 canvas");
  const title = canvas.getByRole("group", { name: "Text box: CPU Scheduling" });
  await expect.element(title).toBeVisible();
  await title.dblClick();
  const field = canvas.getByRole("textbox", { name: "Edit slide text" });
  await field.fill("Scheduling policies");
  await userEvent.keyboard("{Control>}{Enter}{/Control}");
  await expect.element(canvas.getByText("Scheduling policies")).toBeVisible();
  await screen.getByRole("button", { name: "Undo" }).click();
  await expect.element(canvas.getByText("CPU Scheduling")).toBeVisible();
  await screen.getByRole("button", { name: "Redo" }).click();
  await expect.element(canvas.getByText("Scheduling policies")).toBeVisible();

  const notes = screen.getByRole("textbox", { name: "Speaker notes" });
  await notes.fill("Use three short jobs for the worked example.");
  await userEvent.tab();
  await expect.poll(() => stored().revision).toBe(1);
  expect(stored().slides[0].notes).toBe("Use three short jobs for the worked example.");
  expect(stored().slides[0].elements[0]).toMatchObject({ text: "Scheduling policies" });
  await screen.getByRole("button", { name: "Export PowerPoint" }).click();
  await expect.poll(() => vi.mocked(apiDownload).mock.calls).toEqual([[route + "/" + deck.id + "/export"]]);
});

test("moves and resizes elements, inserts slides, duplicates, reorders and deletes", async () => {
  const deck = fixture();
  const stored = mockApi(deck);
  const screen = await render(<PresentationStudio id={deck.id} />);
  const object = screen.getByRole("group", { name: "Text box: CPU Scheduling" });
  await object.click();
  const xpath = screen.getByRole("spinbutton", { name: "X (in)" });
  await xpath.fill("2");
  await userEvent.keyboard("{Enter}");

  const canvasObject = object.element() as HTMLElement;
  const resize = screen.getByTestId("resize-object");
  await expect.element(resize).toBeVisible();
  const handle = resize.element() as HTMLElement;
  // Synthetic events exercise the same pointer handlers. Pointer capture belongs to the browser's
  // native input path, so stub it for this synthetic pointer ID.
  vi.spyOn(handle, "setPointerCapture").mockImplementation(() => {});
  const point = handle.getBoundingClientRect();
  handle.dispatchEvent(new PointerEvent("pointerdown", { pointerId: 7, button: 0, bubbles: true, clientX: point.x, clientY: point.y }));
  canvasObject.dispatchEvent(new PointerEvent("pointermove", { pointerId: 7, bubbles: true, clientX: point.x + 24, clientY: point.y + 15 }));
  canvasObject.dispatchEvent(new PointerEvent("pointerup", { pointerId: 7, bubbles: true, clientX: point.x + 24, clientY: point.y + 15 }));
  await expect.poll(() => stored().slides[0].elements[0].width).toBeGreaterThan(deck.slides[0].elements[0].width);
  expect(stored().slides[0].elements[0].x).toBe(2);
  vi.restoreAllMocks();

  await screen.getByRole("button", { name: "Add slide", exact: true }).click();
  await expect.element(screen.getByRole("button", { name: "Slide 2: Untitled slide" })).toBeVisible();
  await screen.getByRole("button", { name: "Duplicate slide", exact: true }).click();
  await expect.element(screen.getByRole("button", { name: "Slide 3: Untitled slide" })).toHaveAttribute("aria-current", "true");
  await screen.getByRole("button", { name: "Move slide up", exact: true }).click();
  await expect.element(screen.getByRole("button", { name: "Slide 2: Untitled slide" })).toHaveAttribute("aria-current", "true");
  await screen.getByRole("button", { name: "Delete slide", exact: true }).click();
  await expect.element(screen.getByRole("button", { name: "Slide 3: Response time" })).toBeVisible();
});

test("guided AI edits preview the candidate and apply only after acceptance", async () => {
  const deck = fixture();
  const added = newSlide(deck, "Worked FCFS example");
  const candidate = { ...deck, slides: [...deck.slides, added] };
  const proposal: Proposal = {
    id: "review-1", summary: "Drafted a worked scheduling example.", candidate, warnings: [],
    operations: [{ op: "add_slide", slide_id: "" }],
  };
  mockApi(deck, (path) => {
    if (path.endsWith("/review-1/accept")) return { accepted: true, deck: { ...candidate, revision: 1 } };
  });
  vi.mocked(apiStream).mockImplementation(async (_path, receive) => {
    (receive as (event: ProposalEvent) => void)({ event: "done", ...proposal });
  });
  const screen = await render(<PresentationStudio id={deck.id} guided />);
  await screen.getByRole("textbox", { name: "Your request" }).fill("Create an FCFS example.");
  await screen.getByRole("button", { name: "Generate slide" }).click();
  await expect.element(screen.getByText("AI proposal preview")).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Slide 3: Worked FCFS example" })).not.toBeInTheDocument();
  await screen.getByRole("button", { name: "Apply", exact: true }).click();
  await expect.element(screen.getByRole("button", { name: "Slide 3: Worked FCFS example" })).toHaveAttribute("aria-current", "true");
  expect(vi.mocked(apiStream).mock.calls.find(([path]) => path.endsWith("/proposals"))?.[2]?.body)
    .toMatchObject({ scope: "new", prompt: "Create an FCFS example." });
});

test("revision conflicts preserve local edits and give the professor recovery choices", async () => {
  const deck = fixture();
  mockApi(deck, (path, options) => {
    if (path === route + "/" + deck.id && options?.method === "PUT") throw new ApiError("conflict", "A newer revision exists.", 409);
  });
  const screen = await render(<PresentationStudio id={deck.id} />);
  const notes = screen.getByRole("textbox", { name: "Speaker notes" });
  await notes.fill("Local changes");
  await userEvent.tab();
  await expect.element(screen.getByRole("button", { name: "Save my changes as a copy" })).toBeVisible();
  await expect.element(screen.getByRole("alert")).toHaveTextContent("A newer revision exists.");
  await expect.element(notes).toHaveValue("Local changes");
});

test("uploads and inserts a private image with the exported asset ID", async () => {
  const deck = fixture();
  const asset = { id: crypto.randomUUID(), name: "queue.png", kind: "image", mime: "image/png", width: 640, height: 480 };
  const stored = mockApi(deck, (path, options) => {
    if (path.endsWith("/assets?kind=image")) return [];
    if (path.includes("/assets?kind=image&name") && options?.file) return asset;
  });
  const screen = await render(<PresentationStudio id={deck.id} />);
  await screen.getByRole("button", { name: "Image", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Insert images" });
  await dialog.getByLabelText("Upload images").upload(new File(["fixture"], "queue.png", { type: "image/png" }));
  await dialog.getByRole("button", { name: "Insert selected images" }).click();
  await expect.poll(() => stored().slides[0].elements.at(-1)).toMatchObject({ type: "image", asset_id: asset.id });
});

test("shows streamed text and partial images on the slide before a proposal can be applied", async () => {
  const deck = fixture();
  mockApi(deck);
  let emit!: (event: ProposalEvent) => void;
  let finish!: () => void;
  vi.mocked(apiStream).mockImplementation(async (_path, receive) => {
    emit = receive as (event: ProposalEvent) => void;
    await new Promise<void>((resolve) => { finish = resolve; });
  });
  const screen = await render(<PresentationStudio id={deck.id} guided />);
  await screen.getByRole("textbox", { name: "Your request" }).fill("Create an illustrated example.");
  await screen.getByRole("button", { name: "Generate slide" }).click();

  const canvas = screen.getByLabelText("Live slide preview");
  await expect.element(canvas).toBeVisible();
  const draft = newSlide(deck, "Sch");
  emit({ event: "preview", slide: draft, slide_number: 3, image_id: null });
  await expect.element(canvas.getByText("Sch", { exact: true })).toBeVisible();
  const text = newSlide(deck, "Scheduling example");
  const previewId = "live-image";
  const slide = { ...text, elements: [...text.elements, {
    ...text.elements[0], id: previewId, type: "image" as const, asset_id: previewId, alt: "Example image",
    fit: "contain" as const, x: 7, y: 2, width: 5, height: 3,
  }] };
  emit({ event: "preview", slide, slide_number: 3, image_id: previewId });
  await expect.element(canvas.getByText("Scheduling example", { exact: true })).toBeVisible();
  await expect.element(canvas.getByRole("status")).toHaveTextContent("Generating image");
  expect(screen.getByRole("button", { name: "Apply", exact: true }).query()).toBeNull();
  const dataUrl = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ4kAAAAASUVORK5CYII=";
  emit({ event: "image", image_id: previewId, url: dataUrl });
  await expect.element(canvas.getByRole("img", { name: "Example image" })).toHaveAttribute("src", dataUrl);

  emit({ event: "done", id: "draft-1", summary: "Example drafted", warnings: [],
    candidate: { ...deck, slides: [...deck.slides, text] }, operations: [{ op: "add_slide", slide_id: "" }] });
  finish();
  await expect.element(screen.getByRole("button", { name: "Apply", exact: true })).toBeVisible();
  await expect.element(screen.getByRole("button", { name: "Slide 3: Scheduling example" })).not.toBeInTheDocument();
});

test("stopping slide generation clears the temporary edit and preserves the original slide", async () => {
  const deck = fixture();
  const stored = mockApi(deck);
  let emit!: (event: ProposalEvent) => void;
  vi.mocked(apiStream).mockImplementation(async (_path, receive, options) => {
    emit = receive as (event: ProposalEvent) => void;
    await new Promise<void>((resolve) => options?.signal?.addEventListener("abort", () => resolve(), { once: true }));
  });
  const screen = await render(<PresentationStudio id={deck.id} />);
  await screen.getByRole("button", { name: "AI Assistant" }).click();
  await screen.getByRole("textbox", { name: "Your request" }).fill("Write a different title.");
  await screen.getByRole("button", { name: "Propose edit" }).click();
  await expect.element(screen.getByRole("button", { name: "Stop generation" })).toBeVisible();
  emit({ event: "preview", slide: { ...newSlide(deck, "Unsaved draft"), id: deck.slides[0].id }, slide_number: 1, image_id: null });
  await expect.element(screen.getByLabelText("Live slide preview").getByText("Unsaved draft")).toBeVisible();
  await screen.getByRole("button", { name: "Stop generation" }).click();
  await expect.element(screen.getByLabelText("Live slide preview")).not.toBeInTheDocument();
  await expect.element(screen.getByRole("group", { name: "Text box: CPU Scheduling" })).toBeVisible();
  expect(stored().revision).toBe(0);
});
