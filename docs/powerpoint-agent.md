# ProfPilot PowerPoint Agent

Open **PowerPoint Generator** in the authenticated workspace sidebar and choose **Generate a PowerPoint**. Select course sources, attach lecture files, set the student level and slide count, and optionally review the outline. **Improve with AI** rewrites the text in the adjacent field for additional instructions, speaker notes, presentation style, or image directions. The rewrite stays editable before generation.

ProfPilot starts with the AUB Academic theme and uses OpenAI to write the lecture. The agent chooses visuals based on the lecture instructions and optional image directions. Ask for an illustrated explanation followed by an editable diagram per topic to generate pairs, with an even slide count of up to 32. Editable architecture diagrams use labeled flows and recognizable components, and the agent can reuse figures from lecture PDFs. The deck is ready to download when the job reaches **Ready to export**.

The studio shows the slide navigator, a live canvas, speaker notes, and Format and AI Assistant panels. Double-click a text box to edit it. Drag an object to move it, use its corner handle to resize it, or use the Format panel for exact coordinates. Shift-select objects to move, align, or distribute them. Drag a slide thumbnail or use the move buttons to reorder slides. The arrow keys nudge a focused object. For a single-slide request, text appears on the canvas as the model sends it. When image generation is enabled for that request, an image placeholder shows progress and displays any partial images the provider returns. **Stop generation** clears the live draft. **Apply** saves the completed proposal.

## Setup and deployment

1. Install the existing frontend and backend dependencies from the root with commands below. Use Node.js 22 and Python 3.11 or later.
2. Apply migrations through `20261213120000_powerpoint_agent.sql` to the Supabase project, in order. Use the same Auth, publishable key, signed access tokens and API origin as the Assessment Agent. The migration creates a private bucket and the PowerPoint tables and policies. Databases that ran the earlier PowerPoint SQL from the feature branch can apply this migration to register the new version while keeping their existing presentations and assets. Apply it to a development project first.
3. Copy the repository environment examples as described in the main README. Set the backend `OPENAI_API_KEY` for text and image generation. Sign in to the workspace, then open `/workspace/powerpoint`.
4. The quality check needs no extra software. It draws each slide from the deck itself (`backend/app/powerpoint/preview.py`), measuring text with the real font files, fits text that runs past its box without changing a word, and asks `PPT_VISION_MODEL` (default: the reasoning model) to review every slide for layout. The reviewer may only move or resize an object, set smaller type (never under 14 pt, 12 pt in tables) or shorten body text. A slide keeps those fixes only when the deterministic checks find no more problems and a second look rates it no worse; otherwise it is reverted. Install Arial or Calibri, or their metric-compatible Liberation Sans and Carlito, on the server (or point `PPT_FONT_DIR` at them) so measurements match PowerPoint. `PPT_SOFFICE` is optional: with LibreOffice, the reviewer sees LibreOffice's rendering of the exported file instead.
5. Generation also crops the professor's own figures from the selected PDFs (`figures.py`): embedded pictures, and plots or diagrams drawn as vector paths, as LaTeX Beamer decks draw them. Template decoration repeated across pages, tables and text blocks are left out. The planner and writer see the figures on the pages they work from, and a slide that shows one cites its page. A figure is stored as an image asset only when a slide uses it.

```sh
npm ci --prefix frontend
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --port 8000
```

Run `npm run dev --prefix frontend` from the repo root in a separate terminal. For a split deployment, ship `frontend/scripts/`, `frontend/src/lib/powerpoint/diagram.mjs` and the frontend production `node_modules` on the FastAPI host, where Node must be on `PATH`. Set `PPT_RENDERER_PATH` if the renderer is outside the default repository path. Deploy the frontend with the usual Next.js build. The SVG upload helper currently resolves from the repository layout, so include the checkout layout if SVG support is required. The subprocess runs in a temporary directory with its own working files and a limited environment.

Use a persistent FastAPI process for lecture jobs. The API starts work asynchronously with a process-local queue and worker pool, while Supabase holds job state and completed batches. The worker uses the initiating professor's token and observes the existing OpenAI shared call limit. After a graceful shutdown, a job can resume when a signed-in professor revisits it. After a crash, an active lease can be reclaimed after eight minutes without an update. Outline approval and retries reacquire the professor's refreshed session. The current design does not run independently of the professor's authenticated request after a process restart. Keep any load balancer timeout suitable for synchronous AI edits and image requests. Deployments with multiple processes must account for per-process queue and worker limits.

