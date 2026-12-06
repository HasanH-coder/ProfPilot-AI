# Performance and reliability

**No production benchmarks were collected.** Counts/constants are verified source configuration; latency/cost consequences are reasoned risks, not measured incidents. Historical pytest time measures fake-backed test execution, not model latency.

## Existing reliability/cost mechanisms

| Mechanism | Evidence and practical effect |
|---|---|
| Ingestion SHA reuse | Copies chunks/vectors/current knowledge from owned identical file, avoids repeated provider calls |
| Cached lecture profiles/style | Knowledge version+hash; style version+source hash; no repeated analysis when current |
| Bounded per-operation parallelism | gather_limited cancels siblings on error; six default generation calls, two files |
| Early primary exam | Full generation saves batches immediately, opens primary exam before other versions |
| Partial progress | Saved questions survive many generation failures; missing positions can resume |
| Structured-output repair | One repair with validation problems; fail rather than return malformed content |
| Busy retries | SDK + controlled rate-limit/5xx pauses; no retry for quota/individually oversized requests |
| Heartbeat/staleness | 30 s update; stale after 3 min; UI reads interrupted |
| Revision CAS | Reviewer and key saves compare updated_at; ordinary editing remains unguarded |
| Browser rendering | 100 ms caption batching, memoized conversation/cards, coalesced interactive reloads, history viewport |
| Evidence selection | Hybrid excerpts/image caps keep per-writer context smaller than all sources |

Sources: [backend/app/ai/openai_service.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/ai/openai_service.py#L1-L541), [backend/app/services/jobs.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/jobs.py#L1-L223), [backend/app/services/document_ingestion.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/document_ingestion.py#L1-L509), [backend/app/services/slides.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/slides.py#L1-L367), [frontend/src/lib/realtime/use-realtime-call.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/realtime/use-realtime-call.ts#L1-L388), [frontend/src/components/exam/exam-builder.tsx](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/components/exam/exam-builder.tsx#L1-L493).

## Limits that matter to future work

1. **Pagination:** user-scoped adapter has no range pagination. Local Supabase max_rows=1000. Broad question/page/chunk/revision reads can truncate silently; multiple versions (up to 20) amplify this. F07 documents source-defined conditions. Fake tests return unbounded lists.
2. **Job durability:** asyncio tasks and locks live in one process. Restart loses task/registry state; a stale run can coexist with exam status generating. API status does not reconcile the exam into a resumable failed state. Increasing Uvicorn workers changes locking semantics; no shared claim/recovery protocol exists.
3. **Captured token lifetime:** jobs use starting access token; browser refresh before start extends likely window, not a guarantee. Sources preparation starts no new file after 40 min but an individual file/job may continue past expiry. Readiness and health do not validate credentials.
4. **Multi-step writes:** question rewrite deletes before generating; ordinary history/change is two requests; document/page replacement and Storage metadata changes use compensation rather than a database transaction. Cancellation cannot undo saved rows.
5. **Global concurrency:** six is per gather call, not per user/process/provider account. Many users/projects can multiply calls; busy retry layers amplify duration/request pressure. A process-wide/provider admission budget is a proposed improvement.
6. **Context size:** planner sees every slide word up to a 320k-char target, plus inventory/spec/style. This is not a tokenizer budget. Many tiny slides exceed the intended cap due to a 200-char minimum per slide; no model context-length accounting exists. Writers repeat shared plan/spec context across batches.
7. **Visual fidelity:** image caps/render errors degrade to text-only without a per-question failure gate. Full generation source references are attached independently of which capped images actually arrived. Semantic grounding requires human review/model checks.
8. **Memory/CPU:** PDFs are downloaded fully and cached per job; multiple versions/exports accumulate bytes in memory; ReportLab and image/math work run in API process. Full export is synchronous in async route; large exports can block event loop and heartbeats. Render locks serialize some work.
9. **Polling:** useRun 1.5 s, plan 1.5 s, exam 2 s, document 3 s, knowledge 4 s. Interval requests can overlap and return out of order; full exam payload repeated during key generation. Browser API has no shared timeout/retry controller. Source polling lacks component cancellation.
10. **Review/finalization:** editing does not invalidate saved review/finalized flags. Same-user concurrent edits can override approval, and downstream generation may reload updated context despite frozen exam snapshots. See F03/F04/F06.
11. **Progress correctness:** succeeded ai_runs does not mean all requested keys were persisted; rows changed during bulk write can be skipped. Generation ready does not imply other versions complete or quality review passed.

## Observability and proposed measurements

Existing `Usage` counters and `timed` logs record purposes/counts/elapsed time without prompt content; ai_runs stores input/output totals. No distributed traces, metrics backend, queue-depth dashboard, durable audit event log or alert configuration is committed. Proposed minimal metrics: stage duration/error code, rows attempted/persisted/skipped, ready-vs-missing count, retrieval fallback count, image render failures/capped refs, input/output tokens per model, provider retries, event-loop lag and stale-job count. Aggregate identifiers safely; never log source/submission content or tokens.

Measure baseline with representative professor source sets before tuning concurrency. Preserve fast paths (cached profiles, per-question revisions) and bounded work. Fix data-loss/state correctness before adopting a queue or caching layer. See [16](16_TECHNICAL_DEBT_AND_BUGS.md) and [roadmap](17_FUTURE_FEATURES_ROADMAP.md).
