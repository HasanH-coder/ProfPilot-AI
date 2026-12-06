# ProfPilot: first read for the next coding agent

**Baseline:** main at `d4d0ef3c8e8c874ee776d048b34d983118eb555b`, audited 6 December 2026. This is a navigation aid, not a substitute for reading current source before editing. Confirm branch, SHA, working tree and applicable AGENTS.md first. Outside conversation history is not required. No application behavior was changed by this audit.

## Purpose, status and stack

ProfPilot helps professors author source-grounded assessments. Implemented: auth, courses/drafts, reusable Course Sources, extraction/embeddings/hybrid retrieval, lecture knowledge profiles, enhanced brief + structured ExamSpec, progressive question planning, full and interactive generation, revisions/undo, approval locks, variants, explicit answer keys/review, voice and PDF/ZIP export. **Absent in this SHA:** student submission correction/grading, research assistant, lecture/PPT generation. `app/agents` and `app/models` are placeholders. Do not confuse parsing PPTX with generating slides, or generating a reference key with grading submissions.

Next.js 16.3.8, React 19.2.8, strict TypeScript, Tailwind 4 and Base UI/shadcn; FastAPI 0.142.2/Pydantic 2.13.5, Python 3.11 in CI; Supabase SSR/Auth/Postgres/private Storage/pgvector. Node 22 in CI; no engines pin. OpenAI Responses handles text/structured/tool/embedding calls, browser WebRTC handles realtime voice. Exact dependencies, defaults and commands: [13](13_DEPLOYMENT_AND_INFRASTRUCTURE.md).

## Sources of truth and architecture

Server pages/actions authenticate and perform ordinary owned CRUD/uploads through Supabase; browser interactive feature components own local form/dialog/chat/voice state. Browser API client sends current Supabase Bearer JWT to FastAPI. Backend verifies asymmetric JWT/JWKS and builds user-scoped Supabase REST/Storage client using that same token. RLS is the final data boundary. No application service-role bypass, ORM or durable external queue exists.

- **Assessment setup:** exam_projects fields + direct documents + assessment_documents reusable links. Server actions save these in separate operations; join selection RPC is atomic.
- **Approved requirements:** versioned exam_spec envelope with structured spec, inputs/fingerprint, provenance and approval/stale state. Enhanced prompt is a separate prose representation; editing it does not reconcile spec (F06).
- **Plan:** envelope.question_plan stores typed ExamPlan, partial status, touched/outdated slots and associated exam id. Professor edits must survive streaming/replanning.
- **Saved exam:** exams.spec_snapshot + versions + sections + questions; slot_id ties versions, position orders within version. Snapshot and current assessment context can diverge; check F06 before AI edits.
- **Question:** structured choices/subparts/key/rubric/evidence fields; status draft/approved; updated_at CAS in guarded paths; needs_solution_review marks stale keys. Optional key is a deliberate recent contract.
- **History:** question_revisions stores pre-change snapshots, not a global event log; deletion cascades history. Ordinary mutation is currently non-atomic, F03.
- **Jobs:** ai_runs persisted status/usage plus process-local asyncio tasks/locks; heartbeat staleness is not durable recovery.
- **Evidence:** stable document ids/page locations in source_refs; S/L/F labels are context-local. Ready extraction is not proof every figure/page was understood.

Full diagrams and trust boundaries: [02](02_SYSTEM_ARCHITECTURE.md), [10](10_DATABASE_AND_STORAGE.md), [12](12_AUTHENTICATION_AND_SECURITY.md).

## Execution paths to read before changing behavior

| Task | Entry / implementation path |
|---|---|
| Setup + Bloom + upload | frontend/src/components/assessment/assessment-form, use-assessment-draft, lib/assessments/actions + documents; backend domain/setup.py and distribution.py |
| Conversational setup | setup-assistant.tsx → API assistant.py → services/setup_assistant.py → typed allowlisted tools; returns local setup changes, frontend saves |
| Sources | course-sources-library → direct private Storage upload + document metadata → assessments API → document_ingestion → parsers/chunks/embeddings/lecture_knowledge |
| Interpretation | assessment context + selected evidence/style/preferences → interpretation.py → reasoning schema output → explicit form settings re-applied → versioned envelope/approval |
| Plan/write | plan-review/question-plan-builder → question_plan.py → ExamPlanningService + PlanStream → ExamGenerationService.write_slots → ExamStore |
| Full generation | assessments API/JobRunner → exam_generation.run_full → keyless DraftBatch, saved batches → keyless versions; no automatic review |
| Interactive builder | exam-builder → NDJSON builder messages or voice tools → exam_builder.execute → service methods; generate_one currently keyed |
| Manual/AI edits + undo | question-card/edit-dialog → exams API → question_revision → snapshot/write; restore makes a new revision; stale keys retained visibly |
| Answer keys / review | explicit endpoints → answer_keys.py CAS writes or exam_review.py guarded small fixes; review is advisory, not verified grading |
| Export | readiness.py → exams API → pdf_export.py; professor confirmation for serious partial states, student output omits key fields |
| Voice | use-realtime-call → authenticated short-lived secret → browser microphone/WebRTC OpenAI; tools forwarded to API; builder transcript best-effort |

