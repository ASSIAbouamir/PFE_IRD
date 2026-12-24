"""Comptes locaux et sessions du serveur Legal AI Hub.

- Les mots de passe sont hachés. Un ancien mot de passe en clair est accepté une fois,
  puis haché à la connexion.
- Chaque connexion reçoit un jeton aléatoire, gardé en mémoire et valable 8 heures.
"""

import os
import secrets
import sqlite3
import time
from contextlib import closing
from functools import wraps

from flask import jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

SESSION_SECONDS = 8 * 3600
_HASH_PREFIXES = ("scrypt:", "pbkdf2:")
_sessions: dict[str, dict] = {}


def init_db(db_path: str) -> dict[str, str]:
    """Crée les comptes au premier lancement. Retourne les mots de passe générés, à afficher une fois."""
    generated = {}
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT NOT NULL
            )"""
        )
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            for username, role, variable in (
                ("admin", "admin", "ADMIN_PASSWORD"),
                ("avocat", "user", "AVOCAT_PASSWORD"),
            ):
                password = os.getenv(variable)
                if not password:
                    password = generated[username] = secrets.token_urlsafe(9)
                conn.execute(
                    "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), role),
                )
    return generated


def login(db_path: str, username: str, password: str) -> dict | None:
    """Vérifie les identifiants et ouvre une session. Retourne None s'ils sont faux."""
    with closing(sqlite3.connect(db_path)) as conn, conn:
        row = conn.execute("SELECT password, role FROM users WHERE username = ?", (username,)).fetchone()
        if row is None:
            return None
        stored, role = row
        if stored.startswith(_HASH_PREFIXES):
            if not check_password_hash(stored, password):
                return None
        else:
            if not secrets.compare_digest(stored.encode(), password.encode()):
                return None
            conn.execute(
                "UPDATE users SET password = ? WHERE username = ?", (generate_password_hash(password), username)
            )
    token = secrets.token_urlsafe(32)
    _sessions[token] = {"username": username, "role": role, "expires": time.time() + SESSION_SECONDS}
    return {"token": token, "role": role}


def current_session() -> dict | None:
    """Session de la requête en cours, lue dans l'en-tête `Authorization: Bearer <jeton>`."""
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    session = _sessions.get(token)
    if session and session["expires"] < time.time():
        del _sessions[token]
        return None
    return session


def admin_required(view):
    """Réserve une route aux administrateurs connectés."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        session = current_session()
        if session is None:
            return jsonify({"status": "error", "message": "Connexion administrateur requise."}), 401
        if session["role"] != "admin":
            return jsonify({"status": "error", "message": "Accès réservé aux administrateurs."}), 403
        return view(*args, **kwargs)

    return wrapper
