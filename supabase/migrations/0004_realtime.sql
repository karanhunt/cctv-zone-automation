-- P1.5 — Realtime (Postgres Changes) for the app: FR-C8.
alter publication supabase_realtime add table public.relays, public.zones, public.room_settings;
