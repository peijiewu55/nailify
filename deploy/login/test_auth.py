"""Authentication tests use a disposable password. No real account is needed."""
import secrets
import unittest
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from deploy.login.auth import COOKIE, LIFETIME, create_app


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.origin = "https://localhost"
        self.password = secrets.token_urlsafe(18)
        self.client = create_app(self.origin, "demo", generate_password_hash(self.password)).test_client()

    def submit(self, path="/login", origin=None, password=None):
        return self.client.post(path, base_url=self.origin, headers={"Origin": origin or self.origin},
                                data={"username": "demo", "password": password or self.password})

    def mode(self):
        return self.client.get("/check", base_url=self.origin).headers["X-Nailify-Access"]

    def test_guest_and_origin(self):
        self.assertEqual(self.mode(), "guest")
        self.assertEqual(self.submit(origin="https://example.net").status_code, 403)
        self.assertEqual(self.submit(password="incorrect").status_code, 401)
        self.assertEqual(self.mode(), "guest")
        self.assertNotIn(self.password, self.client.get("/login").text)

    def test_login_and_revoke(self):
        response = self.submit()
        self.assertEqual(response.status_code, 303)
        for flag in ("HttpOnly", "Secure", "SameSite=Strict"):
            self.assertIn(flag, response.headers["Set-Cookie"])
        token = self.client.get_cookie(COOKIE).value
        self.assertEqual(self.mode(), "member")
        self.assertEqual(self.submit("/logout", origin="null").status_code, 403)
        self.assertEqual(self.mode(), "member")
        self.assertEqual(self.submit("/logout").status_code, 303)
        self.client.set_cookie(COOKIE, token)
        self.assertEqual(self.mode(), "guest")

    def test_expired(self):
        with patch("deploy.login.auth.time.monotonic", return_value=100):
            self.submit()
        with patch("deploy.login.auth.time.monotonic", return_value=101 + LIFETIME):
            self.assertEqual(self.mode(), "guest")

    def test_limits(self):
        for _ in range(5):
            self.assertEqual(self.submit(password="incorrect").status_code, 401)
        self.assertEqual(self.submit().status_code, 429)
        self.assertEqual(self.mode(), "guest")
