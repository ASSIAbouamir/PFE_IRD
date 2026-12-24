"""Connexion et droits d'accès. Le moteur RAG n'est pas chargé."""

import secrets
import sqlite3
import sys

import pytest

# Valeurs tirées au hasard à chaque lancement
ADMIN, AVOCAT, OLD = (secrets.token_urlsafe(9) for _ in range(3))


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("USERS_DB", str(tmp_path / "users.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN)
    monkeypatch.setenv("AVOCAT_PASSWORD", AVOCAT)
    monkeypatch.setitem(sys.modules, "legal_rag.main_data_integration", None)
    sys.modules.pop("server", None)
    import server

    return server


@pytest.fixture
def client(server):
    return server.app.test_client()


def token(client, username, password):
    return client.post("/api/login", json={"username": username, "password": password}).get_json().get("token")


def test_login(client):
    response = client.post("/api/login", json={"username": "admin", "password": ADMIN})
    assert response.get_json()["role"] == "admin"
    assert client.post("/api/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    assert client.post("/api/login", json={"username": "admin"}).status_code == 400


def test_tokens_are_random(client):
    assert token(client, "admin", ADMIN) != token(client, "admin", ADMIN)


@pytest.mark.parametrize("route", ["/api/upload", "/api/run-monitor"])
def test_admin_routes_are_protected(client, route):
    assert client.post(route).status_code == 401
    assert client.post(route, headers={"Authorization": "Bearer admin-session-token"}).status_code == 401
    user = token(client, "avocat", AVOCAT)
    assert client.post(route, headers={"Authorization": f"Bearer {user}"}).status_code == 403


def test_admin_reaches_the_upload_route(client):
    admin = token(client, "admin", ADMIN)
    response = client.post("/api/upload", headers={"Authorization": f"Bearer {admin}"})
    assert response.status_code == 400  # connecté, mais aucun fichier envoyé


def test_passwords_are_hashed_and_old_ones_are_migrated(server, client):
    def stored():
        return sqlite3.connect(server.DB_PATH).execute("SELECT password FROM users WHERE username='admin'").fetchone()[0]

    assert ADMIN not in stored()
    with sqlite3.connect(server.DB_PATH) as conn:
        conn.execute("UPDATE users SET password = ? WHERE username = 'admin'", (OLD,))
    assert token(client, "admin", "faux") is None
    assert token(client, "admin", OLD)
    assert stored() != OLD
    assert token(client, "admin", OLD)


def test_other_websites_cannot_read_the_api(client):
    allowed = client.get("/api/stats", headers={"Origin": "http://127.0.0.1:5000"})
    foreign = client.get("/api/stats", headers={"Origin": "https://example.com"})
    assert allowed.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:5000"
    assert "Access-Control-Allow-Origin" not in foreign.headers
