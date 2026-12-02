import httpx
import requests


def fetch_account():
    return requests.get("http://accounts.internal/api/accounts/7")


def search():
    return httpx.post("/api/accounts/search")


def dynamic(base):
    return requests.get(base + "/api/accounts")
