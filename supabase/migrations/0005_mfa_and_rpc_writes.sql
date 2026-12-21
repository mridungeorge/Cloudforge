-- Security audit fixes for the Supabase store.
--
-- 1. Row security checks the MFA assurance level. The API already refuses a password-only (aal1)
--    session when the account has a verified factor, but PostgREST is reachable with the anon
--    key, so the database must refuse it too. has_role is behind every policy and every
--    require_role, and is_member calls it, so changing it covers them all.
-- 2. Versions, chat messages and layouts are written only through the security-definer functions
--    (append_version, create_project, set_layout) or by the API with the service key, never by a
--    direct insert that skips their checks.

create function public.mfa_satisfied() returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce(auth.jwt() ->> 'aal', 'aal1') = 'aal2'
    or not exists (
      select 1 from auth.mfa_factors
      where user_id = auth.uid() and status = 'verified'
    )
$$;
revoke all on function public.mfa_satisfied() from public, anon;
grant execute on function public.mfa_satisfied() to authenticated, service_role;

create or replace function public.has_role(p_project uuid, p_roles public.member_role[])
returns boolean
language sql stable security definer set search_path = '' as $$
  select public.mfa_satisfied() and exists (
    select 1 from public.project_members
    where project_id = p_project and user_id = auth.uid() and role = any (p_roles)
  )
$$;

revoke insert on public.ir_versions, public.chat_messages from authenticated;
revoke insert, update, delete on public.layouts from authenticated;
