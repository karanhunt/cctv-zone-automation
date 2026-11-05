-- P1.3 — Triggers: timestamps, automation-off copy (K8 / FR-C5) and event logs (FR-C6).
-- Relay actual ON/OFF events are written by the esp32-sync Edge Function (it knows the source).

-- updated_at on every relay / zone update.
create or replace function public.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

create trigger relays_touch before update on public.relays
  for each row execute function public.touch_updated_at();

create trigger zones_touch before update on public.zones
  for each row execute function public.touch_updated_at();

-- room_settings: updated_at + updated_by.
create or replace function public.room_settings_touch()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  new.updated_by := auth.uid();
  return new;
end;
$$;

create trigger room_settings_touch before update on public.room_settings
  for each row execute function public.room_settings_touch();

-- room_settings after update: K8 copy + event logs.
-- SECURITY DEFINER: the app user may not write auto_on-derived values or event_logs directly.
create or replace function public.room_settings_after_update()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  changed jsonb := '{}'::jsonb;
  col text;
  settings_cols text[] := array['temp_on_c', 'temp_off_c', 'co2_on_ppm', 'co2_off_ppm',
                                'light_on_below', 'light_off_above',
                                'occupied_confirm_s', 'vacant_off_s'];
  old_j jsonb := to_jsonb(old);
  new_j jsonb := to_jsonb(new);
begin
  if new.automation_enabled is distinct from old.automation_enabled then
    -- K8: turning automation OFF must not change anything physically.
    if old.automation_enabled and not new.automation_enabled then
      update public.relays r
         set remote_on = r.auto_on
       where r.room_id = new.room_id
         and r.remote_on is distinct from r.auto_on;
    end if;

    insert into public.event_logs (room_id, kind, source, user_id, details)
    values (new.room_id, 'automation_toggled', 'app', auth.uid(),
            jsonb_build_object('automation_enabled', new.automation_enabled));
  end if;

  foreach col in array settings_cols loop
    if old_j -> col is distinct from new_j -> col then
      changed := changed || jsonb_build_object(col,
                   jsonb_build_object('from', old_j -> col, 'to', new_j -> col));
    end if;
  end loop;

  if changed <> '{}'::jsonb then
    insert into public.event_logs (room_id, kind, source, user_id, details)
    values (new.room_id, 'settings_changed', 'app', auth.uid(), changed);
  end if;

  return null;
end;
$$;

create trigger room_settings_after_update after update on public.room_settings
  for each row execute function public.room_settings_after_update();

-- relays: log remote_on changes. A change made by another trigger (the K8 copy) is 'system'.
create or replace function public.relays_log_remote()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.event_logs (room_id, kind, channel, source, user_id, details)
  values (new.room_id, 'remote_changed', new.channel,
          case when pg_trigger_depth() > 1 then 'system' else 'app' end,
          auth.uid(),
          jsonb_build_object('remote_on', new.remote_on, 'name', new.name));
  return null;
end;
$$;

create trigger relays_log_remote after update of remote_on on public.relays
  for each row when (old.remote_on is distinct from new.remote_on)
  execute function public.relays_log_remote();

-- Trigger functions are not meant to be called directly.
revoke all on function public.touch_updated_at()            from public, anon, authenticated;
revoke all on function public.room_settings_touch()         from public, anon, authenticated;
revoke all on function public.room_settings_after_update()  from public, anon, authenticated;
revoke all on function public.relays_log_remote()           from public, anon, authenticated;
