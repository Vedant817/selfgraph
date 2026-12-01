from factory import make_engine


def run():
    e = make_engine()
    return e.start()


class Service:
    def __init__(self):
        self.engine = make_engine()

    def go(self):
        return self.engine.start()
