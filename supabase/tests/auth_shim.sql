-- Test only: the parts of Supabase that the migrations rely on, for a plain Postgres.
create role anon nologin;
create role authenticated nologin;
create role service_role nologin bypassrls;

create schema auth;
create table auth.users (id uuid primary key, email text);
create function auth.uid() returns uuid language sql stable as $$
  select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;
create function auth.jwt() returns jsonb language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claims', true), ''), '{}')::jsonb
$$;
create table auth.mfa_factors (user_id uuid not null, status text not null);
grant usage on schema auth to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;

-- Runs with the caller's rights. Passes only if the statement fails with the expected SQLSTATE.
create function public.expect_error(stmt text, state text) returns void language plpgsql as $$
begin
  begin
    execute stmt;
  exception when others then
    if sqlstate = state then
      return;
    end if;
    raise exception 'wrong error % (%) for: %', sqlstate, sqlerrm, stmt;
  end;
  raise exception 'expected % but succeeded: %', state, stmt;
end
$$;
