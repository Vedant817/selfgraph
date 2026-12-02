def choose_name():
    return "runtime"


class Account:
    __tablename__ = "accounts"


class Entry:
    class Meta:
        db_table = "entries"


class Plain:
    def save(self):
        pass


class Dynamic:
    __tablename__ = choose_name()


class Text:
    note = '__tablename__ = "fake"'


class Conflicting:
    __tablename__ = "initial"
    __tablename__ = choose_name()


class Shadow:
    objects = object()

    class Meta:
        db_table = "shadows"


app = object()


@app.get("/accounts")
def list_accounts():
    return Account.query.all()
