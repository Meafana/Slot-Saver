"""Tests for rate limiting, one-time codes, cross-site checks, headers and password rules."""
import unittest
import auth, core, security

SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # base32 of the RFC 6238 test key "12345678901234567890"


class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


class Limiter(unittest.TestCase):
    def test_blocks_after_limit_and_recovers(self):
        clock = FakeClock(); lim = security.RateLimiter(clock)
        for _ in range(3): lim.check("k", 3, 60)
        with self.assertRaises(core.TooManyRequests) as cm: lim.check("k", 3, 60)
        self.assertTrue(1 <= cm.exception.retry_after <= 60)
        clock.t += 61
        lim.check("k", 3, 60)

    def test_keys_are_independent_and_count_add_work(self):
        lim = security.RateLimiter(FakeClock())
        lim.check("a", 1, 60); lim.check("b", 1, 60)
        lim.add("x"); lim.add("x"); self.assertEqual(lim.count("x", 60), 2)

    def test_old_keys_are_forgotten(self):
        clock = FakeClock(); lim = security.RateLimiter(clock)
        for i in range(400): lim.add(f"k{i}")
        clock.t += 8000
        for i in range(120): lim.add("fresh")   # pushes the operation counter past 500
        self.assertLess(len(lim._hits), 10)


class OneTimeCodes(unittest.TestCase):
    def test_rfc6238_vector(self):
        self.assertEqual(security.totp(SECRET, at=59, digits=8), "94287082")
        self.assertEqual(security.totp(SECRET, at=1111111109, digits=8), "07081804")

    def test_verify_accepts_neighbouring_window_only(self):
        code = security.totp(SECRET, at=1000)
        self.assertIsNotNone(security.verify_totp(SECRET, code, at=1000))
        self.assertIsNotNone(security.verify_totp(SECRET, code, at=1000 + 30))
        self.assertIsNone(security.verify_totp(SECRET, code, at=1000 + 120))
        self.assertIsNone(security.verify_totp(SECRET, "000000", at=1000) if code != "000000" else None)
        self.assertIsNone(security.verify_totp(SECRET, "", at=1000))

    def test_secret_validation(self):
        security.check_totp_secret(SECRET)
        for bad in ("short", "not base32 !!!", ""):
            with self.assertRaises(ValueError): security.check_totp_secret(bad)


class Guard(unittest.TestCase):
    ok = {"content-type": "application/json", "host": "shop.example.com", "origin": "https://shop.example.com", "sec-fetch-site": "same-origin"}

    def test_reads_are_never_blocked(self):
        self.assertIsNone(security.guard("GET", "/api/slots", {"sec-fetch-site": "cross-site"}))

    def test_normal_post_passes(self):
        self.assertIsNone(security.guard("POST", "/api/login", self.ok))

    def test_cross_site_posts_are_refused(self):
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "sec-fetch-site": "cross-site"})[0], 403)
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "sec-fetch-site": "same-site"})[0], 403)

    def test_origin_is_checked_when_the_browser_sends_no_fetch_metadata(self):
        h = {k: v for k, v in self.ok.items() if k != "sec-fetch-site"}
        self.assertIsNone(security.guard("POST", "/api/login", h))
        self.assertEqual(security.guard("POST", "/api/login", {**h, "origin": "https://evil.example"})[0], 403)
        self.assertEqual(security.guard("POST", "/api/login", {**h, "origin": "null"})[0], 403)
        self.assertIsNone(security.guard("POST", "/api/login", {**h, "origin": "https://other.test"}, allowed_hosts=["other.test"]))

    def test_proxy_forwarded_host_is_accepted(self):
        h = {"content-type": "application/json", "host": "10.0.0.5:10000", "x-forwarded-host": "shop.example.com", "origin": "https://shop.example.com"}
        self.assertIsNone(security.guard("POST", "/api/login", h))

    def test_json_only_and_size_limits(self):
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "content-type": "text/plain"})[0], 415)
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "content-type": "application/x-www-form-urlencoded"})[0], 415)
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "content-length": "999999"})[0], 413)
        self.assertEqual(security.guard("POST", "/api/login", {**self.ok, "content-length": "abc"})[0], 400)
        self.assertIsNone(security.guard("POST", "/api/login", {**self.ok, "content-type": "application/json; charset=utf-8", "content-length": "120"}))


class HeadersAndAddresses(unittest.TestCase):
    def test_security_headers(self):
        h = security.response_headers(False)
        self.assertIn("script-src 'self'", h["Content-Security-Policy"]); self.assertNotIn("script-src 'self' 'unsafe-inline'", h["Content-Security-Policy"])
        self.assertEqual((h["X-Frame-Options"], h["X-Content-Type-Options"], h["Cache-Control"]), ("DENY", "nosniff", "no-store"))
        self.assertNotIn("Strict-Transport-Security", h)
        self.assertIn("Strict-Transport-Security", security.response_headers(True))

    def test_https_detection(self):
        self.assertTrue(security.is_https({"x-forwarded-proto": "https"}))
        self.assertTrue(security.is_https({}, "https"))
        self.assertFalse(security.is_https({"x-forwarded-proto": "http"}))

    def test_client_ip(self):
        self.assertEqual(security.client_ip({"x-forwarded-for": "203.0.113.9, 10.0.0.1"}, "10.0.0.1"), "203.0.113.9")
        self.assertEqual(security.client_ip({"x-forwarded-for": "<script>"}, "10.0.0.1"), "10.0.0.1")
        self.assertEqual(security.client_ip({}, "127.0.0.1"), "127.0.0.1")


class PasswordRules(unittest.TestCase):
    def test_policy(self):
        auth.check_password("a-long-enough-pass")
        for bad in ("short", "password123", "aaaaaaaaaaaa", "x" * 201):
            with self.assertRaises(ValueError): auth.check_password(bad)
        with self.assertRaises(ValueError): auth.check_password("me@example.com", "me@example.com")

    def test_clean_text(self):
        self.assertEqual(core.clean_text("  Hi there ", "name"), "Hi there")
        for bad in ("", "   ", "x" * 81, "bad\x00name", "line\nbreak"):
            with self.assertRaises(ValueError): core.clean_text(bad, "name")


if __name__ == "__main__":
    unittest.main()
