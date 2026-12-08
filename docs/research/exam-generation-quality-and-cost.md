# Blind Verification and Stable Prompts Outrank Bigger Models

Current OpenAI-class models write university exam questions that hold up well against faculty-written ones. In the largest field test, **AI-written exam items told strong and weak students apart at least as well as AP Statistics items, across 1,686 students** ([Isley et al.](https://arxiv.org/html/2508.08314)). Still, roughly one item in five to ten has a flaw, and the flaws are predictable. About 5% have a wrong key or a second defensible answer. Others have cueing or implausible distractors, are near-duplicates, slide down to recall when a higher Bloom's level was asked for, or come out easier than intended. ProfPilot's design (approved spec, editable plan, grounded batch writing, keys written separately, an independent reviewer) already follows the best-supported pattern, so the next gains come from tighter verification and measurement, not a redesign.

On quality, the most valuable change is to make the answer-key check truly blind and run it per question. Today the reviewer sees the keys it is judging, solves a whole exam in one call, and can apply key "fixes" on its own. The literature shows that a model reviewing its own kind of reasoning without outside feedback often turns right answers into wrong ones. On cost, the biggest lever is a small bug: every prompt gets a fresh random security marker in its first ~200 tokens. That stops parallel question batches from sharing OpenAI's cached prefix, which would cost only 5% of the normal input price on ProfPilot's main model.

Neither LLM judges nor LLM difficulty labels can be trusted until they are measured. **GPT-4 caught 79% of the item flaws human experts found** ([Moore et al.](https://arxiv.org/pdf/2307.08161)), and **LLM difficulty labels correlated ρ=0.06 with real student results**, where 0 means no relationship and 1 means a perfect one ([arXiv 2609.27063](https://arxiv.org/abs/2609.27063v1)). That makes a small expert-labelled evaluation set the prerequisite for most later decisions. The current spot check proves little on its own: if 5% of items are defective, four clean items in a row still happen about 81% of the time by chance.

A note on sources: the findings below come from the research notes. Statements about what ProfPilot does today come from reading the backend code (`app/ai/prompts.py`, `app/ai/openai_service.py`, `app/services/exam_review.py`, `app/services/exam_generation.py`, `app/schemas/ai.py`, `app/core/config.py`), which uses `gpt-6.1-sol` as the reasoning model and `gpt-6-luna` as the light model.

## Four in five generated items are usable, and the rest fail in known ways

The best evidence now says AI-written items are close to faculty items on the psychometric measures that matter, but not on every quality criterion.

Two terms are used throughout. **Discrimination** is how well an item separates students who know the material from those who don't. **Difficulty** is the share of students who answer it correctly.

A 2026 meta-analysis pooled 12 medical-education studies. It found **no significant difference between AI and human items in difficulty or discrimination**. The studies varied a lot (a heterogeneity measure, I², of 82%), and the authors position AI items as a supplement to expert writing, not a replacement ([Medical Teacher 2026](https://www.tandfonline.com/doi/full/10.1080/0142159X.2026.2691072)).

The largest field study gave o3-mini-generated exams in real university classes. It found mean discrimination of 1.3 against 1.2 for AP items, **36% of AI items with high discrimination against 21%**, and reliability of 0.79 against 0.72 ([Isley et al.](https://arxiv.org/html/2508.08314)). The best controlled university study, on Python courses with GPT-4, found **81.7% of generated multiple-choice questions passed every quality criterion** ([Doughty et al.](https://arxiv.org/html/2312.03173v1)).

The failures cluster in a few places, and each one maps to a check ProfPilot can run:

| Flaw | AI-written | Human-written | Source |
|---|---|---|---|
| More than one correct option | 4.9% | 1.1% | [Doughty et al.](https://arxiv.org/html/2312.03173v1) |
| Distractor gives the answer away | 4.0% | 0.9% | [Doughty et al.](https://arxiv.org/html/2312.03173v1) |
| Factual inaccuracy | 6% | 4% | [Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/) |
| Inappropriate difficulty | 14% | 1% | [Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/) |
| Duplicates | 14% | 7% | [Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/) |
| Irrelevant to the course | 6% | 0% | [Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/) |

Older GPT-3.5 studies reported error rates of 16–37% or worse ([Postgrad Med J review](https://academic.oup.com/pmj/article/100/1189/858/7688383)). Those figures should not be used as a baseline for current models. A realistic planning figure for a current pipeline is **75–90% of items usable as-is or after light edits, about 5% with a substantive key or factual error, and another 5–15% with structural flaws**. That figure is synthesised across studies, not measured on ProfPilot's setup. No study has tested the exact combination ProfPilot uses: retrieval grounding, slide images and an automated review pass.

**Distractors are the weakest component.** Distractors are the wrong options in a multiple-choice question. LLM distractors are usually valid (clearly wrong and on topic) but less plausible than human ones. In a math study, experts rated LLM distractors 2.68 out of 5 for "would a real student pick this?" against 3.72 for human distractors ([Feng et al.](https://arxiv.org/html/2404.02124v1)). In another, teachers judged only about **37% of LLM-generated misconception–distractor–feedback sets valid**, against 70% of stems and keys ([HEDGE](https://arxiv.org/html/2405.00864v1)).

The techniques with evidence behind them are modest, and they come mostly from K-12 math:

- pick the most similar existing questions as examples;
- base each distractor on a named misconception;
- over-generate distractors and rank them with real student choice data ([Scarlatos et al.](https://aclanthology.org/2024.bea-1.19.pdf)).

ProfPilot's prompts already tell the writer to build distractors from misconceptions listed in its per-lecture knowledge maps. That is the right design. The next step up needs real per-option selection rates, which only come from students sitting the exams.

**Bloom's-level targeting works for lower levels and slips at higher ones.** When told the level explicitly, GPT-4 hit it 88% of the time in an expert-rated study, but most models struggled to produce good "Apply" and "Create" questions ([Scaria et al.](https://aclanthology.org/2024.bea-1.1.pdf)). Without explicit targeting, items skew heavily toward recall. In one emergency-medicine study, 84 of 100 AI items sat at Remember or Understand, against 56 of 100 for humans ([Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/)).

Per-question level planning, with question types and examples matched to the level, is the setup with the best results. In the Python study it gave *fewer* level mismatches than human items (12.0% against 20.5%) ([Doughty et al.](https://arxiv.org/html/2312.03173v1)). ProfPilot already plans a level per question, and its reviewer independently re-judges the level instead of trusting the label. Both are worth keeping. Expect about 10–25% drift at Apply and above, and report adherence per level, not as one overall number.

**Difficulty control is the weakest claim in the whole area.** In a 2026 study of 311 deployed LLM questions answered 7,888 times, the LLM's Easy/Medium/Hard labels correlated **ρ=0.06** with how students actually did. The labels tracked the Bloom's level they were generated with (ρ=0.90), not real difficulty ([arXiv 2609.27063](https://arxiv.org/abs/2609.27063v1)).

Across studies, AI items come out easier. **About 60% of students answered AI items correctly, against 39% for AP items**, even after the researchers kept the hardest AI items ([Isley et al.](https://arxiv.org/html/2508.08314)). One emergency-medicine study found the opposite direction, which shows the effect depends on setting ([Research Square](https://www.researchsquare.com/article/rs-6319788/v1)).

ProfPilot's five-dimension difficulty rubric is thoughtful, and so is its rule to push borderline misconception items into the higher band. Neither has been tested against real students. Difficulty in the plan should be presented to professors as an estimate.

**Grounding in course material is justified more by scope than by correctness.** No controlled university study compares grounded and ungrounded exam generation on correctness. The case for grounding is relevance: the one study without course grounding had 6% irrelevant items ([Law et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806894/)). The best field result also grounded both its writer and its judge in course material, and its judge rejected concepts not found in that material ([Isley et al.](https://arxiv.org/html/2508.08314)).

Two risks are documented:

- Questions can fix on incidental surface details of the slides, such as variable names ([arXiv 2412.04185](https://arxiv.org/pdf/2412.04185)).
- Adding context can *increase* hallucination when the retrieved context is insufficient. Google Research found that whether the context is sufficient matters more than whether it is relevant ([Google Research](https://research.google/blog/deeper-insights-into-retrieval-augmented-generation-the-role-of-sufficient-context/)).

Evidence on generating questions from slide images is preliminary. A radiology study found image-based o3 items at least on par with faculty items ([J Imaging Inform Med 2026](https://link.springer.com/article/10.1007/s10278-026-02225-2)).

**Answer-key correctness is the single most important property, and rubric correctness is nearly unstudied.** For multiple-choice questions written by current models, key or factual errors run about 1–6%, and "more than one correct option" adds roughly another 5%. The best field study removed every question where its judge's answer disagreed with the key, but did not report how many were removed ([Isley et al.](https://arxiv.org/html/2508.08314)). No study was found that measures error rates in LLM-written rubrics or model answers for open-ended university questions. ProfPilot's short-answer and essay keys are therefore the least-evidenced part of the product.

## Independent solving raises key accuracy; self-critique does not

The clearest finding in the generation-technique literature is that **a model checking its own reasoning without outside feedback does not reliably improve, and often gets worse**.

In "LLMs Cannot Self-Correct Reasoning Yet", GPT-4's math accuracy fell from **95.5% to 91.5% to 89.0%** over two rounds of "review and fix your answer". GPT-3.5 on a commonsense benchmark collapsed from 75.8% to 38.1% as it talked itself out of correct answers. Gains appeared only when an oracle (a source of the true answers) told the model when to stop ([Huang et al.](https://arxiv.org/html/2310.01798)). A critical survey reached the same verdict: self-correction works when reliable external feedback exists, such as tool results, retrieval or tests, and not otherwise ([Kamoi et al.](https://arxiv.org/abs/2406.01297)).

Self-refinement does help with preference-like qualities such as clarity, style and following constraints ([Self-Refine](https://arxiv.org/abs/2303.17651)). So it fits wording fixes, not key fixes. These studies used GPT-3.5/4-era models, and no one has re-tested the finding on today's reasoning models. That is a real uncertainty, but nothing suggests the risk has gone away.

What does work is verification that is genuinely independent of the draft:

- **Chain-of-Verification.** The key rule is that the checking questions "should not attend to the original baseline response", or the model repeats its own mistakes. Facts checked one at a time were about **70% correct, against about 17% when embedded in a long draft**. Precision on one list-question task rose from 0.17 to 0.36 ([Dhuliawala et al.](https://arxiv.org/html/2309.11495v2)).
- **Reference-guided judging.** On math, a judge using the default prompt failed 70% of the time. A judge that first solved the problem, or was given the reference answer, failed 15% of the time ([Zheng et al.](https://arxiv.org/html/2306.05685v4)).
- **Self-consistency.** Sampling several solutions and taking the majority answer raised math accuracy by up to 17.9 points ([Wang et al.](https://arxiv.org/abs/2203.11171)).
- **Debate is not better than voting.** With 6 responses each, voting scored 85.3 against 83.2 for multi-agent debate ([Huang et al.](https://arxiv.org/html/2310.01798)). A NeurIPS 2025 analysis attributes most of debate's reported gains to the voting step inside it ([Choi et al.](https://arxiv.org/abs/2508.17536v1)).

ProfPilot's one independent reviewer is therefore close to the efficient design. If more assurance is wanted, add extra independent votes on disputed items rather than debate rounds.

**For numeric and programming questions, computing the key in code is the strongest check.** In MATHWELL, which generates word problems with Python solutions, about three-quarters of problems with executable code met solvability, accuracy and appropriateness together ([MATHWELL](https://arxiv.org/html/2402.15861v4)). Running code proves the program runs, not that it models the problem correctly ([arXiv 2609.00062](https://arxiv.org/pdf/2609.00062)). It should therefore be paired with an independent solve, not used in place of one.

Several other techniques are already well handled by ProfPilot, and the evidence says to keep them.

**Plan first, then write.** A planning stage mainly improves coverage and alignment, not per-item correctness, and errors in the plan carry into the questions ([PFQS](https://aclanthology.org/2024.findings-acl.280.pdf); [arXiv 2211.12835](https://arxiv.org/pdf/2211.12835)). ProfPilot has the professor approve the spec and edit the plan, which is the cheapest way to catch plan errors.

**Structured outputs with reasoning models.** Older models lost a lot of accuracy under strict JSON schemas: GPT-3.5 fell from 76% to 49% on math, because it wrote the answer field before reasoning ([Let Me Speak Freely?](https://arxiv.org/html/2408.02442v3)). Recent closed models show little of this "format tax", and reasoning before formatting recovers most of the loss ([The Format Tax](https://arxiv.org/abs/2604.03616)). ProfPilot's reasoning models think in hidden tokens before writing JSON, which is that protected case. One free improvement for any lower-effort call: put solution fields before answer fields, and the reviewer's own solution before its verdict.

**Previous exams as style examples.** Example questions are the main lever for matching style. The field study used good *and* bad examples ([Isley et al.](https://arxiv.org/html/2508.08314)). The risks are copying and lower topical diversity ([EMNLP 2025 Findings](https://aclanthology.org/2025.findings-emnlp.452.pdf)). OpenAI advises trying zero-shot prompting first with reasoning models, and using examples only if they closely match the instructions ([OpenAI reasoning best practices](https://developers.openai.com/api/docs/guides/reasoning-best-practices)). ProfPilot already tells the writer not to copy previous exams. What it lacks is a check that enforces this (see below).

**Diversity and duplicates.** At low temperature, GPT-4 produced three distinct questions per objective in only 22 of 102 sets. At temperature 1.0 it did so in 68 of 102. Remember-level objectives produced the most duplicates (67% of sets) ([SIGCSE 2024](https://arxiv.org/html/2404.09366v1)). Reasoning models often fix temperature, so prompt-level diversity instructions and deduplication by meaning carry the load. ProfPilot's duplicate check compares characters (`difflib` on the first 400 characters, threshold 0.85). That misses paraphrases, which n-gram (word-overlap) methods are known to miss ([arXiv 2602.13103](https://arxiv.org/pdf/2602.13103)).

**Alternate versions.** The test-design literature separates two kinds of change. "Isomorphs" change only incidental details (numbers, names, context) and should keep the same difficulty. "Variants" change what drives difficulty. Even a careful pipeline built on tools and a panel of solver models kept difficulty statistically equivalent in **73%** of item banks ([arXiv 2602.05114](https://arxiv.org/abs/2602.05114)). Equivalence has to be checked, not assumed. ProfPilot writes each version's keys by solving that version's wording, which avoids the classic error of changing numbers without recomputing the key.

**Retrieval quality.** Three upgrades cut top-20 retrieval failures from 5.7% to 1.9% (−67%): adding context to chunks before embedding them, hybrid keyword-plus-embedding search, and reranking. For material under about 200k tokens, putting everything in a cached prompt is a valid alternative to retrieval ([Anthropic](https://www.anthropic.com/engineering/contextual-retrieval)). This is worth testing only once there is an evaluation set to show whether missed excerpts actually cause bad items.

Against this evidence, the code shows four places where ProfPilot's verification departs from the best-supported pattern:

1. **The reviewer is not blind.** `exam_review.py` sends "THE EXAM TO REVIEW (with answer keys)". It asks the model to solve first, but the key is in view, which is exactly the anchoring Chain-of-Verification warns against.
2. **One long call.** The reviewer checks every question in every version in a single call with up to 40,000 output tokens. The evidence (70% against 17% accuracy for facts checked alone against facts inside a long draft) favours solving each question, or a small group, separately.
3. **Unconfirmed key fixes.** The reviewer can auto-apply `correct_answer_key` fixes on its own say-so, which risks the Huang et al. failure of flipping a correct key to a wrong one.
4. **The writer's answer is thrown away.** Draft questions (`QuestionDraft`) carry no intended answer, and keys are written later by a separate call that solves from scratch. That separation is good, but it wastes a free check: if the writer recorded its intended answer, any disagreement with the key-writer's independent solve would flag a suspect item at almost no cost.

The reviewer prompt also never explicitly asks it to test every option for a second defensible answer, the most common AI-specific flaw in the table above.

## An unmeasured reviewer is a guess: how to evaluate generated questions

Evaluation research gives one blunt message. **LLM judges are good at surface flaws and poor at the semantic flaws that matter most**, and headline accuracy figures hide this.

The standard human rubric for multiple-choice questions is a 19-item list of item-writing flaws. It covers ambiguity, implausible distractors, "longest option is correct", "all/none of the above", grammatical cues, multiple correct answers, negative wording and more. An item with two or more flaws counts as "unacceptable". Agreement between expert raters is measured with kappa, a score from 0 (chance) to 1 (perfect). Kappa is near 1.0 for surface flaws but only about **0.66–0.70 for ambiguity and logical cues** ([Moore et al.](https://arxiv.org/pdf/2307.08161)).

The rubric does not cover key correctness, alignment with the learning objective, coverage or difficulty, and those are much harder to agree on. On learning-objective alignment, LLM judges agreed with experts only weakly, with correlation scores of 0.12–0.38 on a 0-to-1 scale ([Moore & Diana review](https://arxiv.org/pdf/2610.04267)).

Against those rubrics, automated reviewers have clear blind spots:

- **Simple rules beat GPT-4.** Rule-based checks found 91% of human-identified flaws, against 79% for GPT-4 ([Moore et al.](https://arxiv.org/pdf/2307.08161)).
- **Headline accuracy misleads.** SAQUET, an automated quality-check toolkit, reports 94.13% accuracy, but a classifier that always says "no flaw" would score 93.09% on the same data. Its scores (F1, 0 to 1) for "multiple correct answers" ranged from 0.00 to 0.46 ([Moore & Diana](https://aclanthology.org/2026.aimecon-wip.58.pdf)).
- **Uneven detection.** In a dental study, GPT-4 as reviewer caught **7 of 7 duplicates but 1 of 6 incorrect or missing answers** ([Moore & Diana review](https://arxiv.org/pdf/2610.04267)).
- **Fixes break other things.** LLM revision often introduces new flaws: 56–68% of revised items gained one in a benchmark-repair study ([Moore & Diana review](https://arxiv.org/pdf/2610.04267)).

The known judge biases also apply: GPT-4 changed its verdict when two answers were swapped in 35% of cases, and favoured its own outputs ([Zheng et al.](https://arxiv.org/html/2306.05685v4)). ProfPilot cannot use a judge from another model family while staying OpenAI-only. That makes measuring the judge against human labels more important, not less.

**Blind-solve disagreement is a good triage flag but a poor gate.** When two models agreed on an answer that contradicted the key, that flagged a real problem with **specificity 92.9% but sensitivity only 35.3%** ([Moore & Diana review](https://arxiv.org/pdf/2610.04267), summarising Gérard et al.). In plain terms, the alarm rarely fires without cause, but it misses about two-thirds of the defects. It belongs alongside rule checks and human spot checks, not as the only test.

Reference-overlap metrics such as BLEU and ROUGE, and 13 other automatic question-generation metrics, **correlate poorly with human ratings on every dimension tested**, including answerability ([QGEval](https://arxiv.org/html/2406.05707v2)). ProfPilot should not adopt them.

**Predicting difficulty before students see an item is only roughly possible.** The best system in a 2024 shared task on medical licensing items reached ρ=0.25 and barely beat a predictor that always guessed the average ([Xiong et al.](https://arxiv.org/pdf/2610.38402)). Asking a model "what percent will get this right?" gives correlations around zero, with GPT-4o at 0.01–0.15. Simulating a class of 300 role-played students per item and fitting a test-scoring model (IRT) reached r≈0.7–0.8 on school math, but only with specific open models ([Acquaye et al.](https://arxiv.org/html/2601.09953v2)).

The cheapest useful signal is **pairwise comparison**: ask a judge which of two items is harder, then combine the answers into a ranking (the Bradley–Terry method). This reached ρ≈0.42–0.44 on medical licensing items ([Xiong et al.](https://arxiv.org/pdf/2610.38402)). It can confirm that items planned as "hard" rank above those planned as "easy". It cannot replace real data. Simulated classes cost 50–300 calls per item, and evidence on transfer to university lecture content is lacking, so they are not worth it for ProfPilot now.

**Real student results are the ground truth, and class-sized samples are enough for the basics.** Classical item analysis needs three numbers:

- the difficulty index: the share correct, acceptable roughly between 0.4 and 0.8;
- the point-biserial correlation between getting the item right and the total score: acceptable at 0.2 or above, and a negative value often means a wrong key;
- the share choosing each distractor: an option chosen by under 5% of students is "non-functional" ([Perspectives on Medical Education](https://link.springer.com/article/10.1007/s40037-015-0212-x)).

A distractor chosen more by strong students than weak ones signals a second correct answer ([Penn State guide](https://www.schreyerinstitute.psu.edu/pdf/GuideToItemAnalysis.pdf)). These work at class sizes. The simplest scoring model (Rasch) gives usable estimates from about 30–100 students ([Rasch Measurement Transactions](https://www.rasch.org/rmt/rmt74m.htm)), while the more complex models need hundreds to thousands.

No published standard exists for a small team's evaluation set. The review literature supports a layered design:

- a frozen "golden" set of decks and specs, re-run on every prompt or model change;
- cheap automatic checks;
- an LLM judge whose recall and precision per criterion have been measured against human labels;
- periodic expert review that includes *unflagged* items, to estimate what the checks miss;
- real item statistics when available.

The review also asks for results per criterion with counts of positive cases, not overall accuracy ([Moore & Diana review](https://arxiv.org/pdf/2610.04267)).

A concrete version for ProfPilot is 8–12 real lecture decks across 3–5 disciplines, at least one with previous exams, and 2–3 specs each. That gives about 200–400 items per run. One or two subject experts label 150–300 items once against the blocking criteria (key correct, answerable from the material, single best answer) plus the flaw checklist. About 50 items are double-labelled to measure agreement, and deliberately flawed items are added so each criterion has at least 10–20 positive cases.

The sizes are synthesised, not sourced. At about 300 items, a 5% defect rate carries roughly ±2.5 points of statistical noise, so only larger shifts count as regressions.

## A random marker in every prompt is switching off the 95% cache discount

OpenAI's prompt caching changes the economics of ProfPilot's parallel batches more than any choice of model. On GPT-5.6 and later models, cached reads cost **0.05× the input price on GPT-6.1 Sol** (ProfPilot's `gpt-6.1-sol`). Writing to the cache costs 1.25× for a 30-minute lifetime or 2.5× for 12 hours. A cache hit needs the whole prompt prefix to match exactly, with at least 1,024 tokens. The prefix includes the model, the output schema and the reasoning-effort setting, so changing any of them starts a new cache ([OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)).

Working through that arithmetic: if ten question batches share one prefix and only the first pays the write premium, they pay about 1.25 + 9 × 0.05 = **1.7× the prefix's input cost instead of 10×, roughly 83% off** that shared portion.

**ProfPilot cannot get this today.** `DataFramer` creates a new `secrets.token_hex(6)` marker for every call. `preamble()` puts the marker rules third in the system instructions, after `ROLE` and `AUTHORITY`, which together come to roughly 200 tokens, well under the 1,024-token minimum. `_write_batch` builds a new framer for every batch. Every call's instructions therefore differ after about 200 tokens, and no two calls can share a cache entry.

If misses on these models are billed as cache writes, as the caching guide implies, ProfPilot may currently be paying a **25% premium on input for a cache it never reads**. That should be confirmed by logging `cached_tokens`.

The fix keeps the security property. Create one framer per generation job, so the marker stays unguessable to document authors but is shared by all batches in the job. Then:

- keep instructions, course context, the spec and the plan byte-identical at the start of each batch prompt;
- leave the per-batch excerpts, the "already written" list and the images at the end, where they already are;
- remember that "high"-effort and normal batches form two separate cache groups;
- optionally, send the first batch of each group a few seconds ahead so the others find a cache that has already been written.

**Slide images are probably over-sized.** Pages are rendered up to 2048 px a side (`page_image_side`) and sent at `detail: "high"`, up to 12 per writer batch and 16 per review. OpenAI's vision guide counts tokens in 32-pixel squares (patches). On the gpt-5.x formula, a 2048×1152 slide is about 2,300 patches, or roughly 2,800 tokens. A 1024×576 render is about 690 tokens ([OpenAI images & vision](https://developers.openai.com/api/docs/guides/images-vision)). The multiplier for gpt-6.1-sol was not confirmed, so treat the 4× ratio as an estimate. The guide also warns that `low` detail is not always cheaper.

Shrinking images sent to the writer and reviewer (not the one-time figure reading) could cut image tokens by about three-quarters. It needs a legibility test on formula-heavy decks first.

**Reasoning tokens are invisible in ProfPilot's logs.** Reasoning tokens are billed as output: $10 per million on GPT-6.1 Sol, five times its input price ([OpenAI pricing](https://developers.openai.com/api/docs/pricing); [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning)). `Usage` in `openai_service.py` records only total input and output tokens per job. It does not record model, cached tokens, reasoning tokens, image count or per-call step. Without these, nobody can tell whether "high" effort on hard batches is worth what it costs, or whether a caching fix worked.

ProfPilot already sets effort per step and caps `max_output_tokens`, which is right. The missing piece is per-call accounting multiplied by a dated price table, giving cost per exam and per lecture ingest.

**Asynchronous pricing fits evaluation runs, not interactive generation.** The Batch API is 50% off with a 24-hour window. Background mode is 30% off within 2 hours and 40% off within 8 hours, but its beta covers GPT-6.2 Astra/Sol, GPT-6.1 Terra and GPT-6 Luna, not GPT-6.1 Sol. Flex is being wound down ([Batch](https://developers.openai.com/api/docs/guides/batch); [Background](https://developers.openai.com/api/docs/guides/background); [Flex](https://developers.openai.com/api/docs/guides/flex-processing)). Golden-set regression runs and non-urgent re-reads of lectures with the Luna model are the natural candidates.

**Routing to cheaper models has strong benchmark evidence but none for question generation.** These approaches send easy work to a cheap model and hard work to a strong one, sometimes escalating only when cheap answers disagree:

- A learned cascade (FrugalGPT) matched GPT-4 at up to 98% lower cost ([arXiv 2305.05176](https://arxiv.org/abs/2305.05176)).
- Escalating to the strong model only when cheap samples disagree matched it at 40% of the cost ([arXiv 2310.03094](https://arxiv.org/abs/2310.03094)).
- Trained routers needed about 1,500 in-domain labels before they beat random routing on knowledge-heavy tasks ([RouteLLM](https://lmsys.org/blog/2024-07-01-routellm/)).

All of this comes from tasks with automatically checkable answers. ProfPilot already routes by step (Luna for routine reading, effort by difficulty). Moving easy and medium question batches to `gpt-6.1-terra` at half Sol's price, with review-triggered regeneration on Sol, is plausible. It should only be tried once the golden set can show it does not hurt quality.

The evidence argues against four tempting options:

- **Fine-tuning:** OpenAI fine-tuning "is closed to new users", and fine-tuned inference costs about twice the base model.
- **Semantic caching of whole responses:** its 20–70% hit rates come from repetitive Q&A ([arXiv 2411.05276](https://arxiv.org/html/2411.05276v3)), while exams must be new.
- **Prompt compression:** up to 20× compression reported ([LLMLingua](https://arxiv.org/abs/2310.05736)), but it adds a model and saves little once shared context costs 0.05× through the cache.
- **Multi-agent debate:** it costs more than voting and is no better.

The "lecture knowledge" design of extracting concepts once and reusing them is supported on both quality and cost. A concept-driven pipeline tested depth of understanding 1.5–6.5× better than direct whole-document prompting, and its advantage grew with document length ([Savaal](https://arxiv.org/abs/2502.12477)).

## Fourteen changes ranked by value per unit of effort

The table orders changes by how much they buy per unit of effort, with the strength of the evidence and a rough cost for each. "Strong" means controlled studies or vendor documentation of the mechanism. "Moderate" means relevant studies in nearby settings. "Weak" means extrapolation or benchmark-only evidence. Engineering costs are estimates for a small team. Token costs are directional, because there is no per-exam cost baseline yet.

| # | Change | What it fixes | Evidence | Rough cost |
|---|---|---|---|---|
| 1 | Log, per call, the step, model, effort, input, cached, reasoning and output tokens, and image count; multiply by a dated price table to get cost per exam | Cost decisions are blind; caching and effort can't be verified | Strong (usage fields are documented) | ~1 day |
| 2 | One `DataFramer` per job; stable prompt prefix first; warm each effort group | Prompt cache can never hit across batches | Strong on mechanism; savings estimated (~80% off the shared prefix) | Hours to 1 day |
| 3 | Golden set (8–12 decks, ~25 specs) plus 150–300 expert-labelled items; measure the reviewer's recall per criterion | No way to tell whether any change helps or hurts | Moderate (review recommendations; no standard for question generation) | 2–4 expert-days + 2–3 engineering days; runs likely tens of dollars (unsourced) |
| 4 | Blind, per-question key check: solver sees the question and excerpts, never the key; evaluates every option for a second defensible answer | Keys reviewed while visible; "multiple correct" is the top AI flaw | Moderate–strong (CoVe, reference-guided judging, blind-solve triage data; no direct exam-key study) | ~1 extra Sol call per question, cheap once cached; 2–3 days |
| 5 | Apply a reviewer's key change only when a second independent solve agrees (2 of 3); otherwise flag it to the professor | Auto-fixes can flip correct keys | Strong for the failure (Huang, Kamoi); moderate for voting as the fix | Extra calls on disputed items only; ~1 day |
| 6 | Writer records its intended answer (hidden); compare with the key-writer's independent solve | Free disagreement signal thrown away | Weak–moderate (inferred from the independent-solve literature) | Near-zero tokens; ~1 day |
| 7 | Rule checks in code: longest option is the key, spread of key positions, option-length balance, all/none of the above, absolute terms, negative stems | Surface flaws LLMs miss | Strong (rules 91% vs GPT-4 79%) | 1–2 days; no tokens |
| 8 | Duplicate check by meaning (embeddings) within an exam, across versions, and against previous exams | Paraphrased duplicates; copying from old exams | Moderate; no published thresholds, so calibrate on the golden set | ~1 day; fractions of a cent per exam |
| 9 | Downscale slide images sent to writer and reviewer to ~1024–1536 px after a legibility test | ~2,800 tokens per slide image | Strong on the token formula; legibility untested | Hours, plus a golden-set check |
| 10 | Treat difficulty as an estimate in the UI; add one pairwise "which is harder" ranking per exam; tilt generation harder | Labels don't predict real difficulty; items run easy | Strong that labels fail (ρ=0.06); moderate for pairwise (ρ≈0.42) | 1 call per exam; 2–3 days |
| 11 | Compute keys in a sandbox for numeric and CS questions, cross-checked by the blind solve | Arithmetic and code-output key errors | Moderate (execution ≠ correct modelling of the problem) | 1–2 weeks including sandbox security |
| 12 | Run golden-set evaluations and non-urgent Luna re-reads through Batch/Background | Full-price evaluation runs | Strong (vendor pricing) | 2–3 days; 40–50% off those runs |
| 13 | Optional import of student results (share correct, point-biserial, distractor rates) | No ground truth on difficulty or distractor function | Strong (standard psychometrics) | Weeks; needs consent and LMS export formats |
| 14 | Try `gpt-6.1-terra` for easy/medium batches, regenerating on Sol when the review flags an item | Paying Sol prices for routine items | Weak for question generation (benchmark-only cascades) | Only after #3 exists |

Items 1 and 2 come first because they are cheap and every later cost decision depends on them. Item 3 comes next because without it, items 4–14 cannot be shown to help. Items 4 to 7 attack the highest-stakes failure, a wrong or double key, with the best-supported methods.

For open-ended questions, a low-cost addition to item 4 is to test each generated rubric by grading three synthetic answers: one strong, one partial, and one built on a common misconception. Then check that the scores come out in that order. This is inferred from studies of LLM grading, not validated for rubric generation, so treat it as an experiment.

The evidence says to keep, not rework, these parts of ProfPilot:

- the professor-approved spec and editable per-question plan;
- per-question Bloom's levels, with the reviewer re-judging levels instead of trusting labels;
- retrieval plus slide images plus page citations on every question;
- concept maps built once per lecture and cached by content hash;
- the style profile with task counts computed in code;
- misconception-based distractors;
- keys written by a separate call that solves first;
- a single independent reviewer instead of a debate;
- structured outputs on reasoning models;
- effort set per step;
- the professor's final review, which every study in this literature still recommends.

## Built in December 2026: items 2, 6, 8 and 9

**Item 2, one marker per assessment.** The marker code is now an HMAC of the assessment's id under a secret held only by the server process. Every request about one assessment (interpretation, planning, writing, variants, keys, revisions, review) carries the same code, so their shared prefix can be cached. Each kind of request also sends a `prompt_cache_key` derived from the code. The marker stays unguessable to anyone writing a file. Each server process has its own secret, so a restart starts a new cache.

The interpreter's prompt now puts the course material first and the professor's request after it, so a changed request still reuses the material's cache.

**Item 9, smaller and fewer slide images.** The legibility test was run on five real lecture decks: a 289-word table, a dynamic-programming grid and Beamer formulas all stay readable at 1280 px.

Each slide is now rendered to fit 1280 px on its longer side, about 1,100 tokens. Before, it was thumbnailed from a 2× render to at most 2048 px, about 2,800 tokens. Beamer slides now render sharper than before (they used to come out at 726 px).

A slide is sent as an image only when its words can't carry it. That means one of these:

- it has pictures;
- it has almost no words;
- its words contain mathematical characters, whose superscripts and fractions extraction loses;
- it draws noticeably more shapes and images than the deck's plain pages, as a table or diagram does.

On the five decks, this sent images for 7 of 75 slides (an R lecture), 8 of 20 (chemistry) and 13 of 31 (algorithms). It sent 56 of 62 for a JavaScript deck full of screenshots, and 9 of 10 for a formula deck. A skipped slide's words were checked against its render and capture it fully.

**Item 6, the writer's intended answer.** Writers of questions without keys record the choice they meant as correct. It is stored as that choice's text in `exam_questions.intended_answer`, so it survives the reordering of choices and stops matching when the professor rewrites the choice. A professor's rewording clears it.

When the key is written later, a key that the writer or the cheap first solve disagrees with is solved again, blind, by the reasoning model. It is noted for the professor when that solve disagrees as well. The intended answer is never sent to the page.

**Item 8, duplicates and copies by meaning.** A threshold was calibrated on 52 real questions from five exams, embedded with `text-embedding-3-small`:

| Pair | Cosine |
|---|---|
| Different questions within one exam (280 pairs) | up to 0.825 |
| Rewordings of one question | 0.73–0.85 |
| Real copies across exams (the same task reused) | 0.77–0.88 |
| A/B variants of one question | median 0.97 |

The bands overlap, so the published 0.80–0.88 range would miss most rewordings and still flag different questions. No threshold can decide alone. The quality check therefore embeds the exam's questions and the course's previous exam questions, from uploaded exams and from ProfPilot's other assessments, and passes every pair at 0.72 or above to the reviewer. The reviewer reports a pair as duplication only when it is the same question. This costs fractions of a cent per review. A failed embedding never stops the review.

## Built in December 2026: difficulty checked against evidence, and distractor errors

These are items 6, 7 and 8 of the published review's roadmap. Its item 5, the golden set, needs a subject expert's labels and is not built yet.

**Predicted against actual difficulty.** When ProfPilot records an exam it wrote among the course's rated exams, it also stores the level it expected for each question in `rated_questions.predicted_difficulty`. Entering how students did no longer erases that level, and clearing a result brings it back. Once one such question has results, the Sources page shows a per-course table of expected against actual levels, with a count of how often they matched and which way they missed. Each rated question also says what ProfPilot expected. This is the first real measure of whether ProfPilot's easy, medium and hard can be trusted.

**Difficulty by comparison.** The quality check now compares each question with up to 12 of the course's rated questions, as many as four per level. It asks the light model one question per pair: is the new question harder, easier or about the same? Neither side's level or results are shown. Code then places the question on the course's scale:

- below the shares of the rated questions it is harder than;
- above the shares of those it is easier than;
- at the share of one it is about as hard as.

The placement that contradicts the fewest judgements wins. When every placement contradicts more than a third of them, the question is not placed.

A question placed wholly on one side of its planned level is reported as a difficulty warning; nothing is changed. Rated questions the professor gave only a level count at that level's typical share. The assessment's own exam is never a reference. The check needs at least three rated questions and costs one short light-model request per question. A failed comparison leaves that question unchecked.

**The error behind each wrong choice.** Writers of questions without keys now name, for each wrong choice, the misconception or slip that leads a student to it. This applies to the question writer, the variant writer and the reviser. A wrong choice without an error is sent back as weak. The errors are stored by choice text in `exam_questions.choice_errors`, so they follow a choice through reordering and lapse when the professor rewrites it. The professor sees them under each choice whenever answers are shown. They are never sent to the key writer or the blind solver, whose independence they would spoil. Counting which choices students actually pick on rated exams, the second half of this item, needs a way to enter per-choice counts and is not built yet.

## Conclusion

The research reframes what limits ProfPilot. Model capability no longer does: current models already produce items whose discrimination matches standardised tests. The limits are verification and measurement. The failures that remain are semantic: a second defensible answer, a wrong key, a difficulty label with no link to real student results. Those are exactly the failures LLM self-review catches worst. ProfPilot's quality ceiling is therefore set by how *independent* its checks are, not by how strong its writer is. A blind per-question solve, a small vote on disputed items, and plain rule checks will likely do more than moving to a larger model. That is an inference, and the golden set should confirm it.

The cost picture points the same way. The biggest saving available is a prompt-structure fix, not a cheaper model, and it can only be confirmed with per-call accounting that does not exist yet. Two cheap moves come first: about a day of telemetry, and a cache fix that takes hours. After that, a few hundred expert-labelled items turn every later decision, from image size to model tier to difficulty labels, from a guess into a measurement. Real student item statistics, collected with consent, are the only long-term answer on difficulty and distractor quality. Planning their collection now is worth more than any difficulty predictor on offer.
