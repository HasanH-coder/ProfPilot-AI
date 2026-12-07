# Quality and cost upgrades (branch `feat/quality-and-cost-upgrades`)

This branch applies the highest-value recommendations of
[Exam generation quality and cost](exam-generation-quality-and-cost.md), after a read-only audit of the
code, the real usage in `ai_runs`, and 40 real generated questions (70% usable as-is, 0 wrong keys, but
cueing in multiple-choice options, correct answers clustered on B and C (A 15%, B 29%, C 35%, D 21% over
134 MCQs), and no automatic check of answer keys).

It needs no database change: every column it writes already exists.

## Plan

Each change is small, tested on its own, and kept out of the professor's way (nothing a professor wrote or
edited is changed by code).

| # | Problem found | Change | Evidence it should help |
|---|---|---|---|
| 1 | Correct answers cluster on B and C (a known LLM position bias); a test-wise student gains by guessing the middle. | Code shuffles the choices of every multiple-choice question the AI writes (before any key exists), so the correct answer's position is uniform. Numeric choices are put in increasing order instead, and choices that refer to each other ("all of the above", "A and B") keep their order. So do True/False-style pairs and scales ("Increases a lot … Decreases"); "Cannot be determined" and the like go last. | Position bias in LLM-written MCQs; item-writing guidelines (Haladyna et al.) on balanced keys and logical/numeric order. |
| 2 | Nothing checks the classic item-writing flaws in code (longest option correct, absolute words only in wrong options, "all/none of the above", convergence of combination choices, unemphasised negative stems, a/an cues, repeated stem words in the key). | A rule-based checker (`app/domain/item_flaws.py`) runs on every keyed MCQ and reports what it finds on the readiness screen, with the question number. The writer's instructions name the same cues to avoid. | Rule-based IWF detection (Moore et al.) matches human judges on most flaws, at no AI cost. |
| 3 | An answer key is written by one AI call and never compared with anything; the quality check (when run) can change an MCQ key on its own. | Every MCQ key is checked by an independent blind solve (the cheap model, in parallel with the key writer, so no added wait). A disagreement is settled by a second blind solve with the reasoning model. A key two independent solves reject is saved with a visible "Check:" note and counted on the readiness screen, never silently changed. A quality-check fix that changes an MCQ key is applied only if a blind solve agrees with it. | Self-consistency / independent re-solving catches most wrong keys; a solver that sees the claimed key tends to agree with it. |
| 4 | Prompt caching never works: each call's instructions contain a new random data-marker code, so 6 parallel batches pay full price for the same ~10k-token prefix. | One marker code per job (still random and unguessable). The professor's approved spec, brief, preferences, sections and plan move to the end of the instructions; uploaded-file data stays in the input, framed. A `prompt_cache_key` per job, and the first batch gets a 2-second head start. | OpenAI prompt caching: identical prefixes of 1,024+ tokens are billed at a fraction of the input price. Measured below. |
| 5 | Cost can't be measured: only total tokens are kept. | Each call logs its model, cached input tokens and reasoning tokens, and each job's timing line adds them up with an estimated cost. | Needed to prove #4 and to set budgets. |
| 6 | If one parallel batch fails after its retry, every other batch is cancelled, including work already paid for. | The other batches finish and are saved; the job then reports the failure, and generating again writes only the missing questions. | |
| 7 | Keys sometimes contain ProfPilot's internal language ("the revised item", Bloom's levels). | The key writer is told not to, and a key that does is sent back for repair before it is saved. | |
| 8 | Found in the live run, also on `main`: every question batch failed its first attempt, because the writer wrote its question twice (a draft, then its own correction), so every batch was written twice. | The writer is told to write each of its questions once and correct it in its reasoning; if it still writes one twice, the last copy is kept instead of writing the batch again. The rule message now says which numbers came back. | Live run below: 12 calls became 6. |
| 9 | Found in the live run, also on `main`: the Version B job failed every time on this exam. A real variant of a short question (new label and new values) was rejected as "identical to the original", because over 95% of its text stayed the same. | A variant counts as a copy only if its text is over 95% alike **and** its values are unchanged. | Live run below: 3 of 3 failures before, 2 of 2 first-attempt passes after. |

## Results

All measured on 2026-12-07 with this branch's code against the real OpenAI models and real data from the
hosted database (read only; nothing was written to it).

### Tests

559 backend tests pass (524 on `main`, plus 35 new in `tests/test_quality_upgrades.py` and
`tests/test_revisions.py`); ruff is clean. Five existing tests now read the request's instructions as well as
its input, because the approved context moved there.

### Choice order (#1)

Over 800 simulated questions whose writer put the intended answer second, the answer landed in A, B, C and D
150–250 times each (200 expected). On the 134 real MCQs, 123 would be reshuffled, 9 are numeric or already in
order, and 2 keep their order because their choices refer to each other.

### Item-writing flaws (#2)

On the 134 real MCQs, after tuning the rules on them, the checker flags 15 (11%): 5 word repeats, 5 absolute
terms only in wrong choices, 3 clearly-longest correct choices, and 2 unemphasised negative stems. This is in
line with the grading of 40 questions by hand. Rules that flagged ordinary scenario text ("at least",
"false positives", "always-negative baseline", a "not" in the scenario) were narrowed until they didn't.

