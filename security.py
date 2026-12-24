"""Request-level protections that do not depend on the web framework: rate limiting, one-time codes (TOTP),
cross-site request checks, security headers and client address handling."""
import base64, hashlib, hmac, math, re, struct, threading, time
from collections import defaultdict, deque
from urllib.parse import urlparse

from core import TooManyRequests

MAX_BODY_BYTES = 20_000


class RateLimiter:
    """Sliding-window counter kept in memory (one server process; it resets when the server restarts)."""

    def __init__(self, clock=time.monotonic):
        self._clock, self._hits, self._lock, self._ops = clock, defaultdict(deque), threading.Lock(), 0

    def _prune(self, key, window):
        q = self._hits[key]
        cutoff = self._clock() - window
        while q and q[0] <= cutoff:
            q.popleft()
        return q

    def _gc(self):
        self._ops += 1
        if self._ops % 500 == 0:  # forget keys nobody has used for 2 hours, so the table cannot grow forever
            old = self._clock() - 7200
            for k in [k for k, q in self._hits.items() if not q or q[-1] < old]:
                del self._hits[k]

    def count(self, key, window):
        with self._lock:
            return len(self._prune(key, window))

    def add(self, key):
        with self._lock:
            self._hits[key].append(self._clock()); self._gc()

    def check(self, key, limit, window):
        """Count one attempt; refuse when `limit` attempts already happened in the last `window` seconds."""
        with self._lock:
            q = self._prune(key, window)
            if len(q) >= limit:
                raise TooManyRequests("Too many attempts. Please wait a few minutes and try again.", max(1, math.ceil(window - (self._clock() - q[0]))))
            q.append(self._clock()); self._gc()

    def reset(self):
        with self._lock:
            self._hits.clear()


LIMITER = RateLimiter()


# ---------- one-time codes (RFC 6238, works with Google Authenticator, Microsoft Authenticator, 1Password, ...) ----------
def _secret_bytes(secret_b32):
    s = re.sub(r"\s+", "", secret_b32).upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def check_totp_secret(secret_b32):
    """Raise ValueError unless the secret is valid base32 of at least 128 bits."""
    try:
        if len(_secret_bytes(secret_b32)) < 16: raise ValueError
    except Exception:
        raise ValueError("ADMIN_TOTP_SECRET must be a base32 secret of at least 26 characters (run make_admin_secrets.py)")


def totp(secret_b32, at=None, step=30, digits=6):
    counter = int((time.time() if at is None else at) // step)
    mac = hmac.new(_secret_bytes(secret_b32), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    return str((struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** digits).zfill(digits)


def verify_totp(secret_b32, code, at=None, step=30, digits=6, drift=1):
    """Return the matching time step (so a code can be refused when reused) or None."""
    code = re.sub(r"\s+", "", code or "")
    now = time.time() if at is None else at
    for d in range(-drift, drift + 1):
        t = now + d * step
        if hmac.compare_digest(totp(secret_b32, t, step, digits), code):
            return int(t // step)
    return None


# ---------- cross-site and malformed request checks ----------
def _same_origin(origin, headers, allowed_hosts=()):
    hosts = {h.strip().lower() for h in (headers.get("host"), headers.get("x-forwarded-host")) if h} | {h.lower() for h in allowed_hosts}
    return urlparse(origin).netloc.lower() in hosts


def guard(method, path, headers, allowed_hosts=()):
    """Return (status, message) when a request must be refused, else None. `headers` needs a case-insensitive .get()."""
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    site = headers.get("sec-fetch-site")
    if site in ("cross-site", "same-site"):
        return 403, "Cross-site requests are not allowed."
    origin = headers.get("origin")
    if site is None and origin and not _same_origin(origin, headers, allowed_hosts):
        return 403, "Cross-site requests are not allowed."
    if path.startswith("/api/"):
        if (headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            return 415, "Content-Type must be application/json."
    length = headers.get("content-length")
    if length is not None and not length.isdigit():
        return 400, "Bad request."
    if length is not None and int(length) > MAX_BODY_BYTES:
        return 413, "Request is too large."
    return None


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def response_headers(https):
    h = {"Cache-Control": "no-store", "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
         "Referrer-Policy": "no-referrer", "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
         "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin", "X-Robots-Tag": "noindex, nofollow"}
    if https:
        h["Strict-Transport-Security"] = "max-age=31536000"
    return h


def is_https(headers, scheme="http"):
    return scheme == "https" or (headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower() == "https"


def client_ip(headers, peer="unknown"):
    """Best-effort visitor address. Behind a proxy the first X-Forwarded-For entry can be forged, so limits that
    matter (sign-in per account, the admin lockout) never rely on it alone."""
    first = (headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return first if first and re.fullmatch(r"[0-9a-fA-F:.]{2,45}", first) else (peer or "unknown")
