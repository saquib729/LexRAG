"""Run inside the disposable fixture container only. Never emit credentials."""
import asyncio
from pathlib import Path
import os
import re
import time

import httpx
import jwt
import psycopg

from fastapi import HTTPException
from app.common.production import Admission, DEMO_QUERIES

assert os.environ["SUPABASE_URL"] == "https://preview.supabase.co"
key = Path("/tmp/fixture.pem").read_bytes()
a, b = os.environ["ALLOWED_USER_IDS"].split(",")
http = httpx.Client(base_url="http://edge:8080", trust_env=False, timeout=20)
question = {"query": DEMO_QUERIES[0]}


def auth(user, **updates):
    now = int(time.time())
    claims = dict(iss=os.environ["SUPABASE_URL"]+"/auth/v1", sub=user,
                  role="authenticated", aud="authenticated", iat=now, exp=now+60)
    claims.update(updates)
    token = jwt.encode(claims, key, algorithm="ES256", headers={"kid": "preview"})
    return {"Authorization": "Bearer " + token}


def check(method, path, code=200, user=None, data=None, headers=None):
    response = http.request(method, path, json=data, headers=headers or (auth(user) if user else {}))
    assert response.status_code == code, (method, path, code, response.status_code)
    return response


page = check("GET", "/")
assert "no-store" in page.headers["cache-control"] and "frame-ancestors" in page.headers["content-security-policy"]
for path in ("/callback", "/reset-password", "/anything?code=offline"):
    assert check("GET", path).content == page.content
for path in ("/docs", "/redoc", "/openapi.json", "/.env", "/ready", "/assets/missing.js"):
    check("GET", path, 404)
paths = re.findall(r'(/assets/[^"]+\.(?:css|js))"', page.text)
assert len(paths) == 2
for path in paths:
    asset = check("GET", path)
    assert "immutable" in asset.headers["cache-control"]
    for name in ("POSTGRES_PASSWORD", "GEMINI_API_KEY", "DATABASE_URL_MAIN"):
        assert os.environ[name] not in asset.text
    assert "localhost:9000" not in asset.text and "127.0.0.1:9000" not in asset.text
print("SPA, callback paths, assets, headers, bundle and hidden docs passed")
check("GET", "/sessions", 401)
check("GET", "/sessions", 403, headers={"Origin": "https://other.invalid"})
check("POST", "/sessions", 413, a, {"query": "x"*35000})
for bad in (dict(iss="https://other.invalid"), dict(aud="other"), dict(exp=1),
            dict(role="anon"), dict(is_anonymous=True)):
    check("GET", "/sessions", 401, headers=auth(a, **bad))
check("GET", "/sessions", 403, "33333333-3333-4333-8333-333333333333")
for user in (a, b):
    check("POST", "/users/sync", 200, user, {"username": "preview"})
    assert check("GET", "/sessions", 200, user).json() == []
check("POST", "/sessions", 403, a, {"query": "unapproved example"})
check("POST", "/sessions", 422, a, {"query": "x"*2001})
invalid = check("POST", "/sessions", 422, a, {"query": {"test":"redaction-test"}})
assert "redaction-test" not in invalid.text
print("JWT claims, invitations, user sync, CORS, validation and body limits passed")
response = check("POST", "/sessions", 200, a, question)
assert "no-store" in response.headers["cache-control"]
sid = response.json()["session_id"]
path = "/sessions/"+sid
chat = dict(question, thread_id=sid)
assert check("GET", "/sessions", 200, b).json() == []
check("GET", path+"/messages", 403, b)
check("PATCH", path, 404, b, {"title":"other"})
check("DELETE", path, 404, b)
check("POST", "/agent/chat", 404, b, chat)
check("POST", "/agent/chat", 403, a, dict(chat, query="unapproved example"))
check("PATCH", path, 200, a, {"title":"Renamed"})
assert check("GET","/sessions",200,a).json()[0]["title"] == "Renamed"
with http.stream("POST", "/agent/chat", headers=auth(a), json=chat) as stream:
    assert stream.status_code == 200 and "text/event-stream" in stream.headers["content-type"]
    lines = stream.iter_lines()
    assert next(lines) == "event: phase"
    first = time.monotonic()
    check("POST", "/sessions", 429, b, question)
    assert "Offline response" in "".join(lines)
    assert time.monotonic() - first > 0.8, "Streaming was buffered"
assert len(check("GET",path+"/messages",200,a).json()) == 2
check("GET", path+"/messages", 403, b)
check("DELETE", path, 204, a)
assert check("GET","/sessions",200,a).json() == []
with psycopg.connect(os.environ["DATABASE_URL_MAIN"].replace("+psycopg","")) as conn:
    assert conn.execute("SELECT count(*) FROM checkpoints WHERE thread_id=%s", (sid,)).fetchone()[0] == 0
print("Ownership, rename, real hybrid search, checkpoint, streamed chunks, history and delete passed")
for _ in range(2):
    check("POST", "/sessions", 200, a, question)
check("POST", "/sessions", 429, a, question)
check("POST", "/sessions", 200, b, question)
check("POST", "/sessions", 429, b, question)
with psycopg.connect(os.environ["DATABASE_URL_USERS"].replace("+psycopg","")) as conn:
    assert conn.execute("SELECT sum(admitted) FROM ai_usage").fetchone()[0] == 5
    assert conn.execute("SELECT count(*) FROM chat_messages").fetchone()[0] == 0
    assert not conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]
with psycopg.connect(os.environ["DATABASE_URL_CORPUS"].replace("+psycopg","")) as conn:
    assert not conn.execute("SELECT has_table_privilege(current_user,'sections','UPDATE')").fetchone()[0]
codes = [http.get("/sessions", headers=auth(b)).status_code for _ in range(33)]
assert 200 in codes and codes[-1] == 429

async def daily_limit():
    # Fresh counters simulate an API restart. Only the persisted quota can reject this.
    try:
        async with Admission().generation(a):
            raise AssertionError("Daily cap did not survive a fresh worker")
    except HTTPException as exc:
        assert exc.status_code == 429


asyncio.run(daily_limit())
print("Concurrency, per-user, global, persisted daily cap, request cap and SQL role checks passed")
