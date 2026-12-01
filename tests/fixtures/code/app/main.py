import os
from .models import User, format_name


class Service:
    class Config:
        debug = False

    def run(self, user: User) -> str:
        def helper():
            return os.getcwd()

        helper()
        return user.greet()


def main():
    service = Service()
    print(format_name("ada"))
    return service.run(User("ada"))
