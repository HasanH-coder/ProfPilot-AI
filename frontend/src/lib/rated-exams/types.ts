import type { Level } from "@/lib/rated-exams/scale";

/**
 * Where a question's level came from. Only the first two describe how real students performed:
 * measured (the professor entered the share who got it right), rated (the professor chose the level),
 * predicted (ProfPilot's own expectation for an exam it wrote; nobody has checked it).
 */
export type Basis = "measured" | "rated" | "predicted";

export type RatedQuestion = {
  id: string;
  position: number;
  label: string;
  prompt: string;
  questionType: string | null;
  marks: number | null;
  topic: string | null;
  percentCorrect: number | null;
  difficulty: Level | null;
  basis: Basis | null;
  /** For a question ProfPilot wrote: the level it expected, kept once the professor enters how students did. */
  predictedDifficulty: Level | null;
  /** For multiple choice: its choices (for a previous exam, only their letters), else null. */
  choices: RatedChoice[] | null;
  /** What the professor entered for each choice, by choice id: numbers of students or shares of them. */
  choiceCounts: Record<string, number> | null;
};

export type RatedChoice = {
  id: string;
  /** Known for a question ProfPilot wrote; a previous exam's choices are read in its prompt. */
  text: string | null;
  /** Whether it is the key; null when unknown. */
  correct: boolean | null;
  /** For a wrong choice of a question ProfPilot wrote: the student error its writer named behind it. */
  error: string | null;
};

export type RatedExam = {
  id: string;
  courseId: string;
  origin: "uploaded" | "generated";
  documentId: string | null;
  assessmentId: string | null;
  title: string;
  questions: RatedQuestion[];
  ratedCount: number;
  predictedCount: number;
  unratedCount: number;
};

/**
 * One question's rating: a share of students, or a level; both null clears it. choiceCounts, for multiple
 * choice: how many students picked each choice (left out, what was saved stays; null clears it).
 */
export type QuestionRating = {
  questionId: string;
  percentCorrect: number | null;
  difficulty: Level | null;
  choiceCounts?: Record<string, number> | null;
};

/**
 * What easy, medium and hard mean in one course, in words. ProfPilot writes the first version (from the
 * professor's ratings, else from the course material); once the professor edits it, it is theirs.
 */
export type LevelDefinitions = {
  courseId: string;
  easy: string;
  medium: string;
  hard: string;
  source: "ai" | "professor";
  writtenFrom: "ratings" | "material" | null;
  updatedAt: string | null;
};

/** What a course's rated exams add up to, for the generation page. */
export type RatedSummary = {
  exams: number;
  /** Of those, previous exams saved in Sources: only these replace previous exams uploaded on an assessment. */
  sourceExams: number;
  questions: number;
  easy: number;
  medium: number;
  hard: number;
};
