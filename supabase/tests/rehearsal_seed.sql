-- Rehearsal only: a small project with history, written as the database owner.
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000000a1', 'rehearsal-owner@example.invalid');

insert into public.projects (id, name, created_by) values
  ('00000000-0000-0000-0000-0000000000b1', 'Rehearsal shop', '00000000-0000-0000-0000-0000000000a1');

insert into public.ir_versions (project_id, version, document, created_by)
select '00000000-0000-0000-0000-0000000000b1', v,
       jsonb_build_object('schema_version', '1.0', 'version', v),
       '00000000-0000-0000-0000-0000000000a1'
from generate_series(1, 3) as v;

insert into public.chat_messages (project_id, author, content, created_by) values
  ('00000000-0000-0000-0000-0000000000b1', 'user', '{"text": "add a cache"}',
   '00000000-0000-0000-0000-0000000000a1');
