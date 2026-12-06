# Development, deployment and environment contracts

**Verified repository configuration:** two separately started apps; Supabase migrations/local config; GitHub CI. **Unverified:** production frontend/backend hosting, Lightsail service, containers, DNS, TLS, secrets, quotas, deployed migrations, health probe wiring, logs/alerts, rollback implementation and scaling. Prior conversation infrastructure information is not independently established by this checkout. No Dockerfile, Compose, IaC, Procfile or production deploy script was found.

## Source-defined deployment topology

```mermaid
flowchart TD
  B["Browser"] --> N["Next.js process, local port 3000"]
  B --> F["Uvicorn / FastAPI, local port 8000"]
  N --> S["Supabase URL from config"]
  F --> S
  F --> O["OpenAI service"]
  B -->|"Ephemeral WebRTC session"| O
  G["GitHub CI"] --> C["Checks only; no deployment step"]
```

This diagram shows supported service relationships, not a confirmed production host.

## Reproducible commands (instructions, not actions performed by this audit)

Use Python **3.11** and Node **22**, matching CI. Backend uses Python 3.11 features such as TaskGroup/ExceptionGroup; no independent Python patch pin is committed. Frontend exact Next/React pins and lock resolutions are below. Avoid repo-root npm commands: root has only a small package-lock, not an application package.json.

```bash
# From repository root, on a development machine:
python3.11 -m venv backend/.venv
# Activate it with the platform's normal activation command.
cd backend
python -m pip install -r requirements-dev.txt
# Populate backend/.env from backend/.env.example using local values.
uvicorn app.main:app --reload
```

```bash
# Separate terminal, from repository root:
cd frontend
# Populate .env.local from .env.example using public settings.
npm ci
npm run dev
```

**Known blocker:** the audited frontend lockfile fails `npm ci` in the identified Node 22 CI run because @emnapi/runtime/core 1.11.3 entries are missing. An engineer must repair/review the lock under the intended toolchain before this command succeeds on that runner. This audit intentionally did not install or regenerate dependencies. With an already working install, scripts are `npm run dev`, `npm run build`, `npm start`, `npm run lint`, `npm test`. Generate route types before standalone type checking (`npx next typegen`, `npx tsc --noEmit`), as CI does. Install Chromium only on the development/CI machine authorized for dependencies.

For Supabase use the existing project and all nine SQL migrations in order; inspect before applying. `supabase start` is the local workflow when CLI and Docker are available; hosted migration instructions are in README. Auth redirects must match actual origins; local config currently site_url `http://127.0.0.1:3000`, while frontend/API examples use localhost. These hosts are not interchangeable for callback/cookie/CORS settings. `supabase/config.toml` references a seed.sql that is absent; do not promise a clean reset without resolving that setting. This audit ran no database commands.

## Production process requirements and limitations

A source-derived launch command is `uvicorn app.main:app --host 0.0.0.0 --port 8000` from backend and `npm run build` then `npm start` from frontend. They are proposed process commands, not a verified deployment recipe. Configure appropriate browser-facing API URL at frontend build time and CORS origin list at backend runtime, install bundled font assets, and supply Unicode fallback font if needed. No container image/CPU/memory/restart declaration is committed.

`/health` is a static liveness response, not a Supabase/OpenAI readiness check. The process contains its jobs and coordination state; stopping/restarting can interrupt work and lose locks. Multiple workers require shared coordination or explicit acceptance of duplicate/racing operations. Rollback procedures are not implemented; a proposed procedure is retain a known-good frontend/backend build, avoid destructive schema rollback, and verify compatibility before reverting code. Never apply migration rollback based solely on this suggestion.

## Environment variables

Backend Settings reads environment over backend/.env, ignores unknown dotenv keys. Names below are case-insensitive settings field equivalents. “Required” means required for that capability, not necessarily app startup. Secret values are intentionally absent.

