-- P1.4 — Seed data: 1 room, settings, 4 zones, 8 relays, 2 devices.
--
-- Devices start with an 'unset:' key hash, so they CANNOT authenticate until you
-- give them a real key:
--     python scripts/gen_device_key.py esp32
--     python scripts/gen_device_key.py vision
-- Each prints a new key (store it in the password manager) and an UPDATE statement
-- to run in the SQL editor.
--
-- Test user: create it in Dashboard → Authentication → Users, then run
--     insert into public.room_members (room_id, user_id)
--     select '00000000-0000-0000-0000-000000000001', id from auth.users where email = '<email>';

insert into public.rooms (id, name)
values ('00000000-0000-0000-0000-000000000001', 'Classroom 1')
on conflict (id) do nothing;

insert into public.room_settings (room_id)
values ('00000000-0000-0000-0000-000000000001')
on conflict (room_id) do nothing;

insert into public.zones (room_id, key)
select '00000000-0000-0000-0000-000000000001', k
from unnest(array['A', 'B', 'C', 'D']) as k
on conflict do nothing;

insert into public.relays (room_id, channel, name, kind, zone_key) values
  ('00000000-0000-0000-0000-000000000001', 1, 'Fan 1',   'fan',   'A'),
  ('00000000-0000-0000-0000-000000000001', 2, 'Fan 2',   'fan',   'B'),
  ('00000000-0000-0000-0000-000000000001', 3, 'Fan 3',   'fan',   'C'),
  ('00000000-0000-0000-0000-000000000001', 4, 'Fan 4',   'fan',   'D'),
  ('00000000-0000-0000-0000-000000000001', 5, 'Light 1', 'light', 'A'),
  ('00000000-0000-0000-0000-000000000001', 6, 'Light 2', 'light', 'B'),
  ('00000000-0000-0000-0000-000000000001', 7, 'Light 3', 'light', 'C'),
  ('00000000-0000-0000-0000-000000000001', 8, 'Light 4', 'light', 'D')
on conflict do nothing;

insert into public.devices (room_id, kind, name, key_hash) values
  ('00000000-0000-0000-0000-000000000001', 'esp32',  'Relay controller', 'unset:esp32'),
  ('00000000-0000-0000-0000-000000000001', 'vision', 'Vision worker PC', 'unset:vision')
on conflict (room_id, kind) do nothing;
