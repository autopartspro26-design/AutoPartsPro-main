from collections import deque
import logging
import secrets
import threading
import time
from flask import current_app
import redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= limit then
    return 0
end
redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return 1
"""


class RateLimiterUnavailableError(RuntimeError):
    """Raised in production when the shared rate-limiter backend is unavailable."""


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter for single-process dev/testing use."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._last_seen: dict[str, float] = {}

    def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if len(self._buckets) > 1024:
                stale_keys = [k for k, exp in self._last_seen.items() if exp <= now]
                for k in stale_keys:
                    self._buckets.pop(k, None)
                    self._last_seen.pop(k, None)

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            self._last_seen[key] = now + window_seconds
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True


class RedisSlidingWindowRateLimiter:
    """Atomic Redis-backed sliding-window rate limiter safe across multiple workers."""

    def __init__(self, redis_url: str, *, key_prefix: str = "autoparts:rl:") -> None:
        self._client = redis.Redis.from_url(
            redis_url,
            decode_responses=False,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        self._script = self._client.register_script(_SLIDING_WINDOW_LUA)
        self._key_prefix = key_prefix

    def allow(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now_ms = int(time.time() * 1000)
        window_ms = int(window_seconds * 1000)
        member = f"{now_ms}:{secrets.token_hex(8)}"
        redis_key = f"{self._key_prefix}{key}"
        try:
            allowed = self._script(
                keys=[redis_key],
                args=[now_ms, window_ms, limit, member],
            )
            return int(allowed) == 1
        except RedisError as exc:
            logger.error("Shared Redis rate limiter error (%s)", type(exc).__name__)
            raise RateLimiterUnavailableError("Rate limiting service is temporarily unavailable.") from exc


def get_rate_limiter(app=None):
    target = app or current_app
    limiter = target.extensions.get("rate_limiter")
    if limiter is not None:
        return limiter

    env_name = str(target.config.get("ENV_NAME", "development")).lower()
    is_testing = bool(target.config.get("TESTING"))
    redis_url = str(target.config.get("REDIS_URL") or "").strip()

    if env_name == "production" and not is_testing:
        if not redis_url:
            raise RateLimiterUnavailableError("Shared Redis rate limiter is not configured.")
        limiter = RedisSlidingWindowRateLimiter(redis_url)
    elif not is_testing and redis_url:
        limiter = RedisSlidingWindowRateLimiter(redis_url)
    else:
        limiter = InMemoryRateLimiter()

    target.extensions["rate_limiter"] = limiter
    return limiter
