# Repository map and baseline history

**Verified baseline:** `main` at `d4d0ef3c8e8c874ee776d048b34d983118eb555b`. `git status --short` was empty immediately after clone. Git commit timestamp is 8 November 2026; audit date is 6 December. The documentation branch, if created, is not the audited application branch.

| Boundary | Responsibility | Start here |
|---|---|---|
| `frontend/src/app` | App Router pages, layout, confirmation handler, CSS | `workspace/assessments/[id]/question-plan/page.tsx` |
| `frontend/src/components` | Feature UI and local UI primitives | `assessment/assessment-form.tsx`, `exam/exam-workspace.tsx` |
| `frontend/src/lib` | Auth, queries/actions, HTTP client, types, voice | `api/client.ts`, `realtime/use-realtime-call.ts` |
| `frontend/tests` | Browser component tests and runtime mocks | `setup.tsx`, `mocks/realtime.ts` |
| `backend/app/api` | HTTP routes and dependencies | `assessments.py`, `exams.py` |
| `backend/app/services` | Document and assessment workflows | `question_plan.py`, `exam_generation.py` |
| `backend/app/ai` | Provider wrapper, shared prompts, tool schemas | `openai_service.py`, `prompts.py` |
| `backend/app/domain` | Pure setup, mark distributions, style measures | `setup.py`, `distribution.py` |
| `backend/app/schemas` | HTTP and structured AI contracts | `api.py`, `ai.py` |
| `backend/app/core` | Settings, auth, safe errors, timing | `config.py`, `security.py` |
| `backend/app/db` | Supabase HTTP adapter and Database protocol | `supabase.py` |
| `backend/app/assets` | AUB wordmark, export fonts and licensing | `README.md` |
| `backend/tests` | Fake-backed API/service regression tests | `conftest.py`, `fakes.py`, `model.py` |
| `supabase/migrations` | Authoritative repository schema evolution | Apply all nine in filename order |
| `.github/workflows` | CI, no deployment workflow found | `ci.yml` |
| `docs` | Prior feature documentation | Useful context; verify implementation |
| `output`, `tmp` | Tracked generated previews; two manual PDF scripts | Not application entry points |

## Selected historical transitions

Verified through Git history and the corresponding current code; commit subject alone does not establish runtime correctness.

| Commit | Architectural change/previous problem |
|---|---|
| `78838cf` | Reusable Course Sources added |
| `41a2b52` | Assessment selection integrated with reusable sources |
| `e3239fc` | Bloom, sources and undo extended through conversation tools |
| `f5e6cd5` | Reusable lecture profiles added |
| `365326d` | Formula/provenance and honest-coverage guards |
| `ec5c63c` | Prevented loss of values typed before form hydration; current form is inert before hydration |
| `2b5467e` | Reviewer fixes gained guarded history/change handling; ordinary edit paths still differ |
| `fd10cd1` | PDF slide words/images supplied while writing exams; former page-understanding comments are stale |
| `8af5a6d` | Cheap light model selected for routine tasks |
| `f70bb77` | Shared predicted-difficulty prompt rubric |
| `225f9ba`, `5f4124e` | Question plan and progressive planning UI |
| `d4d0ef3` | Optional answer keys for planned/full generation and manual question editing |

**Deprecated:** `exam_projects.difficulty` is explicitly deprecated by migration, kept to preserve old data. **Replaced implementation:** `document_pages` remains, but its migration describes a vision analysis module that no longer exists; current `slides.py` stores words and picture counts. Do not recreate the removed system merely to match an old comment.

The exact [file/symbol/dependency index](19_FILE_AND_SYMBOL_INDEX.md) includes per-file inspection scope. The [coverage ledger](20_AUDIT_COVERAGE.md) includes binaries and generated exclusions. Do not assume an unreferenced shared UI primitive is dead: barrels, framework routes and runtime registration require separate checks.
