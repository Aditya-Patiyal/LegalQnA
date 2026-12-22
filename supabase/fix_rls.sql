-- Run in the Supabase SQL editor. Safe to run more than once; deletes no data.
-- Locks each user table so signed-in users reach only their own rows and
-- visitors who aren't signed in reach nothing.

alter table public.documents           enable row level security;
alter table public.document_chunks     enable row level security;
alter table public.chat_history        enable row level security;
alter table public.generated_documents enable row level security;

-- Remove every existing policy on `documents`, including any permissive one
-- added by hand in the dashboard, then recreate the four correct ones.
do $$
declare p record;
begin
  for p in select policyname from pg_policies
           where schemaname = 'public' and tablename = 'documents'
  loop
    execute format('drop policy %I on public.documents', p.policyname);
  end loop;
end $$;

create policy "documents_select_own" on public.documents
  for select to authenticated using (auth.uid() = user_id);
create policy "documents_insert_own" on public.documents
  for insert to authenticated with check (auth.uid() = user_id);
create policy "documents_update_own" on public.documents
  for update to authenticated using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "documents_delete_own" on public.documents
  for delete to authenticated using (auth.uid() = user_id);

-- Visitors who aren't signed in have no business with these tables at all.
revoke all on public.documents, public.document_chunks,
              public.chat_history, public.generated_documents from anon;

-- Shows the result: every row should say rls_on = true and mention auth.uid().
select c.relname as table_name, c.relrowsecurity as rls_on,
       p.policyname, p.cmd, p.roles, p.qual, p.with_check
from pg_class c
left join pg_policies p on p.tablename = c.relname and p.schemaname = 'public'
where c.relnamespace = 'public'::regnamespace
  and c.relname in ('documents', 'document_chunks', 'chat_history', 'generated_documents')
order by 1, 3;
