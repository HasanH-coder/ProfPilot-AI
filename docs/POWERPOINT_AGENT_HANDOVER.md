# PowerPoint agent upgrade: handover

Written 8 Dec 2026 from the session "Make the PowerPoint agent a mastery-level generator", while it was still running. Use this to continue the work elsewhere if the Claude usage limit runs out.

## Where the work is

- **Folder (git worktree):** `C:\Users\loq\Documents\GitHub\ProfPilot-AI-slides`
- **Branch:** `feat/slide-mastery`, created from `main` at `332f756`.
- **Saved on GitHub:** commit `dae2af2` on branch `feat/slide-mastery` of `HasanH-coder/ProfPilot-AI`. It's a work-in-progress snapshot pushed before the usage limit. Its tests weren't run, and it isn't merged into `main`. The session may have added more commits since then.
- **On another computer:**
  - `git fetch origin`
  - `git checkout feat/slide-mastery`
  - Set up the backend as usual: Python venv, `pip install -r backend/requirements.txt` (or the project's usual setup), and `.env` with the OpenAI key.
  - The renderer also needs the renderer's node packages to export decks. CI installs them.
- **What that commit changed:**
  - `backend/app/powerpoint/ai.py`: +132 lines (planner and slide-writer prompts, plan schema)
  - `backend/app/powerpoint/layouts.py`: +146 lines (layout engine)
  - `backend/app/powerpoint/jobs.py`: parallel batch writing, cards off for paired lectures
  - `backend/app/powerpoint/illustrated.py`, `render.py`: small follow-up changes
  - `backend/tests/test_powerpoint.py`, `backend/tests/powerpoint_samples.py`: test fakes updated for the new plan fields
- **Notes from the session:** `C:\Users\loq\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_ee69811a-d126-4a8a-840a-f243f428d5c3\powerpoint-agent-analysis.md`

First step when resuming: `cd C:\Users\loq\Documents\GitHub\ProfPilot-AI-slides`, then `git status` and `git diff`, to see exactly what is there.

## How the agent works today (main @ 332f756)

1. `jobs.py` loads the selected PDFs, PPTX and DOCX files as excerpts per page.
2. `plan_lecture` makes one AI call that returns an outline: objectives, plus slides with a title, objective and layout. An optional outline review follows.
3. `write_batch` writes the slides 5 per call, **one batch after another**. Each slide draft has a title, layout, points, secondary text, code, table, chart, diagram, image prompt, notes and citations.
4. `layout_slide` places everything on the slide with fixed geometry.
5. Paired-visual illustration (optional).
6. PptxGenJS (node) renders the deck.
7. A QA pass with LibreOffice and a vision model checks 3 sampled slides (optional).
8. `inspect_deck` adds warnings, then the deck is saved.

Every AI call runs at low effort. Each output gets one repair attempt, and if that fails **the whole job fails**.

## Shortfalls found

**Content**
- The planner prompt is a single sentence. It sets no story arc (hook → prerequisites → concept → worked example → check → summary), no key message per slide, and doesn't assign source material to slides.
- Slide writers only see the other slides' titles. That leads to repetition and generic titles ("Cross-validation") instead of titles that state the point.
- Planning runs at low reasoning effort.

**Layout and visuals**
- Every layout uses one template: title and bullets on the left, all visuals stacked on the right. Example, exercise, summary, references and section slides look the same as content slides, and there is no accent or background design.
- Nothing fits text to its box: up to 7 bullets of 110 characters at 22 pt can overflow, and `inspect_deck` only warns about it.
- Images appear only when allowed, and at most 2 per deck.

**Speed**
- Batches are written one after another, even though the outline already fixes each batch's slides.

**Failure handling**
- One invalid chart, diagram or citation that survives the repair attempt fails the whole job.
- `run_tool` joins PATH with `:`, which is the wrong separator on Windows.

## Research takeaways

The user's Chrome tabs had no reports on slide generation, so these come from papers and Gamma's docs.

- **PPTAgent (2025):** works in two stages. It analyses reference decks into slide types by function and their content patterns, then generates by editing. It scores decks on content, design and coherence (PPTEval). → Adopt slide roles by function and a coherence pass over the whole deck.
- **AutoPresent / SlidesBench (2025):** a high-level layout API works better than having the model write raw coordinates, and refining from rendered output helps. → The model picks content and role; the layout engine owns all geometry.
- **DOC2PPT (2021):** goes document → section → slide, tracks what's covered to avoid repeats, and shortens text to slide length. → The plan assigns sources and key points to each slide; writers see the whole plan.
- **SlideCoder (2025):** chooses layout templates per content, using layout-aware retrieval.
- **Gamma:** outline first, varied card layouts, lots of images, short text.
  - Agent API: `POST https://public-api.gamma.app/v1.0/agent/generations` with `{prompt, format: "presentation", numCards, themeId, exportAs: "pptx", additionalInstructions, quality, pace}` and header `X-API-KEY: sk-gamma-…`.
  - Poll `GET /v1.0/agent/generations/{id}` every 5 s until `completed` (gives `gamma.gammaUrl`, `exportUrl`, `credits`) or `failed` (gives `error.reason`).
  - Free plan: at most 10 cards per deck and 2 jobs at once. Paid plans: up to 100 cards and 10 jobs at once.
  - Docs: https://developers.gamma.app (also https://developers.gamma.app/llms.txt).

## Plan, in priority order, with status

| # | Fix | Status when written |
|---|-----|--------------------|
| 1 | **Planner:** story arc, a key message and content brief per slide, source locations, medium effort. Writers see the full plan. | Started: planner and writer prompts rewritten in `ai.py` with key message and content brief. |
| 2 | **Layout engine:** distinct designs per role (title, section, example, exercise, summary, references), card layout for short points, auto-fit text, one main visual with a sensible split, accent bar. | Started: `layouts.py` +146 lines; code that depended on the old element order updated. |
| 3 | **Speed:** write slide batches in parallel, in waves of 3. | Started in `jobs.py`. |
| 4 | **Keep going on errors:** after the repair attempt, drop invalid visuals or citations instead of failing the job. | Started ("an invalid visual no longer fails the whole job"). |
| 5 | **Optional Gamma backend:** `GAMMA_API_KEY` env var, `engine="gamma"`, generate → download PPTX → import into DeckSpec. | In progress: `backend/app/powerpoint/gamma.py` (the API client) is partly written and in the WIP commit. It isn't wired into `jobs.py`, `api.py` or the frontend yet, and has no tests. |
| – | Fix `run_tool` PATH separator for Windows. | Unknown. Check the diff. |

**Tests:** after the changes, 4 PowerPoint tests failed because the test fakes returned plans without the new `message` field. The session was updating the fakes. `test_uploaded_file_validation` also fails on `main`, so that one is not caused by these changes. The renderer tests need the renderer's node packages, which aren't installed in local worktrees; CI runs them.

**Before/after comparison:** the session made a baseline ("before") deck from *Lecture 5 – Evaluating Machine Learning Models* with the real OpenAI pipeline, using the unchanged `main` code. It took 99 s and the export worked. The "after" deck and the written comparison weren't done yet.

## How to continue (in any tool)

0. Get the branch (see "On another computer" above). If you're on this computer, the folder `C:\Users\loq\Documents\GitHub\ProfPilot-AI-slides` already has it.
1. Run the backend checks:
   - `..\ProfPilot-AI\backend\.venv\Scripts\python.exe -m ruff check .` (run from `backend`)
   - `... -m pytest tests/test_powerpoint.py -q`
2. Fix the remaining test failures. Expect the fakes in `tests/powerpoint_samples.py` and `tests/test_powerpoint.py` to need the new plan fields.
3. **Commit what passes right away**, one commit per fix.
4. Finish fixes 1–4. Then generate the "after" deck from the same Lecture 5 PDF and compare it with the baseline on content, design and coherence.
5. Build fix 5 (Gamma) only if the user wants Gamma as a generation engine. The user supplies the API key as an environment variable; never type keys.
6. Push, open a pull request and merge through the user's Chrome on github.com (gh isn't installed). **Ask the user before pushing or merging.**

### House rules

- Never run `npm ci` or `npm install` in the user's frontend.
- Don't edit the main checkout's backend while the user's server runs (uvicorn --reload on port 8000).
- Don't commit the untracked `Microsoft/`, `ProfPilot-AI/` or `backend/research_notes/` folders.
- Never force-push.
- Any write to the hosted database, including applying the PowerPoint migration `20261213120000`, needs the user's OK first.
