import "server-only";

import type { DocumentCategory } from "@/lib/documents/files";
import { LEVELS } from "@/lib/rated-exams/scale";
import type { RatedSummary } from "@/lib/rated-exams/types";
import { createClient } from "@/lib/supabase/server";
import type { Tables } from "@/lib/supabase/database.types";
import type { CourseSource, CourseWithSources, SourceStatus } from "@/lib/sources/types";

// Only the lecture knowledge's status, version and size: the profile itself stays on the server.
// (One literal, so the Supabase client can type the rows.)
export const SOURCE_COLUMNS =
  "id, course_id, category, original_name, size_bytes, processing_status, processing_error, page_count, summary, created_at, content_sha256, knowledge_status:knowledge->>status, knowledge_sha:knowledge->>content_sha256, knowledge_topics:knowledge->stats->>topics";

type SourceRow = Pick<
  Tables<"documents">,
  | "id"
  | "course_id"
  | "original_name"
  | "size_bytes"
  | "processing_status"
  | "processing_error"
  | "page_count"
  | "summary"
  | "created_at"
  | "content_sha256"
> & { knowledge_status: string | null; knowledge_sha: string | null; knowledge_topics: string | null };

/** A profile built for an earlier version of the file (or by older analysis) is offered for rebuild. */
function knowledgeOf(row: SourceRow): CourseSource["knowledge"] {
  const topics = row.knowledge_topics === null ? null : Number(row.knowledge_topics);
  if (row.knowledge_status === "ready") {
    return { state: row.knowledge_sha === row.content_sha256 ? "ready" : "outdated", topics };
  }
  if (row.knowledge_status === "building" || row.knowledge_status === "failed") return { state: row.knowledge_status, topics };
  return { state: "none", topics: null };
}

export function toCourseSource(row: SourceRow, category: DocumentCategory = "course_material"): CourseSource {
  const summary = row.summary && typeof row.summary === "object" && !Array.isArray(row.summary) ? row.summary : null;
  return {
    knowledge: knowledgeOf(row),
    id: row.id,
    courseId: row.course_id ?? "",
    category,
    name: row.original_name,
    size: row.size_bytes,
    status: row.processing_status as SourceStatus,
    error: row.processing_error,
    pageCount: row.page_count,
    title: summary && typeof summary.title === "string" ? summary.title : null,
    createdAt: row.created_at,
  };
}

/** A course's reusable sources: course material not owned by any one assessment. */
function sourcesQuery(supabase: Awaited<ReturnType<typeof createClient>>) {
  return supabase
    .from("documents")
    .select(SOURCE_COLUMNS)
    .is("exam_project_id", null)
    .eq("category", "course_material")
    .not("course_id", "is", null)
    .order("created_at", { ascending: false });
}

export async function getCoursesWithSources(): Promise<CourseWithSources[]> {
  const supabase = await createClient();
  const [{ data: courses, error: coursesError }, { data: documents, error: documentsError }] = await Promise.all([
    supabase.from("courses").select("id, code, name").order("code"),
    sourcesQuery(supabase),
  ]);
  if (coursesError) throw new Error(`Could not load courses: ${coursesError.message}`);
  if (documentsError) throw new Error(`Could not load course sources: ${documentsError.message}`);

  const byCourse = new Map<string, CourseSource[]>();
  for (const row of documents) {
    const source = toCourseSource(row);
    byCourse.set(source.courseId, [...(byCourse.get(source.courseId) ?? []), source]);
  }
  return courses.map((course) => ({ ...course, sources: byCourse.get(course.id) ?? [] }));
}

/** Every course's sources, for a form where the professor may still change the course. */
export async function getSources(): Promise<CourseSource[]> {
  const supabase = await createClient();
  // A source whose removal didn't finish can't be selected any more.
  const { data, error } = await sourcesQuery(supabase).eq("deletion_pending", false);
  if (error) throw new Error(`Could not load course sources: ${error.message}`);
  return data.map((row) => toCourseSource(row));
}

export async function getAssessmentSourceDocumentIds(assessmentId: string): Promise<string[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("assessment_documents")
    .select("document_id")
    .eq("exam_project_id", assessmentId)
    .order("created_at");
  if (error) throw new Error(`Could not load selected sources: ${error.message}`);
  return data.map((row) => row.document_id);
}

/** A course's saved previous exams (files in Sources the professor rates question by question), by course id. */
export async function getPreviousExamSources(): Promise<Record<string, CourseSource[]>> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("documents")
    .select(SOURCE_COLUMNS)
    .is("exam_project_id", null)
    .eq("category", "previous_exam")
    .not("course_id", "is", null)
    .eq("deletion_pending", false)
    .order("created_at", { ascending: false });
  if (error) throw new Error(`Could not load previous exams: ${error.message}`);
  const byCourse: Record<string, CourseSource[]> = {};
  for (const row of data) {
    const source = toCourseSource(row, "previous_exam");
    (byCourse[source.courseId] ??= []).push(source);
  }
  return byCourse;
}

/**
 * Per course, how many questions carry the professor's own evidence of difficulty (a share of students
 * who got them right, or a level they chose). Questions whose level is only ProfPilot's expectation are
 * not counted: they never calibrate anything.
 */
export async function getRatedSummaries(): Promise<Record<string, RatedSummary>> {
  const supabase = await createClient();
  const [exams, questions] = await Promise.all([
    supabase.from("rated_exams").select("id, course_id, origin"),
    supabase.from("rated_questions").select("rated_exam_id, difficulty, basis").in("basis", ["measured", "rated"]),
  ]);
  if (exams.error) throw new Error(`Could not load rated exams: ${exams.error.message}`);
  if (questions.error) throw new Error(`Could not load rated questions: ${questions.error.message}`);
  const courseOf = new Map(exams.data.map((exam) => [exam.id, exam.course_id]));
  const uploaded = new Set(exams.data.filter((exam) => exam.origin === "uploaded").map((exam) => exam.id));
  const withEvidence = new Map<string, Set<string>>();
  const summaries: Record<string, RatedSummary> = {};
  for (const question of questions.data) {
    const courseId: string | undefined = courseOf.get(question.rated_exam_id);
    const level = LEVELS.find((item) => item === question.difficulty);
    if (!courseId || !level) continue;
    const summary = (summaries[courseId] ??= { exams: 0, sourceExams: 0, questions: 0, easy: 0, medium: 0, hard: 0 });
    summary.questions += 1;
    summary[level] += 1;
    const seen = withEvidence.get(courseId) ?? new Set<string>();
    seen.add(question.rated_exam_id);
    withEvidence.set(courseId, seen);
  }
  for (const [courseId, seen] of withEvidence) {
    summaries[courseId].exams = seen.size;
    summaries[courseId].sourceExams = [...seen].filter((id) => uploaded.has(id)).length;
  }
  return summaries;
}

/** Whether the assessment is written from the course's rated exams (on unless the professor unticked it). */
export async function getAssessmentUseRatedExams(assessmentId: string): Promise<boolean> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("exam_projects")
    .select("use_rated_exams")
    .eq("id", assessmentId)
    .maybeSingle();
  if (error) throw new Error(`Could not load the assessment's difficulty setting: ${error.message}`);
  return data?.use_rated_exams ?? true;
}