| Variable | Default/type | Purpose and missing behavior | Exposure |
|---|---|---|---|
| NEXT_PUBLIC_SUPABASE_URL | required URL | Frontend Supabase config; getSupabaseConfig throws if absent; proxy bypasses refresh when unconfigured | Public |
| NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY | required string | Frontend client key; same missing behavior | Public |
| NEXT_PUBLIC_API_URL | http://localhost:8000 | Browser FastAPI origin, trailing slash removed | Public build-time |
| APP_NAME | ProfPilot AI API | API title/root name | Server, nonsensitive |
| CORS_ORIGINS | http://localhost:3000 | Comma-separated allowed browser origins | Server, nonsensitive |
| SUPABASE_URL | empty | Backend PostgREST/Storage/JWKS base; unavailable database/auth if missing | Public value, server consumer |
| SUPABASE_PUBLISHABLE_KEY | empty | Public key sent with user token; missing => not_configured | Public value, server consumer |
| OPENAI_API_KEY | unset SecretStr | Required for AI/embeddings/voice; lazy access => ai_not_configured | Secret server-only |
| REASONING_MODEL | gpt-6.1-sol | Structured assessment work | Server |
| LIGHT_MODEL | gpt-6-luna | Routine work and chat routing | Server |
| REALTIME_MODEL | gpt-realtime-2.1 | Browser voice session | Server; model name returned |
| REALTIME_VOICE | marin | Voice selection | Server |
| REALTIME_TRANSCRIPTION_MODEL | gpt-live-transcribe | Audio transcription | Server |
| EMBEDDING_MODEL | text-embedding-3-small | Embeddings | Server |
| EMBEDDING_DIMENSIONS | 1536 int | Must match SQL vector(1536); changing needs migration/re-embedding | Server |
| REALTIME_CLIENT_SECRET_SECONDS | 120 int | Clamped to 10–7200 by session creator | Server |
| OPENAI_TIMEOUT_SECONDS | 600 float | Provider call timeout | Server |
| OPENAI_MAX_RETRIES | 2 int | SDK retries; custom busy retries additional | Server |
| MAX_EXTRACTED_CHARACTERS | 2000000 int | Text trimming limit | Server |
| MAX_OCR_PAGES | 30 int | Scanned PDF transcription cap | Server |
| MAX_FIGURE_PAGES | 60 int | Informative-picture pages per read pass | Server |
| MAX_FILES_READ_AT_ONCE | 2 int | Pending document ingestion concurrency | Server |
| PAGE_RENDER_SCALE | 2.0 float | PDF page rendering | Server |
| PAGE_IMAGE_SIDE | 2048 int | Max image dimension supplied to writer | Server |
| MAX_CONCURRENT_GENERATION_CALLS | 6 int | Concurrent work per gather operation, not global | Server |
| PDF_FALLBACK_FONT | optional filesystem path | PDF Unicode fallback; system candidates attempted if absent | Server filesystem |
| PROFPILOT_LIVE_TESTS | unset / '1' | Opt-in paid live smoke tests | Test-only |
| NEXT_TELEMETRY_DISABLED | '1' in CI | Framework telemetry suppression | Build/CI |
| NODE_ENV | runtime-provided | Voice diagnostic logging suppressed in production | Framework runtime |

