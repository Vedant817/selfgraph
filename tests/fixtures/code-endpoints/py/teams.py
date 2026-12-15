from fastapi import APIRouter
from flask import Blueprint

router = APIRouter(prefix="/teams", tags=["teams"])
staff = Blueprint("staff", __name__, url_prefix="/staff/")
dynamic = APIRouter(prefix=PREFIX)


@router.get("/{team_id}")
def read_team(team_id: int):
    return {"id": team_id}


@staff.route("/stats")
def stats():
    return "ok"


@dynamic.get("/dynamic")
def skipped():
    return "skipped"
