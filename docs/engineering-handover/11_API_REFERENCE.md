# HTTP API and frontend contracts

**Baseline:** audited SHA in [00](00_START_HERE.md). All custom routes below come from AST inspection of FastAPI decorators: 49 operations. Automatic `/docs`, `/redoc`, `/openapi.json` are also enabled by FastAPI defaults; they are not extra business routes. Next.js auth confirmation is a separate frontend route, and ordinary auth/course/assessment/document CRUD runs through Server Actions/Supabase, not this FastAPI list.

## Shared transport and validation

Every `/api` route uses Depends(get_db), directly or through its service, requiring signed-in professor Bearer JWT. `/` and `/health` are public static liveness. get_db creates user-scoped Supabase adapter; services validate owned parent/entity, RLS independently enforces isolation. get_ai requires configured provider capability for operations which depend on it. UUID parsing, Pydantic types/length/range/enum checks and service invariants are distinct boundaries. ApiModel JSON uses camelCase aliases and accepts field names; nested domain AI dictionaries/models can retain snake_case. Never globally camelize an ExamSpec/ExamPlan.

Common errors: 401 absent/invalid token; 404 missing/not-owned entity; 409 invalid stage, locked question, job already active or stale requirements; 422 invalid input (both normalized to a safe invalid_input envelope); provider/database safe errors 502, provider busy 503, timeout 504, configuration unavailable per dependency. AppError response is a safe code/message envelope; check core/errors.py for exact nested shape. Uncaught failures do not imply committed intermediate writes were rolled back. Errors are conditional per operation, not every status guaranteed on every route.

202 means accepted persisted run or BackgroundTasks work, not completed output. Poll run/status/plan/exam and reconcile final state. Direct document/profile background paths return processing state rather than durable run. Document preparation can invoke paid AI. Streaming builder response uses newline-delimited JSON (`tool`, `done`, `error` event shapes in source), not SSE or streamed question text. HTTP status may already be 200 before a stream error event. Export is binary PDF/ZIP, Content-Disposition exposed by CORS, Cache-Control no-store; browser client decodes blob and revokes object URL.

## Service/table/consumer groups

| Group | Execution and data touched | Frontend consumers / constraints |
|---|---|---|
| Health | settings and fixed response, no DB/provider probes | operational callers; not readiness |
| Preferences | PreferenceService → professor_preferences, preference_signals | preferences form; notes limits, learned reset distinct from explicit notes |
| Status/interpretation | AssessmentContextService / PromptInterpreterService, ingestion/style/retrieval → exam_projects, documents, assessment_documents, chunks/pages, assessment_style_profiles, preferences/signals, ai_runs, exam status | prompt page, PlanReview, setup/assessment overview; approval/current evidence gate |
| Documents | DocumentIngestionService, LectureKnowledgeService, figure/extraction helpers → documents/chunks/pages and private Storage; selected scopes via assessment context | course-sources-library, lecture-knowledge-panel, file upload/status; id+owner checks, byte/MIME caps, process-local guards |
| Planning/generation | QuestionPlanService / ExamGenerationService / JobRunner → exam_projects envelope, exams/versions/sections/questions/revisions, ai_runs; reads selected sources/knowledge/preferences | question-plan-builder, exam-workspace, useRun; partial progress, approval and idle checks; expensive bounded provider calls |
| Exam/readiness/export | ExamStore + readiness/PdfExportService; reads exams/version/sections/questions/revisions, sources for figures, assessment/course/profile header; finalization writes exams + personalization | exam-workspace, exam-builder, FinalReviewPanel; export warning confirmation, no-store binary; synchronous memory/CPU |
| Question edits | QuestionRevisionService/AnswerKeyService/ExamReviewService → questions/revisions, review metadata, preference signals; reads context/evidence and variants | question-card/edit-dialog/revision-history; approval/stale key/CAS differences F03; deletion affects twins |
| Builder | ExamBuilderService → history + allowlisted services above; reorder RPC | exam-builder; text NDJSON or JSON, voice shared executor; changes execute immediately |
| Voice/setup | RealtimeSessionService / SetupAssistantService → OpenAI short-lived secret/tools, owned course sources; setup form not persisted by tool executor | setup-assistant, exam-builder, use-realtime-call; browser saves local setup; tool args validated server-side |

Tables listed are transitive workflow scope; each endpoint's source/calls below disambiguate read vs mutation. Read-only get functions can call status helpers; AI mutation endpoints can leave partial saved state. Source references and caller inventory are navigation evidence, not a substitute for following current service code.

## Exact endpoint signatures and direct call traces

### GET /api/assessments/{assessment_id}/ai-status

