# Repository-defined database and private Storage

**Verified:** nine committed migrations define 17 public tables, vector extension, SQL functions/triggers/indexes/policies and private `assessment-files` bucket. **Unverified:** live schema, migration application, PostgreSQL extension versions, deployed RLS/grants/row cap, backups and data volumes. No database was connected or changed. The catalogue below reads migration declarations in order; later alterations supersede earlier definitions. Never apply only the initial create statements as a final schema.

## Ownership, entity lifecycle and relationships

Profiles are keyed by auth.users id; all other rows carry professor_id. Courses scope assessments and reusable sources. exam_projects is the assessment/draft entity, not a generated exam. Documents are direct assessment uploads or canonical course material; assessment_documents is the reusable selection join. Deleting an assessment deletes direct documents and join rows, while selected canonical sources survive. Deleting a referenced reusable source is rejected by join FK/trigger and restrictive Storage policy. Course deletion refuses canonical sources in application; SQL course_id references generally set null.

```mermaid
erDiagram
  direction TB
  AUTH_USERS ||--o| PROFILES : creates
  AUTH_USERS ||--o{ COURSES : owns
  COURSES o|--o{ EXAM_PROJECTS : scopes
  COURSES o|--o{ DOCUMENTS : scopes
  EXAM_PROJECTS o|--o{ DOCUMENTS : direct_upload
  EXAM_PROJECTS ||--o{ ASSESSMENT_DOCUMENTS : selects
  DOCUMENTS ||--o{ ASSESSMENT_DOCUMENTS : restricts_delete
  DOCUMENTS ||--o{ DOCUMENT_CHUNKS : embeds
  DOCUMENTS ||--o{ DOCUMENT_PAGES : page_words
  EXAM_PROJECTS ||--o| ASSESSMENT_STYLE_PROFILES : caches
  EXAM_PROJECTS ||--o| EXAMS : generates
  EXAM_PROJECTS ||--o{ AI_RUNS : tracks
  EXAMS ||--o{ EXAM_VERSIONS : contains
  EXAMS ||--o{ EXAM_SECTIONS : contains
  EXAM_VERSIONS ||--o{ EXAM_QUESTIONS : contains
  EXAM_SECTIONS o|--o{ EXAM_QUESTIONS : groups
  EXAM_QUESTIONS ||--o{ QUESTION_REVISIONS : snapshots
  EXAMS ||--o{ EXAM_BUILDER_MESSAGES : conversation
  AUTH_USERS ||--o| PROFESSOR_PREFERENCES : personalizes
  AUTH_USERS ||--o{ PREFERENCE_SIGNALS : records
```

The diagram omits repeated professor_id ownership FKs and optional figure-document / run-exam / signal-project edges for clarity. Columns and FK clauses below are authoritative. Question section composite FK enforces same exam but does not cascade section deletion; version composite FK cascades. Source join document FK restricts deletion. No student/submission/score entities or application-defined views are present.

## Table purpose, read/write consumers and lifecycle

| Table | Purpose and major consumers | Integrity/lifecycle |
|---|---|---|
| profiles | signup trigger; professor identity, workspace/auth queries | auth user cascade, owner id RLS |
| courses | frontend course actions/queries, setup and context | owner, code/name constraints; scoped parents |
| exam_projects | draft fields, enhanced prompt/spec envelope; assessment actions/context/interpreter/plan | owner; stale triggers; deletion cascades own work |
| documents | upload metadata/summary/knowledge/state; actions/ingestion/context | private object path unique; ready scope/dedup/deletion_pending |
| document_chunks | extracted chunks + vector; ingestion/retrieval | vector1536, doc/index unique; scope-copy trigger; no UPDATE grant |
| document_pages | page words + understanding status/search; slides/retrieval | doc/page unique, English generated FTS + GIN; current path text-first |
| assessment_style_profiles | cached previous-exam style | one per project, input hash/version; delete with project |
| assessment_documents | selected reusable course sources | composite primary key; restricted document delete; insert trigger + setter RPC |
| exams | saved generated exam, snapshot/review/finalization | one per project; state and json constraints |
| exam_versions | version label/position/summary | unique exam label/position; question composite FK |
| exam_sections | ordered headings/instructions | unique exam/position, same-exam FK for questions |
| exam_questions | authored content, optional keys, approval, refs | positive bounded points/time; types/choices; slot/version/order constraints |
| question_revisions | immutable pre-change snapshots | unique positive question/revision; no UPDATE grant; question cascade |
| ai_runs | job state/stage/heartbeat/usage/error | one running run per project/kind; no global lock; cleanup not automatic |
| professor_preferences | explicit notes + deterministic learned json | one owner row; notes <=2000 |
| preference_signals | accepted edit/finalization learning inputs | two signal kinds, payload object; project deletion sets null |
| exam_builder_messages | text/voice professor/assistant history | exam cascade, bounded content, role/channel constraints |

