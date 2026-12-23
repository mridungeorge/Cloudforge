-- Comments on a design and its parts. Every member may read and write them through the API, which
-- sets the author, so the table itself is read-only to a signed-in person.
create table public.comments (
  id uuid primary key default gen_random_uuid(),
  seq bigint generated always as identity,
  project_id uuid not null references public.projects (id) on delete cascade,
  node_id text,
  author uuid references auth.users (id) on delete set null,
  text text not null check (char_length(text) between 1 and 2000),
  resolved boolean not null default false,
  created_at timestamptz not null default now()
);

create index comments_project on public.comments (project_id, seq);

alter table public.comments enable row level security;
grant select on public.comments to authenticated;
grant all on public.comments to service_role;

create policy read on public.comments for select to authenticated
  using (public.is_member(project_id));
