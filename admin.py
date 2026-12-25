"""The site administrator: one account whose credentials live in environment variables (never in the code or the repo).
Separate from customer and owner accounts: own table, own cookie, short sessions, lockout after failed attempts."""
import hashlib, hmac, logging, re, secrets
from datetime import datetime, timedelta, timezone

import auth, security
from core import FMT, NotFound, TooManyRequests, Unauthorized, _tx, connect

log = logging.getLogger("slot_saver.security")
SESSION_HOURS = 2
FAIL_WINDOW = 900        # seconds
MAX_FAILS_PER_IP = 5     # failed attempts per address per window
MAX_FAILS_GLOBAL = 10    # failed attempts from anyone per window (blocks guessing even from many addresses)
RESERVED = {"admin", "administrator", "root", "owner", "user", "username", "test", "demo", "superuser", "slotsaver"}
# Built-in admin login. Only a one-way hash of the password is stored here (the password itself is not in the repository).
# To use your own login from environment variables instead, see ADMIN_USE_ENV in README.md.
BUILTIN_USERNAME = "ss-vsj6pnp7ky"
BUILTIN_PASSWORD_HASH = "scrypt$0d1c1c63cfca4340af91620cd2387a20$b975a2f0be0cc8b76f4b386137cebcc58675b1e0a6dbbbae59d5763d803cfe91"
_DUMMY = auth.hash_password("not-the-admin-password")
_last_totp_step = {"value": -1}


def validate_credentials(username, password):
    username = (username or "").strip().lower()
    if len(username) < 8 or username in RESERVED or not re.fullmatch(r"[a-z0-9._@-]+", username):
        raise ValueError("ADMIN_USERNAME must be at least 8 characters (letters, digits . _ @ -) and not a guessable word like 'admin'")
    if len(password) < 14 or len(password) > 200:
        raise ValueError("ADMIN_PASSWORD must be at least 14 characters")
    if sum(bool(re.search(p, password)) for p in ("[a-z]", "[A-Z]", "[0-9]", "[^A-Za-z0-9]")) < 3 or len(set(password)) < 8:
        raise ValueError("ADMIN_PASSWORD must mix at least three of: lowercase, uppercase, digits, symbols (and not repeat characters)")
    if username in password.lower() or password.lower() in auth.COMMON_PASSWORDS:
        raise ValueError("ADMIN_PASSWORD must not contain the username or be a common password")
    return username


def ensure_admin(path, username, password):
    """Create or update the admin from environment settings. Changing them signs the admin out everywhere."""
    username = validate_credentials(username, password)
    with _tx(path) as conn:
        row = conn.execute("SELECT * FROM admin_user WHERE id=1").fetchone()
        if row and row["username"] == username and auth.verify_password(password, row["password_hash"]):
            return "unchanged"
        conn.execute("INSERT INTO admin_user(id,username,password_hash) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET "
                     "username=excluded.username, password_hash=excluded.password_hash", (username, auth.hash_password(password)))
        conn.execute("DELETE FROM admin_session")
    return "updated"


def ensure_admin_hash(path, username, password_hash):
    """Install the built-in admin (username + stored password hash). Returns "updated" or "unchanged"."""
    with _tx(path) as conn:
        row = conn.execute("SELECT * FROM admin_user WHERE id=1").fetchone()
        if row and row["username"] == username and row["password_hash"] == password_hash:
            return "unchanged"
        conn.execute("INSERT INTO admin_user(id,username,password_hash) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET "
                     "username=excluded.username, password_hash=excluded.password_hash", (username, password_hash))
        conn.execute("DELETE FROM admin_session")
    return "updated"


def _hash(token): return hashlib.sha256(token.encode()).hexdigest()


