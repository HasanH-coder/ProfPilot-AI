-- PowerPoint data belongs to the same professor account as courses and assessments.
-- The feature-branch script was run manually in some databases before this migration.
-- Keep their tables and data while installing the same policies, triggers and grants.
create table if not exists public.presentations (
  id uuid primary key,
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  deck jsonb not null,
  revision integer generated always as ((deck->>'revision')::integer) stored,
  title text generated always as (deck->>'title') stored,
  course text generated always as (deck->>'course') stored,
  slide_count integer generated always as (jsonb_array_length(deck->'slides')) stored,
  change_kind text not null default 'manual' check (change_kind in ('manual','ai','generation','import','restore')),
  updated_at timestamptz not null default now(),
  unique (professor_id, id),
  check (deck ? 'id' and (deck->>'id')::uuid = id and revision is not null and revision >= 0),
  check (slide_count is not null and slide_count between 0 and 100 and title is not null)
);

create table if not exists public.presentation_revisions (
  id uuid primary key default gen_random_uuid(),
  professor_id uuid not null,
  presentation_id uuid not null,
  revision integer not null,
  deck jsonb not null,
  change_kind text not null,
  created_at timestamptz not null default now(),
  unique (presentation_id, revision),
  foreign key (professor_id, presentation_id) references public.presentations(professor_id, id) on delete cascade
);

create or replace function public.capture_presentation_revision()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if tg_op = 'INSERT' then
    if new.revision <> 0 then
      raise exception 'Initial presentation revision must be zero' using errcode = '23514';
    end if;
  elsif new.revision <> old.revision + 1 then
    raise exception 'Presentation revisions must advance by one' using errcode = '23514';
  end if;
  insert into public.presentation_revisions(professor_id, presentation_id, revision, deck, change_kind)
  values(new.professor_id, new.id, new.revision, new.deck, new.change_kind);
  return null;
end;
$$;
revoke execute on function public.capture_presentation_revision() from public, anon, authenticated;
create or replace trigger capture_presentation_revision after insert or update on public.presentations
for each row execute function public.capture_presentation_revision();
create or replace trigger set_presentations_updated_at before update on public.presentations
for each row execute function public.set_updated_at();

create table if not exists public.presentation_assets (
  id uuid primary key,
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  name text not null,
  kind text not null check (kind in ('material','style','image')),
  mime text not null,
  width integer,
  height integer,
  origin jsonb not null default '{}',
  created_at timestamptz not null default now()
);

create table if not exists public.presentation_profiles (
  id uuid primary key default auth.uid() references public.profiles(id) on delete cascade,
  preferences jsonb not null
);

create table if not exists public.presentation_jobs (
  id uuid primary key default gen_random_uuid(),
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  presentation_id uuid not null,
  base_revision integer not null,
  status text not null check (status in ('awaiting_outline','queued','running','complete','failed','cancelled')),
  progress integer not null default 0 check (progress between 0 and 100),
  stage text not null default 'Queued',
  request jsonb not null,
  checkpoint jsonb not null default '{}',
  lease uuid,
  error text,
  warnings jsonb not null default '[]',
  updated_at timestamptz not null default now(),
  foreign key (professor_id, presentation_id) references public.presentations(professor_id, id) on delete cascade
);
create or replace trigger set_presentation_jobs_updated_at before update on public.presentation_jobs
for each row execute function public.set_updated_at();
create unique index if not exists one_active_presentation_job on public.presentation_jobs(presentation_id)
where status in ('queued','running','awaiting_outline');

create table if not exists public.presentation_proposals (
  id uuid primary key default gen_random_uuid(),
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  presentation_id uuid not null,
  base_revision integer not null,
  scope jsonb not null,
  operations jsonb not null,
  summary text not null,
  created_at timestamptz not null default now(),
  foreign key (professor_id, presentation_id) references public.presentations(professor_id, id) on delete cascade
);

