import type { Level } from "@/lib/rated-exams/scale";
import type { RatedSummary } from "@/lib/rated-exams/types";

/** What easy, medium and hard mean in one course, as the Home page shows it. */
export type CourseDefinitions = Record<Level, string> & {
  source: "ai" | "professor";
  writtenFrom: "ratings" | "material" | null;
};

/** One course, with everything ProfPilot uses when it decides how hard a question is there. */
export type CourseOverview = {
  id: string;
  code: string;
  name: string | null;
  definitions: CourseDefinitions | null;
  /** The professor's own evidence of difficulty (rated or measured questions); null when there is none. */
  evidence: RatedSummary | null;
};

/** Something the professor can do to make ProfPilot's levels truer to their students. */
export type HomeTask = {
  key: string;
  text: string;
  href: string;
};

/** What ProfPilot learned from the professor's accepted work, and what they wrote themselves. */
export type HomePreferences = {
  notes: string;
  learningEnabled: boolean;
  learned: string[];
  basedOn: number;
};

export type HomeOverview = {
  courses: CourseOverview[];
  tasks: HomeTask[];
  preferences: HomePreferences;
};

/** The rows the tasks are worked out from: every exam of the Sources lists, and its questions' levels. */
export type ExamRow = { id: string; courseId: string; origin: "uploaded" | "generated"; documentId: string | null; title: string };
export type QuestionRow = { examId: string; difficulty: string | null; basis: string | null };
export type PreviousExamFile = { id: string; courseId: string; name: string };

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

export const sourcesLink = (courseId: string) => `/workspace/sources#course-${courseId}`;

/**
 * What is waiting for the professor, per course: previous exams whose questions aren't listed or rated yet,
 * ProfPilot's suggestions and expected levels nobody has checked, and courses with no level definitions.
 * Only things that change what ProfPilot knows: nothing here is about a single assessment's progress.
 */
export function homeTasks(
  courses: Pick<CourseOverview, "id" | "code" | "definitions">[],
  exams: ExamRow[],
  questions: QuestionRow[],
  files: PreviousExamFile[],
): HomeTask[] {
  const code = new Map(courses.map((course) => [course.id, course.code]));
  const byExam = new Map<string, QuestionRow[]>();
  for (const question of questions) byExam.set(question.examId, [...(byExam.get(question.examId) ?? []), question]);
  const listed = new Set(exams.map((exam) => exam.documentId).filter(Boolean));
  const tasks: HomeTask[] = [];

  for (const file of files) {
    if (!code.has(file.courseId) || listed.has(file.id)) continue;
    tasks.push({
      key: `file:${file.id}`,
      text: `${code.get(file.courseId)}: rate the questions of “${file.name}”`,
      href: sourcesLink(file.courseId),
    });
  }
  for (const exam of exams) {
    if (!code.has(exam.courseId)) continue;
    const rows = byExam.get(exam.id) ?? [];
    const predicted = rows.filter((row) => row.basis === "predicted" && row.difficulty !== null).length;
    const unrated = rows.filter((row) => row.difficulty === null).length;
    const where = `${code.get(exam.courseId)}, “${exam.title}”`;
    if (exam.origin === "generated" && predicted > 0) {
      tasks.push({
        key: `exam:${exam.id}`,
        text: `${where}: ${plural(predicted, "level", "levels")} ProfPilot expected, not checked by you`,
        href: sourcesLink(exam.courseId),
      });
    } else if (exam.origin === "uploaded" && (predicted > 0 || unrated > 0)) {
      const parts = [
        unrated > 0 ? `${plural(unrated, "question", "questions")} not rated` : null,
        predicted > 0 ? `${plural(predicted, "suggestion", "suggestions")} to accept or change` : null,
      ].filter(Boolean);
      tasks.push({ key: `exam:${exam.id}`, text: `${where}: ${parts.join(", ")}`, href: sourcesLink(exam.courseId) });
    }
  }
  for (const course of courses) {
    if (course.definitions) continue;
    tasks.push({
      key: `definitions:${course.id}`,
      text: `${course.code}: say what easy, medium and hard mean`,
      href: sourcesLink(course.id),
    });
  }
  return tasks;
}

/** The learned preferences as stored (JSON), read defensively: lines of text and how many exams they come from. */
export function readLearned(learned: unknown): { lines: string[]; basedOn: number } {
  const value = learned && typeof learned === "object" && !Array.isArray(learned) ? (learned as Record<string, unknown>) : {};
  const lines = Array.isArray(value.summary) ? value.summary.filter((line): line is string => typeof line === "string") : [];
  const basedOn = typeof value.based_on === "number" ? value.based_on : 0;
  return { lines, basedOn };
}
