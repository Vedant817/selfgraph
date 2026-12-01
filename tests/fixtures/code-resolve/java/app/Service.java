package app;

public class Service extends Widget {
  public int go() {
    Widget w = new Widget();
    Gadget g = new Gadget();
    return w.run() + g.tick();
  }
}
