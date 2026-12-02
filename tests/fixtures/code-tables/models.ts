export class Item {
  static tableName = "items";
}
class Ordinary {
  tableName = "ordinary";
}
export function use() {
  Item.findAll();
  Item.create();
  fetch("/accounts");
  Ordinary.findAll();
}
