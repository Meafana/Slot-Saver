"""Accounts and sessions (standard library only). Passwords are hashed with scrypt; sessions are random tokens
whose SHA-256 hash is stored server-side and sent to the browser in an HttpOnly cookie."""
import hashlib, hmac, os, secrets, sqlite3
from datetime import datetime, timedelta, timezone

import core
from core import FMT, Conflict, Unauthorized, _tx, connect

DEMO_OWNER_EMAIL = "owner@demo.test"  # the built-in demo shop's owner; its password is random (see core.init_db)
SESSION_DAYS = 7
MIN_PASSWORD = 10
COMMON_PASSWORDS = {"password", "password1", "password12", "password123", "1234567890", "12345678910", "qwertyuiop", "qwerty12345",
                    "iloveyou12", "letmein1234", "welcome123", "admin12345", "abcdefghij", "0123456789", "1111111111", "passw0rd123"}


def check_password(password, email=""):
    """Reasonable rules for new passwords (length matters more than symbols)."""
    if len(password) < MIN_PASSWORD: raise ValueError(f"password must be at least {MIN_PASSWORD} characters")
    if len(password) > 200: raise ValueError("password is too long")
    if password.lower() in COMMON_PASSWORDS or len(set(password)) < 4: raise ValueError("that password is too easy to guess")
    if email and password.lower() == email.lower(): raise ValueError("password must not be your email address")


def hash_password(password):
    salt = os.urandom(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()}"


def verify_password(password, stored):
    _, salt, digest = stored.split("$")
    check = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(check, bytes.fromhex(digest))


_DUMMY = hash_password("not-a-real-password")  # so unknown emails cost the same time as wrong passwords
_public = lambda row: {"id": row["id"], "email": row["email"], "name": row["name"], "role": row["role"]}


def register(path, email, password, name, role="customer"):
    email = email.strip().lower()
    if "@" not in email or len(email) > 120 or any(c.isspace() for c in email): raise ValueError("enter a valid email address")
    name = core.clean_text(name, "name")
    check_password(password, email)
    try:
        with _tx(path) as conn:
            if conn.execute("SELECT COUNT(*) FROM account").fetchone()[0] >= core.MAX_ACCOUNTS:
                raise Conflict("This demo has reached its account limit. Please try again later.")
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
    ok = verify_password(password, row["password_hash"] if row else _DUMMY)
    if not row or not ok or row["disabled"]: raise Unauthorized("wrong email or password")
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
        row = conn.execute("SELECT a.* FROM session s JOIN account a ON a.id=s.account_id "
                           "WHERE s.token_hash=? AND s.expires_at>? AND a.disabled=0", (_hash(token), _utcnow().strftime(FMT))).fetchone()
        return _public(row) if row else None
    finally:
        conn.close()


def logout(path, token):
    with _tx(path) as conn:
        conn.execute("DELETE FROM session WHERE token_hash=?", (_hash(token),))


def revoke_sessions(path, account_id):
    with _tx(path) as conn:
        conn.execute("DELETE FROM session WHERE account_id=?", (account_id,))
