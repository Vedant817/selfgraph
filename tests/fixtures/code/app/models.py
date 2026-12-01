from dataclasses import dataclass


@dataclass
class User:
    name: str

    def greet(self) -> str:
        return format_name(self.name)


def format_name(name: str) -> str:
    return name.title()