- Source: [ai_status](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L86); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `AiStatusOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `context.get_assessment`, `context.get_style_profile`, `context.list_documents`, `db.select`, `exam.get`, `public_run`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/documents/processing

- Source: [process_documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L147); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; body: ProcessDocumentsIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Reads, embeds and summarises files that aren't ready (or one file to retry).
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `DocumentIngestionService`, `DocumentIngestionService(db, ai, run.usage).process`, `DocumentIngestionService(db, ai, run.usage).process_pending`, `StyleAnalysisService`, `StyleAnalysisService(db, ai, run.usage).ensure_profile`, `context.get_assessment`, `context.get_document`, `context.list_documents`, `job_runner.start`, `parse_id`, `public_run`, `run.stage`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/documents/{document_id}/status

- Source: [document_status](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L176); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `DocumentStatusOut`; initial status `200`.
- Behavior: Returns processing state for one owned document, including a reusable course source.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/documents/{document_id}/processing

- Source: [process_document](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L193); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `DocumentProcessingOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Starts (or resumes) ingestion for one owned source without requiring an assessment.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`, `DocumentIngestionService`, `DocumentIngestionService(db, ai, usage).process`, `db.update`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/documents/{document_id}/knowledge

- Source: [document_knowledge](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L237); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `200`.
- Behavior: An owned document's lecture knowledge: state, structure, topics, coverage, warnings and a build estimate.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`, `LectureKnowledgeService`, `service.chunks`, `service.get`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/documents/{document_id}/figures

- Source: [read_document_pictures](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L289); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Reads a PowerPoint lecture's pictures again (diagrams, charts, tables, code) when the professor retries a reading that failed. Pictures already read are kept, never paid for twice. The lecture knowledge is rebuilt from them by the next preparation (see prepare_sources); the profile stays in use meanwhile.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`, `DocumentIngestionService`, `DocumentIngestionService(db, ai, usage).refresh_extraction`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/sources/preparation

- Source: [prepare_sources](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L328); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `none`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Brings the professor's course sources up to date for AI work, without them asking.  Started by the Sources page whenever it opens. Each file whose text predates the current reading (page markers; a PowerPoint file's pictures) or whose lecture knowledge is missing, outdated or older than its pictures is prepared in the background: a lecture PDF's slides' words are kept (a PowerPoint file's pictures read), then its knowledge is built. A prepared file needs no closer look, so this costs nothing once all are done. Returns the files being prepared, for their progress to be shown.
- Direct service/validation/persistence calls (including nested job): `db.select`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/documents/{document_id}/extraction

- Source: [reread_document](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L392); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `200`.
- Behavior: Re-reads one owned lecture's stored text with the current parser, only when the professor asks.  Free of language-model calls (only the new chunks are embedded). The document, its links and its lecture knowledge are kept; rebuilding the knowledge is a separate, confirmed step.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`, `DocumentIngestionService`, `DocumentIngestionService(db, ai, usage).refresh_extraction`, `LectureKnowledgeService`, `LectureKnowledgeService(db, ai).extraction`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/documents/{document_id}/knowledge

- Source: [build_document_knowledge](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L419); group: **Documents**; auth: Bearer professor JWT + owned data/RLS.
- Input: `document_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Builds (or rebuilds) one lecture's knowledge profile, only when the professor asks: it costs model calls.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_document`, `LectureKnowledgeService`, `LectureKnowledgeService(db, ai, usage).build`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/interpretation

- Source: [start_interpretation](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L444); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: 'Improve with AI': analyses everything provided and drafts the ExamSpec.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_assessment`, `PromptInterpreterService`, `PromptInterpreterService(db, ai, run.usage).interpret`, `job_runner.start`, `public_run`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/assessments/{assessment_id}/interpretation

- Source: [get_interpretation](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L480); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `InterpretationOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): . Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PATCH /api/assessments/{assessment_id}/interpretation

- Source: [edit_interpretation](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L485); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; body: InterpretationEditIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `InterpretationOut`; initial status `200`.
- Behavior: The professor edits the enhanced prompt; it then needs approving again (and is planned again).
- Direct service/validation/persistence calls (including nested job): `PromptInterpreterService`, `PromptInterpreterService(db, ai).update_enhanced_prompt`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/interpretation/approval

- Source: [approve_interpretation](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L495); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `InterpretationOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `PromptInterpreterService`, `PromptInterpreterService(db, ai).approve`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/question-plan

- Source: [start_question_plan](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L529); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Plans every question from the improved prompt: started while the professor reads the prompt.
- Direct service/validation/persistence calls (including nested job): `PromptInterpreterService`, `PromptInterpreterService(db, ai).require_current`, `QuestionPlanService`, `QuestionPlanService(db, ai, run.usage).create`, `_require_read_material`, `job_runner.start`, `public_run`, `require_idle`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/assessments/{assessment_id}/question-plan

- Source: [get_question_plan](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L545); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionPlanOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionPlanService`, `QuestionPlanService(db, ai).get`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PATCH /api/assessments/{assessment_id}/question-plan/{number}