## Invariants and transaction boundaries

- UUID ids default gen_random_uuid; owner ids generally default auth.uid(); timestamps now() + set_updated_at trigger. User-controlled default ownership never replaces RLS WITH CHECK.
- Question ordering uses `reorder_exam_questions` RPC, validates full owned version membership and defers unique positions. Other record/history writes are separate PostgREST requests. Ordinary max(revision)+1 has a concurrency gap.
- `set_assessment_source_documents` locks project and validates ready, undeleted, same-owner/course canonical material, then changes selection atomically. Insertion trigger locks/checks documents; deletion reservation plus restrictive policies prevents references being added during source deletion. Course change clears selection and stale triggers invalidate spec.
- Stale spec triggers cover setup fields (including Bloom), direct document add/delete and source changes. They are not a complete content hash/version mechanism for every downstream saved exam. Changing enhanced brief alone does not reconcile structured spec.
- Answer-key migration deliberately removes NOT NULL from correct_choice and replaces MCQ check to allow null until requested. Do not restore the older mandatory-key constraint. Questions retain old keys marked stale after edits.
- Source knowledge/json spec/review/summary are denormalized caches/snapshots. Validate their version/hash/context, not merely JSON presence.
- RLS owner isolation, composite FKs and SQL source guards are verified declarations, not executed live-RLS tests. SQL functions use empty search_path; invoker RPCs keep caller auth, signup helper alone elevates for profile creation. Per-object grants/policies are indexed below.
- DB/Storage consistency spans services: upload object then metadata; deletion reservation then object removal then metadata deletion, with compensation. Failed network steps can leave orphan objects or partial multi-file deletion. There is no scheduled reconciliation worker.
- Adapter has no pagination; repository API max_rows=1000 can truncate broad queries. See F07. Vector nearest-neighbor matching and FTS page search are bounded RPCs, but broad assembly reads need independent pagination.

## Storage

Bucket `assessment-files` is private, 25 MiB per file, allowlisted PDF/PPTX/DOCX/TXT/PNG/JPEG/WebP. Owner folder is auth.uid; immutable UUID suffix avoids overwrites. Direct uploads: professor/assessment/category/uuid-filename. Reusable uploads: professor/course/sources/uuid-filename. Application checks Storage metadata before parsing, downloaded bytes determine actual hash; browser hash is a dedup hint. Source deletion reserves deletion_pending before Storage.delete; referenced canonical objects are protected by restrictive policy. Assessment removal only removes its direct files and then cascades DB rows; canonical sources survive. Folder enumeration cap 1000 and lack of periodic orphan cleanup are risks, not a proven production leak.

Backend uses public key + caller Bearer, never service role. `storage.objects` policies are part of this schema even though the platform creates that table. Global local Storage size is 50 MiB, bucket is more restrictive. No public signed-download/figure-preview API was found; backend downloads owned files to build AI image inputs/exports.

## Migration order, complete column/object catalogues

Each link points at the audited SHA. Base column declarations include types/defaults and inline constraints. Subsequent ALTER clauses record added/dropped/changed constraints and columns; evaluate them in order. Index/policy/function/trigger inventories include replacements for history rather than claiming each name is a distinct final object.

### [supabase/migrations/20261003135801_initial_schema.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L1)


#### profiles — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L37)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key references auth.users (id) on delete cascade` |
| `full_name` | `text` |
| `institution` | `text` |
| `department` | `text` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |

#### courses — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L46)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                references public.profiles (id) on delete cascade` |
| `code` | `text not null` |
| `name` | `text` |
| `description` | `text` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |

#### exam_projects — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L58)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                         references public.profiles (id) on delete cascade` |
| `course_id` | `uuid references public.courses (id) on delete set null` |
| `exam_name` | `text not null` |
| `duration_minutes` | `integer` |
| `mcq_percentage` | `integer` |
| `subjective_percentage` | `integer` |
| `number_of_versions` | `integer not null default 1` |
| `difficulty` | `text` |
| `additional_notes` | `text` |
| `professor_prompt` | `text` |
| `enhanced_prompt` | `text` |
| `exam_spec` | `jsonb` |
| `generation_mode` | `text` |
| `status` | `text not null default 'draft'` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `exam_projects_duration_positive     check (duration_minutes > 0)` |
| `constraint` | `exam_projects_versions_positive     check (number_of_versions > 0)` |
| `constraint` | `exam_projects_mcq_percentage_range     check (mcq_percentage between 0 and 100)` |
| `constraint` | `exam_projects_subjective_percentage_range     check (subjective_percentage between 0 and 100)` |
| `constraint` | `exam_projects_percentages_total_100     check (mcq_percentage + subjective_percentage = 100)` |

Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.profiles](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L143): `enable row level security`.
- [public.courses](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L144): `enable row level security`.
- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L145): `enable row level security`.