| Variable | Default or behavior |
| --- | --- |
| `PPT_TEXT_MODEL` | `gpt-6.1-sol` |
| `PPT_VISION_MODEL` | Empty by default, which uses the reasoning model for the visual review |
| `PPT_IMAGE_MODEL` | `gpt-image-2.6-sunburst` |
| `PPT_ENABLE_IMAGE_GENERATION` | `true`, with explicit permission in each generation request |
| `PPT_ENABLE_ONLINE_IMAGE_SEARCH` | `false`. Enables Wikimedia Commons |
| `PPT_MAX_SLIDES` / `PPT_BATCH_SIZE` | 100 slides and five slides per generation call |
| `PPT_WORKERS` / `PPT_QUEUE_SIZE` | Three running jobs and 50 locally queued or active tasks |
| `PPT_MAX_QA_ITERATIONS` | One visual correction pass followed by a recheck |
| `PPT_PRICING_JSON` | Optional JSON keyed by model. Use `input`, `cached_input` and `output` in USD per million tokens or `image` in USD per image. Record a price date and official source alongside deployment settings. Empty or missing rates appear as an unavailable estimate |

## Architecture

DeckSpec version 1 is the saved slide representation. It uses physical inches for geometry, native PowerPoint points for font sizes and array order for layers. Pydantic validates both the saved deck and structured model responses. TypeScript mirrors the public contract. Presentation and element IDs remain stable through saves. Saving creates a revision inside the same database transaction. An optimistic revision check prevents stale clients from overwriting newer changes. Users can restore earlier revisions or save their conflicting local work to a copy.

The React canvas uses DOM objects so editable text, keyboard focus, tables, and LaTeX have browser-native accessibility and editing behavior. Konva's scene graph and transformer were reviewed during editor design. Pointer transforms operate on the same physical coordinates that the server exports, with a local transform preview and one undoable commit per gesture. Chart previews use the underlying data and diagrams use a shared deterministic grid geometry function.

The FastAPI PowerPoint package handles source ingestion, profiles, job orchestration, proposals, and export. Full generation reads only selected source files and existing course documents, plans the lecture, validates each slide batch, lays out the content and renders the deck before publishing it. Targeted editing produces validated operations and checks IDs, revision and ownership during application. Whole-deck edits are requested in groups of eight slides. The service APIs and provider protocols are also callable from a future orchestrator.

PptxGenJS exports native text, tables, charts with embedded workbook data, and editable shapes. The renderer promotes exported diagram edges and arrows to native Open XML connector objects and preserves edge direction. MathJax exports equations as SVGs and includes the original LaTeX in the slide notes. In the browser, KaTeX displays that same source. Pictures are embedded, and speaker notes are native. The PDF route and optional vision review work from the exported PowerPoint through LibreOffice. Automatic review samples the first, middle and last slides. Deterministic layout checks run across all slides and report issues to the professor.

Previous decks can be read for theme fonts, colors, dimensions, text density, and notes or layout patterns. The style profile separates the professor's applied preferences from evidence reviewed in the UI. Repeated font and size changes across at least three presentations generate reviewable suggestions. The professor can also save explicit teaching preferences and ratings, opt out of personalization, or reset preferences and accumulated feedback.

### Projects and dependencies

