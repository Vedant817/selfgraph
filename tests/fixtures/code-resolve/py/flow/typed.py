from typing import Optional


class Item:
    def run(self):
        return 1


def process(items: list[Item], maybe: Optional[Item] = None):
    for it in items:
        it.run()
    first = items[0]
    if maybe is not None:
        maybe.run()
    return first.run()


def narrow(value):
    if isinstance(value, Item):
        return value.run()
    return None
