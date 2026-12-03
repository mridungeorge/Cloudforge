-- What the API needs beyond the core tables: a movable head with undo and redo, saves that are
-- atomic, and member and audit lookups by email (FR-05, FR-19, NFR-11).
--
-- Functions that raise use CF404 (not found, also when the caller may not see the project),
-- CF409 (conflict) and 42501 (role too low).

alter table public.projects
  add column head integer not null default 1,
  add column redo integer[] not null default '{}';
alter table public.ir_versions add column parent integer;

-- The app numbers versions per project; it does not use their row ids.
alter table public.llm_calls
  drop column ir_version_before,
  drop column ir_version_after;
alter table public.llm_calls
  add column ir_version_before integer,
  add column ir_version_after integer;

-- created_at can tie within a turn, so messages carry their own order.
alter table public.chat_messages add column seq bigint generated always as identity;

-- Helpers ----------------------------------------------------------------------------------------

create function public.require_role(p_project uuid, p_roles public.member_role[]) returns void
language plpgsql stable security definer set search_path = '' as $$
begin
  if not public.is_member(p_project) then
    raise exception 'no such project' using errcode = 'CF404';
  end if;
  if not public.has_role(p_project, p_roles) then
    raise exception 'your role does not allow this' using errcode = '42501';
  end if;
end
$$;

-- Versions ---------------------------------------------------------------------------------------

drop trigger ir_versions_audit on public.ir_versions;

create function public.audit_version() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.audit_log (project_id, actor, action, detail)
  values (
    new.project_id,
    coalesce(auth.uid(), new.created_by),
    case when new.version = 1 then 'project.created' else 'ir_version.created' end,
    jsonb_strip_nulls(jsonb_build_object('version', new.version, 'parent', new.parent))
  );
  return new;
end
$$;
create trigger ir_versions_audit after insert on public.ir_versions
  for each row execute function public.audit_version();

create function public.create_project(p_name text, p_document jsonb) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  new_id uuid;
begin
  if auth.uid() is null then
    raise exception 'sign in first' using errcode = '42501';
  end if;
  insert into public.projects (name, created_by) values (p_name, auth.uid())
    returning id into new_id;
  insert into public.ir_versions (project_id, version, document, created_by)
    values (new_id, 1, p_document, auth.uid());
  return new_id;
end
$$;

-- Runs with the caller's rights, so row level security decides what is visible.
create function public.project_state(p_project uuid) returns jsonb
language sql stable set search_path = '' as $$
  select jsonb_build_object(
    'id', p.id,
    'name', p.name,
    'version', p.head,
    'ir', v.document,
    'layout', coalesce(l.positions, '{}'::jsonb),
    'can_undo', v.parent is not null,
    'can_redo', cardinality(p.redo) > 0
  )
  from public.projects p
  join public.ir_versions v on v.project_id = p.id and v.version = p.head
  left join public.layouts l on l.ir_version_id = v.id
  where p.id = p_project
$$;

create function public.append_version(p_project uuid, p_base integer, p_document jsonb)
returns void language plpgsql security definer set search_path = '' as $$
declare
  current_head integer;
  next_version integer;
  new_row uuid;
begin
  perform public.require_role(p_project, '{owner,editor}');
  -- The row lock makes check-then-write safe against a second editor.
  select head into current_head from public.projects where id = p_project for update;
  if current_head <> p_base then
    raise exception 'the design moved on to version %', current_head using errcode = 'CF409';
  end if;
  select max(version) + 1 into next_version from public.ir_versions where project_id = p_project;
  insert into public.ir_versions (project_id, version, parent, document, created_by)
    values (p_project, next_version, current_head, p_document, auth.uid())
    returning id into new_row;
  insert into public.layouts (ir_version_id, project_id, positions)
    select new_row, p_project, l.positions
    from public.layouts l
    join public.ir_versions v on v.id = l.ir_version_id
    where v.project_id = p_project and v.version = current_head;
  update public.projects set head = next_version, redo = '{}' where id = p_project;
end
$$;