Supabase config additionally references `SUPABASE_AUTH_SMS_TWILIO_AUTH_TOKEN`, `SUPABASE_AUTH_EXTERNAL_APPLE_SECRET`, `S3_HOST`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` as optional local platform integrations; their associated integrations are disabled/experimental defaults, not current app dependencies. Consult the exact config for activation requirements. The [generated complete environment-reference inventory](#environment-reference-inventory) below covers code/config mentions without values.

Evidence: [backend/app/core/config.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/core/config.py#L1-L91), [backend/app/services/pdf_export.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/pdf_export.py#L1-L697), [frontend/src/lib/supabase/config.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/supabase/config.ts#L1-L17), [frontend/src/lib/api/client.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/client.ts#L1-L146), [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L1-L415), [.github/workflows/ci.yml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/.github/workflows/ci.yml#L1-L70).

## Exact direct frontend dependency versions

Manifest range vs audited lock resolution. Runtime availability was not verified; installation fails in identified CI. No third-party dependency source was reviewed.

| Dependency | Manifest | Lock version |
|---|---|---|
| `@base-ui/react` (dependencies) | `^1.8.0` | `1.8.0` |
| `@supabase/ssr` (dependencies) | `^0.12.7` | `0.12.7` |
| `@supabase/supabase-js` (dependencies) | `^2.117.2` | `2.117.2` |
| `class-variance-authority` (dependencies) | `^0.7.1` | `0.7.1` |
| `cn` (dependencies) | `^0.4.0` | `0.4.0` |
| `katex` (dependencies) | `^0.19.0` | `0.19.0` |
| `lucide-react` (dependencies) | `^1.51.0` | `1.51.0` |
| `next` (dependencies) | `16.3.8` | `16.3.8` |
| `next-themes` (dependencies) | `^0.4.6` | `0.4.6` |
| `react` (dependencies) | `19.2.8` | `19.2.8` |
| `react-dom` (dependencies) | `19.2.8` | `19.2.8` |
| `shadcn` (dependencies) | `^4.21.1` | `4.21.1` |
| `tw-animate-css` (dependencies) | `^1.4.0` | `1.4.0` |
| `@tailwindcss/postcss` (devDependencies) | `^4` | `4.3.3` |
| `@types/node` (devDependencies) | `^20` | `20.19.43` |
| `@types/react` (devDependencies) | `^19` | `19.3.0` |
| `@types/react-dom` (devDependencies) | `^19` | `19.3.0` |
| `@vitejs/plugin-react` (devDependencies) | `^5.2.0` | `5.2.0` |
| `@vitest/browser-playwright` (devDependencies) | `^4.1.11` | `4.1.11` |
| `eslint` (devDependencies) | `^9` | `9.39.5` |
| `eslint-config-next` (devDependencies) | `16.3.8` | `16.3.8` |
| `playwright` (devDependencies) | `^1.63.0` | `1.63.0` |
| `tailwindcss` (devDependencies) | `^4` | `4.3.3` |
| `typescript` (devDependencies) | `^5` | `5.9.3` |
| `vitest` (devDependencies) | `^4.1.11` | `4.1.11` |
| `vitest-browser-react` (devDependencies) | `^2.3.0` | `2.3.0` |

## Exact Python dependency pins

[backend/requirements.txt](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/requirements.txt#L1-L19)

- `fastapi==0.142.2`.
- `pydantic==2.13.5`.
- `pydantic-settings==2.15.0`.
- `uvicorn[standard]==0.54.0`.
- `openai==3.24.0`.
- `pyjwt[crypto]==2.15.1`.
- `pypdf==6.19.0`.
- `pypdfium2==5.14.0`.
- `python-pptx==1.0.2`.
- `python-docx==1.2.0`.
- `reportlab==5.0.1`.
- `pillow==12.3.0`.
- `matplotlib==3.11.2`.
[backend/requirements-dev.txt](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/requirements-dev.txt#L1-L7)

- `-r requirements.txt`.
- `pytest==9.1.1`.
- `httpx2==2.13.1`.
- `ruff==0.16.10`.

## Environment reference inventory

Names only, never configured secret values. Backend settings fields are in the environment table above. This table lists explicit env-reading references and Supabase platform env(...) placeholders; commented placeholders are labelled and do not imply an enabled integration.

| Name | Consumer | Reference status |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | [frontend/src/lib/api/client.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/api/client.ts#L10) | active reference |
| `NEXT_PUBLIC_API_URL` | [frontend/vitest.config.mts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/vitest.config.mts#L52) | active reference |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | [frontend/src/lib/supabase/config.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/supabase/config.ts#L5) | active reference |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | [frontend/vitest.config.mts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/vitest.config.mts#L51) | active reference |
| `NEXT_PUBLIC_SUPABASE_URL` | [frontend/src/lib/supabase/config.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/supabase/config.ts#L4) | active reference |
| `NEXT_PUBLIC_SUPABASE_URL` | [frontend/vitest.config.mts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/vitest.config.mts#L50) | active reference |
| `NODE_ENV` | [frontend/src/lib/realtime/use-realtime-call.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/realtime/use-realtime-call.ts#L61) | active reference |
| `OPENAI_API_KEY` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L102) | active reference |
| `PDF_FALLBACK_FONT` | [backend/app/services/pdf_export.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/pdf_export.py#L60) | active reference |
| `PROFPILOT_LIVE_TESTS` | [backend/tests/test_live_smoke.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/tests/test_live_smoke.py#L23) | active reference |
| `S3_ACCESS_KEY` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L402) | active reference |
| `S3_HOST` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L398) | active reference |
| `S3_REGION` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L400) | active reference |
| `S3_SECRET_KEY` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L404) | active reference |
| `SECRET_VALUE` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L58) | commented placeholder |
| `SECRET_VALUE` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L387) | commented placeholder |
| `SENDGRID_API_KEY` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L243) | commented placeholder |
| `SUPABASE_AUTH_EXTERNAL_APPLE_SECRET` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L327) | active reference |
| `SUPABASE_AUTH_SMS_TWILIO_AUTH_TOKEN` | [supabase/config.toml](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/supabase/config.toml#L295) | active reference |
