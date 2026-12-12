# PowerPoint agent: before and after (feat/slide-mastery)

Both decks were generated on 8 Dec 2026 from the same lecture, *Lecture 5 – Evaluating Machine Learning Models* (PDF). Each was a 10-slide undergraduate request with images allowed and personalization and quality review turned off. The runs used the real OpenAI pipeline and an in-memory database. "Before" is `main` at 332f756 and "after" is this branch. The generated files are kept outside the repository because the lecture is course material.

| Measure | Before | After |
| --- | --- | --- |
| Deterministic layout warnings | 1 (title overflow) | 0 |
| Titles | Numbered topic labels ("4. Cross-Validation: Evaluate Across Multiple Splits") | Assertion titles that state the point ("Cross-Validation Rotates the Validation Set", "High Accuracy Can Miss Every Positive") |
| Diagrams | 0 | 3 (title, the data split's roles, workflow summary) |
| Distinct designs | One template for every role | Accent cover, section dividers, kicker labels (Worked example, Check your understanding, Key takeaways), exercise panel, cards for short point sets, accent rule under titles |
| Text fitting | Fixed 22 pt; overflow only flagged | Every text box is fitted to its frame (16 pt minimum) |
| Speaker notes | 400–870 characters | 365–600 characters, each with a question to ask and a misconception to address |
| Wall-clock | 96 s (plan 30 s) | 150 s (plan 68 s at medium reasoning effort) |

## What changed

1. **Planner.** It follows a teaching arc: motivate, define, worked example, check, summary. Each planned slide gets one distinct `message` (the claim it proves) and a `brief` (example, visual and source locations). Titles must state that point. Planning runs at medium reasoning effort. Writers see the whole plan, so they stop repeating content across batches.
2. **Layout engine.** `layout_slide` designs each role separately and fits text to its box. `content_elements` keeps decorations out of AI "append objects" edits. Paired illustrated lectures keep their earlier layout (`cards=False`).
3. **Speed.** Slide batches are written in parallel waves of three. A 10-slide deck has only two batches, so the slower medium-effort plan outweighs this gain. Decks of 15 or more slides gain the most.
4. **Failure handling.** After the model's single repair attempt, only hard rules apply: the slide count and titles. An invalid chart or diagram, an unknown citation or an unauthorized image is dropped (`sanitize_draft`) and the deck is kept. Before, the whole job failed.
5. **Gamma backend (optional).** When the server has `GAMMA_API_KEY`, the create dialog offers Gamma as the generator. The job sends the brief and the selected excerpts to `POST /v1.0/agent/generations`, polls the generation every 5 s and imports the PPTX export as an editable deck. The original file is kept as an asset. A resumed job polls the same generation, so it spends no new credits.
6. Windows hosts: the renderer subprocess now builds `PATH` with `os.pathsep`.

## Known gaps

- Neither run generated an image, even though images were allowed. The writer rarely asks for one.
- The 10-slide run took 54 s longer because of the medium-effort plan. For speed, set planning back to `low`.
- The Gamma path is covered by tests with a fake Gamma client only. It still needs one live run with a real key (the Free plan allows up to 10 cards).
- Visual QA (LibreOffice and a vision model) was not configured on this machine. The decks were checked with `inspect_deck` and the Open XML export, not by eye.
