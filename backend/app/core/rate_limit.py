"""Redis-backed, atomic, distributed sliding-window rate limiter.

The whole check-and-record operation is a single Lua script, so it is atomic on the Redis
server: concurrent requests from many API processes/nodes can never both observe "limit - 1"
and both be admitted. The server clock (Redis TIME) is used, so API nodes with skewed clocks
agree on window boundaries. Rejected requests are NOT recorded (a blocked client recovers as
soon as old entries age out of the window).

Failure policy when Redis is unreachable is explicit and configurable:
  * production (default): fail CLOSED  -> HTTP 503 (never silently unlimited)
  * development/test:     fail OPEN    -> request allowed, warning logged
(override with RATE_LIMIT_FAIL_OPEN=true|false).
"""

from dataclasses import dataclass
import time
import uuid

from fastapi import HTTPException, Request, status
import redis

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger("voiceguard.ratelimit")
_WARN_EVERY_SECONDS = 60.0
_last_warning = 0.0

_SLIDING_WINDOW_LUA = """
local key       = KEYS[1]
local limit     = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local member    = ARGV[3]

local t      = redis.call('TIME')
local now_ms = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

redis.call('ZREMRANGEBYSCORE', key, 0, now_ms - window_ms)
local count = redis.call('ZCARD', key)

if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry_ms = window_ms
  if oldest[2] then
    retry_ms = tonumber(oldest[2]) + window_ms - now_ms
  end
  if retry_ms < 1 then retry_ms = 1 end
  return {0, count, retry_ms}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms + 1000)
return {1, count + 1, 0}
"""


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    current: int
    retry_after_seconds: int
    degraded: bool = False  # True when Redis was unavailable and the policy decided


class RedisRateLimiter:
    """Distributed sliding-window limiter keyed by an arbitrary string."""

    def __init__(self, client: "redis.Redis | None" = None, prefix: str = "vg:rl:") -> None:
        self._client = client
        self._script = None
        self._prefix = prefix

    # -- plumbing ------------------------------------------------------------------------
    def _get_client(self) -> "redis.Redis":
        if self._client is None:
            self._client = redis.Redis.from_url(
                get_settings().redis_url,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
                health_check_interval=30,
            )
        return self._client

    def use_client(self, client: "redis.Redis | None") -> None:
        """Inject a client (tests) or reset to lazy default (None)."""
        self._client = client
        self._script = None

    # -- API -----------------------------------------------------------------------------
    def hit(self, key: str, limit: int, window_seconds: int = 60) -> RateLimitDecision:
        if limit <= 0:
            return RateLimitDecision(False, 0, window_seconds)
        try:
            client = self._get_client()
            if self._script is None:
                self._script = client.register_script(_SLIDING_WINDOW_LUA)
            allowed, current, retry_ms = self._script(
                keys=[f"{self._prefix}{key}"],
                args=[limit, window_seconds * 1000, uuid.uuid4().hex],
            )
            return RateLimitDecision(
                allowed=bool(int(allowed)),
                current=int(current),
                retry_after_seconds=max(1, -(-int(retry_ms) // 1000)) if not int(allowed) else 0,
            )
        except (redis.RedisError, OSError) as exc:
            global _last_warning
            fail_open = get_settings().rate_limit_fails_open
            now = time.monotonic()
            if now - _last_warning >= _WARN_EVERY_SECONDS:  # throttle: one log line per minute
                _last_warning = now
                logger.warning("rate_limiter_unavailable", error=exc.__class__.__name__, fail_open=fail_open)
            return RateLimitDecision(
                allowed=fail_open, current=0, retry_after_seconds=1, degraded=True
            )

    def check(self, key: str, limit: int, window_seconds: int = 60) -> None:
        """Raise HTTP 429 (limit exceeded) or 503 (limiter down, fail-closed) when not allowed."""
        decision = self.hit(key, limit, window_seconds)
        if decision.allowed:
            return
        if decision.degraded:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiter unavailable. Please retry shortly.",
                headers={"Retry-After": str(decision.retry_after_seconds)},
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry shortly.",
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )


rate_limiter = RedisRateLimiter()


def client_ip(request: Request) -> str:
    """Best-effort client address; X-Forwarded-For is honoured ONLY behind trusted proxies."""
    trusted = get_settings().trusted_proxy_count
    if trusted > 0:
        xff = request.headers.get("x-forwarded-for", "")
        hops = [h.strip() for h in xff.split(",") if h.strip()]
        if len(hops) >= trusted:
            return hops[-trusted]
    return request.client.host if request.client else "unknown"