- Source: [edit_planned_question](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L552); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; number: int; body: PlannedQuestionEditIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionPlanOut`; initial status `200`.
- Behavior: The professor changes a planned question by hand, or gives their own question.
- Direct service/validation/persistence calls (including nested job): `QuestionPlanService`, `QuestionPlanService(db, ai).edit`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/question-plan/changes

- Source: [change_question_plan](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L564); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; body: PlanChangeIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: The AI changes the plan as the professor asks, keeping everything else.
- Direct service/validation/persistence calls (including nested job): `PromptInterpreterService`, `PromptInterpreterService(db, ai).require_current`, `QuestionPlanService`, `QuestionPlanService(db, ai, run.usage).change`, `job_runner.start`, `public_run`, `require_idle`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/question-plan/{number}/question

- Source: [write_planned_question](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L616); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; number: int; body: PlanWriteIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Writes (or rewrites) one planned question, with its answer key.
- Direct service/validation/persistence calls (including nested job): . Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/question-plan/exam

- Source: [finish_planned_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L628); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; body: PlanWriteIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Writes every question still missing, then the other versions and the quality check.
- Direct service/validation/persistence calls (including nested job): . Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/assessments/{assessment_id}/exam

- Source: [create_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L636); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str; body: CreateExamIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `CreateExamOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Generates the full exam (a job), or starts Build with AI (an empty exam).  Only once every lecture PDF is read: the planner is given every word of every slide, so an exam never starts from a lecture still being read. One that isn't read yet is read in the background, and the reply says so.
- Direct service/validation/persistence calls (including nested job): `ExamGenerationService`, `ExamGenerationService(db, ai, run.usage).run_full`, `PromptInterpreterService`, `_require_read_material`, `db.select`, `db.update`, `interpreter.require_approved`, `job_runner.start`, `public_run`, `serialize_exam`, `store.create_exam`, `store.create_sections`, `store.create_versions`, `store.delete_exam`, `store.exam_for_assessment`, `store.load`, `store.update_exam`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/assessments/{assessment_id}/exam

- Source: [get_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L704); group: **Planning/generation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `assessment_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `ExamOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_assessment`, `serialize_exam`, `store.exam_for_assessment`, `store.load`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/runs/{run_id}

- Source: [get_run](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assessments.py#L714); group: **Status/interpretation**; auth: Bearer professor JWT + owned data/RLS.
- Input: `run_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `RunOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `db.select_one`, `parse_id`, `public_run`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/realtime/client-secrets

- Source: [create_client_secret](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assistant.py#L21); group: **Voice/setup**; auth: Bearer professor JWT + owned data/RLS.
- Input: `body: RealtimeSecretIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `RealtimeSecretOut`; initial status `200`.
- Behavior: A short-lived credential for one voice call. The permanent API key stays on the server.
- Direct service/validation/persistence calls (including nested job): `RealtimeSessionService`, `RealtimeSessionService(db, ai).create`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/setup-assistant/tools/{tool_name}

