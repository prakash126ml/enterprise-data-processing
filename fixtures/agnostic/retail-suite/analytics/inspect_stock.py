def inspect(conn):
    return conn.execute("SELECT product_id FROM stock_report")
