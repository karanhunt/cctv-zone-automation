// P1 checks: applies migrations + seed to an in-memory Postgres (PGlite) with a
// minimal Supabase stand-in (roles, auth.uid(), realtime publication) and checks
// RLS, column grants, constraints, K8 copy and event-log triggers.
// Run: cd supabase/tests/db && npm install && npm test

import { PGlite } from "@electric-sql/pglite";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const repo = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const db = new PGlite();

// Minimal Supabase stand-in.
await db.exec(`
create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
create schema auth;
create table auth.users (id uuid primary key, email text);
create function auth.uid() returns uuid language sql stable as $$
  select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant usage on schema auth to anon, authenticated, service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
create publication supabase_realtime;
`);

const migDir = join(repo, "supabase", "migrations");
for (const f of readdirSync(migDir).sort()) {
  await db.exec(readFileSync(join(migDir, f), "utf8"));
  console.log("applied", f);
}
await db.exec(readFileSync(join(repo, "supabase", "seed.sql"), "utf8"));
console.log("seeded");

const ROOM = "00000000-0000-0000-0000-000000000001";
const U1 = "11111111-1111-1111-1111-111111111111";
const U2 = "22222222-2222-2222-2222-222222222222";
await db.exec(`
insert into auth.users values ('${U1}', 'a@x'), ('${U2}', 'b@x');
insert into room_members values ('${ROOM}', '${U1}');
insert into rooms (id, name) values ('00000000-0000-0000-0000-000000000002', 'Other');
insert into room_settings (room_id) values ('00000000-0000-0000-0000-000000000002');
`);

let fails = 0;
const ok = (name, cond) => { console.log((cond ? "PASS " : "FAIL ") + name); if (!cond) fails++; };
async function asUser(uid, sql) {
  await db.exec(`set role authenticated; select set_config('request.jwt.claim.sub', '${uid}', false);`);
  try { return await db.query(sql); } finally { await db.exec(`reset role;`); }
}
async function expectError(uid, sql) {
  try { await asUser(uid, sql); return false; } catch { return true; }
}
const count = async (sql) => Number((await db.query(sql)).rows[0].n);

ok("9 tables", (await count(`select count(*) n from pg_tables where schemaname='public'`)) === 9);
ok("4 zones, 8 relays, 2 devices", (await count(`select (select count(*) from zones)*100+(select count(*) from relays)*10+(select count(*) from devices) n`)) === 482);

// RLS reads
ok("member sees own room only", (await asUser(U1, `select id from rooms`)).rows.length === 1);
ok("non-member sees nothing (T02)", (await asUser(U2, `select * from relays`)).rows.length === 0);
ok("non-member sees no settings", (await asUser(U2, `select * from room_settings`)).rows.length === 0);
ok("member reads devices without key_hash", (await asUser(U1, `select id, kind, last_seen_at from devices`)).rows.length === 2);
ok("member cannot read key_hash", await expectError(U1, `select key_hash from devices`));

// Column grants
await asUser(U1, `update relays set remote_on = true where channel = 5`);
ok("member can update remote_on", (await count(`select count(*) n from relays where channel=5 and remote_on`)) === 1);
ok("member cannot update actual_on", await expectError(U1, `update relays set actual_on = true where channel = 5`));
ok("member cannot update auto_on", await expectError(U1, `update relays set auto_on = true where channel = 5`));
ok("member cannot insert relays", await expectError(U1, `insert into relays (room_id, channel, name, kind, zone_key) values ('${ROOM}', 1, 'x', 'fan', 'A')`));
ok("member cannot insert event_logs", await expectError(U1, `insert into event_logs (room_id, kind) values ('${ROOM}', 'relay_on')`));
const r = await asUser(U2, `update relays set remote_on = true where channel = 6 returning *`);
ok("non-member update affects 0 rows", r.rows.length === 0);
ok("remote change logged with user", (await count(`select count(*) n from event_logs where kind='remote_changed' and channel=5 and source='app' and user_id='${U1}'`)) === 1);

// Constraints
ok("settings validation (temp order)", await expectError(U1, `update room_settings set temp_off_c = 30 where room_id = '${ROOM}'`));
ok("settings validation (vacant range)", await expectError(U1, `update room_settings set vacant_off_s = 5 where room_id = '${ROOM}'`));
// P10.1: assignment is editable (by the service role / vision-config), still validated.
ok("zone assignment editable", await db.query(`update relays set zone_key='B', kind='light' where channel=1`).then(() => true, () => false));
ok("relay may be unassigned", await db.query(`update relays set zone_key=null where channel=2`).then(() => true, () => false));
ok("bad zone rejected", await db.query(`update relays set zone_key='E' where channel=1`).then(() => false, () => true));
ok("empty name rejected", await db.query(`update relays set name='' where channel=1`).then(() => false, () => true));
ok("member cannot change assignment", await expectError(U1, `update relays set zone_key='C' where channel=1`));
ok("mapping_changed event kind allowed", await db.query(`insert into event_logs (room_id, kind, source) values ('${ROOM}', 'mapping_changed', 'system')`).then(() => true, () => false));
await db.exec(`update relays set zone_key='A', kind='fan' where channel=1; update relays set zone_key='B' where channel=2;`);
ok("channel range enforced", await db.query(`insert into relays (room_id, channel, name, kind, zone_key) values ('${ROOM}', 9, 'x', 'light', 'A')`).then(() => false, () => true));