- Source: [apply_setup_tool](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assistant.py#L37); group: **Voice/setup**; auth: Bearer professor JWT + owned data/RLS.
- Input: `tool_name: str; body: SetupToolIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `SetupToolOut`; initial status `200`.
- Behavior: Applies one setup change the voice assistant chose, with the form's validation.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `context.list_courses`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/setup-assistant/messages

- Source: [setup_chat](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/assistant.py#L50); group: **Voice/setup**; auth: Bearer professor JWT + owned data/RLS.
- Input: `body: SetupChatIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `SetupChatOut`; initial status `200`.
- Behavior: The typed alternative to the voice call: same tools, same rules.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `SetupAssistantService`, `SetupAssistantService(ai, context, await context.list_courses()).chat`, `context.list_courses`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/exams/{exam_id}

- Source: [get_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L87); group: **Exam/readiness/export**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `ExamOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `serialize_exam`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/review

- Source: [review_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L92); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Runs the AI quality check again (for example after many edits).
- Direct service/validation/persistence calls (including nested job): `ExamReviewService`, `ExamReviewService(db, ai, run.usage).review`, `job_runner.start`, `public_run`, `run.stage`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/answer-keys

- Source: [write_answer_keys](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L107); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `StartedRunOut`; initial status `status.HTTP_202_ACCEPTED`.
- Behavior: Writes the answer key of every question (in every version) without an up-to-date one, from the questions as they are saved. Keys that are up to date are kept.
- Direct service/validation/persistence calls (including nested job): `AnswerKeyService`, `AnswerKeyService(db, ai, run.usage).write_missing`, `db.select`, `job_runner.start`, `public_run`, `run.stage`, `store.load`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/exams/{exam_id}/readiness

- Source: [exam_readiness](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L136); group: **Exam/readiness/export**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `ReadinessOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `readiness`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/finalization

- Source: [finalize_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L141); group: **Exam/readiness/export**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `FinalizeOut`; initial status `200`.
- Behavior: The professor marks the exam as final. Personalization learns from finalized exams only.
- Direct service/validation/persistence calls (including nested job): `PreferenceService`, `PreferenceService(db).record_exam_finalized`, `readiness`, `store.load`, `store.update_exam`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/exams/{exam_id}/export

- Source: [export_exam](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L162); group: **Exam/readiness/export**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str; kind: Literal['student', 'answer_key', 'both'] = Query('student'); version: str = Query('all'); confirm: bool = Query(False)`. Path ids are strings at transport and validated by service/parse_id.
- Response: `Response`; initial status `200`.
- Behavior: PDFs for printing: the student paper and/or the answer key, for one or all versions.
- Direct service/validation/persistence calls (including nested job): `AssessmentContextService`, `AssessmentContextService(db).get_assessment`, `PdfExportService`, `PdfExportService().build_many`, `db.download`, `db.select_one`, `readiness`, `store.load`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PUT /api/exams/{exam_id}/versions/{version_id}/order

- Source: [reorder_questions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L226); group: **Exam/readiness/export**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str; version_id: str; body: ReorderIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `ExamOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).reorder`, `serialize_exam`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PATCH /api/questions/{question_id}

- Source: [edit_question](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L239); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str; body: QuestionEdit`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionResultOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).edit`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/questions/{question_id}/revision

- Source: [revise_question](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L246); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str; body: ReviseQuestionIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionResultOut`; initial status `200`.
- Behavior: Asks the AI to change one question; the answer key changes with it.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).revise`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/questions/{question_id}/solution

- Source: [regenerate_solution](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L255); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionResultOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).regenerate_solution`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PUT /api/questions/{question_id}/approval

- Source: [set_approval](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L262); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str; body: ApprovalIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionResultOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).set_approved`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### DELETE /api/questions/{question_id}

- Source: [delete_question](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L269); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `Response`; initial status `status.HTTP_204_NO_CONTENT`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).delete`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/questions/{question_id}/revisions

- Source: [list_revisions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L275); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `list[RevisionOut]`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `store.get_question`, `store.revisions`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/questions/{question_id}/revisions/{revision_id}/restore

- Source: [restore_revision](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L282); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str; revision_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `QuestionResultOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).restore`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/questions/{question_id}/variants

- Source: [sync_variants](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L289); group: **Question edits**; auth: Bearer professor JWT + owned data/RLS.
- Input: `question_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `VariantsOut`; initial status `200`.
- Behavior: Rewrites this question's equivalents in the other versions to match it.
- Direct service/validation/persistence calls (including nested job): `QuestionRevisionService`, `QuestionRevisionService(db, ai).sync_variants`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/exams/{exam_id}/builder/messages

- Source: [builder_messages](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L302); group: **Builder**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str`. Path ids are strings at transport and validated by service/parse_id.
- Response: `list[MessageOut]`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `ExamBuilderService`, `ExamBuilderService(db, ai).messages`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/builder/messages

- Source: [builder_chat](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L308); group: **Builder**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str; body: BuilderMessageIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `Any`; initial status `200`.
- Behavior: One text-chat turn with ProfPilot while building the exam.  With &#96;Accept: application/x-ndjson&#96;, the reply streams as JSON lines: a &#96;tool&#96; event the moment each tool starts (so the page can say "Generating the next question…" right away), then &#96;done&#96; with the reply, or &#96;error&#96;.
- Direct service/validation/persistence calls (including nested job): `ExamBuilderService`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/builder/tools/{tool_name}

- Source: [builder_tool](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L364); group: **Builder**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str; tool_name: str; body: ToolCallIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `dict[str, Any]`; initial status `200`.
- Behavior: Runs a tool the voice assistant chose. Same checks as every other endpoint.
- Direct service/validation/persistence calls (including nested job): `ExamBuilderService`, `ExamBuilderService(db, ai).execute`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### POST /api/exams/{exam_id}/builder/transcript

