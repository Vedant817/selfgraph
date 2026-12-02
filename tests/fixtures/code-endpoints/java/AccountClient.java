package app;

public class AccountClient {
    private RestTemplate rest;
    private WebClient web;

    public Account load() {
        return rest.getForObject("http://svc/api/accounts/{id}", Account.class, 3);
    }

    public void create() {
        web.post().uri("/api/accounts").retrieve();
    }
}
