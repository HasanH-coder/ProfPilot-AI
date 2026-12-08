"use server";

import type { PostgrestError } from "@supabase/supabase-js";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import {
  BULK_DELETE_CONCURRENCY,
  isLiveRun,
  mapLimited,
  MAX_BULK_DELETE,
  RUNNING_JOB_ERROR,
} from "@/lib/assessments/bulk-delete";
import {
  isAssessmentDraft,
  LIMITS,
  validateAssessmentDraft,
  type AssessmentDraft,
  type AssessmentDraftErrors,
} from "@/lib/assessments/draft";
import { getCurrentProfessor } from "@/lib/auth/current-professor";
import { ASSESSMENT_FILES_BUCKET, DOCUMENT_CATEGORIES } from "@/lib/documents/files";
import { listFolder } from "@/lib/documents/storage-tidy";
import { createClient } from "@/lib/supabase/server";

/** Where a draft lives: its exam project, and its folder in Storage. */
export type DraftLocation = {
  examProjectId: string;
  /** {professor_id}/{exam_project_id} */
  folder: string;
};

export type CreateDraftResult = { draft?: DraftLocation; error?: string };

export type SaveDraftResult = {
  /** A problem with the whole form, such as the database being unreachable. */
  error?: string;
  /** Problems with single fields, shown beside them. */
  fieldErrors?: AssessmentDraftErrors;
};

// Every action checks the session itself: Server Actions can be called
// directly, not only from our pages. Row Level Security then makes sure a
// professor can only ever read, change or delete their own assessments.

/**
 * Creates the draft for a new assessment, with its course and name if the
 * professor has given them (both are optional). The form calls this once, on
 * the first upload or the first save. Everything after that updates this
 * draft, so one assessment never becomes two.
 */
export async function createAssessmentDraft(input: {
  courseId: string | null;
  examName: string;
}): Promise<CreateDraftResult> {
  const professor = await getCurrentProfessor();
  const courseId = typeof input?.courseId === "string" ? input.courseId : null;
  const examName = typeof input?.examName === "string" ? input.examName.trim() : "";
  if (examName.length > LIMITS.examName) {
    return { error: `Use an assessment name of ${LIMITS.examName} characters or fewer.` };
  }

  const supabase = await createClient();
  // professor_id defaults to the signed-in professor and status to 'draft'.
  const { data, error } = await supabase
    .from("exam_projects")
    .insert({ course_id: courseId, exam_name: examName || null })
    .select("id")
    .single();
  if (error) {
    if (isCourseError(error)) return { error: "Choose one of your courses." };
    console.error("Could not create assessment draft:", error);
    return { error: "Your assessment couldn't be saved. Please try again." };
  }

  // Other pages, such as the Assessments list, now include the new draft.
  refresh();
  return { draft: { examProjectId: data.id, folder: `${professor.id}/${data.id}` } };
}

/** Saves the form to the professor's draft. An empty result means it was saved. */
export async function saveAssessmentDraft(
  examProjectId: string,
  draft: AssessmentDraft,
): Promise<SaveDraftResult> {
  await getCurrentProfessor();

  // The browser can send anything, so check the shape and the rules again here.
  if (typeof examProjectId !== "string" || !isAssessmentDraft(draft)) {
    return { error: "Something went wrong. Please reload the page and try again." };
  }
  const fieldErrors = validateAssessmentDraft(draft);
  if (Object.keys(fieldErrors).length > 0) return { fieldErrors };

  const supabase = await createClient();
  // Row Level Security only lets the professor update their own drafts.
  const { data, error } = await supabase
    .from("exam_projects")
    .update({
      course_id: draft.courseId,
      // An unnamed assessment is stored as null, never as a placeholder name.
      exam_name: draft.examName.trim() || null,
      duration_minutes: draft.durationMinutes,
      mcq_percentage: draft.mcqPercentage,
      subjective_percentage: draft.subjectivePercentage,
      number_of_versions: draft.numberOfVersions,
      // The deprecated difficulty column is left as it is: these replace it.
      easy_percentage: draft.easyPercentage,
      medium_percentage: draft.mediumPercentage,
      hard_percentage: draft.hardPercentage,
      learning_focus: draft.learningFocus,
      bloom_distribution: draft.bloomDistribution,
      additional_notes: textOrNull(draft.additionalNotes),
      professor_prompt: textOrNull(draft.professorPrompt),
    })
    .eq("id", examProjectId)
    .eq("status", "draft")
    .select("id")
    .maybeSingle();
  if (error) return saveFailure(error);
  if (!data) return { error: "This draft no longer exists. It may have been deleted." };

  // Keep the uploaded files linked to the draft's course, in case it changed.
  const { error: documentsError } = await supabase
    .from("documents")
    .update({ course_id: draft.courseId })
    .eq("exam_project_id", examProjectId);
  if (documentsError) return saveFailure(documentsError);

  // Pages that show this draft, including ones in the browser's history, show the change.
  refresh();
  return {};
}