- This renderer uses PptxGenJS under its MIT license and JSZip under its dual MIT/GPL license, using the MIT terms. [PptxGenJS license](https://github.com/gitbrent/PptxGenJS/blob/master/LICENSE) · [JSZip license](https://github.com/Stuk/jszip/blob/main/LICENSE.markdown)
- MathJax is Apache 2.0, KaTeX is MIT, and the resvg Node binding is MPL 2.0. These dependencies retain their upstream notices. [MathJax](https://github.com/mathjax/MathJax) · [KaTeX](https://github.com/KaTeX/KaTeX) · [resvg-js](https://github.com/thx/resvg-js)
- Presenton informed the independent layout and export stages. PPTAgent informed the sampled review and bounded correction workflow. React Konva informed the interaction design. Those projects were consulted as references. [Presenton](https://github.com/presenton/presenton) · [PPTAgent](https://github.com/icip-cas/PPTAgent) · [React Konva](https://github.com/konvajs/react-konva)
- The provider and conversion adapters follow the OpenAI structured-output and image APIs and LibreOffice's headless options. [Structured output](https://developers.openai.com/api/docs/guides/structured-outputs) · [Image generation](https://developers.openai.com/api/docs/guides/image-generation) · [LibreOffice CLI](https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html)

## API

Every route below uses the prefix `/api/powerpoint` and the existing Supabase bearer token. The running API publishes request and response schemas at `/docs`.

| Resource | Methods and behavior |
| --- | --- |
| `/options`, `/course-sources/{id}` | GET the professor's courses, source choices, and feature flags |
| `/presentations` | GET metadata for saved decks. POST a deck with `title`, optional course, creation mode and template |
| `/presentations/{id}` | GET DeckSpec. PUT DeckSpec using the current revision. PATCH the title. DELETE the deck and revision history |
| `/presentations/{id}/duplicate` | POST an independent copy with new slide and object IDs |
| `/presentations/{id}/revisions` | GET revision metadata. POST `/{revision}/restore` here with the current revision to restore a snapshot |
| `/presentations/{id}/thumbnail`, `/validate` | GET the first slide for a preview or run whole-deck deterministic checks |
| `/presentations/{id}/export`, `/preview` | GET editable PPTX or server-rendered PDF |
| `/presentations/{id}/jobs` | POST for full generation. GET `/latest` here to recover status |
| `/jobs/{id}` | GET status, stage, warnings and outline when awaiting review. POST `/continue` to approve an outline or retry. POST `/cancel` to stop |
| `/presentations/{id}/proposals` | POST prompt, revision, scope and optional attachments. Returns structured operations and a preview DeckSpec. Send `Accept: application/x-ndjson` for stage, live slide, partial image, and completion events |
| `/proposals/{id}/{decision}` | POST `accept` or `reject` |
| `/assets` | GET the private asset library. POST binary data with `name` and `kind` query parameters |
| `/assets/{id}/content`, `/style`, `/import` | GET authorized bytes or style analysis. POST to reconstruct a PPTX |
| `/assets/generate-image`, `/image-search` | POST an image prompt, GET licensed image candidates, or POST `/image-search/{page_id}` to import a candidate |
| `/profile`, `/profile/suggestions` | GET/PUT/DELETE the profile. GET suggestions based on repeated choices |
| `/presentations/{id}/feedback`, `/usage` | POST a presentation rating. GET the professor's recent AI usage |

## Privacy and operational limits

The browser holds the existing publishable Supabase key and authorized session token. Only FastAPI holds the OpenAI key. App routes and database policies both scope presentations and assets to the signed-in professor. Selected course excerpts, AI instructions, relevant slide content, presentation preferences, and up to two image attachments may be sent to OpenAI for the requested operation. Visual review sends three rendered slide images and supporting source excerpts. Image generation sends the image prompt. With Wikimedia enabled, the search text goes to Wikimedia, and the app requests image bytes only from Wikimedia's media host. The app records available attribution and retrieval date and exports credits in notes.

File limits are 25 MB for new material and 12 MB for images. Images are decoded and normalized. The supported SVG subset excludes external references and active content. Office uploads are checked for archive structure, expansion limits and active parts. The parsers treat documents as source data. Model output is declarative and the app does not execute generated code. The private image library retains source and generated assets for reuse. Deleting a deck removes its rows and revisions. Asset retention and cleanup remain deployment concerns.

PPTX import reconstructs supported text, common shapes, lines, pictures, tables and simple charts. It approximates master inheritance, text runs, bullet formatting, crops and chart presentation. Import warns about unsupported content and keeps a private original. Font substitution, text measurements, bullets, equation typography and chart layout can differ between browser, LibreOffice and PowerPoint. Equation SVGs are image objects inside PowerPoint. Diagram connectors can be edited as separate objects. Moving a node in PowerPoint may require adjusting its connectors.

Source retrieval uses selectable course documents, indexed PDF page text where available, and lexical ranking of excerpts. Scanned PDFs with no text layer can require preprocessing or a separate image attachment. The import does not reproduce every PowerPoint template or embedded object. Online image retrieval is limited to Wikimedia and the supported reusable raster formats. Revision history is append-only, and the UI lists the most recent 75 revisions. The AI chat history is local to the open studio. Long-running jobs recover their saved batches when revisited. There is no independent distributed worker or production load-test result. The application does not measure professor satisfaction or system superiority until an FYP study is run.

## Checks and fixtures

```sh
cd backend
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q
.venv/bin/python -m tests.powerpoint_samples ../output/powerpoint
PROFPILOT_LIVE_POWERPOINT=1 .venv/bin/pytest -q tests/test_powerpoint_live.py
```

Run `npm run lint`, `npm test` and `npm run build` in `frontend/`. The live smoke tests make small, paid requests with a synthetic topic and one image. The normal suite replaces the providers. The fixture command generates four Computer Science lectures and a 100-slide ordering deck under `output/powerpoint/`.

## Implementation report

| Status | Result |
| --- | --- |
| Implemented and tested | Workspace navigation, manual editing, undo and redo, autosave, conflict recovery, revision history, private asset upload and insertion, full generation, outline approval, targeted and slide-by-slide AI edits, native export, professor profiles, and account isolation |
| Verified with live integrations | OpenAI produced a lecture outline and slide, changed one selected text object, generated an image using GPT-Image-2.6 Sunburst, and reviewed actual slide images rendered by LibreOffice. Wikimedia Commons returned 14 licensed matches for the public test query, and a public-domain JPEG was fetched and stored by the asset service |
| Verified with local infrastructure | PostgreSQL 17 exercised the migration, job publishing, revision sequencing and cross-account row and storage policies. LibreOffice opened and rendered all five sample decks, totaling 125 slides. Open XML inspection confirmed native text, tables, charts, connectors, embedded images, and notes |
| Implemented with verification pending | Deployment against the hosted Supabase project and editing the sample files in Microsoft PowerPoint desktop. The complete 100-slide generation and 20 concurrent professor jobs used controlled mock providers |
| Partial support | PPTX import is selective. Quality review samples rendered slides. Diagram connections and equations have the export limitations described above. Long-term memory suggests repeated global font and size choices. Jobs resume with an authenticated professor's session |
| Remaining work | Dedicated distributed workers, course-specific inferred preference learning, broader PowerPoint template fidelity, production load testing, and the controlled professor study |

The regression suite passed 613 backend tests with four opt-in live tests skipped, and 128 Chromium frontend tests. The two PowerPoint-specific live tests passed on their separate opt-in run. A live single-slide request received 14 progressive slide updates and a final generated image. That request returned zero partial image frames. The browser tests verified that partial frames display when received. Ruff, ESLint, TypeScript, and the Next.js production build passed. The existing Assessment Agent tests ran alongside the new PowerPoint tests.

| Changed area | Files |
| --- | --- |
| Backend and data | `backend/app/powerpoint/`, `backend/app/ai/openai_service.py`, `backend/app/core/config.py`, `backend/app/db/supabase.py`, `backend/app/main.py`, `backend/.env.example`, and `supabase/migrations/20261213120000_powerpoint_agent.sql` |
| Frontend and rendering | `frontend/src/app/workspace/powerpoint/`, `frontend/src/components/powerpoint/`, `frontend/src/lib/powerpoint/`, `frontend/src/components/layout/workspace-sidebar.tsx`, `frontend/src/lib/api/client.ts`, `frontend/scripts/`, `frontend/package.json`, and `frontend/package-lock.json` |
| Tests and workflow | `backend/tests/fakes.py`, `backend/tests/test_powerpoint.py`, `backend/tests/test_powerpoint_live.py`, `backend/tests/powerpoint_samples.py`, `frontend/tests/powerpoint-studio.test.tsx`, `frontend/tests/workspace-sidebar.test.tsx`, and `.github/workflows/ci.yml` |
| Documentation and sample generator | `README.md`, `docs/README.md`, `docs/powerpoint-agent.md`, `docs/research/powerpoint-evaluation.md` |
