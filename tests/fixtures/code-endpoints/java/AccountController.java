package app;

@RestController
@RequestMapping("/api/accounts")
public class AccountController {
    @GetMapping("/{id}")
    public Account get(long id) {
        return null;
    }

    @PostMapping
    public Account create(Account account) {
        return account;
    }

    @RequestMapping(value = "/search", method = {RequestMethod.GET, RequestMethod.POST})
    public List<Account> search() {
        return null;
    }
}

@RequestMapping(BASE)
class Hidden {
    @GetMapping("/hidden")
    void hidden() {}
}
