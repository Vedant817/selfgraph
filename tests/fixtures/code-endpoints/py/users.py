from web import App

app = App(__name__)


@app.route("/users/<int:user_id>", methods=["GET", "PUT"])
def user(user_id):
    return str(user_id)


@app.route("/health")
def health():
    return "ok"


@app.route("/dynamic", methods=METHODS)
def dynamic():
    return "skipped"


@app.get(f"/users/{PREFIX}")
def formatted():
    return "skipped"
