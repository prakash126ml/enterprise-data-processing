CREATE TABLE public.accounts (account_id BIGINT PRIMARY KEY, balance_cents BIGINT);
CREATE TABLE public.daily_balances (account_id BIGINT REFERENCES public.accounts(account_id), balance_cents BIGINT);
CREATE VIEW public.balance_report AS SELECT account_id, balance_cents FROM public.daily_balances;