### [supabase/migrations/20261003163734_documents_and_storage.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L1)


#### documents — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L17)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                   references public.profiles (id) on delete cascade` |
| `course_id` | `uuid references public.courses (id) on delete set null` |
| `exam_project_id` | `uuid references public.exam_projects (id) on delete cascade` |
| `category` | `text not null` |
| `original_name` | `text not null` |
| `storage_path` | `text not null unique` |
| `mime_type` | `text` |
| `size_bytes` | `bigint` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `documents_category_valid     check (category in ('course_material', 'previous_exam', 'additional_attachment'))` |
| `constraint` | `documents_size_not_negative     check (size_bytes >= 0)` |

Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L50): `enable row level security`.

### [supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql#L1)


Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql#L21): `alter column exam_name drop not null`.
- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql#L25): `add constraint exam_projects_exam_name_not_blank check (btrim(exam_name) <> '')`.
- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql#L34): `add column easy_percentage smallint, add column medium_percentage smallint, add column hard_percentage smallint`.
- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005194656_optional_assessment_name_and_difficulty_distribution.sql#L41): `add constraint exam_projects_easy_percentage_range check (easy_percentage between 0 and 100), add constraint exam_projects_medium_percentage_range check (medium_percentage between 0 and 100), add constraint exam_projects_hard_percentage_range check (hard_percentage between 0 and 100), add constraint exam_projects_difficulty_distribution_valid check ( (easy_percentage is null and medium_percentage is null and hard_percentage is null) or ( easy_percentage is not null and medium_percentage is not null and hard_percentage is not null and easy_percentage + medium_percentage + hard_percentage = 100 ) )`.

### [supabase/migrations/20261005203838_assessment_ai_workflow.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L1)


#### document_chunks — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L58)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                    references public.profiles (id) on delete cascade` |
| `document_id` | `uuid not null references public.documents (id) on delete cascade` |
| `exam_project_id` | `uuid references public.exam_projects (id) on delete cascade` |
| `category` | `text not null` |
| `chunk_index` | `integer not null` |
| `content` | `text not null` |
| `page_start` | `integer` |
| `page_end` | `integer` |
| `location_label` | `text` |
| `token_estimate` | `integer` |
| `embedding` | `extensions.vector(1536)` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `document_chunks_index_not_negative check (chunk_index >= 0)` |
| `constraint` | `document_chunks_token_estimate_not_negative check (token_estimate >= 0)` |
| `constraint` | `document_chunks_content_not_empty check (length(content) > 0)` |
| `constraint` | `document_chunks_category_valid     check (category in ('course_material', 'previous_exam', 'additional_attachment'))` |
| `constraint` | `document_chunks_unique_index unique (document_id, chunk_index)` |

#### assessment_style_profiles — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L250)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                       references public.profiles (id) on delete cascade` |
| `exam_project_id` | `uuid not null unique                       references public.exam_projects (id) on delete cascade` |
| `source_hash` | `text not null` |
| `source_document_ids` | `uuid[] not null` |
| `profile` | `jsonb not null` |
| `model` | `text` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |

#### exams — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L274)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                    references public.profiles (id) on delete cascade` |
| `exam_project_id` | `uuid not null unique                    references public.exam_projects (id) on delete cascade` |
| `mode` | `text not null` |
| `status` | `text not null default 'generating'` |
| `spec_snapshot` | `jsonb not null` |
| `enhanced_prompt_snapshot` | `text` |
| `plan` | `jsonb` |
| `review` | `jsonb` |
| `review_status` | `text not null default 'not_run'` |
| `reviewed_at` | `timestamptz` |
| `error_message` | `text` |
| `finalized_at` | `timestamptz` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `exams_mode_valid check (mode in ('full', 'interactive'))` |
| `constraint` | `exams_status_valid check (status in ('generating', 'building', 'ready', 'failed'))` |
| `constraint` | `exams_review_status_valid     check (review_status in ('not_run', 'running', 'passed', 'needs_attention', 'failed'))` |

#### exam_versions — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L307)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                references public.profiles (id) on delete cascade` |
| `exam_id` | `uuid not null references public.exams (id) on delete cascade` |
| `label` | `text not null` |
| `position` | `integer not null` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `exam_versions_label_valid check (label ~ '^[A-Z]$')` |
| `constraint` | `exam_versions_position_positive check (position > 0)` |
| `constraint` | `exam_versions_unique_label unique (exam_id, label)` |
| `constraint` | `exam_versions_unique_position unique (exam_id, position)` |
| `constraint` | `exam_versions_id_exam_unique unique (id, exam_id)` |

