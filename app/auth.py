"""One shared password for the whole app, checked before anything reaches Shiny."""

import asyncio
import hashlib
import hmac
import html
import secrets
import sqlite3
import sys
import time
from contextlib import closing

from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, RedirectResponse

import db

COOKIE = "best_buds_session"
SESSION_SECONDS = 90 * 24 * 3600
MIN_LENGTH = 8


def _hash_password(password: str, salt: bytes) -> str:
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${key.hex()}"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def password_is_set() -> bool:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT 1 FROM login").fetchone() is not None


def create_password(password: str) -> bool:
    """Set the first password. Returns False if one already exists."""
    try:
        with closing(db.connect()) as conn, conn:
            conn.execute("INSERT INTO login VALUES (1, ?)", (_hash_password(password, secrets.token_bytes(16)),))
    except sqlite3.IntegrityError:
        return False
    return True


def password_matches(password: str) -> bool:
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT password_hash FROM login").fetchone()
    if row is None:
        return False
    salt = bytes.fromhex(row[0].split("$")[0])
    return hmac.compare_digest(_hash_password(password, salt), row[0])


def reset_password() -> None:
    """Forget the password and sign every device out."""
    with closing(db.connect()) as conn, conn:
        conn.execute("DELETE FROM login")
        conn.execute("DELETE FROM login_sessions")


def start_session() -> str:
    token = secrets.token_urlsafe(32)
    with closing(db.connect()) as conn, conn:
        conn.execute("DELETE FROM login_sessions WHERE expires_at < ?", (time.time(),))
        conn.execute("INSERT INTO login_sessions VALUES (?, ?)", (_hash_token(token), time.time() + SESSION_SECONDS))
    return token


def session_is_valid(token: str | None) -> bool:
    if not token:
        return False
    with closing(db.connect()) as conn:
        return (
            conn.execute(
                "SELECT 1 FROM login_sessions WHERE token_hash = ? AND expires_at > ?",
                (_hash_token(token), time.time()),
            ).fetchone()
            is not None
        )


def end_session(token: str | None) -> None:
    with closing(db.connect()) as conn, conn:
        conn.execute("DELETE FROM login_sessions WHERE token_hash = ?", (_hash_token(token or ""),))


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Best Buds</title>
<style>
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f4f6ef;
         color: #1f2d22; font: 1rem/1.5 system-ui, sans-serif; }}
  form {{ box-sizing: border-box; width: min(22rem, calc(100vw - 2rem)); padding: 1.5rem; background: #fff;
         border: 1px solid #d5dccb; border-radius: 12px; }}
  h1 {{ margin: 0 0 .25rem; font-size: 1.5rem; }}
  p {{ margin: 0 0 1rem; }}
  label {{ display: block; margin-bottom: 1rem; font-weight: 600; }}
  input, button {{ box-sizing: border-box; width: 100%; min-height: 44px; font: inherit; border-radius: 8px; }}
  input {{ margin-top: .25rem; padding: 0 .75rem; border: 1px solid #8a9a86; }}
  button {{ border: 0; background: #2f6b3f; color: #fff; font-weight: 600; cursor: pointer; }}
  .error {{ color: #a3261b; }}
</style></head>
<body><form method="post" action="/login"><h1>Best Buds</h1>{body}</form></body></html>"""

LOGIN = """<p>Log in to see today's plants.</p>{error}
<label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<button>Log in</button>"""

SETUP = """<p>Choose a password for this app. You'll use it on every device.</p>{error}
<label>New password<input type="password" name="password" autocomplete="new-password" minlength="8" required autofocus></label>
<label>Repeat it<input type="password" name="repeat" autocomplete="new-password" required></label>
<button>Save password</button>"""


def _page(form: str, error: str = "") -> HTMLResponse:
    message = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(PAGE.format(body=form.format(error=message)), status_code=400 if error else 200)


class RequireLogin:
    """ASGI wrapper that sends anyone without a valid session to the login page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        token = HTTPConnection(scope).cookies.get(COOKIE)
        if scope["type"] == "http" and scope["path"] in ("/login", "/logout"):
            response = await self.respond(Request(scope, receive), token)
        elif await asyncio.to_thread(session_is_valid, token):
            return await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        else:
            response = RedirectResponse("/login", status_code=303)
        await response(scope, receive, send)

    async def respond(self, request: Request, token: str | None):
        if request.url.path == "/logout":
            if request.method == "POST":
                await asyncio.to_thread(end_session, token)
            return RedirectResponse("/login", status_code=303)

        is_set = await asyncio.to_thread(password_is_set)
        if request.method != "POST":
            return _page(LOGIN if is_set else SETUP)

        form = await request.form()
        password = str(form.get("password", ""))
        if is_set:
            if not await asyncio.to_thread(password_matches, password):
                await asyncio.sleep(1)  # Slows down guessing.
                return _page(LOGIN, "That password isn't right.")
        elif len(password) < MIN_LENGTH:
            return _page(SETUP, f"Use at least {MIN_LENGTH} characters.")
        elif password != form.get("repeat"):
            return _page(SETUP, "The two passwords don't match.")
        elif not await asyncio.to_thread(create_password, password):
            return _page(LOGIN, "A password was already set. Log in with it.")

        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            COOKIE,
            await asyncio.to_thread(start_session),
            max_age=SESSION_SECONDS,
            httponly=True,
            samesite="lax",
        )
        return response


if __name__ == "__main__":
    if sys.argv[1:] != ["reset"]:
        sys.exit("Usage: python auth.py reset")
    reset_password()
    print("Password cleared. Open the app to choose a new one.")
