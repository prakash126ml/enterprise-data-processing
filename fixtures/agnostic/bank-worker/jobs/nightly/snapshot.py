def refresh(conn):
    conn.execute("INSERT INTO public.daily_balances SELECT account_id, balance_cents FROM public.accounts")
