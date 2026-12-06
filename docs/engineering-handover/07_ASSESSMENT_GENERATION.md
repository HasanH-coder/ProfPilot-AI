# Assessment generation and editing execution paths

**Verified baseline:** `d4d0ef3`. Distinguish three objects: saved setup, approved ExamSpec, and question-level ExamPlan. `plan` route reviews the brief/spec; `question-plan` route reviews individual planned questions. They are not interchangeable.

## Main professor flow

```mermaid
sequenceDiagram
  participant UI as Professor UI
  participant API as FastAPI
  participant DB as Supabase
  participant AI as OpenAI
  UI->>DB: Save draft and selected source ids through Server Actions
  UI->>API: POST interpretation
  API-->>UI: 202 ai_runs id
  API->>DB: Load owned setup, sources, preferences
  API->>AI: Interpret prepared evidence into brief and ExamSpec
  API->>DB: Save envelope, fingerprint, draft status
  UI->>API: Start question plan while brief is reviewed
  API->>AI: Plan sections then question slots
  API->>DB: Persist completed plan objects progressively
  UI->>API: Approve interpretation and write/finish slots
  API->>AI: DraftBatch without keys, selected slide images and excerpts
  API->>DB: Save primary questions as each batch completes
  API-->>UI: Primary exam ready; versions may follow
  UI->>API: Generate missing answer keys on request
  API->>AI: Solve saved wording and validate keys
  API->>DB: Conditional key saves
  UI->>API: Optional review, edit, finalize and export
```

## Data transformations and sources of truth

| Stage | Representation | Enforced constraints |
|---|---|---|
| Form | FormValues -> AssessmentDraft (camelCase) | Frontend shared validation; server action revalidates |
| Saved setup | `exam_projects` snake_case columns | RLS, FK, positive/range/total constraints; app limits stronger than some SQL limits |
| Interpretation | `{version:1,spec,inputs,model,generated_at}` + enhanced_prompt | Setup fingerprint and doc ids; explicit settings re-applied after AI |
| Approval | spec_status and spec_approved_at | Rejected when stale_reasons finds changes |
| Plan state | `exam_spec.question_plan`: plan, exam_id, outdated, status, run_id, touched | Per-process lock, current-brief check, allowed references and structural plan validation |
| Generated exam | `exams.spec_snapshot`, enhanced_prompt_snapshot, plan, mode/status | One exam per project; versions/sections; current requirements also reloaded later |
| Question | DraftBatch -> draft_to_content -> content_to_row | Empty key fields for planned writer; validated structure and stable source provenance |
| Versions | VariantDraftBatch -> same slot_id, different version_id | Same type/points/difficulty/Bloom; numeric equality checked, semantic equivalence judged by AI |
| Keys | AnswerKeyBatch -> key_values | Labels/order/choice ids/rubric sums; CAS on question timestamp |
| Export | FullExam -> selected safe fields -> ReportLab PDF or ZIP | Readiness checks, version selection, confirmation rules |

