-- Usage: replace <test-user-uuid>, then: npx supabase@3.0.0 db query --remote --yes -f supabase/tests/rls_check_project.sql
-- P1.2 RLS check as the test user. Ends with RAISE EXCEPTION so the whole statement rolls back.
do $$
declare r text := ''; n int;
begin
  insert into public.rooms (id, name) values ('00000000-0000-0000-0000-0000000000ff', 'Other room');
  perform set_config('request.jwt.claims', '{"sub":"<test-user-uuid>","role":"authenticated"}', true);
  execute 'set local role authenticated';
  select count(*) into n from public.rooms;            r := r || 'rooms_visible=' || n || '; ';
  select count(*) into n from public.relays;           r := r || 'relays_visible=' || n || '; ';
  select count(*) into n from public.zones;            r := r || 'zones_visible=' || n || '; ';
  begin update public.relays set remote_on = not remote_on where channel = 8; get diagnostics n = row_count; r := r || 'update_remote_on_rows=' || n || '; ';
  exception when others then r := r || 'update_remote_on=DENIED(' || sqlstate || '); '; end;
  begin update public.relays set actual_on = true where channel = 8; get diagnostics n = row_count; r := r || 'update_actual_on_rows=' || n || '; ';
  exception when others then r := r || 'update_actual_on=DENIED(' || sqlstate || '); '; end;
  begin perform key_hash from public.devices; r := r || 'read_key_hash=ALLOWED; ';
  exception when others then r := r || 'read_key_hash=DENIED(' || sqlstate || '); '; end;
  begin select count(*) into n from public.devices; r := r || 'devices_visible=' || n || '; ';
  exception when others then r := r || 'read_devices=DENIED(' || sqlstate || '); '; end;
  begin update public.room_settings set vacant_off_s = 200; get diagnostics n = row_count; r := r || 'update_settings_rows=' || n || '; ';
  exception when others then r := r || 'update_settings=DENIED(' || sqlstate || '); '; end;
  begin insert into public.relays (room_id, channel, name, kind, zone_key) values ('00000000-0000-0000-0000-000000000001', 1, 'x', 'fan', 'A'); r := r || 'insert_relay=ALLOWED; ';
  exception when others then r := r || 'insert_relay=DENIED(' || sqlstate || '); '; end;
  begin delete from public.event_logs; get diagnostics n = row_count; r := r || 'delete_events_rows=' || n || '; ';
  exception when others then r := r || 'delete_events=DENIED(' || sqlstate || '); '; end;
  raise exception 'RLS_RESULTS %', r;
end $$;
