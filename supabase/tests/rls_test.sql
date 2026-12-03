-- Tenant isolation and role checks (FR-19, NFR-11).
-- 42501 = permission denied or row-level security violation; P0001 = raised by a trigger.
\set alice '''00000000-0000-0000-0000-00000000000a'''
\set bob '''00000000-0000-0000-0000-00000000000b'''
\set carol '''00000000-0000-0000-0000-00000000000c'''
\set pa '''10000000-0000-0000-0000-00000000000a'''
\set pb '''10000000-0000-0000-0000-00000000000b'''

insert into auth.users (id) values (:alice), (:bob), (:carol);
set role authenticated;

-- Alice and Bob each create a project and become its owner.
set request.jwt.claim.sub = :alice;
insert into public.projects (id, name) values (:pa, 'alpha') returning id;
insert into public.ir_versions (id, project_id, version, document)
  values ('20000000-0000-0000-0000-00000000000a', :pa, 1, '{"schema_version": "1.0"}');

set request.jwt.claim.sub = :bob;
insert into public.projects (id, name) values (:pb, 'beta') returning id;

-- Bob sees nothing of Alice's and cannot write into it.
do $$ begin
  assert (select count(*) from public.projects) = 1, 'bob sees only beta';
  assert (select count(*) from public.ir_versions) = 0, 'bob reads no foreign versions';
  assert (select count(*) from public.audit_log) = 0, 'bob reads no foreign audit rows';
  assert (select count(*) from public.project_members) = 1, 'bob sees only own membership';
end $$;
select public.expect_error($$
  insert into public.ir_versions (project_id, version, document)
  values ('10000000-0000-0000-0000-00000000000a', 2, '{"schema_version": "1.0"}')$$, '42501');
select public.expect_error($$
  insert into public.project_members values
  ('10000000-0000-0000-0000-00000000000a', '00000000-0000-0000-0000-00000000000b', 'owner')$$,
  '42501');
-- A layout in Bob's project cannot point at Alice's version.
select public.expect_error($$
  insert into public.layouts values
  ('20000000-0000-0000-0000-00000000000a', '10000000-0000-0000-0000-00000000000b', '{}')$$,
  '23503');
select public.expect_error('select * from public.review_item', '42501');
select public.expect_error('select * from public.fetched_page', '42501');
select public.expect_error($$
  insert into public.catalog_version (version) values ('9.9.9')$$, '42501');

-- Alice adds Carol as a viewer. Carol can read but not change anything.
set request.jwt.claim.sub = :alice;
insert into public.project_members values (:pa, :carol, 'viewer');
set request.jwt.claim.sub = :carol;
update public.project_members set role = 'owner' where user_id = :carol;
update public.projects set name = 'taken' where id = :pa;
delete from public.projects where id = :pa;
do $$ begin
  assert (select count(*) from public.ir_versions) = 1, 'viewer can read';
  assert (select role from public.project_members
          where user_id = auth.uid()) = 'viewer', 'viewer cannot promote themselves';
  assert (select name from public.projects) = 'alpha', 'viewer cannot rename or delete';
end $$;
select public.expect_error($$
  insert into public.ir_versions (project_id, version, document)
  values ('10000000-0000-0000-0000-00000000000a', 2, '{"schema_version": "1.0"}')$$, '42501');

-- History and the audit log cannot be rewritten, even by the owner.
set request.jwt.claim.sub = :alice;
select public.expect_error('update public.ir_versions set version = 9', '42501');
select public.expect_error('delete from public.audit_log', '42501');
select public.expect_error($$
  insert into public.audit_log (project_id, action)
  values ('10000000-0000-0000-0000-00000000000a', 'forged')$$, '42501');
-- Lab evidence is written only by the API, after it has parsed the paste.
select public.expect_error($$
  insert into public.lab_evidence (project_id, version, results)
  values ('10000000-0000-0000-0000-00000000000a', 1, '[]')$$, '42501');
select public.expect_error($$
  delete from public.project_members where user_id = '00000000-0000-0000-0000-00000000000a'$$,
  'P0001');
do $$ begin
  assert (select count(*) from public.audit_log) = 2, 'the version insert and the new member were audited';
end $$;

-- Not even the table owner can edit history in place.
reset role;
select public.expect_error('update public.ir_versions set version = 9', 'P0001');
select public.expect_error('delete from public.audit_log', 'P0001');

-- Deleting a project removes customer data and keeps the audit trail (NFR-16).
set role authenticated;
set request.jwt.claim.sub = :alice;
delete from public.projects where id = :pa;
reset role;
do $$ begin
  assert (select count(*) from public.ir_versions) = 0, 'versions cascade';
  assert (select count(*) from public.project_members
          where project_id = '10000000-0000-0000-0000-00000000000a') = 0, 'members cascade';
  assert (select count(*) from public.audit_log) = 2, 'audit survives';
end $$;
