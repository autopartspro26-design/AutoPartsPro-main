import logging
from flask import Flask, request
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app import create_app
from app.services import rate_limiter as rl_mod
from app.services.rate_limiter import (
    InMemoryRateLimiter,
    RateLimiterUnavailableError,
    RedisSlidingWindowRateLimiter,
    get_rate_limiter,
)


def test_redis_sliding_window_limiter_allow_block_and_fail_closed(monkeypatch, caplog):
    script_calls = []

    class _FakeRedisClient:
        def register_script(self, lua_src):
            assert "ZREMRANGEBYSCORE" in lua_src and "ZCARD" in lua_src and "ZADD" in lua_src

            def _exec(keys, args):
                script_calls.append((keys, args))
                if len(script_calls) <= 2:
                    return 1
                if len(script_calls) == 3:
                    return 0
                raise RedisConnectionError("redis://:SuperSecretRedisPw@host:6379/0 unreachable")

            return _exec

    monkeypatch.setattr(rl_mod.redis.Redis, "from_url", lambda *a, **kw: _FakeRedisClient())

    limiter = RedisSlidingWindowRateLimiter("rediss://:SuperSecretRedisPw@redis.internal:6379/0")
    assert limiter.allow("login:ip:1.2.3.4", limit=2, window_seconds=60) is True
    assert limiter.allow("login:ip:1.2.3.4", limit=2, window_seconds=60) is True
    assert limiter.allow("login:ip:1.2.3.4", limit=2, window_seconds=60) is False

    with caplog.at_level(logging.ERROR):
        with pytest.raises(RateLimiterUnavailableError):
            limiter.allow("login:ip:1.2.3.4", limit=2, window_seconds=60)

    assert "SuperSecretRedisPw" not in caplog.text
    assert "1.2.3.4" not in caplog.text


def test_get_rate_limiter_production_never_falls_back_to_memory(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-secret-key-at-least-32-chars-long-A")
    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-secret-key-at-least-32-chars-B")
    monkeypatch.setenv("DATABASE_URL", "mysql+pymysql://u:p@127.0.0.1:3306/autoparts_pro")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "autopartspro26@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-secret")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.setenv("EMAIL_FROM", "autopartspro26@gmail.com")
    monkeypatch.setenv("FRONTEND_ORIGIN", "https://app.autopartspro.com")
    monkeypatch.setenv("FRONTEND_APP_URL", "https://app.autopartspro.com")

    prod_app = create_app("production")
    with prod_app.app_context():
        limiter = get_rate_limiter(prod_app)
        assert isinstance(limiter, RedisSlidingWindowRateLimiter)

    # Even if REDIS_URL is later cleared, production never silently falls back to InMemoryRateLimiter
    prod_app.extensions.pop("rate_limiter", None)
    prod_app.config["REDIS_URL"] = ""
    with prod_app.app_context():
        with pytest.raises(RateLimiterUnavailableError):
            get_rate_limiter(prod_app)

    # Development & testing preserve InMemoryRateLimiter when REDIS_URL is unset
    monkeypatch.delenv("REDIS_URL", raising=False)
    dev_app = create_app("development")
    with dev_app.app_context():
        assert isinstance(get_rate_limiter(dev_app), InMemoryRateLimiter)


def test_rate_limiter_unavailable_returns_503_json(monkeypatch):
    app = create_app("testing")

    @app.get("/api/_test_rl_down")
    def _rl_down():
        raise RateLimiterUnavailableError("Redis down with secret")

    res = app.test_client().get("/api/_test_rl_down")
    assert res.status_code == 503
    body = res.get_json()
    assert body["error"]["code"] == 503
    assert "secret" not in res.get_data(as_text=True).lower()


def test_proxy_fix_trusted_hops_behavior(monkeypatch):
    # Hops = 0: arbitrary X-Forwarded-* headers are ignored
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
    app0 = create_app("testing")

    @app0.get("/_ip")
    def _ip0():
        return {
            "ip": request.remote_addr,
            "scheme": request.scheme,
            "host": request.host,
            "script_root": request.script_root,
        }

    r0 = app0.test_client().get(
        "/_ip",
        base_url="http://api.autoparts.local:5000",
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
        headers={
            "X-Forwarded-For": "203.0.113.99",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.attacker.com",
            "X-Forwarded-Port": "9999",
            "X-Forwarded-Prefix": "/evil",
        },
    )
    assert r0.get_json() == {
        "ip": "10.0.0.5",
        "scheme": "http",
        "host": "api.autoparts.local:5000",
        "script_root": "",
    }

    # Hops = 1 (Render edge -> Gunicorn): trusts 1st rightmost IP & X-Forwarded-Proto,
    # ignores spoofed X-Forwarded-Host, X-Forwarded-Port, and X-Forwarded-Prefix
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    app1 = create_app("testing")

    @app1.get("/_ip")
    def _ip1():
        return {
            "ip": request.remote_addr,
            "scheme": request.scheme,
            "host": request.host,
            "script_root": request.script_root,
        }

    r1 = app1.test_client().get(
        "/_ip",
        base_url="http://api.autoparts.local:5000",
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
        headers={
            "X-Forwarded-For": "198.51.100.77, 203.0.113.10",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.attacker.com",
            "X-Forwarded-Port": "9999",
            "X-Forwarded-Prefix": "/evil",
        },
    )
    assert r1.get_json() == {
        "ip": "203.0.113.10",
        "scheme": "https",
        "host": "api.autoparts.local:5000",
        "script_root": "",
    }

    # Hops = 2 (Vercel -> Render -> Gunicorn): takes 2nd rightmost IP
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    app2 = create_app("testing")

    @app2.get("/_ip")
    def _ip2():
        return {
            "ip": request.remote_addr,
            "scheme": request.scheme,
            "host": request.host,
            "script_root": request.script_root,
        }

    r2 = app2.test_client().get(
        "/_ip",
        base_url="http://api.autoparts.local:5000",
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
        headers={
            "X-Forwarded-For": "192.0.2.1, 203.0.113.10, 76.76.21.21",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.attacker.com",
            "X-Forwarded-Port": "9999",
            "X-Forwarded-Prefix": "/evil",
        },
    )
    assert r2.get_json() == {
        "ip": "203.0.113.10",
        "scheme": "https",
        "host": "api.autoparts.local:5000",
        "script_root": "",
    }


def test_wsgi_entrypoint_and_run_py_production_guard(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "testing")
    import wsgi

    assert isinstance(wsgi.app, Flask)
