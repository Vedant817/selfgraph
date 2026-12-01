namespace Shapes {
  interface IShape { int Area(); }

  class Square : IShape {
    public int Area() { return Side(); }
    int Side() { return 2; }
  }

  class Board {
    private Square square = new Square();
    public int Total() { return this.square.Area(); }
  }
}
