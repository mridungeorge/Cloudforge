-- Core tables (brief section 20). Customer data is protected by Row Level Security (FR-19, NFR-11).
-- Assumes Supabase's auth schema, auth.uid() and the anon / authenticated / service_role roles.

create type public.member_role as enum ('owner', 'editor', 'viewer');

-- Customer data ----------------------------------------------------------------------------------

create table public.projects (
  id uuid primary key default gen_random_uuid(),
  name text not null check (length(name) between 1 and 200),
  created_by uuid default auth.uid() references auth.users (id) on delete set null,
  created_at timestamptz not null default now()
);

create table public.project_members (
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role public.member_role not null,
  primary key (project_id, user_id)
);

-- Immutable. created_by has no foreign key so that removing a user never rewrites history.
create table public.ir_versions (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  version integer not null check (version > 0),
  document jsonb not null check (document ? 'schema_version'),
  created_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  unique (project_id, version),
  unique (id, project_id)
);

-- The composite keys below stop a row in one project pointing at another project's version.
create table public.layouts (
  ir_version_id uuid primary key,
  project_id uuid not null,
  positions jsonb not null,
  foreign key (ir_version_id, project_id)
    references public.ir_versions (id, project_id) on delete cascade
);

create table public.chat_messages (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  author text not null check (author in ('user', 'assistant')),
  content jsonb not null,
  created_by uuid default auth.uid(),
  created_at timestamptz not null default now()
);

create table public.llm_calls (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects (id) on delete cascade,
  user_id uuid,
  trace_id uuid not null,
  task text not null,
  model text not null,
  prompt_version text not null,
  ir_version_before uuid,
  ir_version_after uuid,
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  cache_read_tokens integer not null default 0,
  cache_write_tokens integer not null default 0,
  cost_usd numeric(12, 6) not null default 0,
  first_token_ms integer,
  total_ms integer,
  stop_reason text,
  tool_calls jsonb not null default '[]',
  retry_count integer not null default 0,
  used_fallback boolean not null default false,
  created_at timestamptz not null default now()
);

create table public.jobs (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null,
  ir_version_id uuid not null,
  kind text not null,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'succeeded', 'failed')),
  result jsonb,
  created_at timestamptz not null default now(),
  finished_at timestamptz,
  foreign key (ir_version_id, project_id)
    references public.ir_versions (id, project_id) on delete cascade
);

create table public.exports (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null,
  ir_version_id uuid not null,
  cloud text not null check (cloud in ('aws', 'azure', 'gcp')),
  catalog_version text not null,
  target text not null check (target in ('zip', 'github')),
  created_by uuid,
  created_at timestamptz not null default now(),
  foreign key (ir_version_id, project_id)
    references public.ir_versions (id, project_id) on delete cascade
);

-- Append-only, and deliberately without a foreign key so it outlives a deleted project.
create table public.audit_log (
  id bigint generated always as identity primary key,
  project_id uuid not null,
  actor uuid,
  action text not null,
  detail jsonb not null default '{}',
  at timestamptz not null default now()
);

-- Reference data ---------------------------------------------------------------------------------

create table public.price_sku (
  id bigserial primary key,
  cloud text not null check (cloud in ('aws', 'azure', 'gcp')),
  service text not null,
  sku_id text not null,
  region text not null,
  attributes jsonb not null,
  price_type text not null check (price_type in
    ('on_demand', 'reserved_1y', 'reserved_3y', 'savings_1y', 'savings_3y', 'spot')),
  unit text not null,
  tiers jsonb not null,
  effective_date date not null,
  source_url text not null,
  fetched_at timestamptz not null,
  unique (cloud, sku_id, region, price_type, effective_date)
);

create table public.fx_rate (
  base text not null,
  quote text not null,
  rate numeric(18, 8) not null check (rate > 0),
  rate_date date not null,
  source_url text not null,
  fetched_at timestamptz not null default now(),
  primary key (base, quote, rate_date)
);

create table public.sla_entry (
  id bigserial primary key,
  cloud text not null check (cloud in ('aws', 'azure', 'gcp')),
  service_key text not null,
  configuration text not null,
  region_class text not null default 'default',
  sla_pct numeric(7, 4) check (sla_pct > 0 and sla_pct < 100),  -- null means "no SLA"
  source_url text not null,
  checked_on date not null,
  approved_by uuid,
  unique (cloud, service_key, configuration, region_class)
);

create table public.fetched_page (
  id uuid primary key default gen_random_uuid(),
  url text not null,
  content_hash text not null,
  body text not null,
  fetched_at timestamptz not null default now()
);

create table public.review_item (
  id uuid primary key default gen_random_uuid(),
  fetched_page_id uuid not null references public.fetched_page (id),
  target text not null,
  old_value jsonb,
  new_value jsonb not null,
  quote text not null,
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  reviewer uuid,
  reviewed_at timestamptz,
  check (status = 'pending' or (reviewer is not null and reviewed_at is not null))
);

create table public.library_entry (
  id text primary key,
  title text not null,
  body jsonb not null,
  source_url text not null,
  checked_on date not null
);

create table public.catalog_version (
  version text primary key,
  released_at timestamptz not null default now(),
  notes text not null default ''
);

-- Functions and triggers -------------------------------------------------------------------------

