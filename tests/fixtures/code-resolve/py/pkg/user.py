from . import db
from pkg import run


def main():
    return run() + len(db.history())
