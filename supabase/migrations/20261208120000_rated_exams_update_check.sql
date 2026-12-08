-- ProfPilot AI: a rated exam, once changed, must still point only at the professor's own course, file and
-- assessment. The insert policy already checked this; the update policy only checked professor_id, so an
-- update could move a rated exam onto a course, file or assessment of someone else.

drop policy if exists "Professors can update their rated exams" on public.rated_exams;

create policy "Professors can update their rated exams"
  on public.rated_exams for update
  to authenticated
  using ((select auth.uid()) = professor_id)
  with check (
    (select auth.uid()) = professor_id
    and course_id in (select c.id from public.courses c where c.professor_id = (select auth.uid()))
    and (
      document_id is null
      or document_id in (
        select d.id from public.documents d
        where d.professor_id = (select auth.uid())
          and d.exam_project_id is null
          and d.category = 'previous_exam'
          and d.course_id = rated_exams.course_id
      )
    )
    and (
      exam_project_id is null
      or exam_project_id in (
        select e.id from public.exam_projects e
        where e.professor_id = (select auth.uid())
          and e.course_id = rated_exams.course_id
      )
    )
  );
