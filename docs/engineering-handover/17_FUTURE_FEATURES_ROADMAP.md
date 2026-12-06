# Future features and integration roadmap

**Proposed**, except where existing reusable code is identified. Current executable scope is assessment authoring. Research and presentation generation are goals in the audit brief and reserved-package intent, not implemented features. Student grading is absent at this revision despite any outside descriptions of other branches or deployments.

## Stabilize the shared foundation first

1. Restore reproducible frontend CI; establish browser auth/setup/source/plan/export smoke coverage and real migration/RLS tests.
2. Preserve content during rewrite; atomic revision + compare-and-set, review invalidation and versioned approved context. See F02–F06.
3. Paginate source/exam reads; define persisted job claims, checkpoints, cancellation, recovery and token lifetime. Add scoped quotas and usage visibility before concurrent users/features expand.
4. Add evidence coverage and extraction tests, partial key outcome reporting and measured stage latency/token metrics.

These steps reduce repeated failure modes for new features; they do not require replacing Next.js/FastAPI/Supabase or introducing a general agent framework.

## Reuse and boundaries

| Capability | Reuse unchanged or with a narrow extension | Keep independent / missing |
|---|---|---|
| Auth/data access | get_db, JWT/JWKS checks, per-user Supabase adapter, RLS ownership pattern | New entities need explicit migrations, grants, RLS and parent ownership tests |
| Structured AI | OpenAIService.parse, schema validation, DataFramer, Usage, bounded gather | New schemas and prompts; exam-specific authority/rubric/difficulty prompts must not leak into research/slides |
| Conversation | run_tool_loop, function_tool/realtime_tools, ConversationLog/voice transport patterns | New domain executor and tool allowlist; exam_builder assumes exam/question ids |
| Evidence | Source upload, parsers, chunks/embeddings, stable document/page references, lecture profiles | Current context/selection joins tied to assessments; introduce explicit new workspace links, not fake exam_projects |
| Jobs | ai_runs/status/error vocabulary and polling UX | ai_runs requires assessment association/kinds; extend schema or add generic owned workspaces, then shared durable semantics |
| Output | Download API, error envelopes, math rendering/PDF patterns | PdfExportService serializes exams; python-pptx currently parses, not builds editable lecture decks |
| Preferences | Explicit professor notes and deterministic learned preference aggregation | Exam-finalization signals do not establish research or teaching style preferences |

Evidence: [backend/app/ai/openai_service.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/ai/openai_service.py#L1-L541), [backend/app/services/exam_builder.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_builder.py#L1-L462), [backend/app/services/document_retrieval.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/document_retrieval.py#L1-L224), [backend/app/services/lecture_knowledge.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/lecture_knowledge.py#L1-L1021), [backend/app/services/jobs.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/jobs.py#L1-L223), [frontend/src/components/ai/conversation-log.tsx](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/components/ai/conversation-log.tsx#L1-L143), [frontend/src/lib/realtime/use-realtime-call.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/realtime/use-realtime-call.ts#L1-L388).

## Research assistant: proposed staged design

Start with professor-selected course/research sources and a bounded research plan, evidence search and citation-backed synthesis. Store `research_projects`, selected-document links, conversations, evidence records and versioned outputs with professor ownership. Separate primary-source retrieval from interpretation: a valid citation id is not entailment. Each research claim should refer to a stable evidence record (document/page/quote provenance and, later, URL/fetch date), and clearly identify unresolved contradictions/gaps.

Logical modules: `services/research_context.py`, `services/research_planning.py`, `services/research_agent.py`, `schemas/research.py`, `api/research.py`, a new prompt module, and frontend `components/research` plus workspace routes. Names are suggestions. Preserve AI transport/database adapter contracts; move genuinely shared utilities only after two consumers exist. Do not subclass ExamGenerationService or reuse question tables for papers.

Initial tools: read_project_state, search_selected_evidence, inspect_evidence, propose_plan, draft_section, revise_section. Read-only external search, if later authorized, needs an actual provider integration, provenance store, URL/fetch restrictions, document-size bounds and tool-output framing. Current repo has no external scholarly search/citation resolver. Source uploads must not grant model-selected arbitrary network/file access. Writing/publishing/email actions need explicit product controls and idempotency. Professor reviews plan, claims and bibliography before export. Test fabricated citations, prompt injection in papers, contradiction handling, unavailable full text, repeated requests and interruption recovery.

## Lecture presentation generator: proposed staged design

Use selected source profiles to produce a typed lecture outline: objectives, audience/prerequisites, duration, sections and ordered slide slots. Each slide stores title, concise content blocks, speaker notes, stable evidence refs and an optional figure request. Validate slide count, time budget, coverage and figure provenance before content generation. Reuse progressive-slot UX and bounded structured batches as patterns; question-plan scoring/Bloom allocation should remain assessment-specific unless professor explicitly requests teaching objectives.

Add separate owned presentation/slide/revision/export entities and `services/presentation_planning.py`, `presentation_generation.py`, `presentation_export.py`, `schemas/presentation.py`, `api/presentations.py`, `components/presentations`. Implement editable PPTX export using the installed python-pptx writer API only after template/font/aspect-ratio/math/figure licensing requirements are agreed. Existing parser library availability is not an export implementation. Export should validate text overflow/layout and render a preview; avoid a complex WYSIWYG editor as the first dependency.

Professor approval gates: outline, slide content/figures, final export. Preserve student-facing vs speaker-note separation, alt text and source attribution. Test long text, Arabic/RTL, equations, image aspect ratios, absent figures, output reopening, source deletion and export failure. Generated illustrations require a separate provider/permissions/cost policy; none is committed today.

## Correction: separate product decision

Before implementing, define student identity, submission formats, exam/version mapping, consent/retention, rubric versioning, scoring bounds/partial-credit policies, repeated-grading idempotency and manual override audit. Existing answer keys are useful references but not a trustworthy end-to-end grader. See [08](08_ASSESSMENT_CORRECTION.md). Do not add student rows into professor tables or expose private key fields through student-facing endpoints.

## Delivery order and exit criteria

| Milestone | Reviewable result | Exit evidence |
|---|---|---|
| Shared correctness | Safe mutation/recovery and passing supported CI | Concurrency, failure and RLS tests; no content lost on AI failure |
| Research MVP | Selected-source evidence plan + cited draft | Every citation resolves; human review and interruption recovery |
| Presentation MVP | Outline + editable slides + PPTX | Schema/layout/export tests and professor content review |
| External research/tools | Bounded web scholarly retrieval | Provenance/security/cost controls and adversarial evidence tests |
| Broader automation | Durable multi-user long-running work | Observed budgets, queue/recovery/idempotency metrics |

No feature above was implemented or deployed during this audit. Production hosts, infrastructure capacity and deployed DB migration status remain unverified.
