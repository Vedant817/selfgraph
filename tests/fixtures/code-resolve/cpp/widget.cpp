struct Widget {
  int run();
  int render();
};

int Widget::run() { return render(); }
int Widget::render() { return 2; }
