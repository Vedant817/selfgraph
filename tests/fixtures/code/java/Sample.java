package fixture;

import java.util.List;

public class Sample {
    private final List<String> names;

    public Sample(List<String> names) {
        this.names = names;
    }

    public int greet() {
        return names.size();
    }

    public int run() {
        return greet();
    }

    interface Inner {
        void call();
    }
}