create table if not exists public.presentation_feedback (
  id uuid primary key default gen_random_uuid(),
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  presentation_id uuid,
  event text not null check (event in ('accepted','rejected','manual','rating')),
  details jsonb not null default '{}',
  created_at timestamptz not null default now(),
  foreign key (professor_id, presentation_id) references public.presentations(professor_id, id) on delete cascade
);

create table if not exists public.presentation_usage (
  id uuid primary key default gen_random_uuid(),
  professor_id uuid not null default auth.uid() references public.profiles(id) on delete cascade,
  operation text not null,
  provider text not null default 'openai',
  model text not null,
  metrics jsonb not null,
  success boolean not null,
  latency_ms bigint not null,
  created_at timestamptz not null default now()
);

do $$
declare item text;
begin
  foreach item in array array['presentations','presentation_assets','presentation_jobs',
    'presentation_proposals','presentation_feedback','presentation_usage']
  loop
    execute format('alter table public.%I enable row level security', item);
    execute format('drop policy if exists own_rows on public.%I', item);
    execute format('create policy own_rows on public.%I for all to authenticated using (professor_id = (select auth.uid())) with check (professor_id = (select auth.uid()))', item);
    execute format('revoke all on public.%I from anon, authenticated', item);
    execute format('grant select, insert, update, delete on public.%I to authenticated', item);
    execute format('create index if not exists %I on public.%I (professor_id)', item || '_professor_id_idx', item);
  end loop;
end $$;
alter table public.presentation_profiles enable row level security;
revoke all on public.presentation_profiles from anon, authenticated;
grant select, insert, update, delete on public.presentation_profiles to authenticated;
drop policy if exists own_profile on public.presentation_profiles;
create policy own_profile on public.presentation_profiles for all to authenticated
using (id = (select auth.uid())) with check (id = (select auth.uid()));
alter table public.presentation_revisions enable row level security;
revoke all on public.presentation_revisions from anon, authenticated;
grant select on public.presentation_revisions to authenticated;
drop policy if exists own_revisions on public.presentation_revisions;
create policy own_revisions on public.presentation_revisions for select to authenticated
using (professor_id = (select auth.uid()));

insert into storage.buckets (id, name, public, file_size_limit)
values ('presentation-assets', 'presentation-assets', false, 26214400)
on conflict (id) do update set public = false;
drop policy if exists own_presentation_storage on storage.objects;
create policy own_presentation_storage on storage.objects for all to authenticated
using (bucket_id = 'presentation-assets' and (storage.foldername(name))[1] = (select auth.uid())::text)
with check (bucket_id = 'presentation-assets' and (storage.foldername(name))[1] = (select auth.uid())::text);

create or replace function public.save_presentation_profile(profile jsonb)
returns jsonb language sql security invoker set search_path = '' as $$
  insert into public.presentation_profiles (id, preferences)
  values (auth.uid(), profile)
  on conflict (id) do update set preferences = excluded.preferences
  returning preferences;
$$;
revoke all on function public.save_presentation_profile(jsonb) from public, anon;
grant execute on function public.save_presentation_profile(jsonb) to authenticated;

create or replace function public.finish_presentation_job(job_id uuid, worker_lease uuid, finished_deck jsonb)
returns boolean language plpgsql security invoker set search_path = '' as $$
declare job public.presentation_jobs%rowtype;
begin
  select * into job from public.presentation_jobs where id = job_id and professor_id = auth.uid()
  and status = 'running' and lease = worker_lease for update;
  if not found then return false; end if;
  update public.presentations set deck = finished_deck, change_kind = 'generation'
  where id = job.presentation_id and professor_id = auth.uid() and revision = job.base_revision;
  if not found then return false; end if;
  update public.presentation_jobs set status = 'complete', stage = 'Ready to export', progress = 100, checkpoint = '{}'
  where id = job_id;
  return true;
end;
$$;
revoke all on function public.finish_presentation_job(uuid, uuid, jsonb) from public, anon;
grant execute on function public.finish_presentation_job(uuid, uuid, jsonb) to authenticated;
