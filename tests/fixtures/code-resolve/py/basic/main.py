from a import helper, Widget
import b.util as util


def main():
    w = Widget()
    return helper() + w.run() + util.tweak()


def handle(store: Widget):
    return store.render()


def mystery(thing):
    return thing.run()


def save_all(service):
    return service.save()


def shadowed():
    helper = make_other()
    return helper()


def nested():
    def helper():
        return 3

    return helper()
