-- Lab results pasted back into a project as blueprint evidence (brief section 15).
-- Written only by the API, after it has parsed the paste down to known fields.
create table public.lab_evidence (
  id uuid primary key default gen_random_uuid(),
  seq bigint generated always as identity,
  project_id uuid not null references public.projects (id) on delete cascade,
  version integer not null,
  results jsonb not null,
  created_at timestamptz not null default now()
);

create index lab_evidence_project on public.lab_evidence (project_id, seq);

alter table public.lab_evidence enable row level security;
grant select on public.lab_evidence to authenticated;
grant all on public.lab_evidence to service_role;

create policy read on public.lab_evidence for select to authenticated
  using (public.is_member(project_id));