#### exam_sections — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L327)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                references public.profiles (id) on delete cascade` |
| `exam_id` | `uuid not null references public.exams (id) on delete cascade` |
| `position` | `integer not null` |
| `title` | `text not null` |
| `instructions` | `text` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `exam_sections_position_positive check (position > 0)` |
| `constraint` | `exam_sections_title_length check (length(title) between 1 and 200)` |
| `constraint` | `exam_sections_unique_position unique (exam_id, position)     deferrable initially immediate` |
| `constraint` | `exam_sections_id_exam_unique unique (id, exam_id)` |

#### exam_questions — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L347)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                         references public.profiles (id) on delete cascade` |
| `exam_id` | `uuid not null references public.exams (id) on delete cascade` |
| `version_id` | `uuid not null` |
| `section_id` | `uuid` |
| `slot_id` | `uuid not null default gen_random_uuid()` |
| `position` | `integer not null` |
| `type` | `text not null` |
| `difficulty` | `text not null` |
| `points` | `numeric(6, 2) not null` |
| `prompt` | `text not null` |
| `choices` | `jsonb` |
| `correct_choice` | `text` |
| `subparts` | `jsonb` |
| `answer` | `text` |
| `solution` | `text` |
| `rubric` | `jsonb` |
| `explanation` | `text` |
| `concepts` | `text[] not null default '{}'` |
| `learning_objectives` | `text[] not null default '{}'` |
| `source_refs` | `jsonb not null default '[]'` |
| `figure_document_id` | `uuid references public.documents (id) on delete set null` |
| `estimated_minutes` | `numeric(5, 1)` |
| `status` | `text not null default 'draft'` |
| `needs_solution_review` | `boolean not null default false` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `exam_questions_version_fkey foreign key (version_id, exam_id)     references public.exam_versions (id, exam_id) on delete cascade` |
| `constraint` | `exam_questions_section_fkey foreign key (section_id, exam_id)     references public.exam_sections (id, exam_id)` |
| `constraint` | `exam_questions_type_valid     check (type in ('mcq', 'short_answer', 'long_answer', 'problem'))` |
| `constraint` | `exam_questions_difficulty_valid     check (difficulty in ('easy', 'medium', 'hard'))` |
| `constraint` | `exam_questions_status_valid check (status in ('draft', 'approved'))` |
| `constraint` | `exam_questions_points_range check (points > 0 and points <= 1000)` |
| `constraint` | `exam_questions_position_positive check (position > 0)` |
| `constraint` | `exam_questions_prompt_length check (length(prompt) between 1 and 20000)` |
| `constraint` | `exam_questions_estimated_minutes_positive check (estimated_minutes > 0)` |
| `constraint` | `exam_questions_choices_shape check (     case       when type = 'mcq' then         choices is not null         and jsonb_typeof(choices) = 'array'         and jsonb_array_length(choices) between 2 and 8         and correct_choice is not null         and choices @> jsonb_build_array(jsonb_build_object('id', correct_choice))       else choices is null and correct_choice is null     end   )` |
| `constraint` | `exam_questions_subparts_shape     check (subparts is null or jsonb_typeof(subparts) = 'array')` |
| `constraint` | `exam_questions_rubric_shape     check (rubric is null or jsonb_typeof(rubric) = 'array')` |
| `constraint` | `exam_questions_source_refs_shape check (jsonb_typeof(source_refs) = 'array')` |
| `constraint` | `exam_questions_unique_position unique (version_id, position)     deferrable initially immediate` |
| `constraint` | `exam_questions_unique_slot unique (version_id, slot_id)` |

#### question_revisions — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L431)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                   references public.profiles (id) on delete cascade` |
| `question_id` | `uuid not null references public.exam_questions (id) on delete cascade` |
| `revision_number` | `integer not null` |
| `source` | `text not null` |
| `instruction` | `text` |
| `snapshot` | `jsonb not null` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `question_revisions_source_valid check (     source in ('ai_revision', 'manual_edit', 'ai_review_fix', 'solution_regenerated', 'restore')   )` |
| `constraint` | `question_revisions_number_positive check (revision_number > 0)` |
| `constraint` | `question_revisions_unique_number unique (question_id, revision_number)` |

