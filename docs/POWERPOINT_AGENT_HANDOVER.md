# PowerPoint agent upgrade: handover

Updated 8 Dec 2026, after the first round of work finished. Use this to continue the work elsewhere, for example in another Claude Code account.

## Where the work is

- **Branch:** `feat/slide-mastery` of `HasanH-coder/ProfPilot-AI`, created from `main` at `332f756`. **Not merged into `main` yet.**
- **Commits on the branch:**
  - `dae2af2`: work-in-progress snapshot (planner, layouts, parallel writing, error handling, early Gamma client)
  - `e02539a`: first version of this handover doc
  - `4a03bf7`: finishes the Gamma backend and adds tests for the upgraded agent (`tests/test_powerpoint_mastery.py`)
  - `6769450`: before/after comparison, `docs/research/powerpoint-before-after.md`
  - plus the commit that updated this doc
- **Getting it:**
  - `git fetch origin`
  - `git checkout feat/slide-mastery`
  - Set up the backend as usual: Python venv, dependencies, `.env` with the OpenAI key.
  - The renderer needs the renderer's node packages to export decks. CI installs them.
- **Checks when finished:** ruff clean, and 38 PowerPoint tests passed. `test_uploaded_file_validation` was skipped locally because the machine lacks the SVG converter that CI has. It fails on `main` for the same reason.

## Status: all 5 planned fixes are built

1. **Planner:**
   - Each lecture follows a teaching arc: motivate → define → worked example → exercise → summary.
   - Every slide gets one key `message` (the claim it proves) and a `brief` (example, visual, source locations).
   - Titles state the point ("Cross-Validation Rotates the Validation Set") instead of naming a topic.
   - Planning runs at medium reasoning effort, and the writers see the whole plan, so they stop repeating content.
2. **Layouts:** `layout_slide` designs each slide role separately:
   - coloured cover and section-divider slides;
   - labels such as "Worked example", "Check your understanding" and "Key takeaways";
   - an exercise panel, cards for short point lists, and an accent rule under titles.
   - Every text box shrinks to fit its frame, down to a 16 pt minimum.
   - Paired illustrated lectures keep their old layout (`cards=False`).
3. **Speed:** slide batches are written in parallel, three at a time. This mainly helps decks of 15 or more slides.
4. **Failure handling:** after the model's one repair attempt, an invalid chart or diagram, an unknown citation or an unauthorised image is dropped (`sanitize_draft`). The deck is kept instead of the whole job failing.
5. **Gamma backend (optional):**
   - When the server has `GAMMA_API_KEY`, the create dialog shows "Generator: Gamma".
   - The job sends the brief and the selected excerpts to `POST https://public-api.gamma.app/v1.0/agent/generations`, polls the generation every 5 s, and imports the PPTX export as an editable deck. Gamma's original file is kept as an asset.
   - A resumed job polls the same generation, so it doesn't spend credits again.
   - Code: `backend/app/powerpoint/gamma.py`, `jobs.py`, `core/config.py`, `frontend/src/components/powerpoint/create.tsx`.
6. **Windows:** the renderer now builds `PATH` with `os.pathsep`.

## Before / after

Both decks: 10 slides from *Lecture 5 – Evaluating Machine Learning Models*. Details are in `docs/research/powerpoint-before-after.md`.

| | Before (`main`) | After (this branch) |
|---|---|---|
| Layout warnings | 1 (title overflow) | 0 |
| Titles | "4. Cross-Validation: Evaluate Across Multiple Splits" | "Cross-Validation Rotates the Validation Set" |
| Diagrams | 0 | 3 |
| Time | 96 s | 150 s |

The two `.pptx` files are only on the original computer, in `ProfPilot-AI-slides\output\slide-comparison\`. They're not committed because the lecture is course material.

## What's left (next steps)

1. **Run Gamma live once.** So far it's tested only against a fake Gamma client. The user sets `GAMMA_API_KEY` in the backend environment; never write keys into code. The Free plan allows up to 10 cards and 2 jobs at once.
2. **Look at the decks by eye.** They were checked only by the built-in layout checks. Visual QA (LibreOffice and a vision model) wasn't set up.
3. **Images:** neither run produced one even though images were allowed, because the writer rarely asks for one. Make the planner ask for an image where a slide benefits from one.
4. **Speed on short decks:** the medium-effort plan added about 54 s on a 10-slide deck. Consider low effort for short decks.
5. **Review, then merge:**
   - Open a pull request from `feat/slide-mastery` into `main`.
   - Let CI run, including the renderer tests.
   - Merge only after the user agrees.
   - The PowerPoint database migration `20261213120000` may not be applied on the hosted Supabase. Ask before applying it.

## Background: research behind the plan

The user's Chrome tabs and ChatGPT history had no slide-generation reports. The plan comes from these sources:

- **PPTAgent (2025):** slide types by function, plus content, design and coherence scoring → a role per slide and a whole-deck coherence pass.
- **AutoPresent / SlidesBench (2025):** a layout API beats raw coordinates → the model picks content and role; code owns the geometry.
- **DOC2PPT (2021):** document → section → slide, tracking what's covered, shortening text to slide length → the plan assigns sources and key points to each slide.
- **SlideCoder (2025):** layout templates chosen per content.
- **Gamma API docs** (https://developers.gamma.app, also /llms.txt):
  - The agent endpoint takes `{prompt, format: "presentation", numCards, themeId, exportAs: "pptx", additionalInstructions, quality, pace}` with header `X-API-KEY`.
  - Poll `GET /v1.0/agent/generations/{id}` until `completed` (gives `exportUrl`) or `failed` (gives `error.reason`).

## House rules

- Never run `npm ci` or `npm install` in the user's frontend.
- Don't commit the untracked `Microsoft/`, `ProfPilot-AI/` or `backend/research_notes/` folders.
- Ask before pushing or merging. Never force-push.
- Any write to the hosted database, including migrations, needs the user's OK first.
- Never type passwords or API keys.
