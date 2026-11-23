-- P11 — Camera snapshot on request (decided 2026-11-23; changes rule 8, see PRD K10).
--
-- A room member taps "Show camera" in the app → request_snapshot() stamps requested_at.
-- vision-sync tells the PC worker; the worker uploads ONE small JPEG (zones drawn on it)
-- with its next sync. Only the latest image per room is kept, and vision-sync erases it
-- 10 minutes after it was taken. No video, no history.

create table public.snapshots (
  room_id      uuid primary key references public.rooms(id) on delete cascade,
  requested_at timestamptz,
  requested_by uuid references auth.users(id) on delete set null,
  taken_at     timestamptz,
  image_jpeg   text check (image_jpeg is null or char_length(image_jpeg) <= 400000) -- base64, ≤ ~300 kB
);

alter table public.snapshots enable row level security;
revoke all on public.snapshots from anon, authenticated;
grant select on public.snapshots to authenticated;
create policy snapshots_select on public.snapshots
  for select to authenticated using (public.is_room_member(room_id));

-- Members ask for a snapshot only through this function (they can't write the table).
create or replace function public.request_snapshot(p_room_id uuid)
returns timestamptz
language plpgsql
security definer
set search_path = ''
as $$
declare t timestamptz := now();
begin
  if not public.is_room_member(p_room_id) then
    raise exception 'not a member of this room' using errcode = '42501';
  end if;
  insert into public.snapshots (room_id, requested_at, requested_by)
  values (p_room_id, t, auth.uid())
  on conflict (room_id) do update set requested_at = t, requested_by = auth.uid();
  return t;
end;
$$;
revoke all on function public.request_snapshot(uuid) from public;
grant execute on function public.request_snapshot(uuid) to authenticated;