#### ai_runs — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L462)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                   references public.profiles (id) on delete cascade` |
| `exam_project_id` | `uuid not null references public.exam_projects (id) on delete cascade` |
| `exam_id` | `uuid references public.exams (id) on delete cascade` |
| `kind` | `text not null` |
| `status` | `text not null default 'running'` |
| `stage` | `text` |
| `error_message` | `text` |
| `input_tokens` | `integer not null default 0` |
| `output_tokens` | `integer not null default 0` |
| `started_at` | `timestamptz not null default now()` |
| `heartbeat_at` | `timestamptz not null default now()` |
| `finished_at` | `timestamptz` |
| `constraint` | `ai_runs_kind_valid check (     kind in ('document_processing', 'interpretation', 'generation', 'review', 'versioning')   )` |
| `constraint` | `ai_runs_status_valid check (status in ('running', 'succeeded', 'failed'))` |
| `constraint` | `ai_runs_tokens_not_negative check (input_tokens >= 0 and output_tokens >= 0)` |

#### professor_preferences — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L500)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `professor_id` | `uuid primary key default auth.uid()                    references public.profiles (id) on delete cascade` |
| `explicit_notes` | `text` |
| `learned` | `jsonb not null default '{}'` |
| `learning_enabled` | `boolean not null default true` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `professor_preferences_notes_length check (length(explicit_notes) <= 2000)` |

#### preference_signals — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L515)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                   references public.profiles (id) on delete cascade` |
| `exam_project_id` | `uuid references public.exam_projects (id) on delete set null` |
| `kind` | `text not null` |
| `payload` | `jsonb not null` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `preference_signals_kind_valid     check (kind in ('exam_finalized', 'revision_accepted'))` |
| `constraint` | `preference_signals_payload_object check (jsonb_typeof(payload) = 'object')` |

#### exam_builder_messages — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L539)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                references public.profiles (id) on delete cascade` |
| `exam_id` | `uuid not null references public.exams (id) on delete cascade` |
| `role` | `text not null` |
| `channel` | `text not null default 'text'` |
| `content` | `text not null` |
| `created_at` | `timestamptz not null default now()` |
| `constraint` | `exam_builder_messages_role_valid check (role in ('professor', 'assistant'))` |
| `constraint` | `exam_builder_messages_channel_valid check (channel in ('text', 'voice'))` |
| `constraint` | `exam_builder_messages_content_length check (length(content) between 1 and 8000)` |

Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L35): `add column processing_status text not null default 'pending', add column processing_error text, add column processed_at timestamptz, add column content_sha256 text, add column page_count integer, add column extracted_characters integer, add column summary jsonb, add constraint documents_processing_status_valid check (processing_status in ('pending', 'processing', 'ready', 'failed')), add constraint documents_page_count_not_negative check (page_count >= 0), add constraint documents_extracted_characters_not_negative check (extracted_characters >= 0)`.
- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L171): `add column spec_status text not null default 'none', add column spec_generated_at timestamptz, add column spec_approved_at timestamptz, add constraint exam_projects_spec_status_valid check (spec_status in ('none', 'draft', 'approved', 'stale')), add constraint exam_projects_generation_mode_valid check (generation_mode in ('full', 'interactive'))`.
- [public.document_chunks](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L630): `enable row level security`.
- [public.assessment_style_profiles](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L631): `enable row level security`.
- [public.exams](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L632): `enable row level security`.
- [public.exam_versions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L633): `enable row level security`.
- [public.exam_sections](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L634): `enable row level security`.
- [public.exam_questions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L635): `enable row level security`.
- [public.question_revisions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L636): `enable row level security`.
- [public.ai_runs](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L637): `enable row level security`.
- [public.professor_preferences](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L638): `enable row level security`.
- [public.preference_signals](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L639): `enable row level security`.
- [public.exam_builder_messages](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L640): `enable row level security`.

