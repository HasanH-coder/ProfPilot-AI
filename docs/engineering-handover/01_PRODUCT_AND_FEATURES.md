# Product and feature boundaries

**Baseline:** `d4d0ef3`; confidence refers to code, not production readiness. ProfPilot supports university professors who retain ownership and judgment over their assessments. Every signed-in user is treated as a professor; no verified institution membership, student role, administrator role or shared team workspace is implemented. Public signup creates the profile through a database trigger.

## Feature status

| Feature | Verified implementation | Limitations/status |
|---|---|---|
| Accounts | Email/password, confirmation by OTP hash or auth code, local logout | No password-recovery UI or institution verification found |
| Courses | Create/edit/delete, code/name, search | Delete is blocked while reusable sources remain |
| Draft setup | Optional course/name/duration/format/difficulty, versions 1–20, notes and prompt | Three-step save of draft, direct-document course scope, and source selection is not one transaction |
| Bloom controls | Automatic, three presets, six-field custom split; chart and sliders | Shares are by marks. Impossible mixes warn; they are not universally hard-blocked |
| Course Sources | Upload once, hash deduplication, processing, lecture profiles, source selection | Provider calls may begin on upload or opening Sources; no global spending quota |
| Improve with AI | Enhanced brief + structured ExamSpec; explicit settings re-applied in code | Edited brief does not regenerate structured spec; dual-authority inconsistency is possible |
| Question plan | Progressive sections and question slots, manual/AI plan changes, professor wording | Plan edits/rewrite have failure and concurrency risks in findings |
| Full/planned generation | DraftBatch without keys, bounded parallel batches, partial persistence, resume | Marks/coverage target misses may remain as warnings; no automatic final quality review |
| Interactive Build with AI | Text tools and voice tools share server executor | `generate_one` still produces keys; variants do not |
| Answer keys | One/all missing or stale keys, checked choice ids, rubric totals, compare-and-set save | This is reference-key writing, not student grading; semantics still depend on model judgment |
| Question editor | Manual fields, AI presets/instructions, approval locks, revisions, restore, variants, order | Locks checked in application; some concurrent updates do not recheck at write time |
| Undo | Revision restore for questions; another undo reverses restore | No global undo, deleted-question recovery or undo of exam replacement |
| Voice | Browser microphone, WebRTC to OpenAI, captions, typed interjections | Requires browser support and secure origin; connection cancellation race remains unverified dynamically |
| Quality review | Deterministic checks plus independent model review; constrained fixes | Explicitly requested on full/planned route; review can remain stale after editing |
| Export | Student PDF, answer-key PDF, multiple-version ZIP | AUB branding hardcoded; partial exams/keys can be downloaded with relevant confirmation |
| Preferences | Explicit notes; deterministic learning from finalized exams and approved AI revisions | No general long-term cross-agent memory |
| Student correction | No student uploads, submission model, matching/scoring route or results export | **Absent in this baseline**, regardless of status in other branches or conversations |
| Research/PPT generation | Product intentions in README only | **Planned**, no runnable feature found |
| Notifications | Static “no notifications” dialog | UI placeholder, no notification backend |

Evidence: [frontend/src/lib/auth/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/auth/actions.ts#L1-L143), [frontend/src/lib/courses/actions.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/courses/actions.ts#L1-L119), [backend/app/services/prompt_interpreter.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/prompt_interpreter.py#L1-L374), [backend/app/services/question_plan.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/question_plan.py#L1-L508), [backend/app/services/exam_generation.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_generation.py#L1-L1553), [backend/app/services/answer_keys.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/answer_keys.py#L1-L254), [backend/app/services/exam_builder.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_builder.py#L1-L462), [frontend/src/components/layout/workspace-topbar.tsx](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/components/layout/workspace-topbar.tsx#L1-L189).

## Professor journeys and sources of truth

1. Sign up/confirm or log in. Workspace pages check claims; RLS scopes all data.
2. Create a course and upload reusable material in Sources, or create an assessment and upload its own material. Draft creation is deferred until first save/upload/call.
3. Set up manually or use the setup chat/voice assistant. Its tool responses update the form; the frontend persists changes after an 800 ms debounce. Setup chat history is local to that component.
4. Save, then Improve with AI/Continue. The interpreter processes pending sources, previous exams and preferences and writes `exam_projects.exam_spec` and `enhanced_prompt`. The professor reviews/edits the brief. The question plan may already be preparing while this happens.
5. Approve the interpretation, review the question plan, change slots, write individual questions or finish all. Already-written non-outdated questions are reused; outdated slots are cleared and written again. Alternatively, explicitly choose interactive Build with AI.
6. Review/edit/approve questions. Ask for reference keys, optionally run quality review, inspect readiness and export. Marking final records personalization; it does not make the exam immutable.

Unlike an ordinary chatbot, ProfPilot persists structured questions and provenance, keeps course material scoped to explicit assessment links, exposes per-question review/history, and exports printable artifacts. The term “multi-agent” describes the broader product ambition; current orchestration is confined to assessment services and conversational tools.

Do not label any feature production-ready solely from its presence or fake-backed tests. Live migrations, provider access, deployment and end-to-end behavior remain unverified. See [security](12_AUTHENTICATION_AND_SECURITY.md), [testing](14_TESTING_AND_QUALITY.md), [correction](08_ASSESSMENT_CORRECTION.md).
