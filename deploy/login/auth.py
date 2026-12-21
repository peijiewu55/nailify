"""Small, single-process login service for the Nailify HTTPS reverse proxy."""
from collections import deque
import os
from pathlib import Path
import secrets
import threading
import time

from flask import Flask, abort, redirect, render_template, request
from werkzeug.security import check_password_hash

COOKIE = "__Host-nailify"
LIFETIME = 8 * 60 * 60
WINDOW = 5 * 60


def create_app(origin, username, password_hash):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=4096, TRUSTED_HOSTS=["localhost"])
    sessions = {}
    attempts = deque()
    lock = threading.Lock()
    verifier = threading.BoundedSemaphore(1)

    def active():
        now = time.monotonic()
        with lock:
            for token, expiry in list(sessions.items()):
                if expiry <= now:
                    sessions.pop(token)
            return request.cookies.get(COOKIE) in sessions

    @app.before_request
    def same_origin():
        if request.method == "POST" and request.headers.get("Origin") != origin:
            abort(403)

    @app.after_request
    def protect(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.get("/check")
    def check():
        return "", 204, {"X-Nailify-Access": "member" if active() else "guest"}

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if active():
            return redirect("/", 303)
        if request.method == "GET":
            return render_template("login.html")
        ip = request.headers.get("X-Real-IP", request.remote_addr)
        if not verifier.acquire(blocking=False):
            return render_template("login.html", error="登录验证中，请稍后再试。"), 429
        try:
            now = time.monotonic()
            while attempts and attempts[0][0] <= now - WINDOW:
                attempts.popleft()
            if len(attempts) >= 20 or sum(client == ip for _, client in attempts) >= 5:
                return render_template("login.html", error="尝试过于频繁，请 5 分钟后再试。"), 429
            password_ok = check_password_hash(password_hash, request.form.get("password", ""))
            user_ok = secrets.compare_digest(request.form.get("username", "").encode(), username.encode())
            if not (password_ok and user_ok):
                attempts.append((now, ip))
                return render_template("login.html", error="账号或密码不正确，请重新输入。"), 401
            token = secrets.token_urlsafe(32)
            with lock:
                if len(sessions) >= 128:
                    sessions.pop(next(iter(sessions)))
                sessions[token] = time.monotonic() + LIFETIME
            response = redirect("/", 303)
            response.set_cookie(COOKIE, token, max_age=LIFETIME, secure=True,
                                httponly=True, samesite="Strict", path="/")
            return response
        finally:
            verifier.release()

    @app.post("/logout")
    def logout():
        with lock:
            sessions.pop(request.cookies.get(COOKIE), None)
        response = redirect("/", 303)
        for name in (COOKIE, "nailify_private"):
            response.delete_cookie(name, secure=True, httponly=True, samesite="Strict", path="/")
        response.headers["Clear-Site-Data"] = '"cache"'
        return response

    return app


def service():
    account = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "account"
    name, encoded = account.read_text(encoding="utf-8").splitlines()
    if not name or not encoded.startswith("scrypt:"):
        raise ValueError("Missing login configuration")
    return create_app(os.environ["NAILIFY_ORIGIN"], name, encoded)
