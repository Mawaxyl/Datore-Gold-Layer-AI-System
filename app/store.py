"""The platform's own small database: clients, users and chat history (SQLite).

Client DATA never lives here. Each client's data has its own folder and its own warehouse file,
so one client's numbers can never appear in another client's screens.
"""

import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
create table if not exists clients (
    client_id   text primary key,
    name        text not null,
    created_at  text not null,
    is_demo     integer not null default 0
);
create table if not exists users (
    email        text primary key,
    name         text not null,
    password     text not null,
    role         text not null check (role in ('admin', 'client')),
    client_id    text references clients(client_id),
    created_at   text not null
);
create table if not exists dashboards (
    id          integer primary key autoincrement,
    client_id   text not null,
    title       text not null,
    tiles_json  text not null,
    created_by  text not null,
    created_at  text not null,
    updated_at  text not null
);
create table if not exists chats (
    id          integer primary key autoincrement,
    client_id   text not null,
    email       text not null,
    question    text not null,
    answer_json text not null,
    created_at  text not null
);
"""


def _db_path():
    config.DATA_ROOT.mkdir(parents=True, exist_ok=True)
    return config.DATA_ROOT / "platform.sqlite"


@contextmanager
def connect():
    con = sqlite3.connect(_db_path())
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------- passwords (scrypt, from the standard library) ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except ValueError:
        return False


# ---------- set-up ----------

def init():
    with connect() as con:
        con.executescript(SCHEMA)
        # Databases created before the demo flag existed: add it, and mark the Northgate demo client.
        cols = [r[1] for r in con.execute("pragma table_info(clients)")]
        if "is_demo" not in cols:
            con.execute("alter table clients add column is_demo integer not null default 0")
            con.execute("update clients set is_demo = 1 where client_id like 'northgate%'")
        if config.ADMIN_PASSWORD:
            con.execute(
                """insert into users (email, name, password, role, client_id, created_at)
                   values (?, 'Datore admin', ?, 'admin', null, ?)
                   on conflict(email) do update set password = excluded.password, role = 'admin'""",
                (config.ADMIN_EMAIL, hash_password(config.ADMIN_PASSWORD), now()),
            )


# ---------- clients ----------

def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:40] or "client"


def create_client(name: str, is_demo: bool = False) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Enter the client's name.")
    base = slugify(name)
    with connect() as con:
        client_id, n = base, 2
        while con.execute("select 1 from clients where client_id = ?", (client_id,)).fetchone():
            client_id, n = f"{base}-{n}", n + 1
        con.execute("insert into clients (client_id, name, created_at, is_demo) values (?, ?, ?, ?)",
                    (client_id, name, now(), 1 if is_demo else 0))
    return client_id


def list_clients():
    with connect() as con:
        return [dict(r) for r in con.execute("select * from clients order by name")]


def get_client(client_id: str):
    with connect() as con:
        row = con.execute("select * from clients where client_id = ?", (client_id,)).fetchone()
        return dict(row) if row else None


# ---------- users ----------

def add_client_user(client_id: str, email: str, name: str) -> str:
    """Creates a client user and returns a one-time password for the admin to pass on."""
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid email address.")
    if not get_client(client_id):
        raise ValueError("That client does not exist.")
    temp_password = secrets.token_urlsafe(9)
    with connect() as con:
        if con.execute("select 1 from users where email = ?", (email,)).fetchone():
            raise ValueError("A user with that email already exists.")
        con.execute(
            "insert into users values (?, ?, ?, 'client', ?, ?)",
            (email, name.strip() or email, hash_password(temp_password), client_id, now()),
        )
    return temp_password


def authenticate(email: str, password: str):
    with connect() as con:
        row = con.execute("select * from users where email = ?", (email.strip().lower(),)).fetchone()
    if row and check_password(password, row["password"]):
        return dict(row)
    return None


def get_user(email: str):
    with connect() as con:
        row = con.execute("select * from users where email = ?", (email,)).fetchone()
        return dict(row) if row else None


def list_users():
    with connect() as con:
        return [dict(r) for r in con.execute(
            "select email, name, role, client_id, created_at from users order by role, email")]


# ---------- chat history ----------

def save_chat(client_id, email, question, answer_json):
    with connect() as con:
        con.execute(
            "insert into chats (client_id, email, question, answer_json, created_at) values (?, ?, ?, ?, ?)",
            (client_id, email, question, answer_json, now()),
        )


def delete_chats(client_id, email, chat_id=None):
    """Clears one question and answer, or all of them, for this person and client only."""
    with connect() as con:
        if chat_id is None:
            con.execute("delete from chats where client_id = ? and email = ?", (client_id, email))
        else:
            con.execute("delete from chats where client_id = ? and email = ? and id = ?", (client_id, email, chat_id))


def recent_chats(client_id, email, limit=5):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "select * from chats where client_id = ? and email = ? order by id desc limit ?",
            (client_id, email, limit))]


# ---------- dashboards (tiles are specs; the numbers are worked out each time one is opened) ----------

def create_dashboard(client_id, title, tiles, email):
    import json
    with connect() as con:
        cur = con.execute("insert into dashboards (client_id, title, tiles_json, created_by, created_at, updated_at) "
                          "values (?, ?, ?, ?, ?, ?)",
                          (client_id, title.strip()[:80] or "Dashboard", json.dumps(tiles), email, now(), now()))
        return cur.lastrowid


def list_dashboards(client_id):
    import json
    with connect() as con:
        rows = con.execute("select * from dashboards where client_id = ? order by updated_at desc, id desc",
                           (client_id,)).fetchall()
    return [dict(r) | {"tiles": json.loads(r["tiles_json"])} for r in rows]


def get_dashboard(client_id, dashboard_id):
    """Only ever returns a dashboard that belongs to this client."""
    import json
    with connect() as con:
        r = con.execute("select * from dashboards where client_id = ? and id = ?", (client_id, dashboard_id)).fetchone()
    return dict(r) | {"tiles": json.loads(r["tiles_json"])} if r else None


def save_dashboard(client_id, dashboard_id, title=None, tiles=None):
    import json
    with connect() as con:
        if title is not None:
            con.execute("update dashboards set title = ?, updated_at = ? where client_id = ? and id = ?",
                        (title.strip()[:80] or "Dashboard", now(), client_id, dashboard_id))
        if tiles is not None:
            con.execute("update dashboards set tiles_json = ?, updated_at = ? where client_id = ? and id = ?",
                        (json.dumps(tiles), now(), client_id, dashboard_id))


def delete_dashboard(client_id, dashboard_id):
    with connect() as con:
        con.execute("delete from dashboards where client_id = ? and id = ?", (client_id, dashboard_id))


def get_chat(client_id, email, chat_id):
    with connect() as con:
        r = con.execute("select * from chats where client_id = ? and email = ? and id = ?",
                        (client_id, email, chat_id)).fetchone()
    return dict(r) if r else None


def delete_client(client_id):
    """Removes a client and everything that belongs to it in this database: its users, their questions and
    answers, and its dashboards. Admin accounts are never touched. Returns how many users were removed."""
    with connect() as con:
        n = con.execute("select count(*) from users where client_id = ? and role = 'client'", (client_id,)).fetchone()[0]
        con.execute("delete from chats where client_id = ?", (client_id,))
        con.execute("delete from dashboards where client_id = ?", (client_id,))
        con.execute("delete from users where client_id = ? and role = 'client'", (client_id,))
        con.execute("delete from clients where client_id = ?", (client_id,))
    return n
