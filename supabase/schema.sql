-- =============================================================================
-- QueryMind AI — Supabase PostgreSQL & Storage Schema
-- Run this script in your Supabase Dashboard -> SQL Editor.
-- =============================================================================

-- Enable UUID generation extension if not already active
create extension if not exists "pgcrypto";

-- =============================================================================
-- 1. TABLES
-- =============================================================================

-- User profiles linked 1-to-1 with Supabase Auth users
create table if not exists public.users_profiles (
    id uuid primary key references auth.users (id) on delete cascade,
    full_name text not null default '',
    email text not null default '',
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

-- Uploaded database files metadata (actual files live in Supabase Storage)
create table if not exists public.uploaded_databases (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    database_name text not null,
    file_name text not null,
    file_type text not null check (file_type in ('sqlite', 'csv')),
    storage_path text not null unique,
    file_size bigint not null default 0,
    table_count integer not null default 0,
    created_at timestamptz not null default timezone('utc', now())
);

-- Personal query execution history strictly isolated per user
create table if not exists public.query_history (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    database_id uuid references public.uploaded_databases (id) on delete set null,
    database_name text not null default 'Unknown Database',
    question text not null,
    generated_sql text,
    explanation text not null default '',
    provider text not null default '',
    execution_status text not null default 'success' check (execution_status in ('success', 'error', 'no_sql')),
    result_count integer not null default 0,
    execution_ms integer not null default 0,
    result_snapshot jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

-- =============================================================================
-- 2. INDEXES
-- =============================================================================

create index if not exists idx_uploaded_databases_user_created
    on public.uploaded_databases (user_id, created_at desc);

create index if not exists idx_query_history_user_created
    on public.query_history (user_id, created_at desc);

create index if not exists idx_query_history_database_id
    on public.query_history (database_id);

-- =============================================================================
-- 3. AUTOMATIC PROFILE TRIGGER
-- =============================================================================

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.users_profiles (id, full_name, email)
    values (
        new.id,
        coalesce(new.raw_user_meta_data ->> 'full_name', ''),
        coalesce(new.email, '')
    )
    on conflict (id) do update
        set email = excluded.email,
            full_name = case
                when coalesce(public.users_profiles.full_name, '') = ''
                then excluded.full_name
                else public.users_profiles.full_name
            end,
            updated_at = timezone('utc', now());
    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- Keep updated_at current on profile updates
create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = timezone('utc', now());
    return new;
end;
$$;

drop trigger if exists users_profiles_set_updated_at on public.users_profiles;
create trigger users_profiles_set_updated_at
    before update on public.users_profiles
    for each row execute function public.set_updated_at();

-- =============================================================================
-- 4. ROW LEVEL SECURITY (RLS) POLICIES
-- =============================================================================

alter table public.users_profiles enable row level security;
alter table public.uploaded_databases enable row level security;
alter table public.query_history enable row level security;

-- users_profiles policies
drop policy if exists "Users can view own profile" on public.users_profiles;
create policy "Users can view own profile"
    on public.users_profiles for select
    to authenticated
    using (auth.uid() = id);

drop policy if exists "Users can insert own profile" on public.users_profiles;
create policy "Users can insert own profile"
    on public.users_profiles for insert
    to authenticated
    with check (auth.uid() = id);

drop policy if exists "Users can update own profile" on public.users_profiles;
create policy "Users can update own profile"
    on public.users_profiles for update
    to authenticated
    using (auth.uid() = id)
    with check (auth.uid() = id);

-- uploaded_databases policies
drop policy if exists "Users can view own databases" on public.uploaded_databases;
create policy "Users can view own databases"
    on public.uploaded_databases for select
    to authenticated
    using (auth.uid() = user_id);

drop policy if exists "Users can insert own databases" on public.uploaded_databases;
create policy "Users can insert own databases"
    on public.uploaded_databases for insert
    to authenticated
    with check (auth.uid() = user_id);

drop policy if exists "Users can update own databases" on public.uploaded_databases;
create policy "Users can update own databases"
    on public.uploaded_databases for update
    to authenticated
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

drop policy if exists "Users can delete own databases" on public.uploaded_databases;
create policy "Users can delete own databases"
    on public.uploaded_databases for delete
    to authenticated
    using (auth.uid() = user_id);

-- query_history policies
drop policy if exists "Users can view own history" on public.query_history;
create policy "Users can view own history"
    on public.query_history for select
    to authenticated
    using (auth.uid() = user_id);

drop policy if exists "Users can insert own history" on public.query_history;
create policy "Users can insert own history"
    on public.query_history for insert
    to authenticated
    with check (auth.uid() = user_id);

drop policy if exists "Users can update own history" on public.query_history;
create policy "Users can update own history"
    on public.query_history for update
    to authenticated
    using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

drop policy if exists "Users can delete own history" on public.query_history;
create policy "Users can delete own history"
    on public.query_history for delete
    to authenticated
    using (auth.uid() = user_id);

-- =============================================================================
-- 5. SUPABASE STORAGE BUCKET & POLICIES
-- =============================================================================

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
    'user-databases',
    'user-databases',
    false,
    26214400, -- 25 MB limit per file
    null
)
on conflict (id) do nothing;

-- Storage objects are keyed as: <auth.uid()>/<database_id>/<filename>
drop policy if exists "Users can upload own database files" on storage.objects;
create policy "Users can upload own database files"
    on storage.objects for insert
    to authenticated
    with check (
        bucket_id = 'user-databases'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

drop policy if exists "Users can read own database files" on storage.objects;
create policy "Users can read own database files"
    on storage.objects for select
    to authenticated
    using (
        bucket_id = 'user-databases'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

drop policy if exists "Users can update own database files" on storage.objects;
create policy "Users can update own database files"
    on storage.objects for update
    to authenticated
    using (
        bucket_id = 'user-databases'
        and (storage.foldername(name))[1] = auth.uid()::text
    )
    with check (
        bucket_id = 'user-databases'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

drop policy if exists "Users can delete own database files" on storage.objects;
create policy "Users can delete own database files"
    on storage.objects for delete
    to authenticated
    using (
        bucket_id = 'user-databases'
        and (storage.foldername(name))[1] = auth.uid()::text
    );
