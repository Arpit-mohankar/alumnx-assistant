-- The names and other personal details found in each user message. The public dashboard hides them.
-- Null means the message has not been checked yet, and then its text is not shown at all.
alter table public.messages add column private jsonb;
