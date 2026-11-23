-- P12 — Control any relay from the app while automation is ON (decided 2026-11-23, PRD K11).
--
-- relays.override_on: NULL = follow automation (auto_on); true/false = forced ON/OFF by an
-- app user. target = automation_enabled ? coalesce(override_on, auto_on) : remote_on.
-- Toggling automation clears every override, so nothing stays forced by accident.
-- Turning automation OFF still changes nothing physically (rule 6): remote_on takes the
-- value the relay was following (override if set, else auto_on).

alter table public.relays add column override_on boolean;
grant update (override_on) on public.relays to authenticated;

alter table public.event_logs drop constraint event_logs_kind_check;
alter table public.event_logs add constraint event_logs_kind_check check (kind in (
  'relay_on', 'relay_off', 'remote_changed',
  'automation_toggled', 'settings_changed', 'mapping_changed', 'override_changed'));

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
         set remote_on = coalesce(r.override_on, r.auto_on)
       where r.room_id = new.room_id
         and r.remote_on is distinct from coalesce(r.override_on, r.auto_on);
    end if;
    -- K11: overrides end whenever the mode changes.
    update public.relays r set override_on = null
     where r.room_id = new.room_id and r.override_on is not null;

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

-- Log override changes. Cleared by the automation toggle (nested trigger) → 'system'.
create or replace function public.relays_log_override()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.event_logs (room_id, kind, channel, source, user_id, details)
  values (new.room_id, 'override_changed', new.channel,
          case when pg_trigger_depth() > 1 then 'system' else 'app' end,
          auth.uid(),
          jsonb_build_object('override_on', new.override_on, 'name', new.name));
  return null;
end;
$$;

create trigger relays_log_override after update of override_on on public.relays
  for each row when (old.override_on is distinct from new.override_on)
  execute function public.relays_log_override();
