-- P1.2 — Row Level Security and column grants (PRD §13, FR-C2, FR-C3).
--
-- App users (role `authenticated`) can read rows of rooms they are members of.
-- They may update only relays.remote_on and the settings columns of room_settings.
-- Everything else is written by Edge Functions with the service role (bypasses RLS).
-- devices.key_hash is never readable by app users.

-- Membership check. SECURITY DEFINER so policies don't recurse through room_members RLS.
create or replace function public.is_room_member(p_room_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.room_members m
    where m.room_id = p_room_id and m.user_id = (select auth.uid())
  );
$$;
revoke all on function public.is_room_member(uuid) from public;
grant execute on function public.is_room_member(uuid) to authenticated;

-- Enable RLS everywhere.
alter table public.rooms           enable row level security;
alter table public.room_members    enable row level security;
alter table public.room_settings   enable row level security;
alter table public.devices         enable row level security;
alter table public.zones           enable row level security;
alter table public.relays          enable row level security;
alter table public.sensor_readings enable row level security;
alter table public.event_logs      enable row level security;

-- Start from nothing: Supabase grants everything to anon/authenticated by default.
revoke all on public.rooms, public.room_members, public.room_settings, public.devices,
              public.zones, public.relays, public.sensor_readings, public.event_logs
  from anon, authenticated;

-- Read access (table-level select, except devices).
grant select on public.rooms, public.room_members, public.room_settings,
                public.zones, public.relays, public.sensor_readings, public.event_logs
  to authenticated;

-- devices: every column except key_hash. The app must select explicit columns.
grant select (id, room_id, kind, name, firmware, last_seen_at, last_report, created_at)
  on public.devices to authenticated;

-- Write access: only these columns.
grant update (remote_on) on public.relays to authenticated;
grant update (automation_enabled, temp_on_c, temp_off_c, co2_on_ppm, co2_off_ppm,
              light_on_below, light_off_above, occupied_confirm_s, vacant_off_s)
  on public.room_settings to authenticated;

-- Select policies.
create policy rooms_select on public.rooms
  for select to authenticated using (public.is_room_member(id));

create policy room_members_select on public.room_members
  for select to authenticated using (public.is_room_member(room_id));

create policy room_settings_select on public.room_settings
  for select to authenticated using (public.is_room_member(room_id));

create policy devices_select on public.devices
  for select to authenticated using (public.is_room_member(room_id));

create policy zones_select on public.zones
  for select to authenticated using (public.is_room_member(room_id));

create policy relays_select on public.relays
  for select to authenticated using (public.is_room_member(room_id));

create policy sensor_readings_select on public.sensor_readings
  for select to authenticated using (public.is_room_member(room_id));

create policy event_logs_select on public.event_logs
  for select to authenticated using (public.is_room_member(room_id));

-- Update policies (column grants above limit *which* columns).
create policy relays_update on public.relays
  for update to authenticated
  using (public.is_room_member(room_id))
  with check (public.is_room_member(room_id));

create policy room_settings_update on public.room_settings
  for update to authenticated
  using (public.is_room_member(room_id))
  with check (public.is_room_member(room_id));
