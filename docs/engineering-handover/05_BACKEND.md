# Backend engineering reference

**Verified source:** FastAPI initialized by `app.main:app`; no ORM, service-role client, durable worker or central multi-agent dispatcher is present. [backend/app/main.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/main.py#L1-L45) registers health, assessments, exams, assistant and preferences routers, installs safe exception handlers, CORS and a lifespan that closes the shared Supabase HTTP pool.

## Boundaries and entry points

| Area | Contract / behavior |
|---|---|
| `api/deps.py` | `get_db` depends on `get_current_professor`, constructs SupabaseDatabase; `get_ai` returns process singleton |
| `core/security.py` | JWKS-backed local JWT verification; normalized UUID subject becomes identity |
| `db/supabase.py` | Database protocol: select/select_one/insert/update/delete/rpc/download. User Bearer + publishable key on every HTTP request |
| `schemas/common.py` | ApiModel camelCase aliases, accepts snake_case by name; malformed UUID paths become 404 |
| `schemas/api.py` | HTTP input bounds and output contracts; `dict[str,Any]` areas remain deliberately flexible |
| `schemas/ai.py` | Structured output models; independent cross-field business validation in services |
| `domain/setup.py` | Mirrors frontend draft rules and Bloom presets; fingerprints normalized saved inputs |
| `domain/distribution.py` | Actual mark shares, duration and target comparisons; not question-count percentages |
| `domain/exam_style.py` | Counts model-labelled previous questions, case sizes, task/word distributions; validates mix/length |
| `services/assessment_context.py` | Loads setup, direct+linked documents, style/preferences, pages/knowledge; prompt rendering |
| `services/jobs.py` | asyncio job registration + persisted stage/heartbeat/token counts |
| `services/exam_store.py` | FullExam aggregate, structured question validation/serialization and revision operations |

The full [endpoint reference](11_API_REFERENCE.md) lists every registered custom route, request/return annotations, execution dependencies, side effects and consumers. Next.js course/draft/source actions are not FastAPI endpoints.

## Service execution contracts

| Service | Inputs and output / persistence |
|---|---|
| DocumentIngestionService | DocumentRecord -> parses/embeds/chunks/pages, ready/failed metadata; prepares course knowledge |
| DocumentRetrievalService | Assessment id + queries -> ranked Excerpt records through scoped vector + word RPCs |
| LectureKnowledgeService | Ready course document -> versioned structured profile; safe retained profile on rebuild failure |
| StyleAnalysisService | Ready previous-exam docs -> hash-cached StyleProfile row |
| PromptInterpreterService | Saved assessment + documents/preferences -> enhanced prompt and version-1 envelope |
| QuestionPlanService | Current interpretation -> mutable envelope PlanState; changed/outdated/touched slots |
| ExamPlanningService | GenerationContext -> validated ExamPlan, one soft repair, deterministic point fitting/order |
| ExamGenerationService | Approved current context -> primary drafts, variants; saved batches survive many failures |
| AnswerKeyService | Saved question(s) -> validated keys using current wording, conditional save by updated_at |
| QuestionRevisionService | Owned editable question + instruction/manual fields -> question/revision; not all paths use conditional writes |
| ExamReviewService | FullExam + context -> deterministic/model issues, guarded small fixes, persisted review |
| ExamBuilderService | Interactive exam + tool/message -> server tool loop, persisted builder messages, optional finish job |
| RealtimeSessionService | Owned setup/exam purpose -> ephemeral client secret, configured tools/model/voice |
| PreferenceService | Explicit preferences / accepted signals -> deterministic learned summary, no LLM |
| PdfExportService | FullExam + header + selected versions/kinds/figure bytes -> PDF or ZIP bytes |

## Request trace example

`POST /api/assessments/{id}/question-plan/exam` -> get_db/JWT -> `_start_writing` -> approved/current interpreter -> plan completeness + idle/read-material checks -> `prepare_exam` -> `JobRunner.start(kind='generation')` returns 202 -> `QuestionPlanService.finish` clears outdated positions -> `ExamGenerationService.run_full` -> existing plan + versions/sections -> concurrent draft batches -> status ready -> versioning job if >1 version. No answer-key or quality-review call is automatic on that route.

## Errors and resource lifecycle

`AppError` subclasses return `{error:{code,message}}`: AuthenticationError 401, NotFoundError 404, ConflictError 409, InvalidInputError 422, DatabaseError/AIServiceError 502, busy 503 and timeout 504. Validation errors include field locations without submitted values. Unexpected exceptions log type/method/path and return 500. Tool executors may instead return `{ok:false,error}` inside a successful HTTP response; consumers must inspect it.

Supabase HTTP uses a shared `httpx2.AsyncClient` with total/default timeout 30 s and read 120 s. Queries use known operators and parameter encoding, with mandatory filters on update/delete. Services often add professor filters in addition to RLS, but not literally every query does; avoid repeating that stronger comment as a guarantee. `select_one` fetches at most two and rejects ambiguity. There is no range pagination in the Database protocol.

OpenAI has a lazy AsyncOpenAI singleton, timeout 600 s, SDK retries plus custom busy retries; this client is not explicitly closed by the app lifespan. Parsers/PDF slide rendering run in `asyncio.to_thread`; synchronous PDF export itself runs inside its async endpoint. Rendering is serialized by a PDFium lock; math typesetting has its own lock/cache.

## Async jobs and concurrency

`ai_runs` unique partial index enforces one running job per assessment/kind. It does not serialize all kinds. Source ingestion, picture reads, extraction, knowledge builds and planning use process-local maps/sets/locks. A multi-process deployment therefore changes protection semantics. Jobs keep the access token captured when started, with no backend refresh token. Token expiry can stop writes; the missing heartbeat later exposes interruption. Cancellation is not a database rollback. See [reliability](15_PERFORMANCE_AND_RELIABILITY.md) and [findings](16_TECHNICAL_DEBT_AND_BUGS.md).
