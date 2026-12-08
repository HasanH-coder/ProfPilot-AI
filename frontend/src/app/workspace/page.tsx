import { Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { AssessmentList } from "@/components/assessment/assessment-list";
import { CoursesSection, PreferencesCard, ProfileCard, TasksCard } from "@/components/home/home-overview";
import { PageHeader } from "@/components/layout/page-header";
import { LinkPendingIcon } from "@/components/link-pending-icon";
import { buttonVariants } from "@/components/ui/button";
import { getAssessments } from "@/lib/assessments/queries";
import { getCurrentProfessor } from "@/lib/auth/current-professor";
import { getHomeOverview } from "@/lib/home/queries";

export const metadata: Metadata = { title: "Workspace" };

export default async function WorkspaceHomePage() {
  const professor = await getCurrentProfessor();
  const [overview, recentAssessments] = await Promise.all([getHomeOverview(professor.id), getAssessments({ limit: 3 })]);

  return (
    <div className="flex flex-col gap-10">
      <PageHeader
        title={professor.fullName ? `Welcome, ${professor.fullName}` : "Welcome"}
        description="Here is what ProfPilot knows about you and your courses. It uses all of it whenever it plans and writes your exams."
      >
        <Link href="/workspace/assessments/new" className={buttonVariants({ size: "lg" })}>
          <LinkPendingIcon>
            <Plus />
          </LinkPendingIcon>
          Create assessment
        </Link>
      </PageHeader>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <ProfileCard professor={professor} courses={overview.courses.length} />
        <TasksCard tasks={overview.tasks} />
      </div>

      <CoursesSection courses={overview.courses} />

      <PreferencesCard preferences={overview.preferences} />

      {recentAssessments.length > 0 && (
        <section aria-labelledby="recent-assessments" className="flex flex-col gap-4">
          <div className="flex items-baseline justify-between gap-4">
            <h2 id="recent-assessments" className="text-base font-semibold tracking-tight">
              Recent assessments
            </h2>
            <Link
              href="/workspace/assessments"
              className="text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
            >
              View all assessments
            </Link>
          </div>
          <AssessmentList assessments={recentAssessments} />
        </section>
      )}
    </div>
  );
}
