# Course Sources

Course Sources is the reusable materials layer for ProfPilot agents. A professor uploads a PDF, slide deck, document, text file, or image once under a course. The existing ingestion service extracts, summarizes, chunks, and embeds it once; assessments and future agents refer to the canonical document id.

## Data model

- A library source is a `documents` row with a `course_id` and no `exam_project_id`.
- Existing direct assessment uploads remain `documents` rows with an `exam_project_id` and continue to work unchanged.
- `assessment_documents` stores the selected reusable document ids for an assessment. Its RLS policy permits only sources owned by the professor and belonging to the assessment's course.
- `assessment_documents` is a second relationship between `exam_projects` and `documents`, so a PostgREST embed of an assessment's own uploads must name its foreign key: `documents!documents_exam_project_id_fkey(...)`. A plain `documents(...)` is ambiguous and fails.
- `match_document_chunks` searches direct uploads plus the reusable documents selected for that assessment. Unselected course sources cannot enter AI context.

Removing a source first sets `deletion_pending`, which the database refuses while any assessment has it selected; only then may Storage delete its file, and the row (with its chunks) goes last. Direct-upload removal never touches course sources.

The browser computes SHA-256 before upload. A partial unique index on professor, course, and digest prevents duplicate canonical source rows, including concurrent uploads. Ingestion recomputes the digest from the private Storage object before trusting it and reuses already-processed chunks when possible.

## Assessment form integration

The Course material card of the assessment form shows `CourseSourceSelector` under the direct uploads, for the chosen course's `ready` sources.

- The create and edit pages load `getSources()` (every course's selectable sources) and, when editing, `getAssessmentSourceDocumentIds(assessmentId)`.
- The selection is part of the form's values, so "Unsaved changes", the card's closed summary and the Assessment summary all count it. Changing the course (by hand or through Set up with AI) clears it.
- Saving calls `setAssessmentSourceDocuments(assessmentId, ids)` right after the draft, with only ids of the chosen course's sources. The database function replaces the selection atomically and marks an existing AI spec stale.
- Direct uploads stay assessment-owned and are combined with the selection by `AssessmentContextService.list_documents()`.

No file copy or new ingestion request is needed when a source is selected.

## Ready for AI without anyone asking

A lecture PDF has every slide's words kept page by page as it's read (from the file itself, with no AI; a scanned lecture's transcribed), and its slides are shown to the AI as images when an exam is written, the way a chat assistant reads a PDF (a PowerPoint file has its pictures read instead; see [the Assessment Agent](assessment-agent.md#reading-the-uploaded-files)). Its lecture knowledge is built as soon as it's uploaded. Sources read before that are brought up to date when Sources opens: the page calls `POST /api/sources/preparation` (with a fresh session), which prepares in the background, two at a time, every source that isn't up to date, and each lecture shows what's under way until it's done. Nothing needs the professor; only a failure shows **Retry** (or **Try again** for a PowerPoint's pictures). Prepared sources cost nothing to check.

## Recovery

- Opening Sources resumes any source left `pending` or `processing`. The backend skips a source it is still reading, and reads one again whose reading was interrupted (for example by a restart). This assumes a single backend process, like the job runner.
- A removal that stopped part-way leaves the source reserved (`deletion_pending`): it can't be selected, isn't searched, and removing it again finishes the job. Opening Sources also finishes it (`tidyCourseSources`).
- A file an interrupted upload left in Storage (uploaded, never recorded, or its clean-up failed) is deleted when Sources opens (a course's `sources` folder) or when the assessment opens (its own folders), once it is an hour old, so an upload still being recorded is never taken. Only files no `documents` row records are touched (`lib/documents/storage-tidy.ts`). Deleting a course clears its folder too.

## Database rollout

Apply `20261016160000_course_sources.sql` after the existing migrations, then regenerate Supabase TypeScript types. The migration is versioned only; it is not applied automatically or to a live project by this branch.

Keeping every slide's words needs `20261028120000_page_understanding.sql` (the `document_pages` table and `search_document_pages`), applied before the backend that uses it is started.

## Previous exams and difficulty

Easy, medium and hard are defined by results: the share of a professor's students who answered a question correctly (easy 75% or more, medium 33% up to 75%, hard under 33%; `backend/app/domain/difficulty_scale.py`, mirrored in `frontend/src/lib/rated-exams/scale.ts`).

- **Sources → Previous exams and difficulty** (per course): the professor saves a previous exam, ProfPilot lists its questions, and the professor enters each question's share of students correct, or picks a level. Typing a share fills in the level it suggests (computed in code); the professor may still choose a different level, which is then stored as their own rating with the share kept for reference. Tables `rated_exams` and `rated_questions` (`20261207120000_difficulty_calibration.sql`); API `backend/app/api/rated_exams.py`.
- **Generation page**: when the course has rated questions, "Use my rated exams as the basis for easy, medium and hard" appears (on by default; `exam_projects.use_rated_exams`). Ticked, the saved exams replace previous exams uploaded on the assessment, and the AI is shown real examples of each level for these students (`DIFFICULTY CALIBRATION` in the prompts). Unticked, the upload box works as before.
- **Generated exams** are added to the course's list when generation finishes, each question with ProfPilot's expected level, marked *predicted*. Predicted levels are never shown to the AI as evidence (it would only learn to agree with itself) until the professor enters real results for them. Once any question is rated, later generations don't overwrite that exam.

- **Each professor's own.** Rated exams, ratings and courses are rows of one professor (Row Level Security on `professor_id`). Two professors teaching the same course each have their own course row, so neither ever sees, nor is calibrated by, the other's ratings.

Apply the migration after the existing ones, then `20261208120000_rated_exams_update_check.sql` (a changed rated exam must still point only at the professor's own course, file and assessment).