### [supabase/migrations/20261016120000_bloom_learning_focus.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016120000_bloom_learning_focus.sql#L1)


Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.exam_projects](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016120000_bloom_learning_focus.sql#L47): `add column learning_focus text not null default 'automatic', add column bloom_distribution jsonb, add constraint exam_projects_learning_focus_valid check (learning_focus in ('automatic', 'balanced', 'practical', 'critical', 'custom')), add constraint exam_projects_bloom_distribution_valid check ( (learning_focus <> 'custom' and bloom_distribution is null) or ( learning_focus = 'custom' and bloom_distribution is not null and coalesce(public.is_bloom_distribution(bloom_distribution), false) ) )`.
- [public.exam_questions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016120000_bloom_learning_focus.sql#L103): `add column cognitive_level text, add constraint exam_questions_cognitive_level_valid check (cognitive_level in ('remember', 'understand', 'apply', 'analyze', 'evaluate', 'create'))`.

### [supabase/migrations/20261016160000_course_sources.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L1)


#### assessment_documents — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L12)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `exam_project_id` | `uuid not null     references public.exam_projects (id) on delete cascade` |
| `document_id` | `uuid not null     references public.documents (id) on delete restrict` |
| `professor_id` | `uuid not null default auth.uid()     references public.profiles (id) on delete cascade` |
| `created_at` | `timestamptz not null default now()` |
| `primary` | `key (exam_project_id, document_id)` |

Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L9): `add column deletion_pending boolean not null default false`.
- [public.assessment_documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L38): `enable row level security`.

### [supabase/migrations/20261018120000_lecture_knowledge.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261018120000_lecture_knowledge.sql#L1)


Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.documents](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261018120000_lecture_knowledge.sql#L13): `add column knowledge jsonb`.

### [supabase/migrations/20261028120000_page_understanding.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L1)


#### document_pages — [create declaration](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L11)

| Column / table rule | Type, default and constraint declaration |
|---|---|
| `id` | `uuid primary key default gen_random_uuid()` |
| `professor_id` | `uuid not null default auth.uid()                     references public.profiles (id) on delete cascade` |
| `document_id` | `uuid not null references public.documents (id) on delete cascade` |
| `page_number` | `integer not null` |
| `status` | `text not null default 'pending'` |
| `text_layer` | `text` |
| `analysis` | `jsonb` |
| `verification` | `jsonb` |
| `search_text` | `text` |
| `search` | `tsvector generated always as (to_tsvector('english', coalesce(search_text, ''))) stored` |
| `error` | `text` |
| `attempts` | `integer not null default 0` |
| `content_sha256` | `text` |
| `analysis_version` | `integer not null default 1` |
| `model` | `text` |
| `created_at` | `timestamptz not null default now()` |
| `updated_at` | `timestamptz not null default now()` |
| `constraint` | `document_pages_page_positive check (page_number > 0)` |
| `constraint` | `document_pages_status_valid check (status in ('pending', 'analysed', 'blank', 'failed'))` |
| `constraint` | `document_pages_attempts_not_negative check (attempts >= 0)` |
| `constraint` | `document_pages_unique_page unique (document_id, page_number)` |

Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.document_pages](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L50): `enable row level security`.

### [supabase/migrations/20261108120000_optional_answer_keys.sql](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261108120000_optional_answer_keys.sql#L1)


Alterations (chronological; constraints/defaults may replace earlier declarations):

