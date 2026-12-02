-- Price and SLA tables (brief sections 10 and 11). The local engines read the JSON and YAML
-- files in packages/catalog; these tables are the production target for the same records.

create table price_sku (
  id bigserial primary key,
  cloud text not null check (cloud in ('aws', 'azure', 'gcp')),
  service text not null,
  sku_id text not null,
  region text not null,
  attributes jsonb not null,
  price_type text not null check (
    price_type in ('on_demand', 'reserved_1y', 'reserved_3y', 'savings_1y', 'savings_3y', 'spot')
  ),
  unit text not null,
  tiers jsonb not null,
  effective_date date not null,
  source_url text not null,
  fetched_at timestamptz not null,
  unique (cloud, sku_id, region, price_type, effective_date)
);

create index price_sku_lookup on price_sku (cloud, region, service);

create table sla (
  id bigserial primary key,
  cloud text not null check (cloud in ('aws', 'azure', 'gcp')),
  key text not null,
  region text,
  availability_pct numeric(7, 4) not null check (availability_pct > 0 and availability_pct <= 100),
  applies text not null,
  basis text not null check (basis in ('stated', 'credit_table')),
  source_url text not null,
  checked_on date not null,
  unique nulls not distinct (cloud, key, region, checked_on)
);

-- Reference data: signed-in users read it; only the service role writes it.
alter table price_sku enable row level security;
alter table sla enable row level security;
create policy price_sku_read on price_sku for select to authenticated using (true);
create policy sla_read on sla for select to authenticated using (true);
grant select on price_sku, sla to authenticated;
