-- Tables for the Alumnx assistant.
-- Only the FastAPI backend connects. Row level security is on with no policies,
-- so Supabase's public API keys cannot read anything.
create extension if not exists vector with schema extensions;

create table public.kb_chunks (
  id text primary key,
  title text not null,
  content text not null,
  embedding extensions.vector(768) not null,
  fts tsvector not null generated always as (
    setweight(to_tsvector('english'::regconfig, title), 'A')
    || setweight(to_tsvector('english'::regconfig, content), 'D')
  ) stored
);
-- No vector or text index: with about 30 rows a full scan is exact and faster.

create table public.guests (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now()
);

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  guest_id uuid not null references public.guests (id) on delete cascade,
  title text not null default 'New chat',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index conversations_guest_idx on public.conversations (guest_id, updated_at desc);

create table public.messages (
  id bigint generated always as identity primary key,
  conversation_id uuid not null references public.conversations (id) on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  citations jsonb not null default '[]',
  jobs jsonb not null default '[]',
  created_at timestamptz not null default now()
);
create index messages_conversation_idx on public.messages (conversation_id, id);

create table public.resume_profiles (
  guest_id uuid primary key references public.guests (id) on delete cascade,
  profile jsonb not null,
  created_at timestamptz not null default now()
);

-- Feedback the user gave on one assistant reply.
create table public.feedback (
  message_id bigint primary key references public.messages (id) on delete cascade,
  rating text not null check (rating in ('happy', 'neutral', 'not_happy')),
  created_at timestamptz not null default now()
);

-- What the AI inferred about the same assistant reply. Kept apart from feedback on purpose.
create table public.message_analysis (
  message_id bigint primary key references public.messages (id) on delete cascade,
  question_type text not null,
  sentiment text not null check (sentiment in ('happy', 'neutral', 'not_happy')),
  unanswered boolean not null,
  created_at timestamptz not null default now()
);

-- One row per step. All rows with the same trace_id make up the trace of one message.
-- Rows survive when a user deletes their chat, so spending totals stay correct.
create table public.trace_steps (
  id bigint generated always as identity primary key,
  trace_id uuid not null,
  conversation_id uuid references public.conversations (id) on delete set null,
  message_id bigint references public.messages (id) on delete set null,
  step text not null,
  model text,
  input_tokens integer not null default 0,
  cached_tokens integer not null default 0,
  output_tokens integer not null default 0,
  thinking_tokens integer not null default 0,
  cost_usd numeric(12, 8) not null default 0,
  duration_ms integer not null default 0,
  detail jsonb not null default '{}',
  error text,
  created_at timestamptz not null default now()
);
create index trace_steps_conversation_idx on public.trace_steps (conversation_id);
create index trace_steps_message_idx on public.trace_steps (message_id);
create index trace_steps_created_idx on public.trace_steps (created_at);

alter table public.kb_chunks enable row level security;
alter table public.guests enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;
alter table public.resume_profiles enable row level security;
alter table public.feedback enable row level security;
alter table public.message_analysis enable row level security;
alter table public.trace_steps enable row level security;
