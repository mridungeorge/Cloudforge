-- A deleted project leaves an audit entry, as it does on the local and Postgres stores
-- (security audit X-6e24d71858). audit_log has no foreign key to projects, so the row outlives
-- the project; the trigger runs as its owner because authenticated cannot insert audit rows.
create function public.audit_project_delete() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.audit_log (project_id, actor, action)
  values (old.id, auth.uid(), 'project.deleted');
  return old;
end
$$;
revoke all on function public.audit_project_delete() from public, anon, authenticated;
create trigger projects_audit_delete before delete on public.projects
  for each row execute function public.audit_project_delete();

-- A client must not choose a project's id: reusing a deleted project's id would make the
-- caller a member of the old audit rows (security audit X-fecbbf3069). New projects take the
-- generated id; create_project, which the API uses, already does.
revoke insert on public.projects from authenticated;
grant insert (name, created_by) on public.projects to authenticated;

-- Creating a project also needs the second factor when the account has one; a password-only
-- session could otherwise create projects in the person's name (security audit X-c8a620006a).
alter policy create_own on public.projects
  with check (created_by = auth.uid() and public.mfa_satisfied());

create or replace function public.create_project(p_name text, p_document jsonb) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  new_id uuid;
begin
  if auth.uid() is null then
    raise exception 'sign in first' using errcode = '42501';
  end if;
  if not public.mfa_satisfied() then
    raise exception 'two-step sign-in required' using errcode = '42501';
  end if;
  insert into public.projects (name, created_by) values (p_name, auth.uid())
    returning id into new_id;
  insert into public.ir_versions (project_id, version, document, created_by)
    values (new_id, 1, p_document, auth.uid());
  return new_id;
end
$$;
