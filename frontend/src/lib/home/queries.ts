import "server-only";

import { homeTasks, readLearned, type CourseDefinitions, type HomeOverview } from "@/lib/home/overview";
import { getRatedSummaries } from "@/lib/sources/queries";
import { createClient } from "@/lib/supabase/server";

/**
 * Everything the Home page shows about the professor: their courses with what the levels mean there and the
 * evidence behind them, what is waiting for them, and what ProfPilot learned. Row Level Security returns only
 * their own rows; the reads run at once.
 */
export async function getHomeOverview(professorId: string): Promise<HomeOverview> {
  const supabase = await createClient();
  const [courses, definitions, exams, questions, files, preferences, evidence] = await Promise.all([
    supabase.from("courses").select("id, code, name").order("code"),
    supabase.from("course_level_definitions").select("course_id, easy, medium, hard, source, written_from"),
    supabase.from("rated_exams").select("id, course_id, origin, document_id, title").order("created_at"),
    supabase.from("rated_questions").select("rated_exam_id, difficulty, basis"),
    supabase
      .from("documents")
      .select("id, course_id, original_name")
      .is("exam_project_id", null)
      .eq("category", "previous_exam")
      .eq("processing_status", "ready")
      .eq("deletion_pending", false)
      .not("course_id", "is", null)
      .order("created_at"),
    supabase
      .from("professor_preferences")
      .select("explicit_notes, learned, learning_enabled")
      .eq("professor_id", professorId)
      .maybeSingle(),
    getRatedSummaries(),
  ]);
  for (const [what, result] of [
    ["courses", courses],
    ["level definitions", definitions],
    ["rated exams", exams],
    ["rated questions", questions],
    ["previous exams", files],
    ["preferences", preferences],
  ] as const) {
    if (result.error) throw new Error(`Could not load ${what}: ${result.error.message}`);
  }

  const byCourse = new Map(
    (definitions.data ?? []).map((row): [string, CourseDefinitions] => [
      row.course_id,
      {
        easy: row.easy,
        medium: row.medium,
        hard: row.hard,
        source: row.source === "professor" ? "professor" : "ai",
        writtenFrom: row.written_from === "ratings" || row.written_from === "material" ? row.written_from : null,
      },
    ]),
  );
  const overview = (courses.data ?? []).map((course) => ({
    ...course,
    definitions: byCourse.get(course.id) ?? null,
    evidence: evidence[course.id] ?? null,
  }));
  const learned = readLearned(preferences.data?.learned);

  return {
    courses: overview,
    tasks: homeTasks(
      overview,
      (exams.data ?? []).map((exam) => ({
        id: exam.id,
        courseId: exam.course_id,
        origin: exam.origin === "generated" ? "generated" : "uploaded",
        documentId: exam.document_id,
        title: exam.title,
      })),
      (questions.data ?? []).map((row) => ({ examId: row.rated_exam_id, difficulty: row.difficulty, basis: row.basis })),
      (files.data ?? []).map((file) => ({ id: file.id, courseId: file.course_id ?? "", name: file.original_name })),
    ),
    preferences: {
      notes: preferences.data?.explicit_notes?.trim() ?? "",
      learningEnabled: preferences.data?.learning_enabled ?? true,
      learned: learned.lines,
      basedOn: learned.basedOn,
    },
  };
}
