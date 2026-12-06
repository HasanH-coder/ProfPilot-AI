# Authentication, authorization and security review

**Scope:** Static code/migration review, fake-test inspection and identified historical CI. No live user data, database, keys, deployment configuration or exploit testing was accessed. A source-level control is **Verified in repository**, not proof of correct production deployment.

## Authentication/session lifecycle

```mermaid
flowchart TD
  A["Email and password"] --> S["Supabase Auth"]
  S --> C["SSR session cookies in browser"]
  C --> P["Next.js proxy getClaims and refresh"]
  P --> W["Page or Server Action getCurrentProfessor"]
  C --> B["Browser getSession, refresh if expiring"]
  B --> J["FastAPI Bearer JWT validation"]
  J --> K["JWKS cached public signing key"]
  J --> D["Supabase calls as professor"]
  W --> D
  D --> R["RLS ownership and Storage folder policies"]
```

Signup uses full_name metadata and database handle_new_user trigger. Auth confirmation supports token_hash/type -> verifyOtp or code -> exchangeCodeForSession, then fixed workspace redirect; errors return login notice. Login uses signInWithPassword. Logout uses scope local, leaving other devices intact. Password UI requires 8–72 chars; local Supabase config minimum is 6. No institutional signup restriction, password reset UI, enforced MFA or verified teacher role is implemented.

`getCurrentProfessor` uses verified `getClaims`, never server-side getSession, then queries owned profile. Supabase server clients are request-local and read/write cookie options supplied by the SSR library; exact secure/sameSite/httpOnly options are not explicitly set in repository code. Do not claim cookies are HttpOnly: browser SDK intentionally needs session access. Proxy copies refreshed cookies on redirects and sets private/no-store. Public pages still work with missing Supabase configuration; protected pages/actions fail when required config is absent.

## Backend token controls

`verify_access_token` permits ES256, RS256, EdDSA only, requires kid and JWT exp/iat/sub/aud/iss, audience authenticated, configured issuer, role authenticated, anonymous flag not true, UUID sub, leeway 10 s. JWKS cache TTL 600 s and minimum unknown-key refresh interval 30 s; cached keys may be used when refresh fails. Network key fetch uses a ten-second timeout. Provider revocation/logout is not checked remotely on each request, so local JWT verification remains valid to token expiry unless other controls intervene. That is a limitation, not a demonstrated bypass.

[backend/app/core/security.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/core/security.py#L1-L154), [frontend/src/lib/auth/current-professor.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/auth/current-professor.ts#L1-L43), [frontend/src/lib/supabase/proxy.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/supabase/proxy.ts#L1-L68), [frontend/src/lib/auth/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/auth/actions.ts#L1-L143).

## Data authorization and trust

All 17 public tables defined by migrations have RLS; profiles use id, other entities use professor_id. Insert/update policies additionally validate owned parents where needed. Composite question FKs enforce version/section belong to same exam; figure document must belong to owner. Storage policies require bucket and first folder=auth.uid. Course-source selection has course/owner checks, row locking, restrictive deletion policy and a reference-protection trigger. Invoker RPCs preserve caller RLS. Signup security-definer helper pins empty search_path and is not executable by API roles. SQL grants service_role privileges, but no application service_role client is used—distinguish a grant from runtime use.

RLS is tenant isolation, not privileged workflow enforcement. An authenticated owner is granted broad writes to AI runs, exam questions, specs and derived metadata via Supabase. Approval locks/review provenance are therefore application conventions, not tamper-proof attestation. This is relevant if future grading requires trusted audit trails. No cross-user leak was confirmed in code; live policies and provider credentials were not inspected.

## Controls and residual concerns

| Area | Verified controls | Residual concern / confidence |
|---|---|---|
| Secrets | Backend SecretStr, ignored .env files, ephemeral voice credentials | No real secret value found in audited text; heuristic/static review is not historic secret scanning |
| API errors/logs | Safe AppError envelope, validation field names only, unexpected error types | Some frontend server actions log raw Supabase error objects; content exposure is possible, not demonstrated |
| Uploads | Own folder, original-name limit, metadata recheck, MIME/25 MiB bucket restriction, immutable object paths | MIME is user-provided at upload; no malware scan, decompression or page-count admission bounds; authenticated resource-exhaustion risk |
| Injection | Nonce-framed evidence; professor rules remain above source data; tools allowlisted/validated | Prompt delimiters are advisory model context, not a security proof; unframed summaries/filenames deserve hardening |
| XSS | React escapes prose; KaTeX trust=false, bounds and fallback; PDF escapes XML | No confirmed executable HTML injection; renderer-specific malformed-content robustness not exhaustively fuzzed |
| CSRF/CORS | Backend requires explicit Bearer, CORS configured origins; Next Server Actions | No custom CSRF layer; deployment origin/proxy handling not verified; framework protection not dynamically tested |
| SQL | Parameterized PostgREST queries, invoker SQL functions, ownership checks | No raw interpolated SQL endpoint found; query adapter is internal, not an arbitrary browser query interface |
| Abuse/cost | One running job per kind/project; voice max 12 credentials/300 s per user/process | No broad per-user budget/rate limit for model work; process-local limits multiply across workers |
| Privacy | Provider calls store=False; transcripts persisted for builder, no raw-audio store in source | Course content/images/text go to OpenAI; account retention/training settings, agreements, backups and region are unverified |
| Dependency security | Committed package lock, backend direct pins, pinned CI action SHAs | No vulnerability advisory scan performed; absence of a finding is not absence of CVEs |

## Prioritized security/reliability items

**S01, Medium, verified control gap:** general AI operations have no global user-level spending/admission quota; any authenticated account can repeatedly start work across projects. Evidence: public signup plus `JobRunner.start`, expensive route handlers, and voice-only limiter. Impact: bill/resource exhaustion; precondition authenticated access. Proposed: per-professor budget and shared limiter, no need for a new general agent framework.

**S02, Medium, source-level risk, operational impact unverified:** parser/render/export workloads can consume large CPU/memory after compressed/document uploads. Evidence: 25 MiB byte restriction, unrestricted page/ZIP expansion paths and in-process tasks. Proposed: parsed-page/decompressed-size/time limits and isolated workers where needed. No malicious file was used.

**S03, Medium, confirmed application race:** question approval checked before a slow AI call, but ordinary revision writes do not condition on the observed timestamp/status. Concurrent approval or edit may be overwritten. This concerns the same professor's work, not cross-user isolation. See F03.

**S04, Low/Medium, suspected log disclosure:** raw frontend Supabase errors can include database details; source-level logging calls exist, actual payload exposure unverified. Proposed log code/type only consistently.

**S05, deployment-dependent:** production TLS, CORS allowlist, cookie flags, Auth redirect URLs and signing keys are not verified. Local config is not evidence of public exposure. Read [13](13_DEPLOYMENT_AND_INFRASTRUCTURE.md) for reproducible source-defined configuration and missing infrastructure.

These findings are not exploitation reports. Evidence, preconditions and simplest remediations are also consolidated in [16](16_TECHNICAL_DEBT_AND_BUGS.md).