Evidence: [backend/app/services/prompt_interpreter.py · interpret](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/prompt_interpreter.py#L86-L88), [backend/app/services/question_plan.py · PlanState](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/question_plan.py#L73-L118), [backend/app/services/exam_generation.py · ExamGenerationService](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_generation.py#L963-L1332), [backend/app/services/exam_store.py · draft_to_content](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_store.py#L91-L118), [backend/app/services/answer_keys.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/answer_keys.py#L1-L254).

## Interpretation and staleness

`PromptInterpreterService._interpret` processes pending documents (failed files are not automatically retried), prepares unsettled course sources, ensures PDF page words, derives hash-cached previous-exam style, gathers preferences and hybrid excerpts, then sends structured interpretation. A complex request (>3 ready course docs, prompt >800 chars, or prior style) uses high effort; otherwise medium. The returned setup is re-applied deterministically to stop the model changing explicit duration, versions, chosen mark splits and Bloom presets/custom values.

The envelope records fingerprint, source documents/signatures, failed ids, style/preference usage and excerpt labels. If setup or document ids changed during the call it saves stale. SQL triggers also mark draft/approved specs stale when setup fields or direct/linked document membership changes. `stale_reasons` compares fingerprint and membership/readiness, not full equality of every stored digest/name/derived profile. Sources are intended immutable; out-of-band metadata changes are a separate risk.

Editing enhanced_prompt removes the question plan, returns draft approval state, but leaves structured ExamSpec in the envelope. A changed prose duration/count can therefore contradict the structured spec. Documented as F06; do not silently treat edited prose as a regenerated spec.

## Planning and progressive UI

`ExamPlanningService._planning_input` combines common binding spec/brief/preferences/style, every PDF slide's words (320k character target), all current lecture topic inventory, and spread samples for files without stored slides. Plan validation separates hard structural failures from soft target misses. Hard: sections, sequential numbers, valid section/figure/topic/page ids, MCQ/Create incompatibility and section text unsuitable for students. Soft: mark distributions (6 percentage-point tolerance), duration, question count, total points, repeated targets, prior-exam task mix and front-heavy slide usage.

A structured-output repair handles hard invalidity; at most one extra soft-repair call is attempted, and a plan with warnings can survive. `fit_points` scales/rounds to whole/half marks, preserves fixed professor-touched slots; interleaving mixes topic/difficulty inside sections unless a requested order is detected. These are deterministic transformations, not extra model calls.

`PlanStream` extracts completed section/question objects from streamed JSON prefixes. Partial objects are validated as schemas but whole-plan business rules are not all known at that point. `PlanState.touched` protects manually edited/generated slots from later streamed updates and final repair. Plan locks are keyed by event loop/assessment and work within one process only. Completed sections appear before questions; GET question-plan exposes `planning`, `stopped`, `ready` states for polling.

## Writing one slot and finishing

`_start_writing` requires approved/current interpretation; full finish requires ready plan. A single planned question can be written while other planning continues. `prepare_exam` creates a `full`/`building` exam once, snapshots the spec and creates versions and sections. It replaces an unrelated existing exam only when replace=true; UI confirms. `write` clears the selected position across versions **before** generating the replacement. `finish` clears outdated positions, updates plan and status generating, then calls run_full. This ordering can lose previous saved questions on failure (F02).

`run_full` reuses an existing exam plan/positions. `_batches` balances bounded work with a nominal four-question batch size and configured maximum six calls. Each batch receives full plan targets/cases, selected slide images (max 12), relevant hybrid excerpts (max 10/18k chars) and full notes for cited topics. The writer uses DraftBatch/`keys=False` and medium/high effort based on type/difficulty. Validation enforces planned metadata, choices, source id membership, formula guards, length limits and near-duplicates against an initial snapshot of already-written prompts.

Questions are inserted with their planned positions, so concurrent completion does not reorder the exam. Concurrent batches do not have a complete view of each other's newly generated content. Primary questions are marked ready before other versions; full generation launches versioning with `review=False` and no automatic answer keys or quality review. Partial primary-generation failure saves completed rows and marks exam failed; resume fills missing positions. A process crash can leave status generating after the run becomes stale (F10).

## Interactive builder differences

Interactive creation creates empty versions/sections and status building. The tool loop's generate_next_question calls `generate_one`, which selects underrepresented types/difficulty/Bloom/topics unless professor overrides. It still requests **QuestionBatch with complete keys**, uses retrieval/topic notes but no slide-image attachment call, and inserts at next_position. Finishing starts variants and an independent review. This is a separate, active path; do not retrofit its behavior from full-generation comments.

## Editing, review, undo and keys

Manual edits merge only supplied fields, validate QuestionContent and relaxed manual question rules, save a pre-change revision and then update. A content-only edit keeps an existing key and flags needs_solution_review; a supplied key edit is checked structurally. AI revisions write RevisedDraft and retain old keys as stale, preserve stable planned refs, and save history. Approved questions reject ordinary edits/revisions/delete unless unlocked; current checks are susceptible to time-of-check/write races. Restore saves the current state as a revision before restoring the requested snapshot. It is not undo of deletion.

`AnswerKeyService` batches four, supplies saved wording/case, slides and retrieval, validates parts and rubric totals, and saves only if updated_at still matches. Existing keys use guarded change_question with compensation; missing keys use update_if_unchanged. A skipped changed question remains missing; bulk skip accounting can still report success (F11). Key notes about unanswerability are persisted in explanation, not a hard grading/answerability gate.

Independent review performs deterministic structure/duplicates/distribution/version/formula/leak checks and model solving. Allowed fixes are corrected key/solution/rubric, minimal wording, Bloom relabel. It skips approved/keyless-inappropriate fixes; rejects newly introduced problems/leaks and unsafe math rewrites; saves timestamp-guarded history/change. Ordinary edits do not invalidate saved passed review/finalization (F04).

## Readiness and export

`canExport` is false while generating or without primary questions; a failed/building exam with questions can be exported under the implemented warnings/confirmation policy. Uneven versions and failed generation are serious; warnings (including critical AI issues represented in one review warning) do not necessarily demand confirmation. Missing keys never block student export; answer-key/both export asks confirmation for missing/outdated keys. `finalize` checks canExport but not requiresConfirmation and does not lock content. Treat this as a permissive professor decision model, not strict certification.

Student PDF rendering reads question prompt/choices/parts/marks/figures, not key fields. AUB header is bundled and unconditional; title/course/duration are loaded from current record/spec. Multiple requested PDFs become a ZIP. Rich text/PDF behavior and limitations are detailed in [09](09_DOCUMENT_PROCESSING.md) and [15](15_PERFORMANCE_AND_RELIABILITY.md).
