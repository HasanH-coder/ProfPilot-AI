# Assessment correction: verified absence and integration boundary

**Verified scope:** No student-submission grading workflow exists at `d4d0ef3`. The route inventory, schema models, all nine SQL migrations and UI routes contain no student/submission/grade entities or workflow. Searches for grading/correction references resolve to reference answer keys, rubric labels, quality checking, or product ambitions—not submission marking.

| Requested correction stage | Actual baseline status |
|---|---|
| Assessment selection | Existing professor assessment/exam selection can be reused conceptually |
| Student submission upload | Absent; document categories are course_material, previous_exam, additional_attachment |
| Student answer extraction | Absent; parsers read source material, not identity-linked submissions |
| Answer-to-question matching | Absent |
| Rubric-based student grading / partial credit | Absent; reference rubrics exist on generated questions |
| Alternative valid student answers | No grading judgment/normalization pipeline |
| Per-student feedback and manual overrides | Absent |
| Scores bounded by allowed marks | No student score contract; question/rubric mark checks are different |
| Deduplicated/repeated grading | Absent |
| Results persistence/export | Absent; export is the exam and reference key only |

## What “correction” could be confused with

`ExamReviewService` reviews the **exam itself**, can repair a wrong key or inconsistent rubric, and reports ambiguity/answerability. `AnswerKeyService` solves **saved questions** and writes model/reference answers. `QuestionRevisionService.regenerate_solution` delegates to that key writer. None accepts a student's response or returns a student score. No supported claim that the completed correction feature exists elsewhere can be inferred from this repo.

Evidence: [backend/app/api/exams.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/api/exams.py#L1-L381), [backend/app/services/answer_keys.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/answer_keys.py#L1-L254), [backend/app/services/exam_review.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/services/exam_review.py#L1-L528), [backend/app/schemas/api.py](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/backend/app/schemas/api.py#L1-L425), [frontend/src/lib/documents/files.ts](https://github.com/HasanH-coder/ProfPilot-AI/blob/d4d0ef3c8e8c874ee776d048b34d983118eb555b/frontend/src/lib/documents/files.ts#L1-L110); complete schema object inventory in [10](10_DATABASE_AND_STORAGE.md).

## Verified workflow versus missing future workflow

```mermaid
flowchart TD
  E["Saved exam questions"] --> K["Generate reference keys"]
  K --> R["Professor review and key PDF"]
  E --> Q["Quality review of exam"]
  Q --> F["Findings and guarded repairs"]
  P["Student-submission grading"] --> N["Not implemented in audited revision"]
```

The disconnected future node is intentional: there is no execution edge to student grading. This is a scope diagram, not an implemented correction sequence.

## Proposed future design, not current functionality

Keep submissions and scores independent of immutable source evidence and reference-key revisions. Add versioned grading sessions pinned to an exam/question/key snapshot; separate private submission Storage paths and RLS; explicit question-answer mapping confidence and manual resolution; numeric score/rubric constraints; reproducible AI input/model/prompt provenance; unique grading/idempotency keys; reviewable partial credit and alternative-answer feedback; and human overrides with history. Reuse parsers and OpenAIService, but do not overload additional_attachment or exam_questions with student answers. Student identifiers and full submissions should not be propagated into generic lecture-knowledge caches or personalization.

Before designing this feature, establish the intended correction requirements and whether another branch/repository contains completed work. That is an open context question, not a reason to invent a missing implementation. See [future roadmap](17_FUTURE_FEATURES_ROADMAP.md).
