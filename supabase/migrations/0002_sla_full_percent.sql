-- AWS states Route 53 hosted zones against 100% (credits start below it), so 100 is a valid figure.
alter table public.sla_entry drop constraint sla_entry_sla_pct_check;
alter table public.sla_entry
  add constraint sla_entry_sla_pct_check check (sla_pct > 0 and sla_pct <= 100);