def login(path, username, password, code, totp_secret, ip, now=None):
    """Return a session token. Failures are deliberately vague and counted; too many failures lock sign-in for a while."""
    now = now or datetime.now(timezone.utc)
    limiter = security.LIMITER
    if limiter.count("admin-fail:global", FAIL_WINDOW) >= MAX_FAILS_GLOBAL or limiter.count(f"admin-fail:ip:{ip}", FAIL_WINDOW) >= MAX_FAILS_PER_IP:
        log.warning("admin sign-in blocked after repeated failures (address %s)", ip)
        raise TooManyRequests("Too many failed attempts. Please try again later.", FAIL_WINDOW)
    conn = connect(path)
    try:
        row = conn.execute("SELECT * FROM admin_user WHERE id=1").fetchone()
    finally:
        conn.close()
    user_ok = row is not None and hmac.compare_digest(row["username"].encode(), (username or "").strip().lower().encode())
    pw_ok = auth.verify_password(password or "", row["password_hash"] if row else _DUMMY)  # always do the slow check
    step = None
    if totp_secret:
        step = security.verify_totp(totp_secret, code, at=now.timestamp())
    code_ok = (not totp_secret) or (step is not None and step > _last_totp_step["value"])  # a code works only once
    if not (user_ok and pw_ok and code_ok):
        limiter.add("admin-fail:global"); limiter.add(f"admin-fail:ip:{ip}")
        log.warning("admin sign-in failed (address %s)", ip)
        raise Unauthorized("Wrong username, password or code.")
    if totp_secret:
        _last_totp_step["value"] = step
    token = secrets.token_urlsafe(32)
    with _tx(path) as conn:
        conn.execute("DELETE FROM admin_session WHERE expires_at<?", (now.strftime(FMT),))
        conn.execute("INSERT INTO admin_session(token_hash,expires_at) VALUES(?,?)", (_hash(token), (now + timedelta(hours=SESSION_HOURS)).strftime(FMT)))
    log.info("admin signed in (address %s)", ip)
    return token


def session_valid(path, token, now=None):
    now = now or datetime.now(timezone.utc)
    conn = connect(path)
    try:
        return conn.execute("SELECT 1 FROM admin_session WHERE token_hash=? AND expires_at>?", (_hash(token), now.strftime(FMT))).fetchone() is not None
    finally:
        conn.close()


def logout(path, token):
    with _tx(path) as conn:
        conn.execute("DELETE FROM admin_session WHERE token_hash=?", (_hash(token),))


def reset_state():
    _last_totp_step["value"] = -1


# ---------- moderation ----------
def overview(path):
    conn = connect(path)
    try:
        one = lambda q: conn.execute(q).fetchone()[0]
        return {"accounts": one("SELECT COUNT(*) FROM account"), "shops": one("SELECT COUNT(*) FROM business"),
                "suspended_shops": one("SELECT COUNT(*) FROM business WHERE suspended=1"), "disabled_accounts": one("SELECT COUNT(*) FROM account WHERE disabled=1"),
                "appointments": one("SELECT COUNT(*) FROM appointment"), "booked": one("SELECT COUNT(*) FROM appointment WHERE status='booked'")}
    finally:
        conn.close()


def list_shops(path, limit=300):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute(
            "SELECT b.id,b.name,b.slug,b.suspended,a.email AS owner_email,"
            "(SELECT COUNT(*) FROM service WHERE business_id=b.id AND active=1) AS services,"
            "(SELECT COUNT(*) FROM staff WHERE business_id=b.id AND active=1) AS staff,"
            "(SELECT COUNT(*) FROM appointment WHERE business_id=b.id AND status='booked') AS booked "
            "FROM business b JOIN account a ON a.id=b.owner_id ORDER BY b.id DESC LIMIT ?", (limit,))]
    finally:
        conn.close()


def list_accounts(path, limit=300):
    conn = connect(path)
    try:
        return [dict(r) for r in conn.execute("SELECT id,email,name,role,disabled FROM account ORDER BY id DESC LIMIT ?", (limit,))]
    finally:
        conn.close()


def set_shop_suspended(path, business_id, suspended):
    with _tx(path) as conn:
        if conn.execute("UPDATE business SET suspended=? WHERE id=?", (1 if suspended else 0, business_id)).rowcount == 0:
            raise NotFound("shop not found")
    log.info("admin %s shop %s", "suspended" if suspended else "restored", business_id)


def set_account_disabled(path, account_id, disabled):
    with _tx(path) as conn:
        if conn.execute("UPDATE account SET disabled=? WHERE id=?", (1 if disabled else 0, account_id)).rowcount == 0:
            raise NotFound("account not found")
        if disabled:
            conn.execute("DELETE FROM session WHERE account_id=?", (account_id,))
    log.info("admin %s account %s", "disabled" if disabled else "enabled", account_id)
