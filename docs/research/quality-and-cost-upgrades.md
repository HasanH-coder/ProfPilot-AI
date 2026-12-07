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
| 1 | Correct answers cluster on B and C (a known LLM position bias); a test-wise student gains by guessing the middle. | Code shuffles the choices of every multiple-choice question the AI writes (before any key exists), so the correct answer's position is uniform. Numeric choices are put in increasing order instead, and choices that refer to each other ("all of the above", "A and B") keep their order. | Position bias in LLM-written MCQs; item-writing guidelines (Haladyna et al.) on balanced keys and logical/numeric order. |
| 2 | Nothing checks the classic item-writing flaws in code (longest option correct, absolute words only in wrong options, "all/none of the above", convergence of combination choices, unemphasised negative stems, a/an cues, repeated stem words in the key). | A rule-based checker (`app/domain/item_flaws.py`) runs on every keyed MCQ and reports what it finds on the readiness screen, with the question number. The writer's instructions name the same cues to avoid. | Rule-based IWF detection (Moore et al.) matches human judges on most flaws, at no AI cost. |
| 3 | An answer key is written by one AI call and never compared with anything; the quality check (when run) can change an MCQ key on its own. | Every MCQ key is checked by an independent blind solve (the cheap model, in parallel with the key writer, so no added wait). A disagreement is settled by a second blind solve with the reasoning model. A key two independent solves reject is saved with a visible "Check:" note and counted on the readiness screen, never silently changed. A quality-check fix that changes an MCQ key is applied only if a blind solve agrees with it. | Self-consistency / independent re-solving catches most wrong keys; a solver that sees the claimed key tends to agree with it. |
| 4 | Prompt caching never works: each call's instructions contain a new random data-marker code, so 6 parallel batches pay full price for the same ~10k-token prefix. | One marker code per job (still random and unguessable), so a job's calls share their instructions and context; a `prompt_cache_key` per job; the other batches start a few seconds after the first so they can reuse its cached prefix. | OpenAI prompt caching: identical prefixes of 1,024+ tokens are billed at a fraction of the input price. |
| 5 | Cost can't be measured: only total tokens are kept. | Each call logs its model, cached input tokens and reasoning tokens, and each job's timing line adds them up with an estimated cost. | Needed to prove #4 and to set budgets. |
| 6 | If one parallel batch fails after its retry, every other batch is cancelled, including work already paid for. | The other batches finish and are saved; the job then reports the failure, and generating again writes only the missing questions. | |
| 7 | Keys sometimes contain ProfPilot's internal language ("the revised item", Bloom's levels). | The key writer is told not to, and a key that does is sent back for repair before it is saved. | |

## Results

(Filled in after the changes were tested; see below.)