### Blind key checks (#3)

| | Result |
|---|---|
| Real keyed MCQs checked | 134 |
| First blind solve (light model, choices reordered) agreed with the stored key | 134 (100%) |
| Second solves needed, keys disputed | 0, 0 |
| Cost | $0.0098 in all (about $0.00007 per question), 14.5 s |

No false alarms on keys that were graded correct by hand, at almost no cost. The check runs at the same time as
the key writer, so writing keys takes no longer. A dispute appears only when two independent blind solves agree
the key is wrong.

### Prompt caching (#4)

Four requests sharing a 17k-token prefix (the generator's instructions and an exam's worth of shared context),
with the reasoning model:

| Set-up | Cached tokens | Cost of the 4 requests |
|---|---|---|
| As on `main`: a new marker code per request | 0 (every input token billed as a cache write, 1.25x) | $0.175 |
| One code per job, context in the input, sent together | 17k (only the instructions of one request) | $0.139 |
| One code per job, context in the instructions, sent together | 17k (one request of three) | $0.133 |
| **As on this branch: context in the instructions, 2 s head start** | **52k (every later request, 99.9%)** | **$0.050 (−71%)** |

Two findings decided the design:

- The cache stops where the instructions end and where the whole input ends. A shared context at the start of
  the input is never reused when each batch adds its own text after it, even as a separate message. So the
  shared, professor-approved context moved into the instructions.
- Requests sent at the same instant mostly miss each other's cache. A 2-second head start for the first was
  enough for every other request to hit it.

On `main`, every input token is billed as a cache write (1.25x the input price) and nothing is ever read back:
today's real cost is somewhat above the earlier estimates.

**Estimated effect on a typical exam.** The writer's shared prefix is about 10–13k tokens per batch, over about 6
batches. Caching it cuts roughly $0.10–0.15 from question writing, about a quarter to a third of a typical
assessment's AI cost (about $0.41 at list prices). The answer-key batches and the versions save in the same way, on
a smaller scale. The job logs on this branch now show the real figure (#5).

**Trade-off to know.** The professor's approved spec, brief and plan are now part of the instructions. They were
already treated as the professor's binding instructions; text from uploaded files (previous exams, attachments,
slides, excerpts) stays in the input inside the random data markers, as before.

### Cost logging (#5)

Each AI call now logs its model, cached tokens, cache writes and reasoning tokens. Each job logs its totals with
an estimated cost in dollars (`app/ai/pricing.py` holds the list prices). These are kept in the logs only. Storing
them in `ai_runs` would need a migration, which this branch avoids.

### Batch failures (#6) and internal text in keys (#7)

These are covered by unit tests. A failed batch no longer cancels the others, and generating again writes only
the missing questions. Keys that say "the revised item", "Bloom's" or "as planned" are sent back once for a
repair.

### End to end: one real exam, `main` and this branch side by side

On a test assessment made for this run (a 25-minute logistic-regression quiz from the professor's own
`Logistic_regression.pdf`: 4 MCQs and 2 short answers, 2 versions), the same reviewed plan was generated on
`main` and on this branch, with the real models. The `main` run used the main checkout on a spare port; the
professor's own servers were not touched.

| | `main` | This branch |
|---|---|---|
| Question-writing calls | 12 (every batch failed its first attempt: #8) | **6** (every batch passed first time) |
| Tokens for writing the questions | 388k in / 9.6k out | **194k in (49k cached) / 5.0k out** |
| Time to write the questions | 64.8 s | **57.0 s** |
| Estimated cost of writing the questions | not logged on `main` (about twice the branch's tokens) | **$0.41** |
| Version B | **failed** ("didn't pass ProfPilot's quality checks"; the same in 3 of 3 runs: #9) | **written first time, $0.06** |
| Answer keys (12) | — (no Version B to key) | written in 70 s, $0.41, all 8 MCQ keys confirmed by the blind check |
| Readiness | — | no flaw warnings, no disputed keys, versions matched (Bloom's, difficulty, points, time) |

The 8 MCQ keys were also checked by hand: all correct. Correct answers fell on B, D, A, D (Version A) and
C, A, D, C (Version B). Version B changed the values and scenarios, not just the wording (for example
`z = -0.5 + 0.5x` at `x = 2` became `z = 1 - 0.5x` at `x = 3`; a threshold of 0.40 became 0.65).

The first two branch runs, before #8 and #9, cost $0.52 and $0.49 for the questions. So most of the gain in
this table comes from #8; prompt caching (#4) adds 9.9k cached tokens per later batch, as measured above.

Where the money now goes: writing the keys ($0.41) costs as much as writing the questions. Each of the three
key batches sent about 46k input tokens, of which only 3k were cached.

## Not done (next steps)

- Store per-call cost in `ai_runs` (needs a migration on the hosted database).
- Semantic duplicate checks across batches and across an assessment's earlier quizzes.
- Keep higher Bloom levels from drifting: rewrite instead of relabel.
- An evaluation set of professor-rated questions, to measure each change end to end.
- Smaller slide images, and reusing the versions' worked answers when writing their keys.
- Cut the key writer's input (about 46k tokens per batch, the largest remaining cost): find what fills it and
  send each batch only what its questions need.
