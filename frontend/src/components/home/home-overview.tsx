import { ArrowRight, BookOpen, CircleCheck, ListTodo, Mail, School, SlidersHorizontal, Sparkles } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import type { Professor } from "@/lib/auth/current-professor";
import { sourcesLink, type CourseOverview, type HomePreferences, type HomeTask } from "@/lib/home/overview";
import { definitionOrigin } from "@/lib/rated-exams/definitions";
import { EASY_AT_LEAST, HARD_BELOW, LEVELS, LEVEL_LABELS } from "@/lib/rated-exams/scale";

const LINK = "inline-flex items-center gap-1 text-xs font-medium text-primary underline-offset-4 hover:underline";

function Card({ title, icon, action, children, labelledBy }: { title: string; icon: ReactNode; action?: ReactNode; children: ReactNode; labelledBy: string }) {
  return (
    <section aria-labelledby={labelledBy} className="flex flex-col gap-4 rounded-2xl border bg-card p-5 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <h2 id={labelledBy} className="inline-flex items-center gap-2 text-base font-semibold tracking-tight">
          {icon}
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function initials(professor: Professor): string {
  const words = (professor.fullName || professor.email).split(/[\s@._-]+/).filter(Boolean);
  return words.slice(0, 2).map((word) => word[0]!.toUpperCase()).join("") || "?";
}

/** Who the professor is, as ProfPilot knows them. */
export function ProfileCard({ professor, courses }: { professor: Professor; courses: number }) {
  return (
    <Card
      title="Your profile"
      labelledBy="home-profile"
      icon={<School className="size-4 text-primary" aria-hidden />}
      action={<Link href="/workspace/preferences" className={LINK}>Preferences <ArrowRight className="size-3" /></Link>}
    >
      <div className="flex items-center gap-3">
        <span aria-hidden className="flex size-12 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">
          {initials(professor)}
        </span>
        <div className="min-w-0">
          <p className="truncate font-medium">{professor.fullName || "Name not set"}</p>
          <p className="inline-flex max-w-full items-center gap-1 truncate text-sm text-muted-foreground">
            <Mail className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{professor.email}</span>
          </p>
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-3 text-sm">
        <div className="rounded-xl bg-muted/40 p-3">
          <dt className="text-xs text-muted-foreground">Institution</dt>
          <dd className="font-medium">{professor.institution || "Not set"}</dd>
        </div>
        <div className="rounded-xl bg-muted/40 p-3">
          <dt className="text-xs text-muted-foreground">Courses</dt>
          <dd className="font-medium">{courses}</dd>
        </div>
      </dl>
    </Card>
  );
}

/** What the professor can do so ProfPilot's levels match their students better. */
export function TasksCard({ tasks }: { tasks: HomeTask[] }) {
  return (
    <Card title="Waiting for you" labelledBy="home-tasks" icon={<ListTodo className="size-4 text-primary" aria-hidden />}>
      {tasks.length === 0 ? (
        <p className="inline-flex items-center gap-2 text-sm text-muted-foreground">
          <CircleCheck className="size-4 text-emerald-600" aria-hidden /> Nothing waiting: every saved exam is rated and every course has its level definitions.
        </p>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">Each of these makes easy, medium and hard truer to your students.</p>
          <ul className="divide-y rounded-xl border">
            {tasks.map((task) => (
              <li key={task.key}>
                <Link href={task.href} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm hover:bg-muted/50">
                  <span className="min-w-0">{task.text}</span>
                  <ArrowRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

/** One course: what the levels mean there and the professor's own evidence behind them. */
function CourseCard({ course }: { course: CourseOverview }) {
  const titleId = `home-course-${course.id}`;
  const evidence = course.evidence;
  return (
    <article aria-labelledby={titleId} className="flex flex-col gap-4 rounded-2xl border bg-card p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={titleId} className="font-heading text-lg font-semibold">{course.code}</h3>
          {course.name && <p className="truncate text-xs text-muted-foreground">{course.name}</p>}
        </div>
        <Link href={sourcesLink(course.id)} className={LINK}>Open in Sources <ArrowRight className="size-3" /></Link>
      </div>

      <div className="space-y-2">
        <p className="text-xs font-medium text-muted-foreground">Your ratings</p>
        {evidence ? (
          <>
            <p className="text-sm">
              {evidence.questions} rated {evidence.questions === 1 ? "question" : "questions"} from {evidence.exams}{" "}
              {evidence.exams === 1 ? "exam" : "exams"}
            </p>
            <div className="flex flex-wrap gap-2" aria-label="Rated questions by level">
              {LEVELS.map((level) => (
                <Badge key={level} variant="secondary">{evidence[level]} {LEVEL_LABELS[level].toLowerCase()}</Badge>
              ))}
            </div>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">No rated questions yet: ProfPilot goes by the shared scale alone.</p>
        )}
      </div>

      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-xs font-medium text-muted-foreground">What the levels mean</p>
          {course.definitions && (
            <Badge variant={course.definitions.source === "professor" ? "default" : "outline"}>{definitionOrigin(course.definitions)}</Badge>
          )}
        </div>
        {course.definitions ? (
          <dl className="space-y-1.5">
            {LEVELS.map((level) => (
              <div key={level} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2 text-sm">
                <dt className="font-medium">{LEVEL_LABELS[level]}</dt>
                <dd className="text-muted-foreground">{course.definitions![level]}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-sm text-muted-foreground">
            Not written yet.{" "}
            <Link href={sourcesLink(course.id)} className="font-medium text-primary underline-offset-4 hover:underline">Write them in Sources</Link>
          </p>
        )}
      </div>
    </article>
  );
}

/** The professor's courses, each with what ProfPilot uses when it decides how hard a question is there. */
export function CoursesSection({ courses }: { courses: CourseOverview[] }) {
  return (
    <section aria-labelledby="home-courses" className="flex flex-col gap-4">
      <div>
        <h2 id="home-courses" className="inline-flex items-center gap-2 text-base font-semibold tracking-tight">
          <BookOpen className="size-4 text-primary" aria-hidden /> Your courses and their levels
        </h2>
        <p className="text-sm text-muted-foreground">
          Easy means {EASY_AT_LEAST}% or more of your students answer correctly, hard under {HARD_BELOW}%. Your ratings and each
          course&apos;s definitions tell ProfPilot what that looks like in your questions.
        </p>
      </div>
      {courses.length === 0 ? (
        <p className="rounded-2xl border border-dashed p-6 text-center text-sm text-muted-foreground">
          No courses yet. <Link href="/workspace/courses" className="font-medium text-primary underline-offset-4 hover:underline">Add a course</Link>
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {courses.map((course) => <CourseCard key={course.id} course={course} />)}
        </div>
      )}
    </section>
  );
}

/** What the professor wrote about their preferences and what ProfPilot learned from their accepted work. */
export function PreferencesCard({ preferences }: { preferences: HomePreferences }) {
  const shown = preferences.learned.slice(0, 5);
  return (
    <Card
      title="What ProfPilot learned about you"
      labelledBy="home-preferences"
      icon={<Sparkles className="size-4 text-primary" aria-hidden />}
      action={<Link href="/workspace/preferences" className={LINK}>Edit in Preferences <ArrowRight className="size-3" /></Link>}
    >
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5">
          <p className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <SlidersHorizontal className="size-3.5" aria-hidden /> Your notes
          </p>
          {preferences.notes ? (
            <p className="line-clamp-5 whitespace-pre-line text-sm">{preferences.notes}</p>
          ) : (
            <p className="text-sm text-muted-foreground">You haven&apos;t written any preferences yet.</p>
          )}
        </div>
        <div className="space-y-1.5">
          <p className="text-xs font-medium text-muted-foreground">
            {!preferences.learningEnabled
              ? "Learning from your work is off"
              : preferences.basedOn > 0
                ? `Learned from ${preferences.basedOn} finalized ${preferences.basedOn === 1 ? "exam" : "exams"}`
                : "Learned from your work"}
          </p>
          {shown.length > 0 ? (
            <ul className="list-disc space-y-1 pl-5 text-sm">
              {shown.map((line) => <li key={line}>{line}</li>)}
              {preferences.learned.length > shown.length && (
                <li className="list-none text-xs text-muted-foreground">and {preferences.learned.length - shown.length} more in Preferences</li>
              )}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              {preferences.learningEnabled ? "Nothing yet. Mark an exam as final to start." : "Turn it on in Preferences to let ProfPilot learn."}
            </p>
          )}
        </div>
      </div>
    </Card>
  );
}
