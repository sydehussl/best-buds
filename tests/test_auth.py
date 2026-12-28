import time

import pytest
from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import auth


async def inner(scope, receive, send):
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.close"})
    else:
        await PlainTextResponse("plants")(scope, receive, send)


@pytest.fixture
def client(conn, monkeypatch):
    async def no_wait(_):
        pass

    monkeypatch.setattr(auth.asyncio, "sleep", no_wait)
    return TestClient(auth.RequireLogin(inner))


def test_first_visit_sets_the_password(client):
    assert "Choose a password" in client.get("/").text
    assert client.post("/login", data={"password": "short", "repeat": "short"}).status_code == 400
    assert client.post("/login", data={"password": "long enough", "repeat": "different"}).status_code == 400
    assert client.post("/login", data={"password": "long enough", "repeat": "long enough"}).text == "plants"
    assert client.get("/anything").text == "plants"
    with client.websocket_connect("/websocket/"):
        pass


def test_login_and_logout(client):
    auth.create_password("long enough")
    assert not auth.create_password("someone else")
    assert client.post("/login", data={"password": "someone else"}).status_code == 400
    assert "Log in" in client.get("/").text
    assert client.post("/login", data={"password": "long enough"}).text == "plants"
    assert "Log in" in client.post("/logout").text
    assert "Log in" in client.get("/").text


def test_websocket_needs_a_session(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/websocket/"):
        pass


def test_sessions_expire(conn, monkeypatch):
    token = auth.start_session()
    assert auth.session_is_valid(token)
    assert not auth.session_is_valid("made up")
    now = time.time()
    monkeypatch.setattr(auth.time, "time", lambda: now + auth.SESSION_SECONDS + 1)
    assert not auth.session_is_valid(token)


def test_reset_password(conn):
    auth.create_password("long enough")
    token = auth.start_session()
    auth.reset_password()
    assert not auth.password_is_set() and not auth.session_is_valid(token)
