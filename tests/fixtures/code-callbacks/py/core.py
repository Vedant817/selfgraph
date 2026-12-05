from collections.abc import Callable


class Context:
    def render(self):
        return 1


class Base:
    def ping(self):
        return 1


class App:
    def get(self, path: str, handler: Callable[[Context], int]) -> None:
        return None


def make_base() -> type[Base]:
    return Base


def pair() -> tuple[Context, Base]:
    return Context(), Base()