- Source: [builder_transcript](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L373); group: **Builder**; auth: Bearer professor JWT + owned data/RLS.
- Input: `exam_id: str; body: TranscriptIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `MessageOut`; initial status `200`.
- Behavior: Keeps what was said in a voice call in the conversation history.
- Direct service/validation/persistence calls (including nested job): `ExamBuilderService`, `builder.store.get_exam`, `parse_id`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /

- Source: [read_root](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/health.py#L12); group: **Health**; auth: public.
- Input: `none`. Path ids are strings at transport and validated by service/parse_id.
- Response: `ApiInfo`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): . Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /health

- Source: [health_check](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/health.py#L17); group: **Health**; auth: public.
- Input: `none`. Path ids are strings at transport and validated by service/parse_id.
- Response: `HealthStatus`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): . Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### GET /api/preferences

- Source: [get_preferences](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/preferences.py#L14); group: **Preferences**; auth: Bearer professor JWT + owned data/RLS.
- Input: `none`. Path ids are strings at transport and validated by service/parse_id.
- Response: `PreferencesOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `PreferenceService`, `PreferenceService(db).get`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### PUT /api/preferences

- Source: [update_preferences](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/preferences.py#L19); group: **Preferences**; auth: Bearer professor JWT + owned data/RLS.
- Input: `body: PreferencesIn`. Path ids are strings at transport and validated by service/parse_id.
- Response: `PreferencesOut`; initial status `200`.
- Direct service/validation/persistence calls (including nested job): `PreferenceService`, `service.update`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

### DELETE /api/preferences/learned

- Source: [reset_learned](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/preferences.py#L27); group: **Preferences**; auth: Bearer professor JWT + owned data/RLS.
- Input: `none`. Path ids are strings at transport and validated by service/parse_id.
- Response: `PreferencesOut`; initial status `200`.
- Behavior: Forgets everything learned from past exams and revisions.
- Direct service/validation/persistence calls (including nested job): `PreferenceService`, `PreferenceService(db).reset_learned`. Follow linked functions for data-dependent branches; group table above supplies transitive scope/consumers.

## Request/response schema fields and exact bounds

ApiModel aliases snake_case to camelCase at the top-level contract. `Field` declarations below retain source spelling to make bounds/defaults/required fields searchable. “required” means no default in the model; optional nullable without default is still a required key. Validators and nested models must also be read. QuestionEdit lives in a service module, AssessmentSetup in domain; they are deliberately included here. AI content models are in [06](06_AI_AND_AGENTIC_SYSTEM.md).

### RunOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L15) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `assessment_id` | `str` | `required` |
| `exam_id` | `str \| None` | `required` |
| `kind` | `str` | `required` |
| `status` | `Literal['running', 'succeeded', 'failed']` | `required` |
| `stage` | `str \| None` | `required` |
| `error_message` | `str \| None` | `required` |
| `started_at` | `str \| None` | `required` |
| `finished_at` | `str \| None` | `required` |

### StartedRunOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L27) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `run` | `RunOut` | `required` |
| `exam_id` | `str \| None` | `None` |

### DocumentStatusOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L37) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `name` | `str` | `required` |
| `category` | `str` | `required` |
| `status` | `Literal['pending', 'processing', 'ready', 'failed']` | `required` |
| `error` | `str \| None` | `required` |
| `page_count` | `int \| None` | `required` |
| `title` | `str \| None` | `required` |

### DocumentProcessingOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L47) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `status` | `Literal['pending', 'processing', 'ready', 'failed']` | `required` |

### StyleStatusOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L52) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `exams_analyzed` | `int` | `required` |
| `summary` | `str` | `required` |

### ExamStatusOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L57) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `mode` | `str` | `required` |
| `status` | `str` | `required` |
| `review_status` | `str` | `required` |
| `question_count` | `int` | `required` |
| `finalized_at` | `str \| None` | `required` |

### SpecStatusOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L66) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `status` | `Literal['none', 'draft', 'approved', 'stale']` | `required` |
| `generated_at` | `str \| None` | `required` |
| `approved_at` | `str \| None` | `required` |
| `stale_reasons` | `list[str]` | `required` |

### AiStatusOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L73) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `assessment_id` | `str` | `required` |
| `spec` | `SpecStatusOut` | `required` |
| `documents` | `list[DocumentStatusOut]` | `required` |
| `style_profile` | `StyleStatusOut \| None` | `required` |
| `exam` | `ExamStatusOut \| None` | `required` |
| `runs` | `list[RunOut]` | `required` |

### ProcessDocumentsIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L82) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `retry_failed` | `bool` | `False` |
| `document_id` | `str \| None` | `None` |

### InterpretationOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L92) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `status` | `Literal['none', 'draft', 'approved', 'stale']` | `required` |
| `stale_reasons` | `list[str]` | `required` |
| `enhanced_prompt` | `str \| None` | `required` |
| `spec` | `dict[str, Any] \| None` | `required` |
| `inputs` | `dict[str, Any] \| None` | `required` |
| `generated_at` | `str \| None` | `required` |
| `approved_at` | `str \| None` | `required` |
| `model` | `str \| None` | `required` |

### InterpretationEditIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L103) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `enhanced_prompt` | `str` | `Field(min_length=1, max_length=12000)` |

### CreateExamIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L113) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `mode` | `Literal['full', 'interactive']` | `required` |
| `replace` | `bool` | `False` |
| `resume` | `bool` | `False` |

### QuestionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L121) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `exam_id` | `str` | `required` |
| `version_id` | `str` | `required` |
| `section_id` | `str \| None` | `required` |
| `slot_id` | `str` | `required` |
| `number` | `int` | `required` |
| `position` | `int` | `required` |
| `type` | `str` | `required` |
| `difficulty` | `str` | `required` |
| `cognitive_level` | `str \| None` | `required` |
| `points` | `float` | `required` |
| `prompt` | `str` | `required` |
| `choices` | `list[dict[str, Any]] \| None` | `required` |
| `correct_choice` | `str \| None` | `required` |
| `subparts` | `list[dict[str, Any]] \| None` | `required` |
| `answer` | `str \| None` | `required` |
| `solution` | `str \| None` | `required` |
| `rubric` | `list[dict[str, Any]] \| None` | `required` |
| `explanation` | `str \| None` | `required` |
| `concepts` | `list[str]` | `required` |
| `learning_objectives` | `list[str]` | `required` |
| `sources` | `list[str]` | `required` |
| `figure_document_id` | `str \| None` | `required` |
| `estimated_minutes` | `float \| None` | `required` |
| `status` | `str` | `required` |
| `needs_solution_review` | `bool` | `required` |
| `has_answer_key` | `bool` | `False` |
| `answer_key_outdated` | `bool` | `False` |
| `revision_count` | `int` | `required` |
| `updated_at` | `str` | `required` |

### VersionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L156) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `label` | `str` | `required` |
| `position` | `int` | `required` |
| `summary` | `dict[str, Any]` | `required` |
| `warnings` | `list[dict[str, Any]]` | `required` |

### SectionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L164) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `position` | `int` | `required` |
| `title` | `str` | `required` |
| `instructions` | `str \| None` | `required` |

### ExamOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L171) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `assessment_id` | `str` | `required` |
| `mode` | `str` | `required` |
| `status` | `str` | `required` |
| `error_message` | `str \| None` | `required` |
| `review_status` | `str` | `required` |
| `review` | `dict[str, Any] \| None` | `required` |
| `reviewed_at` | `str \| None` | `required` |
| `finalized_at` | `str \| None` | `required` |
| `created_at` | `str` | `required` |
| `updated_at` | `str` | `required` |
| `spec` | `dict[str, Any] \| None` | `required` |
| `planned_question_count` | `int` | `required` |
| `planned_sections` | `list[int]` | `[]` |
| `versions` | `list[VersionOut]` | `required` |
| `sections` | `list[SectionOut]` | `required` |
| `questions` | `list[QuestionOut]` | `required` |

### PlannedSectionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L196) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `title` | `str` | `required` |
| `instructions` | `str \| None` | `required` |

### PlannedQuestionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L202) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `number` | `int` | `required` |
| `section_index` | `int` | `0` |
| `type` | `str` | `required` |
| `difficulty` | `str` | `required` |
| `cognitive_level` | `str` | `required` |
| `task` | `str \| None` | `None` |
| `points` | `float` | `required` |
| `estimated_minutes` | `float` | `required` |
| `topic` | `str` | `required` |
| `learning_objective` | `str` | `required` |
| `assessment_target` | `str` | `required` |
| `source_hint` | `str \| None` | `required` |
| `source_pages` | `list[str]` | `required` |
| `professor_question` | `str` | `required` |
| `outdated` | `bool` | `required` |
| `written` | `QuestionOut \| None` | `required` |

### PlanExamOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L223) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `status` | `str` | `required` |
| `error_message` | `str \| None` | `required` |

### QuestionPlanOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L229) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `status` | `Literal['none', 'planning', 'stopped', 'ready']` | `required` |
| `sections` | `list[PlannedSectionOut]` | `[]` |
| `questions` | `list[PlannedQuestionOut]` | `required` |
| `expected_questions` | `int \| None` | `None` |
| `tasks` | `dict[str, int] \| None` | `None` |
| `previous_tasks` | `dict[str, int] \| None` | `None` |
| `rationale` | `str \| None` | `required` |
| `warnings` | `list[str]` | `[]` |
| `summary` | `dict[str, Any] \| None` | `None` |
| `distribution_warnings` | `list[dict[str, Any]]` | `[]` |
| `exam` | `PlanExamOut \| None` | `None` |

### PlannedQuestionEditIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L247) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `type` | `Literal['mcq', 'short_answer', 'long_answer', 'problem']` | `required` |
| `difficulty` | `Literal['easy', 'medium', 'hard']` | `required` |
| `cognitive_level` | `Literal['remember', 'understand', 'apply', 'analyze', 'evaluate', 'create']` | `required` |
| `points` | `float` | `Field(gt=0, le=1000)` |
| `topic` | `str` | `Field(min_length=1, max_length=300)` |
| `assessment_target` | `str` | `Field(max_length=1000)` |
| `professor_question` | `str` | `Field(max_length=4000)` |

### PlanChangeIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L257) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `instruction` | `str` | `Field(min_length=1, max_length=2000)` |

### PlanWriteIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L261) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `replace` | `bool` | `False` |

### CreateExamOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L266) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `exam` | `ExamOut \| None` | `None` |
| `run` | `RunOut \| None` | `None` |

### QuestionResultOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L271) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `question` | `QuestionOut` | `required` |
| `change_summary` | `str \| None` | `None` |
| `notes` | `str \| None` | `None` |
| `distribution` | `dict[str, Any] \| None` | `None` |
| `distribution_warnings` | `list[dict[str, Any]]` | `[]` |

### ReviseQuestionIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L279) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `instruction` | `str \| None` | `Field(default=None, max_length=2000)` |
| `preset` | `Literal['harder', 'easier', 'application', 'clearer', 'shorter', 'alternative', 'replace'] \| None` | `None` |

### ApprovalIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L284) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `approved` | `bool` | `required` |

### RevisionOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L288) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `revision_number` | `int` | `required` |
| `source` | `str` | `required` |
| `instruction` | `str \| None` | `required` |
| `created_at` | `str` | `required` |
| `snapshot` | `dict[str, Any]` | `required` |

### VariantsOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L297) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `questions` | `list[QuestionOut]` | `required` |
| `skipped_versions` | `list[str]` | `required` |

### ReorderIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L302) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `question_ids` | `list[str]` | `Field(min_length=1, max_length=300)` |

### ReadinessCheckOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L306) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `status` | `Literal['ok', 'info', 'warning', 'serious', 'blocked']` | `required` |
| `label` | `str` | `required` |
| `detail` | `str \| None` | `required` |

### ReadinessOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L313) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `can_export` | `bool` | `required` |
| `requires_confirmation` | `bool` | `required` |
| `checks` | `list[ReadinessCheckOut]` | `required` |
| `answer_keys` | `dict[str, Any]` | `{}` |
| `versions` | `list[dict[str, Any]]` | `required` |
| `duration_minutes` | `int \| None` | `required` |

### FinalizeOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L323) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `finalized_at` | `str` | `required` |

### MessageOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L332) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `id` | `str` | `required` |
| `role` | `Literal['professor', 'assistant']` | `required` |
| `channel` | `Literal['text', 'voice']` | `required` |
| `content` | `str` | `required` |
| `created_at` | `str` | `required` |

### BuilderMessageIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L340) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `content` | `str` | `Field(min_length=1, max_length=4000)` |

### BuilderChatOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L344) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `reply` | `str` | `required` |
| `changed_question_ids` | `list[str]` | `required` |
| `run_id` | `str \| None` | `required` |

### TranscriptIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L350) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `role` | `Literal['professor', 'assistant']` | `required` |
| `content` | `str` | `Field(min_length=1, max_length=8000)` |

### ToolCallIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L355) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `arguments` | `dict[str, Any]` | `{}` |

### RealtimeSecretIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L359) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `purpose` | `Literal['setup', 'builder']` | `required` |
| `assessment_id` | `str \| None` | `None` |
| `exam_id` | `str \| None` | `None` |
| `setup` | `AssessmentSetup \| None` | `None` |
| `addressed` | `list[str]` | `Field(default=[], max_length=20)` |
| `source_ids` | `list[str]` | `Field(default=[], max_length=100)` |

### RealtimeSecretOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L370) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `client_secret` | `str` | `required` |
| `expires_at` | `int` | `required` |
| `model` | `str` | `required` |

### SetupToolIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L376) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `setup` | `AssessmentSetup` | `required` |
| `arguments` | `dict[str, Any]` | `{}` |
| `addressed` | `list[str]` | `Field(default=[], max_length=20)` |
| `source_ids` | `list[str]` | `Field(default=[], max_length=100)` |

### SetupToolOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L385) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `setup` | `AssessmentSetup` | `required` |
| `result` | `dict[str, Any]` | `required` |

### ChatMessageIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L390) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `role` | `Literal['professor', 'assistant']` | `required` |
| `content` | `str` | `Field(max_length=4000)` |

### SetupChatIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L395) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `setup` | `AssessmentSetup` | `required` |
| `messages` | `list[ChatMessageIn]` | `Field(min_length=1, max_length=40)` |
| `addressed` | `list[str]` | `Field(default=[], max_length=20)` |
| `source_ids` | `list[str]` | `Field(default=[], max_length=100)` |

### SetupChatOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L402) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `reply` | `str` | `required` |
| `setup` | `AssessmentSetup` | `required` |
| `changed_fields` | `list[str]` | `required` |
| `finished` | `bool` | `required` |
| `addressed` | `list[str]` | `required` |
| `source_ids` | `list[str]` | `required` |

### PreferencesOut

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L416) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `explicit_notes` | `str` | `required` |
| `learning_enabled` | `bool` | `required` |
| `learned` | `dict[str, Any]` | `required` |
| `updated_at` | `str \| None` | `required` |

### PreferencesIn

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L423) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `explicit_notes` | `str \| None` | `Field(default=None, max_length=2000)` |
| `learning_enabled` | `bool \| None` | `None` |