create function public.undo_version(p_project uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  current_head integer;
  previous integer;
begin
  perform public.require_role(p_project, '{owner,editor}');
  select head into current_head from public.projects where id = p_project for update;
  select parent into previous from public.ir_versions
    where project_id = p_project and version = current_head;
  if previous is not null then
    update public.projects set head = previous, redo = redo || current_head where id = p_project;
    insert into public.audit_log (project_id, actor, action, detail)
      values (p_project, auth.uid(), 'ir_version.undone',
              jsonb_build_object('version', previous));
  end if;
end
$$;

create function public.redo_version(p_project uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  stack integer[];
  next_head integer;
begin
  perform public.require_role(p_project, '{owner,editor}');
  select redo into stack from public.projects where id = p_project for update;
  if cardinality(stack) > 0 then
    next_head := stack[cardinality(stack)];
    update public.projects
      set head = next_head, redo = stack[1:cardinality(stack) - 1]
      where id = p_project;
    insert into public.audit_log (project_id, actor, action, detail)
      values (p_project, auth.uid(), 'ir_version.redone',
              jsonb_build_object('version', next_head));
  end if;
end
$$;

create function public.set_layout(p_project uuid, p_version integer, p_positions jsonb)
returns void language plpgsql security definer set search_path = '' as $$
declare
  row_id uuid;
begin
  perform public.require_role(p_project, '{owner,editor}');
  select id into row_id from public.ir_versions
    where project_id = p_project and version = p_version;
  if row_id is null then
    raise exception 'no such version' using errcode = 'CF404';
  end if;
  insert into public.layouts (ir_version_id, project_id, positions)
    values (row_id, p_project, p_positions)
    on conflict (ir_version_id) do update set positions = excluded.positions;
end
$$;

-- Members ----------------------------------------------------------------------------------------

create function public.member_list(p_project uuid)
returns table (user_id uuid, email text, role public.member_role)
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_role(p_project, '{owner,editor,viewer}');
  return query
    select m.user_id, u.email::text, m.role
    from public.project_members m
    join auth.users u on u.id = m.user_id
    where m.project_id = p_project
    order by u.email;
end
$$;

-- Owners only, so that nobody else can test whether an email has an account.
create function public.find_user(p_project uuid, p_email text) returns uuid
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_role(p_project, '{owner}');
  return (select id from auth.users where lower(email) = lower(p_email));
end
$$;

create function public.set_member(p_project uuid, p_user uuid, p_role public.member_role)
returns void language plpgsql security definer set search_path = '' as $$
begin
  perform public.require_role(p_project, '{owner}');
  -- One owner change at a time, so two owners cannot demote each other at once.
  perform 1 from public.projects where id = p_project for update;
  if p_role is null then
    delete from public.project_members where project_id = p_project and user_id = p_user;
  else
    insert into public.project_members (project_id, user_id, role)
      values (p_project, p_user, p_role)
      on conflict (project_id, user_id) do update set role = excluded.role;
  end if;
end
$$;

create function public.audit_member() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  target public.project_members;
begin
  if tg_op = 'DELETE' then
    target := old;
  else
    target := new;
  end if;
  -- Members removed because the whole project was deleted are not a change of members.
  if not exists (select 1 from public.projects where id = target.project_id) then
    return null;
  end if;
  -- The creator becoming owner is part of creating the project, not a change of members.
  if tg_op = 'INSERT' and not exists (
    select 1 from public.project_members
    where project_id = target.project_id and user_id <> target.user_id
  ) then
    return null;
  end if;
  insert into public.audit_log (project_id, actor, action, detail)
  values (target.project_id, auth.uid(), 'member.changed', jsonb_build_object(
    'user_id', target.user_id,
    'role', case when tg_op = 'DELETE' then null else target.role end
  ));
  return null;
end
$$;
create trigger project_members_audit after insert or update or delete on public.project_members
  for each row execute function public.audit_member();

-- Audit and spend --------------------------------------------------------------------------------

create function public.project_audit(p_project uuid)
returns table (actor text, action text, detail jsonb, at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_role(p_project, '{owner,editor,viewer}');
  return query
    select u.email::text, a.action, a.detail, a.at
    from public.audit_log a
    left join auth.users u on u.id = a.actor
    where a.project_id = p_project
    order by a.id;
end
$$;

-- Text, so the exact decimal survives JSON.
create function public.month_spend(p_project uuid) returns text
language sql stable set search_path = '' as $$
  select coalesce(sum(cost_usd), 0)::text from public.llm_calls
  where project_id = p_project
    and created_at >= date_trunc('month', now() at time zone 'utc') at time zone 'utc'
$$;

-- Privileges -------------------------------------------------------------------------------------

-- Functions are executable by everyone unless revoked.
do $$
declare
  name text;
begin
  foreach name in array array[
    'require_role', 'create_project', 'project_state', 'append_version', 'undo_version',
    'redo_version', 'set_layout', 'member_list', 'find_user', 'set_member', 'project_audit',
    'month_spend'
  ] loop
    execute format('revoke all on function public.%I from public, anon', name);
    execute format('grant execute on function public.%I to authenticated, service_role', name);
  end loop;
end
$$;
