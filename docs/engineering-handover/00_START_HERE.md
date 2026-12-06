# ProfPilot engineering handover

**Audit date:** 6 December 2026. **Source baseline:** `main`, `d4d0ef3c8e8c874ee776d048b34d983118eb555b`. The fresh checkout was clean. This documentation is an audit of that revision, not a certification of the deployed application.

Read [AGENT_HANDOVER.md](AGENT_HANDOVER.md) first. It gives the constraints and execution paths needed before editing. Then read [architecture](02_SYSTEM_ARCHITECTURE.md), [generation](07_ASSESSMENT_GENERATION.md), [database](10_DATABASE_AND_STORAGE.md), and [findings](16_TECHNICAL_DEBT_AND_BUGS.md). Use the [file and symbol index](19_FILE_AND_SYMBOL_INDEX.md) to navigate individual modules. Check [coverage](20_AUDIT_COVERAGE.md) before interpreting a claim as tested.

## What exists at this revision

ProfPilot is a professor-owned assessment workspace: Next.js renders the workspace and handles account/course/draft/upload actions; FastAPI performs document and AI work; Supabase provides Auth, Postgres with RLS, private Storage and pgvector. The conversational setup and interactive builder are bounded tool-calling agents. Exam planning, generation, review and answer-key writing are application-controlled structured-output pipelines, not a general multi-agent orchestrator.

**Verified boundary:** assessment generation, question revisions, source reuse, voice, answer-key generation and PDF/ZIP export exist. Student-submission correction/grading, research workflows and lecture/PPT generation do not exist in this baseline. Reading a PPTX and writing a rubric are not evidence of either missing feature. `app/agents` and `app/models` are empty package placeholders.

**Important recent behavior:** planned/full generation writes questions without keys and does not automatically review them; interactive `generate_one` still writes keyed questions. Other versions use keyless variants. See [product status](01_PRODUCT_AND_FEATURES.md) and [AI workflows](06_AI_AND_AGENTIC_SYSTEM.md).

## Evidence and results

- 318 tracked baseline files accounted for: 299 UTF-8 text files read by static inventory/analysis, including two generated lockfiles; 19 binary assets/previews inventoried with exclusions. See coverage levels, not just counts, in [20](20_AUDIT_COVERAGE.md).
- Local backend pytest/Ruff and frontend tests/lint/build could not start because dependencies are absent. No dependencies were installed.
- Historical GitHub CI for **this exact SHA**, [run 42513623880](https://github.com/HasanH-coder/ProfPilot-AI/actions/runs/42513623880), reports backend **457 passed, 2 skipped**, Ruff checks successful; frontend `npm ci` failed with missing `@emnapi/runtime@1.11.3` and `@emnapi/core@1.11.3` lock entries. Frontend validation then skipped. This is historical CI evidence, not a local rerun.
- An isolated, in-memory DOCX reproduction confirmed loss of equal-valued distinct table cells. Python AST parsing and a deterministic distribution smoke check passed. See [validation](14_TESTING_AND_QUALITY.md).
- Application code, tests, migrations, configuration and infrastructure were not modified. Only this documentation directory was created.

## Confidence vocabulary

**Verified** means observed in source/configuration, a stated local check, or identified CI evidence. **Inferred** means an architectural rationale suggested by code. **Unverified** requires unavailable runtime/infrastructure or further execution. **Planned** is future work supported by existing documentation. **Incomplete** means a present implementation has a specific functional gap. **Deprecated** requires explicit replacement evidence. Static behavior findings do not claim a live exploit or a production incident.

## Document map

| Area | Read |
|---|---|
| Product and boundaries | [01](01_PRODUCT_AND_FEATURES.md) |
| Architecture and repository navigation | [02](02_SYSTEM_ARCHITECTURE.md), [03](03_REPOSITORY_MAP.md) |
| Frontend, backend, AI | [04](04_FRONTEND.md), [05](05_BACKEND.md), [06](06_AI_AND_AGENTIC_SYSTEM.md) |
| Generation, correction boundary, ingestion | [07](07_ASSESSMENT_GENERATION.md), [08](08_ASSESSMENT_CORRECTION.md), [09](09_DOCUMENT_PROCESSING.md) |
| Database, API, security | [10](10_DATABASE_AND_STORAGE.md), [11](11_API_REFERENCE.md), [12](12_AUTHENTICATION_AND_SECURITY.md) |
| Deployment, tests, reliability | [13](13_DEPLOYMENT_AND_INFRASTRUCTURE.md), [14](14_TESTING_AND_QUALITY.md), [15](15_PERFORMANCE_AND_RELIABILITY.md) |
| Findings, roadmap, conventions | [16](16_TECHNICAL_DEBT_AND_BUGS.md), [17](17_FUTURE_FEATURES_ROADMAP.md), [18](18_ENGINEERING_CONVENTIONS.md) |
| Detailed evidence and scope | [19](19_FILE_AND_SYMBOL_INDEX.md), [20](20_AUDIT_COVERAGE.md) |