### AssessmentSetup

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L46) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `course_id` | `str \| None` | `None` |
| `exam_name` | `str` | `''` |
| `duration_minutes` | `int \| None` | `None` |
| `mcq_percentage` | `int \| None` | `None` |
| `subjective_percentage` | `int \| None` | `None` |
| `number_of_versions` | `int` | `1` |
| `easy_percentage` | `int \| None` | `None` |
| `medium_percentage` | `int \| None` | `None` |
| `hard_percentage` | `int \| None` | `None` |
| `learning_focus` | `str` | `'automatic'` |
| `bloom_distribution` | `dict[str, int] \| None` | `None` |
| `additional_notes` | `str` | `''` |
| `professor_prompt` | `str` | `''` |

Methods/validators: [from_row](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L68), [to_row](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L85), [errors](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L103), [fingerprint](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L128), [resolved_bloom](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L138), [duration_text](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L147), [format_text](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L151), [difficulty_text](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L157), [learning_focus_text](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/domain/setup.py#L163).

### QuestionEdit

[definition](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/question_revision.py#L94) · bases: `ApiModel`

| Field | Type | Default / validation |
|---|---|---|
| `prompt` | `str \| None` | `None` |
| `type` | `str \| None` | `None` |
| `difficulty` | `str \| None` | `None` |
| `cognitive_level` | `str \| None` | `None` |
| `points` | `float \| None` | `None` |
| `choices` | `list[dict[str, Any]] \| None` | `None` |
| `correct_choice` | `str \| None` | `None` |
| `subparts` | `list[dict[str, Any]] \| None` | `None` |
| `answer` | `str \| None` | `None` |
| `solution` | `str \| None` | `None` |
| `rubric` | `list[dict[str, Any]] \| None` | `None` |
| `explanation` | `str \| None` | `None` |
| `section_id` | `str \| None` | `None` |
| `estimated_minutes` | `float \| None` | `None` |

## Frontend transport and Server Action inventory

These files contain explicit request/action entry points. The full file index also records components and callers. Backend routes are not duplicated as Next route handlers.

- [frontend/src/app/auth/confirm/route.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/app/auth/confirm/route.ts#L1-L30): `GET`.
- [frontend/src/lib/api/client.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/client.ts#L1-L146): `accessToken`, `send`, `errorFrom`, `apiRequest`, `apiStream`, `apiDownload`, `errorMessage`.
- [frontend/src/lib/api/runs.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/runs.ts#L1-L78): `stageLabel`, `useRun`.
- [frontend/src/lib/api/types.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/types.ts#L1-L403): .

Owned Supabase Server Actions (outside FastAPI):

- [frontend/src/lib/assessments/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/assessments/actions.ts#L1-L194): `createAssessmentDraft`, `saveAssessmentDraft`, `deleteAssessment`. Calls validate session/ownership, write via Supabase under RLS, and refresh frontend route state.
- [frontend/src/lib/auth/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/auth/actions.ts#L1-L143): `login`, `signup`, `logout`. Calls validate session/ownership, write via Supabase under RLS, and refresh frontend route state.
- [frontend/src/lib/courses/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/courses/actions.ts#L1-L119): `createCourse`, `updateCourse`, `deleteCourse`. Calls validate session/ownership, write via Supabase under RLS, and refresh frontend route state.
- [frontend/src/lib/documents/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/documents/actions.ts#L1-L131): `recordUploadedDocument`, `removeDocument`. Calls validate session/ownership, write via Supabase under RLS, and refresh frontend route state.
- [frontend/src/lib/sources/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/sources/actions.ts#L1-L195): `findCourseSource`, `recordCourseSource`, `removeCourseSource`, `getCourseSourceUrl`, `setAssessmentSourceDocuments`. Calls validate session/ownership, write via Supabase under RLS, and refresh frontend route state.