/** Deletes a draft and all its files (see deleteOneAssessment), then opens the Assessments page. */
export async function deleteAssessment(examProjectId: string): Promise<{ error?: string }> {
  const professor = await getCurrentProfessor();
  if (typeof examProjectId !== "string") return { error: "This assessment no longer exists." };
  const supabase = await createClient();

  const result = await deleteOneAssessment(supabase, professor.id, examProjectId);
  if (result.error) return result;

  // Make sure no page, including ones in the browser's history, still shows it.
  refresh();
  redirect("/workspace/assessments?deleted=1");
}

export type DeleteAssessmentsResult = {
  /** The ids that were deleted. */
  deleted: string[];
  /** The ids that weren't, each with a message that is safe to show. */
  failed: { id: string; error: string }[];
  /** A problem with the whole request. Nothing was deleted. */
  error?: string;
};

/**
 * Deletes several drafts and their files, a few at a time, each exactly as
 * deleteAssessment does. One that can't be deleted (an AI job is running on it,
 * say) doesn't stop the others: it is reported in `failed`.
 */
export async function deleteAssessments(examProjectIds: string[]): Promise<DeleteAssessmentsResult> {
  const professor = await getCurrentProfessor();

  // The browser can send anything.
  if (!Array.isArray(examProjectIds) || examProjectIds.some((id) => typeof id !== "string")) {
    return { deleted: [], failed: [], error: "Something went wrong. Please reload the page and try again." };
  }
  const ids = [...new Set(examProjectIds)];
  if (ids.length === 0) return { deleted: [], failed: [] };
  if (ids.length > MAX_BULK_DELETE) {
    return { deleted: [], failed: [], error: `Delete at most ${MAX_BULK_DELETE} assessments at a time.` };
  }

  const supabase = await createClient();
  const results = await mapLimited(ids, BULK_DELETE_CONCURRENCY, async (id) => ({
    id,
    ...(await deleteOneAssessment(supabase, professor.id, id)),
  }));

  const deleted = results.filter((result) => !result.error).map((result) => result.id);
  const failed = results.flatMap((result) => (result.error ? [{ id: result.id, error: result.error }] : []));
  // Make sure no page, including ones in the browser's history, still shows them.
  if (deleted.length > 0) refresh();
  return { deleted, failed };
}

type SupabaseClient = Awaited<ReturnType<typeof createClient>>;

/**
 * Deletes one draft and all its files. The files in Storage go first, so a
 * failure never leaves files without their assessment. Deleting the exam
 * project then deletes its documents rows too (on delete cascade). An
 * assessment with an AI job still running is left alone: the job would keep
 * writing to it.
 */
async function deleteOneAssessment(
  supabase: SupabaseClient,
  professorId: string,
  examProjectId: string,
): Promise<{ error?: string }> {
  // Row Level Security only finds the professor's own drafts.
  const { data: assessment, error: findError } = await supabase
    .from("exam_projects")
    // Only its own uploads; course sources it selected outlive it.
    .select("id, documents!documents_exam_project_id_fkey(storage_path)")
    .eq("id", examProjectId)
    .eq("status", "draft")
    .maybeSingle();
  if (findError) return deleteFailure(findError);
  if (!assessment) return { error: "This assessment no longer exists." };

  const { data: runs, error: runsError } = await supabase
    .from("ai_runs")
    .select("status, heartbeat_at, started_at")
    .eq("exam_project_id", assessment.id)
    .eq("status", "running");
  if (runsError) return deleteFailure(runsError);
  if (runs.some((run) => isLiveRun(run))) return { error: RUNNING_JOB_ERROR };

  // Every recorded file, plus anything an interrupted upload left in the draft's folder.
  const storage = supabase.storage.from(ASSESSMENT_FILES_BUCKET);
  const paths = new Set(assessment.documents.map((document) => document.storage_path));
  try {
    for (const category of DOCUMENT_CATEGORIES) {
      for (const file of await listFolder(supabase, `${professorId}/${assessment.id}/${category}`)) paths.add(file.path);
    }
  } catch (listError) {
    // Deleting the assessment now could leave files no one can reach: it's tried again instead.
    return deleteFailure(listError as { message: string });
  }
  if (paths.size > 0) {
    const { error } = await storage.remove([...paths]);
    if (error) return deleteFailure(error);
  }

  const { data: deleted, error } = await supabase
    .from("exam_projects")
    .delete()
    .eq("id", assessment.id)
    .select("id");
  if (error) return deleteFailure(error);
  if (deleted.length === 0) return { error: "This assessment no longer exists." };
  return {};
}

function saveFailure(error: PostgrestError): SaveDraftResult {
  if (isCourseError(error)) return { fieldErrors: { courseId: "Choose one of your courses." } };
  console.error("Could not save assessment draft:", error);
  return { error: "Your draft couldn't be saved. Please try again." };
}

function deleteFailure(error: { message: string }) {
  console.error("Could not delete assessment:", error);
  return { error: "The assessment couldn't be deleted. Please try again." };
}

// Row Level Security (42501) or the foreign key (23503) rejects a course that
// doesn't exist or belongs to another professor.
function isCourseError(error: PostgrestError) {
  return error.code === "42501" || error.code === "23503";
}

/** Keeps the text exactly as the professor wrote it, or stores nothing if it is blank. */
function textOrNull(text: string) {
  return text.trim() ? text : null;
}