- [public.exam_questions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261108120000_optional_answer_keys.sql#L4): `drop constraint exam_questions_choices_shape`.
- [public.exam_questions](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261108120000_optional_answer_keys.sql#L6): `add constraint exam_questions_choices_shape check ( case when type = 'mcq' then choices is not null and jsonb_typeof(choices) = 'array' and jsonb_array_length(choices) between 2 and 8 and ( correct_choice is null or choices @> jsonb_build_array(jsonb_build_object('id', correct_choice)) ) else choices is null and correct_choice is null end )`.

## Functions, indexes, triggers and RLS policies

All declarations/replacements below were examined. Links contain exact predicates/function bodies; policy expressions enforce owner and, where needed, owned-parent joins. RLS enablement/grants are in migration ALTER/grant statements, not inferred from policy names. No application SQL view definition was found.

| Object | Target/action | Evidence |
|---|---|---|
| Function `public.set_updated_at` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L18) |
| Function `public.handle_new_user` | SECURITY DEFINER; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L118) |
| Index `courses_professor_id_idx` | public.courses | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L93) |
| Index `exam_projects_professor_id_idx` | public.exam_projects | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L94) |
| Index `exam_projects_course_id_idx` | public.exam_projects | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L95) |
| Trigger `set_profiles_updated_at` | public.profiles; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L97) |
| Trigger `set_courses_updated_at` | public.courses; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L101) |
| Trigger `set_exam_projects_updated_at` | public.exam_projects; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L105) |
| Trigger `on_auth_user_created` | auth.users; after insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L134) |
| Policy `"Professors can view their own profile"` | public.profiles; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L151) |
| Policy `"Professors can update their own profile"` | public.profiles; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L156) |
| Policy `"Professors can view their own courses"` | public.courses; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L164) |
| Policy `"Professors can create their own courses"` | public.courses; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L169) |
| Policy `"Professors can update their own courses"` | public.courses; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L174) |
| Policy `"Professors can delete their own courses"` | public.courses; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L180) |
| Policy `"Professors can view their own exam projects"` | public.exam_projects; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L188) |
| Policy `"Professors can create their own exam projects"` | public.exam_projects; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L193) |
| Policy `"Professors can update their own exam projects"` | public.exam_projects; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L207) |
| Policy `"Professors can delete their own exam projects"` | public.exam_projects; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003135801_initial_schema.sql#L222) |
| Index `documents_professor_id_idx` | public.documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L41) |
| Index `documents_course_id_idx` | public.documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L42) |
| Index `documents_exam_project_id_idx` | public.documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L43) |
| Policy `"Professors can view their own documents"` | public.documents; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L52) |
| Policy `"Professors can add their own documents"` | public.documents; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L60) |
| Policy `"Professors can update their own documents"` | public.documents; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L82) |
| Policy `"Professors can delete their own documents"` | public.documents; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L105) |
| Policy `"Professors can upload assessment files to their own folder"` | storage.objects; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L144) |
| Policy `"Professors can read their own assessment files"` | storage.objects; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L152) |
| Policy `"Professors can delete their own assessment files"` | storage.objects; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261003163734_documents_and_storage.sql#L160) |
| Function `public.set_document_chunk_scope` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L94) |
| Function `public.match_document_chunks` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L123) |
| Function `public.mark_exam_spec_stale` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L184) |
| Function `public.mark_exam_spec_stale_for_documents` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L215) |
| Function `public.reorder_exam_questions` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L592) |
| Index `document_chunks_professor_id_idx` | public.document_chunks | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L85) |
| Index `document_chunks_exam_project_category_idx` | public.document_chunks | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L86) |
| Index `document_chunks_embedding_idx` | public.document_chunks | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L89) |
| Index `assessment_style_profiles_professor_id_idx` | public.assessment_style_profiles | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L266) |
| Index `exams_professor_id_idx` | public.exams | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L305) |
| Index `exam_versions_professor_id_idx` | public.exam_versions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L325) |
| Index `exam_sections_professor_id_idx` | public.exam_sections | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L345) |
| Index `exam_questions_professor_id_idx` | public.exam_questions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L424) |
| Index `exam_questions_exam_id_idx` | public.exam_questions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L425) |
| Index `exam_questions_version_exam_idx` | public.exam_questions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L427) |
| Index `exam_questions_section_exam_idx` | public.exam_questions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L428) |
| Index `exam_questions_figure_document_id_idx` | public.exam_questions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L429) |
| Index `question_revisions_professor_id_idx` | public.question_revisions | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L455) |
| Index `ai_runs_professor_id_idx` | public.ai_runs | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L488) |
| Index `ai_runs_exam_project_id_idx` | public.ai_runs | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L489) |
| Index `ai_runs_exam_id_idx` | public.ai_runs | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L490) |
| Index `ai_runs_one_running_per_kind` | public.ai_runs | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L492) |
| Index `preference_signals_professor_id_idx` | public.preference_signals | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L529) |
| Index `preference_signals_exam_project_id_idx` | public.preference_signals | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L531) |
| Index `exam_builder_messages_exam_id_idx` | public.exam_builder_messages | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L554) |
| Index `exam_builder_messages_professor_id_idx` | public.exam_builder_messages | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L556) |
| Trigger `set_document_chunk_scope` | public.document_chunks; before insert or update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L117) |
| Trigger `mark_exam_spec_stale` | public.exam_projects; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L210) |
| Trigger `mark_exam_spec_stale_for_documents` | public.documents; after insert or delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L241) |
| Trigger `set_assessment_style_profiles_updated_at` | public.assessment_style_profiles; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L564) |
| Trigger `set_exams_updated_at` | public.exams; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L568) |
| Trigger `set_exam_sections_updated_at` | public.exam_sections; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L572) |
| Trigger `set_exam_questions_updated_at` | public.exam_questions; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L576) |
| Trigger `set_professor_preferences_updated_at` | public.professor_preferences; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L580) |
| Policy `"Professors can view their own document chunks"` | public.document_chunks; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L645) |
| Policy `"Professors can add chunks to their own documents"` | public.document_chunks; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L650) |
| Policy `"Professors can delete their own document chunks"` | public.document_chunks; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L661) |
| Policy `"Professors can view their own style profiles"` | public.assessment_style_profiles; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L668) |
| Policy `"Professors can create style profiles for their own assessments"` | public.assessment_style_profiles; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L673) |
| Policy `"Professors can update their own style profiles"` | public.assessment_style_profiles; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L684) |
| Policy `"Professors can delete their own style profiles"` | public.assessment_style_profiles; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L696) |
| Policy `"Professors can view their own exams"` | public.exams; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L703) |
| Policy `"Professors can create exams for their own assessments"` | public.exams; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L708) |
| Policy `"Professors can update their own exams"` | public.exams; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L719) |
| Policy `"Professors can delete their own exams"` | public.exams; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L731) |
| Policy `"Professors can view their own exam versions"` | public.exam_versions; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L738) |
| Policy `"Professors can create versions of their own exams"` | public.exam_versions; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L743) |
| Policy `"Professors can update their own exam versions"` | public.exam_versions; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L753) |
| Policy `"Professors can delete their own exam versions"` | public.exam_versions; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L764) |
| Policy `"Professors can view their own exam sections"` | public.exam_sections; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L771) |
| Policy `"Professors can create sections of their own exams"` | public.exam_sections; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L776) |
| Policy `"Professors can update their own exam sections"` | public.exam_sections; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L786) |
| Policy `"Professors can delete their own exam sections"` | public.exam_sections; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L797) |
| Policy `"Professors can view their own exam questions"` | public.exam_questions; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L805) |
| Policy `"Professors can create questions in their own exams"` | public.exam_questions; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L810) |
| Policy `"Professors can update their own exam questions"` | public.exam_questions; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L827) |
| Policy `"Professors can delete their own exam questions"` | public.exam_questions; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L845) |
| Policy `"Professors can view their own question revisions"` | public.question_revisions; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L852) |
| Policy `"Professors can record revisions of their own questions"` | public.question_revisions; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L857) |
| Policy `"Professors can delete their own question revisions"` | public.question_revisions; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L868) |
| Policy `"Professors can view their own AI runs"` | public.ai_runs; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L875) |
| Policy `"Professors can start AI runs for their own assessments"` | public.ai_runs; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L880) |
| Policy `"Professors can update their own AI runs"` | public.ai_runs; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L897) |
| Policy `"Professors can delete their own AI runs"` | public.ai_runs; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L915) |
| Policy `"Professors can view their own preferences"` | public.professor_preferences; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L922) |
| Policy `"Professors can create their own preferences"` | public.professor_preferences; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L927) |
| Policy `"Professors can update their own preferences"` | public.professor_preferences; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L932) |
| Policy `"Professors can delete their own preferences"` | public.professor_preferences; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L938) |
| Policy `"Professors can view their own preference signals"` | public.preference_signals; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L945) |
| Policy `"Professors can record their own preference signals"` | public.preference_signals; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L950) |
| Policy `"Professors can delete their own preference signals"` | public.preference_signals; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L964) |
| Policy `"Professors can view their own builder messages"` | public.exam_builder_messages; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L971) |
| Policy `"Professors can add builder messages to their own exams"` | public.exam_builder_messages; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L976) |
| Policy `"Professors can delete their own builder messages"` | public.exam_builder_messages; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261005203838_assessment_ai_workflow.sql#L986) |
| Function `public.is_bloom_distribution` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016120000_bloom_learning_focus.sql#L27) |
| Function `public.mark_exam_spec_stale` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016120000_bloom_learning_focus.sql#L74) |
| Function `public.set_assessment_source_documents` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L76) |
| Function `public.check_assessment_source_selection` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L140) |
| Function `public.protect_referenced_course_source` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L172) |
| Function `public.clear_sources_on_assessment_course_change` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L212) |
| Function `public.match_document_chunks` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L231) |
| Index `assessment_documents_professor_id_idx` | public.assessment_documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L23) |
| Index `assessment_documents_document_id_idx` | public.assessment_documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L25) |
| Index `documents_unique_course_source_digest_idx` | public.documents | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L31) |
| Trigger `mark_exam_spec_stale_for_assessment_documents` | public.assessment_documents; after insert or delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L136) |
| Trigger `check_assessment_source_selection` | public.assessment_documents; before insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L166) |
| Trigger `protect_referenced_course_source` | public.documents; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L191) |
| Trigger `clear_sources_on_assessment_course_change` | public.exam_projects; after update of course_id | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L225) |
| Policy `"Professors can view their assessment sources"` | public.assessment_documents; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L40) |
| Policy `"Professors can select their course sources"` | public.assessment_documents; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L45) |
| Policy `"Professors can unselect their assessment sources"` | public.assessment_documents; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L64) |
| Policy `"Course source objects require a deletion reservation"` | storage.objects; restrictive; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261016160000_course_sources.sql#L198) |
| Function `public.search_document_pages` | invoker; empty search_path | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L91) |
| Index `document_pages_professor_id_idx` | public.document_pages | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L42) |
| Index `document_pages_document_status_idx` | public.document_pages | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L43) |
| Index `document_pages_search_idx` | public.document_pages | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L44) |
| Trigger `set_document_pages_updated_at` | public.document_pages; before update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L46) |
| Policy `"Professors can view their own document pages"` | public.document_pages; select | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L52) |
| Policy `"Professors can add pages to their own documents"` | public.document_pages; insert | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L57) |
| Policy `"Professors can update their own document pages"` | public.document_pages; update | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L68) |
| Policy `"Professors can delete their own document pages"` | public.document_pages; delete | [source](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/migrations/20261028120000_page_understanding.sql#L80) |

Consumers and application operations are mapped in [11](11_API_REFERENCE.md), [19](19_FILE_AND_SYMBOL_INDEX.md). Detailed source lifecycle and compensation: [09](09_DOCUMENT_PROCESSING.md); security evidence [12](12_AUTHENTICATION_AND_SECURITY.md).
