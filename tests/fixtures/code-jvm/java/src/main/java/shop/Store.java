package shop;

import shop.model.Element;

public class Store {
  private Element root = new Element();

  public String name() {
    root.settings().charset("utf-8");
    root.attr("id", "store");
    return root.attr("name");
  }
}
