-- Supabase schema for the drone-dti shared brain (notes table).
--
-- Paste this whole file into the Supabase project's SQL editor and run it,
-- then set SUPABASE_URL and SUPABASE_KEY (the project's anon key) in every
-- teammate's environment. See CLAUDE.md's "Supabase setup" section for the
-- full click-by-click.
--
-- Access model note: this script turns row-level security OFF on the notes
-- table so every teammate can read and write with the same anon key. That is
-- the deliberately simple "shared team secret" model. Do not use it for a
-- team you would not also trust with a shared password, and do not commit the
-- anon key to a public repo.

create table if not exists notes (
    id     bigserial primary key,
    ts     double precision not null default extract(epoch from now()),
    author text             not null,
    tag    text             not null default 'general',
    text   text             not null
);

create index if not exists idx_notes_tag on notes(tag);
create index if not exists idx_notes_ts  on notes(ts);

-- Simple "shared team secret" access model: everyone uses the same anon key,
-- everyone can read and write. Flip to a proper RLS policy set (per-user
-- auth, insert-only for anon, and so on) if the team wants stricter control.
alter table notes disable row level security;

-- Row-level security off is not enough on its own; the anon role also needs
-- table-level grants, since Supabase does not hand those out for tables
-- created via raw SQL (only for tables created through the dashboard's Table
-- Editor). Without these, GET /rest/v1/notes still works but POST returns
-- 401 Unauthorized. The sequence grant is what lets INSERT pick the next id.
grant select, insert on notes to anon, authenticated;
grant usage, select on sequence notes_id_seq to anon, authenticated;