-- Security definer so that policies on project_members do not recurse into themselves.
create function public.has_role(p_project uuid, p_roles public.member_role[]) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.project_members
    where project_id = p_project and user_id = auth.uid() and role = any (p_roles)
  )
$$;

create function public.is_member(p_project uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select public.has_role(p_project, '{owner,editor,viewer}')
$$;

create function public.has_members(p_project uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.project_members where project_id = p_project)
$$;

create function public.add_owner() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.created_by is not null then
    insert into public.project_members values (new.id, new.created_by, 'owner');
  end if;
  return new;
end
$$;
create trigger projects_add_owner after insert on public.projects
  for each row execute function public.add_owner();

create function public.keep_an_owner() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if old.role = 'owner'
     and (tg_op = 'DELETE' or new.role <> 'owner' or new.project_id <> old.project_id)
     and exists (select 1 from public.projects where id = old.project_id)
     and not exists (
       select 1 from public.project_members
       where project_id = old.project_id and role = 'owner' and user_id <> old.user_id
     )
  then
    raise exception 'a project must keep at least one owner';
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end
$$;
create trigger project_members_keep_owner before update or delete on public.project_members
  for each row execute function public.keep_an_owner();

create function public.reject_change() returns trigger
language plpgsql as $$
begin
  raise exception '% is immutable', tg_table_name;
end
$$;
create trigger ir_versions_immutable before update on public.ir_versions
  for each row execute function public.reject_change();
create trigger audit_log_append_only before update or delete on public.audit_log
  for each row execute function public.reject_change();
create trigger audit_log_no_truncate before truncate on public.audit_log
  for each statement execute function public.reject_change();

create function public.audit_insert() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.audit_log (project_id, actor, action, detail)
  values (new.project_id, coalesce(auth.uid(), new.created_by),
          tg_argv[0], jsonb_build_object('id', new.id));
  return new;
end
$$;
create trigger ir_versions_audit after insert on public.ir_versions
  for each row execute function public.audit_insert('ir_version.created');
create trigger exports_audit after insert on public.exports
  for each row execute function public.audit_insert('export.created');

-- Privileges and policies ------------------------------------------------------------------------

revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;

alter table public.projects enable row level security;
alter table public.project_members enable row level security;
alter table public.ir_versions enable row level security;
alter table public.layouts enable row level security;
alter table public.chat_messages enable row level security;
alter table public.llm_calls enable row level security;
alter table public.jobs enable row level security;
alter table public.exports enable row level security;
alter table public.audit_log enable row level security;
alter table public.price_sku enable row level security;
alter table public.fx_rate enable row level security;
alter table public.sla_entry enable row level security;
alter table public.fetched_page enable row level security;
alter table public.review_item enable row level security;
alter table public.library_entry enable row level security;
alter table public.catalog_version enable row level security;

grant select, insert, delete on public.projects to authenticated;
grant update (name) on public.projects to authenticated;
grant select, insert, update, delete on public.project_members, public.layouts to authenticated;
grant select, insert on public.ir_versions, public.chat_messages to authenticated;
-- Written only by the API and workers with the service key.
grant select on public.llm_calls, public.jobs, public.exports, public.audit_log to authenticated;
grant select on public.price_sku, public.fx_rate, public.sla_entry,
  public.library_entry, public.catalog_version to authenticated;
grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;

-- The second clause lets "insert ... returning" see the row before the owner trigger has run.
create policy read on public.projects for select to authenticated
  using (public.is_member(id) or (created_by = auth.uid() and not public.has_members(id)));
create policy create_own on public.projects for insert to authenticated
  with check (created_by = auth.uid());
create policy rename on public.projects for update to authenticated
  using (public.has_role(id, '{owner}'));
create policy remove on public.projects for delete to authenticated
  using (public.has_role(id, '{owner}'));

create policy read on public.project_members for select to authenticated
  using (public.is_member(project_id));
create policy manage on public.project_members for all to authenticated
  using (public.has_role(project_id, '{owner}'))
  with check (public.has_role(project_id, '{owner}'));

create policy read on public.ir_versions for select to authenticated
  using (public.is_member(project_id));
create policy append on public.ir_versions for insert to authenticated
  with check (public.has_role(project_id, '{owner,editor}') and created_by = auth.uid());

create policy read on public.layouts for select to authenticated
  using (public.is_member(project_id));
create policy edit on public.layouts for all to authenticated
  using (public.has_role(project_id, '{owner,editor}'))
  with check (public.has_role(project_id, '{owner,editor}'));

create policy read on public.chat_messages for select to authenticated
  using (public.is_member(project_id));
create policy append on public.chat_messages for insert to authenticated
  with check (public.has_role(project_id, '{owner,editor}')
              and created_by = auth.uid() and author = 'user');

create policy read on public.llm_calls for select to authenticated
  using (public.is_member(project_id));
create policy read on public.jobs for select to authenticated
  using (public.is_member(project_id));
create policy read on public.exports for select to authenticated
  using (public.is_member(project_id));
create policy read on public.audit_log for select to authenticated
  using (public.is_member(project_id));

create policy read on public.price_sku for select to authenticated using (true);
create policy read on public.fx_rate for select to authenticated using (true);
create policy read on public.sla_entry for select to authenticated using (true);
create policy read on public.library_entry for select to authenticated using (true);
create policy read on public.catalog_version for select to authenticated using (true);
-- fetched_page and review_item have no policy: only the service role can reach them.
