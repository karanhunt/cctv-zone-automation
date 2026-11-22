-- P10.1 — Zone → relay assignment is set on the PC setup app (decided 2026-11-22).
--
-- Before: channel 1–4 = fans of zones A–D, 5–8 = lights (constraint fixed_mapping).
-- Now:    each relay has a name, a kind (fan/light) and a zone (A–D, or NULL = not
--         controlled by the camera). Several relays may belong to one zone.
-- Only the vision device (Edge Function `vision-config`, service role) changes these;
-- app users still can only update remote_on (0002_security.sql is unchanged).

alter table public.relays drop constraint fixed_mapping;
alter table public.relays alter column zone_key drop not null;
alter table public.relays
  add constraint relay_name_length check (char_length(name) between 1 and 40);

-- New event kind for the history screen.
alter table public.event_logs drop constraint event_logs_kind_check;
alter table public.event_logs add constraint event_logs_kind_check check (kind in (
  'relay_on', 'relay_off', 'remote_changed',
  'automation_toggled', 'settings_changed', 'mapping_changed'));
