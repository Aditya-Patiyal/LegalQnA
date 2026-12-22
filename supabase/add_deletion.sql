-- Run in the Supabase SQL editor. Safe to run more than once; deletes no data.
-- Lets signed-in users delete their own generated documents and their own account.

drop policy if exists "generated_delete_own" on public.generated_documents;
create policy "generated_delete_own" on public.generated_documents
  for delete to authenticated using (auth.uid() = user_id);

-- Deletes only the caller's own account. Every user table references
-- auth.users with `on delete cascade`, so their rows go with it.
-- Without confirm => true it does nothing and returns false; the backend uses
-- that to check this function is installed before it removes any files.
create or replace function public.delete_my_account(confirm boolean default false)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
begin
  if auth.uid() is null then
    raise exception 'Not signed in';
  end if;
  if not confirm then
    return false;
  end if;
  delete from auth.users where id = auth.uid();
  return found;
end;
$$;

revoke all on function public.delete_my_account(boolean) from public, anon;
grant execute on function public.delete_my_account(boolean) to authenticated;

-- Result: both columns should say true.
select
  exists (select 1 from pg_policies where schemaname = 'public' and policyname = 'generated_delete_own') as can_delete_generated,
  exists (select 1 from pg_proc where proname = 'delete_my_account') as can_delete_account;