Locations are under frontend/src and backend/app as appropriate. Exact file/symbol links: [19](19_FILE_AND_SYMBOL_INDEX.md); detailed stage contracts [06](06_AI_AND_AGENTIC_SYSTEM.md), [07](07_ASSESSMENT_GENERATION.md), [09](09_DOCUMENT_PROCESSING.md); all endpoints [11](11_API_REFERENCE.md).

## AI conventions that must survive changes

Default reasoning model gpt-6.1-sol; light gpt-6-luna; embedding text-embedding-3-small/1536; realtime gpt-realtime-2.1. Environment overrides are authoritative at runtime, deployment access unverified. OpenAIService centralizes store=False, timeout/retry/repair and Usage. Structured shape is followed by deterministic validators; one repair does not guarantee truth. Prompt/source framing mitigates injection but is not an authorization layer. Setup/builder tool loops are genuinely agentic (six rounds); planning/writing/review are application-controlled LLM workflows. There is no general multi-agent engine to extend.

Full/planned questions and variants intentionally omit keys. Interactive primary writer still returns keys. Preserve nullable correct_choice and hasAnswerKey/answerKeyOutdated contracts across SQL/Pydantic/TS/PDF. Marks splits are not question-count splits. Bloom is independent of difficulty; MCQ Create is rejected. Existing soft distribution/time warnings should not become hard failures accidentally. Professor approval locks and irreversible replace/delete require deliberate semantics.

## Highest-priority findings

1. F01: exact-SHA frontend CI fails npm ci (missing @emnapi lock entries); frontend checks skipped.
2. F02: populated plan rewrite deletes question/twins/history before AI replacement; failure loses saved work.
3. F03/F04: ordinary edits lack CAS/atomic revision and do not invalidate review/finalization; approval can race.
4. F05: DOCX equal-valued distinct cells collapse; locally reproduced A|5|5 → A|5.
5. F06: edited enhanced brief/current assessment context can disagree with structured/frozen exam context.
6. F07/F08: unpaginated reads vs repository 1000-row cap; process-local jobs/token lifetime/restart recovery.
7. F09–F13: wrong model attribution, partial OCR/visual coverage, skipped-key outcome accounting, quotas and suspected late voice-start race.

Evidence, severity/preconditions and reproduction plans: [16](16_TECHNICAL_DEBT_AND_BUGS.md). Do not describe suspected browser races or source-defined risks as observed production incidents. Major debt: oversized orchestration files, duplicated math rendering, no committed production deployment recipe, missing real-RLS/E2E/restart/accuracy coverage. Preserve working code instead of a broad rewrite.

## Validation and safe next steps

Backend from backend/: `python -m pytest -q`, `python -m ruff check .`, `python -m ruff format --check .`. Frontend from frontend/: `npm ci`, `npx tsc --noEmit`, `npm run lint`, `npm test`, `npm run build`; CI installs Chromium for browser tests. Read frontend/AGENTS.md and installed Next documentation before actual frontend code modifications.

Audit-local suites could not start: pytest/Ruff/backend dependencies and frontend node_modules were absent; nothing installed. Exact-SHA historical CI backend passed **457 tests, 2 skipped**, Ruff check/format passed. Frontend npm ci failed, so frontend validations were skipped. Safe AST and isolated parser/distribution smoke checks ran; no real AI, DB, browser session, deployment or destructive test. See [14](14_TESTING_AND_QUALITY.md), [20](20_AUDIT_COVERAGE.md).

Before new features: fix validation/content preservation/atomic mutations, bind context and review to versions, then pagination/recovery/budgets. Research should own projects/evidence/citations and an independent tool executor. Presentation generation should own slide plans/content/revisions/PPTX export. Reuse provider/auth/source/retrieval patterns while keeping exam-specific schemas/tables/prompts separate. [17](17_FUTURE_FEATURES_ROADMAP.md) explains reusable code and missing pieces; [08](08_ASSESSMENT_CORRECTION.md) defines the absent grading boundary.

Never assume live DB matches nine committed migrations or production uses any remembered host. No Dockerfile/IaC/deployment workflow was found. Read-only audit could not verify hosting, secrets, backups, RLS in production, external model availability or provider costs. Full per-file scope and exclusions: [20](20_AUDIT_COVERAGE.md).

**Recommended reading:** this file → [architecture](02_SYSTEM_ARCHITECTURE.md) → [generation](07_ASSESSMENT_GENERATION.md) → [database](10_DATABASE_AND_STORAGE.md) → [findings](16_TECHNICAL_DEBT_AND_BUGS.md) → relevant file/API/prompt index. Conventions: [18](18_ENGINEERING_CONVENTIONS.md).
