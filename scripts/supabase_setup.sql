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


-- ---------------------------------------------------------------------------
-- turn_summaries: the firehose of every Claude Code turn every teammate
-- takes, so a session opening in one chat can pull down what the other
-- person was just working on. Kept separate from `notes` on purpose:
-- `notes` is curated (dozens of rows), `turn_summaries` is high-volume
-- (thousands per day if the team chats a lot), and mixing them would
-- drown the curated stream on every get_notes call. push_context.py
-- writes to this table on Stop; pull_context.py reads from it on
-- SessionStart and UserPromptSubmit, filtering out the reader's own
-- entries.
-- ---------------------------------------------------------------------------
create table if not exists turn_summaries (
    id         bigserial primary key,
    ts         double precision not null default extract(epoch from now()),
    session_id text,
    author     text             not null,
    kind       text             not null default 'turn_summary',
    text       text             not null
);

create index if not exists idx_turn_summaries_ts     on turn_summaries(ts);
create index if not exists idx_turn_summaries_author on turn_summaries(author);

alter table turn_summaries disable row level security;
grant select, insert on turn_summaries to anon, authenticated;
grant usage, select on sequence turn_summaries_id_seq to anon, authenticated;