// K8: automation off copies auto_on -> remote_on
await db.exec(`update relays set auto_on = (channel in (1, 2)) where room_id='${ROOM}'`);
await asUser(U1, `update room_settings set automation_enabled = false where room_id = '${ROOM}'`);
const rel = (await db.query(`select channel, remote_on, auto_on from relays order by channel`)).rows;
ok("K8 copy: remote_on == auto_on for all", rel.every((x) => x.remote_on === x.auto_on));
ok("automation_toggled logged", (await count(`select count(*) n from event_logs where kind='automation_toggled' and user_id='${U1}'`)) === 1);
ok("K8 copies logged as system", (await count(`select count(*) n from event_logs where kind='remote_changed' and source='system'`)) === 3);
ok("updated_by set", (await count(`select count(*) n from room_settings where updated_by='${U1}'`)) === 1);

await asUser(U1, `update room_settings set vacant_off_s = 300 where room_id = '${ROOM}'`);
const sc = (await db.query(`select details from event_logs where kind='settings_changed'`)).rows;
ok("settings_changed logged with diff", sc.length === 1 && sc[0].details.vacant_off_s.to === 300);

// Turning automation on does NOT copy.
await db.exec(`update relays set auto_on = false where channel = 1`);
await asUser(U1, `update room_settings set automation_enabled = true where room_id = '${ROOM}'`);
ok("automation on: no copy", (await count(`select count(*) n from relays where channel=1 and remote_on`)) === 1);

// Realtime publication
ok("realtime tables", (await count(`select count(*) n from pg_publication_tables where pubname='supabase_realtime'`)) === 3);

// Unset device keys
ok("bad key_hash rejected", await db.query(`update devices set key_hash='abc' where kind='esp32'`).then(() => false, () => true));

// P11: snapshot on request
ok("member can request a snapshot", await asUser(U1, `select public.request_snapshot('${ROOM}') t`).then(() => true, () => false));
ok("request stored", (await count(`select count(*) n from snapshots where room_id='${ROOM}' and requested_at is not null and requested_by='${U1}'`)) === 1);
ok("non-member cannot request", await expectError(U2, `select public.request_snapshot('${ROOM}')`));
ok("member cannot write the image", await expectError(U1, `update snapshots set image_jpeg='x' where room_id='${ROOM}'`));
ok("member cannot insert snapshots", await expectError(U1, `insert into snapshots (room_id) values ('00000000-0000-0000-0000-000000000002')`));
await db.exec(`update snapshots set image_jpeg='abc', taken_at=now() where room_id='${ROOM}'`);
ok("member reads own room snapshot", (await asUser(U1, `select image_jpeg from snapshots`)).rows.length === 1);
ok("other user sees no snapshot", (await asUser(U2, `select * from snapshots`)).rows.length === 0);
ok("image size limit", await db.query(`update snapshots set image_jpeg=repeat('a', 400001) where room_id='${ROOM}'`).then(() => false, () => true));

// P12 / K11: override while automation is on
await db.exec(`update room_settings set automation_enabled=true where room_id='${ROOM}'; update relays set auto_on=(channel=1), remote_on=false, override_on=null where room_id='${ROOM}';`);
ok("member can set an override", await asUser(U1, `update relays set override_on=true where channel=3`).then(() => true, () => false));
ok("override stored", (await count(`select count(*) n from relays where channel=3 and override_on`)) === 1);
ok("override logged", (await count(`select count(*) n from event_logs where kind='override_changed' and channel=3 and source='app'`)) === 1);
ok("other user cannot set an override", (await asUser(U2, `update relays set override_on=true where channel=4 returning 1`)).rows.length === 0);
await asUser(U1, `update relays set override_on=false where channel=1`);
await asUser(U1, `update room_settings set automation_enabled=false where room_id='${ROOM}'`);
ok("automation off keeps the forced states (rule 6)", (await db.query(`select channel, remote_on from relays where room_id='${ROOM}' and channel in (1,3) order by channel`)).rows.map(r => r.remote_on).join() === "false,true");
ok("automation toggle clears overrides", (await count(`select count(*) n from relays where room_id='${ROOM}' and override_on is not null`)) === 0);
ok("clearing logged as system", (await count(`select count(*) n from event_logs where kind='override_changed' and source='system'`)) >= 2);

console.log(fails ? `${fails} FAILED` : "ALL PASS");
process.exit(fails ? 1 : 0);
