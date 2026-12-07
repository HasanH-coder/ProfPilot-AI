-- ProfPilot AI: rated exams, so "easy / medium / hard" means what this professor's students experienced.
--
-- A rated exam is an exam whose questions each carry a difficulty level. It comes from one of two places:
--   uploaded   a previous exam the professor saved in Sources (a documents row, category previous_exam)
--   generated  an exam ProfPilot wrote, recorded when its generation finishes
--
-- Each question's level comes from, strongest first:
--   measured   the professor entered the share of students who answered it correctly; the level is
--              computed from that share in code (see backend/app/domain/difficulty_scale.py)
--   rated      the professor chose the level: from experience, or over the level a share suggested
--              (the share is then kept for reference)
--   predicted  ProfPilot's own expectation for a question it wrote; nobody has checked it. It is shown
--              to the professor but never used as evidence of how students perform.

-- Previous exams saved in Sources are reusable course documents, like course material. The same file
-- can't be saved twice for a course.
create unique index documents_unique_course_previous_exam_digest_idx
  on public.documents (professor_id, course_id, content_sha256)
  where exam_project_id is null
    and course_id is not null
    and category = 'previous_exam'
    and content_sha256 is not null;

-- Whether the assessment is written from the course's rated exams. When it is, they stand in for
-- previous exams uploaded on the assessment itself.
alter table public.exam_projects
  add column use_rated_exams boolean not null default true;

create table public.rated_exams (
  id              uuid primary key default gen_random_uuid(),
  professor_id    uuid not null default auth.uid()
                  references public.profiles (id) on delete cascade,
  course_id       uuid not null references public.courses (id) on delete cascade,
  origin          text not null,
  -- uploaded: the previous exam's file. Removing the file removes its ratings.
  document_id     uuid unique references public.documents (id) on delete cascade,
  -- generated: the assessment ProfPilot wrote an exam for. Generating again updates the same row.
  exam_project_id uuid unique references public.exam_projects (id) on delete cascade,
  title           text not null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),

  constraint rated_exams_origin_valid check (origin in ('uploaded', 'generated')),
  constraint rated_exams_origin_matches check (
    (origin = 'uploaded' and document_id is not null and exam_project_id is null)
    or (origin = 'generated' and exam_project_id is not null and document_id is null)
  )
);

create index rated_exams_professor_id_idx on public.rated_exams (professor_id);
create index rated_exams_course_id_idx on public.rated_exams (course_id);

create trigger set_rated_exams_updated_at
  before update on public.rated_exams
  for each row execute function public.set_updated_at();

create table public.rated_questions (
  id               uuid primary key default gen_random_uuid(),
  professor_id     uuid not null default auth.uid()
                   references public.profiles (id) on delete cascade,
  rated_exam_id    uuid not null references public.rated_exams (id) on delete cascade,
  -- Order within the exam. The label is the number as printed ("3", "2b").
  position         integer not null,
  label            text not null,
  -- The question as written (cut to a reasonable length), so the professor knows which it is and the
  -- AI can be shown what a hard question looked like for these students.
  prompt           text not null,
  question_type    text,
  marks            numeric(6, 2),
  topic            text,
  -- The share of students (0-100) who answered it correctly; for a question with several marks, the
  -- class average as a share of its marks.
  percent_correct  numeric(5, 2),
  -- null until the professor rates it.
  difficulty       text,
  basis            text,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),

  constraint rated_questions_type_valid
    check (question_type is null or question_type in ('mcq', 'short_answer', 'long_answer', 'problem')),
  constraint rated_questions_percent_valid
    check (percent_correct is null or (percent_correct >= 0 and percent_correct <= 100)),
  constraint rated_questions_difficulty_valid
    check (difficulty is null or difficulty in ('easy', 'medium', 'hard')),
  constraint rated_questions_basis_valid
    check (basis is null or basis in ('measured', 'rated', 'predicted')),
  -- A level always says where it came from. "measured" has a share of students (the level follows from it);
  -- "rated" is the professor's own call, with or without a share they overrode; "predicted" has no share.
  constraint rated_questions_basis_matches check (
    (difficulty is null and basis is null and percent_correct is null)
    or (difficulty is not null and basis = 'measured' and percent_correct is not null)
    or (difficulty is not null and basis = 'rated')
    or (difficulty is not null and basis = 'predicted' and percent_correct is null)
  ),
  constraint rated_questions_position_unique unique (rated_exam_id, position)
);

create index rated_questions_professor_id_idx on public.rated_questions (professor_id);
create index rated_questions_rated_exam_id_idx on public.rated_questions (rated_exam_id);

create trigger set_rated_questions_updated_at
  before update on public.rated_questions
  for each row execute function public.set_updated_at();

-- Row Level Security: every professor sees and changes only their own rows, and a rated exam may only
-- point at the professor's own course, file or assessment.
alter table public.rated_exams enable row level security;
alter table public.rated_questions enable row level security;

create policy "Professors can view their rated exams"
  on public.rated_exams for select
  to authenticated
  using ((select auth.uid()) = professor_id);

create policy "Professors can add their rated exams"
  on public.rated_exams for insert
  to authenticated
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

create policy "Professors can update their rated exams"
  on public.rated_exams for update
  to authenticated
  using ((select auth.uid()) = professor_id)
  with check ((select auth.uid()) = professor_id);

create policy "Professors can delete their rated exams"
  on public.rated_exams for delete
  to authenticated
  using ((select auth.uid()) = professor_id);

create policy "Professors can view their rated questions"
  on public.rated_questions for select
  to authenticated
  using ((select auth.uid()) = professor_id);

create policy "Professors can add their rated questions"
  on public.rated_questions for insert
  to authenticated
  with check (
    (select auth.uid()) = professor_id
    and rated_exam_id in (select r.id from public.rated_exams r where r.professor_id = (select auth.uid()))
  );

create policy "Professors can update their rated questions"
  on public.rated_questions for update
  to authenticated
  using ((select auth.uid()) = professor_id)
  with check ((select auth.uid()) = professor_id);

create policy "Professors can delete their rated questions"
  on public.rated_questions for delete
  to authenticated
  using ((select auth.uid()) = professor_id);

revoke all on public.rated_exams, public.rated_questions from anon, authenticated;
grant select, insert, update, delete on public.rated_exams, public.rated_questions to authenticated;
grant select, insert, update, delete on public.rated_exams, public.rated_questions to service_role;
