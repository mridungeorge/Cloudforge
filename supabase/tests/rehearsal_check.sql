-- Rehearsal only: fails unless the seeded project survived intact.
do $$
begin
  if (select count(*) from public.projects
      where id = '00000000-0000-0000-0000-0000000000b1') <> 1 then
    raise exception 'the project is missing';
  end if;
  if (select count(*) from public.project_members
      where project_id = '00000000-0000-0000-0000-0000000000b1' and role = 'owner') <> 1 then
    raise exception 'the owner is missing';
  end if;
  if (select array_agg(version order by version) from public.ir_versions
      where project_id = '00000000-0000-0000-0000-0000000000b1') <> array[1, 2, 3] then
    raise exception 'the version history is wrong';
  end if;
  if (select count(*) from public.chat_messages
      where project_id = '00000000-0000-0000-0000-0000000000b1') <> 1 then
    raise exception 'the chat history is missing';
  end if;
end
$$;
select 'rehearsal data intact' as result;
