-- P1.1 — Tables (PRD §11) with check constraints and §8.5 defaults.

create table public.rooms (
  id         uuid primary key default gen_random_uuid(),
  name       text not null check (length(name) between 1 and 100),
  created_at timestamptz not null default now()
);

create table public.room_members (
  room_id    uuid not null references public.rooms(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (room_id, user_id)
);
create index room_members_user_idx on public.room_members(user_id);

create table public.room_settings (
  room_id            uuid primary key references public.rooms(id) on delete cascade,
  automation_enabled boolean  not null default true,
  temp_on_c          numeric(4,1) not null default 28.0,
  temp_off_c         numeric(4,1) not null default 26.0,
  co2_on_ppm         integer  not null default 1000,
  co2_off_ppm        integer  not null default 800,
  light_on_below     integer  not null default 1200,
  light_off_above    integer  not null default 1800,
  occupied_confirm_s integer  not null default 3,
  vacant_off_s       integer  not null default 120,
  updated_at         timestamptz not null default now(),
  updated_by         uuid references auth.users(id) on delete set null,

  constraint temp_order       check (temp_off_c < temp_on_c),
  constraint temp_range       check (temp_off_c >= 0 and temp_on_c <= 60),
  constraint co2_order        check (co2_off_ppm < co2_on_ppm),
  constraint co2_range        check (co2_off_ppm >= 300 and co2_on_ppm <= 5000),
  constraint light_order      check (light_on_below < light_off_above),
  constraint light_range      check (light_on_below >= 0 and light_off_above <= 4095),
  constraint confirm_range    check (occupied_confirm_s between 1 and 30),
  constraint vacant_range     check (vacant_off_s between 10 and 1800)
);

create table public.devices (
  id           uuid primary key default gen_random_uuid(),
  room_id      uuid not null references public.rooms(id) on delete cascade,
  kind         text not null check (kind in ('esp32', 'vision')),
  name         text not null,
  -- SHA-256 hex of the device key. A value starting with 'unset:' can never
  -- match a real hash, so the device cannot authenticate until a key is set.
  key_hash     text not null unique
               check (key_hash ~ '^[0-9a-f]{64}$' or key_hash like 'unset:%'),
  firmware     text,
  last_seen_at timestamptz,
  last_report  jsonb,
  created_at   timestamptz not null default now(),
  unique (room_id, kind)
);

create table public.zones (
  room_id      uuid not null references public.rooms(id) on delete cascade,
  key          text not null check (key in ('A', 'B', 'C', 'D')),
  occupied     boolean not null default false,
  person_count integer not null default 0 check (person_count >= 0),
  updated_at   timestamptz not null default now(),
  primary key (room_id, key)
);

create table public.relays (
  room_id    uuid not null references public.rooms(id) on delete cascade,
  channel    smallint not null check (channel between 1 and 8),
  name       text not null,
  kind       text not null check (kind in ('fan', 'light')),
  zone_key   text not null check (zone_key in ('A', 'B', 'C', 'D')),
  remote_on  boolean not null default false,
  auto_on    boolean not null default false,
  manual_on  boolean not null default false,
  actual_on  boolean not null default false,
  updated_at timestamptz not null default now(),
  primary key (room_id, channel),
  -- Fixed mapping (PRD §7): channels 1–4 fans, 5–8 lights; zone = A,B,C,D.
  constraint fixed_mapping check (
    kind = case when channel <= 4 then 'fan' else 'light' end
    and zone_key = (array['A','B','C','D'])[((channel - 1) % 4) + 1]
  )
);

create table public.sensor_readings (
  id            bigint generated always as identity primary key,
  room_id       uuid not null references public.rooms(id) on delete cascade,
  temperature_c numeric(5,2),
  co2_ppm       integer,
  ldr           integer,
  recorded_at   timestamptz not null default now()
);
create index sensor_readings_room_time_idx on public.sensor_readings(room_id, recorded_at desc);

create table public.event_logs (
  id         bigint generated always as identity primary key,
  room_id    uuid not null references public.rooms(id) on delete cascade,
  kind       text not null check (kind in (
               'relay_on', 'relay_off', 'remote_changed',
               'automation_toggled', 'settings_changed')),
  channel    smallint check (channel between 1 and 8),
  source     text check (source in ('manual', 'auto', 'remote', 'app', 'system')),
  user_id    uuid references auth.users(id) on delete set null,
  details    jsonb,
  created_at timestamptz not null default now()
);
create index event_logs_room_time_idx on public.event_logs(room_id, created_at desc);
