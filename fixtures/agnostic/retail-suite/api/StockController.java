package shop;
@RestController
@RequestMapping("/inventory")
public class StockController {
    private final StockRepository repo;
    @GetMapping("/stock")
    public List<Stock> list() { return repo.find(); }
}
