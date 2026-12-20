"""Accounts and sessions (standard library only). Passwords are hashed with scrypt; sessions are random tokens
whose SHA-256 hash is stored server-side and sent to the browser in an HttpOnly cookie."""
import hashlib, hmac, os, secrets, sqlite3
from datetime import datetime, timedelta, timezone

from core import FMT, Conflict, Unauthorized, _tx, connect

DEMO_OWNER_EMAIL = "owner@demo.test"
DEMO_OWNER_PASSWORD = "owner-demo-1"  # demo only: change or remove before any real deployment
SESSION_DAYS = 7


def hash_password(password):
    salt = os.urandom(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()}"


def _verify(password, stored):
    _, salt, digest = stored.split("$")
    check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(check, bytes.fromhex(digest))


_DUMMY = hash_password("not-a-real-password")  # so unknown emails cost the same time as wrong passwords
_public = lambda row: {"id": row["id"], "email": row["email"], "name": row["name"], "role": row["role"]}


def register(path, email, password, name, role="customer"):
    email, name = email.strip().lower(), name.strip()
    if "@" not in email or len(email) > 120: raise ValueError("enter a valid email address")
    if len(password) < 8: raise ValueError("password must be at least 8 characters")
    if not name: raise ValueError("name is required")
    try:
        with _tx(path) as conn:
            cur = conn.execute("INSERT INTO account(email,password_hash,name,role) VALUES(?,?,?,?)",
                               (email, hash_password(password), name, role))
            return {"id": cur.lastrowid, "email": email, "name": name, "role": role}
    except sqlite3.IntegrityError:
        raise Conflict("that email is already registered")


def login(path, email, password):
    conn = connect(path)
    try:
        row = conn.execute("SELECT * FROM account WHERE email=?", (email.strip().lower(),)).fetchone()
    finally:
        conn.close()
    ok = _verify(password, row["password_hash"] if row else _DUMMY)
    if not row or not ok: raise Unauthorized("wrong email or password")
    return _public(row)


def _hash(token): return hashlib.sha256(token.encode()).hexdigest()
_utcnow = lambda: datetime.now(timezone.utc)


def create_session(path, account_id):
    token = secrets.token_urlsafe(32)
    with _tx(path) as conn:
        conn.execute("DELETE FROM session WHERE expires_at<?", (_utcnow().strftime(FMT),))
        conn.execute("INSERT INTO session(token_hash,account_id,expires_at) VALUES(?,?,?)",
                     (_hash(token), account_id, (_utcnow() + timedelta(days=SESSION_DAYS)).strftime(FMT)))
    return token


def account_for_token(path, token):
    conn = connect(path)
    try:
        row = conn.execute("SELECT a.* FROM session s JOIN account a ON a.id=s.account_id WHERE s.token_hash=? AND s.expires_at>?",
                           (_hash(token), _utcnow().strftime(FMT))).fetchone()
        return _public(row) if row else None
    finally:
        conn.close()


def logout(path, token):
    with _tx(path) as conn:
        conn.execute("DELETE FROM session WHERE token_hash=?", (_hash(token),))
