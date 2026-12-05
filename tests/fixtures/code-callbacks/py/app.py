from .core import App, make_base, pair


class Mixed(make_base()):
    def run(self):
        return self.ping()


def use(app: App, handler):
    app.get("/", lambda c: c.render())
    handler(lambda c: c.render())
    ctx, base = pair()
    ctx.render()
    base.ping()
    first, *rest = pair()
    return first.render()
