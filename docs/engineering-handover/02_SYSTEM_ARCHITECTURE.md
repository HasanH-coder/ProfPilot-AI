# Verified system architecture

**Baseline:** `d4d0ef3`. Two independent applications share a Supabase project. There is no repo-root application package or checked-in production deployment manifest.

## Overall architecture

```mermaid
flowchart TD
  B["Professor browser"] -->|"Pages and Server Actions"| N["Next.js frontend"]
  B -->|"Bearer JSON / NDJSON"| F["FastAPI assessment service"]
  B -->|"Publishable key and session"| S["Supabase Auth, Postgres, Storage"]
  N -->|"Request cookies and RLS"| S
  F -->|"Professor access token and RLS"| S
  F -->|"Server API key"| O["OpenAI"]
  B -->|"Ephemeral secret and WebRTC"| O
```

Evidence: [frontend/src/lib/api/client.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/client.ts#L1-L146), [frontend/src/lib/supabase/server.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/supabase/server.ts#L1-L37), [backend/app/main.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/main.py#L1-L45), [backend/app/db/supabase.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/db/supabase.py#L1-L282), [backend/app/services/realtime_session.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/realtime_session.py#L1-L119).

## Communication and trust boundaries

```mermaid
flowchart TD
  U["User action"] --> C{"Operation"}
  C -->|"Draft, course, upload record"| A["Next.js Server Action"]
  C -->|"AI, exam, key, export"| R["Browser API client"]
  A -->|"Session-scoped Supabase client"| D["Postgres RLS and Storage policies"]
  R -->|"Authorization Bearer token"| V["FastAPI JWT verification"]
  V -->|"Database interface"| D
  V -->|"AI service"| M["OpenAI structured output or tools"]
```

The API address and Supabase publishable key are public configuration. The OpenAI key is backend-only. Browser-supplied professor ids are not used as backend identities. Supabase's Auth signing keys validate JWTs; PostgREST and Storage receive the same professor token. Database ownership and business editability differ: RLS prevents cross-user access, but does not enforce every workflow/approval rule for an authenticated owner.

## Backend decomposition

`api/` validates request shape and starts jobs; `services/` coordinates capability-specific workflows; `schemas/ai.py` defines structured model outputs; `schemas/api.py` defines HTTP payloads; `domain/` holds setup/distribution/style calculations; `db/` implements user-scoped PostgREST/Storage; `ai/` centralizes prompts, tools and provider calls. Reserved `agents/` and `models/` are not active orchestration/ORM layers.

Long operations use process-local asyncio tasks with persisted `ai_runs` status and 30-second heartbeats. Three minutes without a heartbeat reads as interrupted. This is not a durable queue. Single-document background ingestion uses FastAPI BackgroundTasks plus process-local registries rather than `ai_runs`. The text builder may stream tool-start/done/error NDJSON while the actual tools continue on a detached task if the browser disconnects.

## State layers

| Layer | State | Authority |
|---|---|---|
| Setup UI | Form values, pending files, selected ids | Unsaved local state until actions succeed |
| `exam_projects` | Saved setup, brief, spec envelope, approval, mutable question plan | Current assessment requirements |
| `exams` | Spec/brief snapshot, saved plan, review, status | Snapshot of generated artifact intention |
| `exam_questions` | Structured prompt/choices/parts/key/rubrics, slot/position | Actual saved content, used for export |
| `question_revisions` | Pre-change snapshots | Restore source, not full event log |
| `documents` + chunks/pages | Metadata, immutable bytes reference, extracted evidence, derived knowledge | Source evidence; knowledge summaries are derived |
| `ai_runs` | Status/stage/usage | Progress, not proof of a complete/valid exam |

An important limitation is that later AI work reloads current assessment context even though `exams` holds snapshots. See F06 in [findings](16_TECHNICAL_DEBT_AND_BUGS.md).

## Inferred design rationale

These are **Inferred**, not author-confirmed: user-token propagation reduces the backend's authority; structured questions make targeted edits and safe student exports possible; cached profiles/hash reuse avoid repeated paid analysis; parallel batches reduce latency while preserving planned position; separate light/reasoning models control cost. None of these choices proves deployed isolation or benchmark performance.

Detailed lifecycle diagrams: [auth](12_AUTHENTICATION_AND_SECURITY.md), [generation](07_ASSESSMENT_GENERATION.md), [correction boundary](08_ASSESSMENT_CORRECTION.md), [ingestion](09_DOCUMENT_PROCESSING.md), [AI execution](06_AI_AND_AGENTIC_SYSTEM.md), [ERD](10_DATABASE_AND_STORAGE.md), [deployment](13_DEPLOYMENT_AND_INFRASTRUCTURE.md).
