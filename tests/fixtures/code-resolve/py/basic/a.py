def helper():
    return 1


class Widget:
    def run(self):
        return self.render() + helper()

    def render(self):
        return 2


class Service:
    def __init__(self):
        self.widget = Widget()

    def go(self):
        return self.widget.run()
