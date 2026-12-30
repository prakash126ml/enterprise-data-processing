package shop;
public class StockRepository {
    private final JdbcTemplate jdbc;
    public List<Stock> find() { return jdbc.query("SELECT product_id, units FROM stock_report", mapper); }
}
