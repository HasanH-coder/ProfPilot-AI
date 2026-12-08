-- ProfPilot AI: what easy, medium and hard mean in each course, in words.
--
-- The share of students who answered a question correctly says how hard it turned out (see
-- 20261207120000_difficulty_calibration.sql). These definitions say what kind of question each level is
-- for this professor, so ProfPilot can rate questions, and write new ones, the way they would.
--
-- One row per course. ProfPilot writes the first version (source "ai"): from the professor's ratings when
-- the course has some (written_from "ratings"), else from the course material ("material"). Once the
-- professor edits it, it is theirs (source "professor").

create table public.course_level_definitions (
  id            uuid primary key default gen_random_uuid(),
  professor_id  uuid not null default auth.uid()
                references public.profiles (id) on delete cascade,
  course_id     uuid not null unique references public.courses (id) on delete cascade,
  easy          text not null,
  medium        text not null,
  hard          text not null,
  source        text not null,
  written_from  text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),

  constraint course_level_definitions_source_valid check (source in ('ai', 'professor')),
  constraint course_level_definitions_written_from_valid
    check (written_from is null or written_from in ('ratings', 'material')),
  constraint course_level_definitions_length check (
    char_length(easy) between 1 and 1000
    and char_length(medium) between 1 and 1000
    and char_length(hard) between 1 and 1000
  )
);

create index course_level_definitions_professor_id_idx on public.course_level_definitions (professor_id);

create trigger set_course_level_definitions_updated_at
  before update on public.course_level_definitions
  for each row execute function public.set_updated_at();

-- Row Level Security: every professor sees and changes only their own rows, for their own courses.
alter table public.course_level_definitions enable row level security;

create policy "Professors can view their level definitions"
  on public.course_level_definitions for select
  to authenticated
  using ((select auth.uid()) = professor_id);

create policy "Professors can add their level definitions"
  on public.course_level_definitions for insert
  to authenticated
  with check (
    (select auth.uid()) = professor_id
    and course_id in (select c.id from public.courses c where c.professor_id = (select auth.uid()))
  );

create policy "Professors can update their level definitions"
  on public.course_level_definitions for update
  to authenticated
  using ((select auth.uid()) = professor_id)
  with check (
    (select auth.uid()) = professor_id
    and course_id in (select c.id from public.courses c where c.professor_id = (select auth.uid()))
  );

create policy "Professors can delete their level definitions"
  on public.course_level_definitions for delete
  to authenticated
  using ((select auth.uid()) = professor_id);

revoke all on public.course_level_definitions from anon, authenticated;
grant select, insert, update, delete on public.course_level_definitions to authenticated;
grant select, insert, update, delete on public.course_level_definitions to service_role;
