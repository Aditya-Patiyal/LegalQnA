"""Limits on AI requests, per user and per internet connection, so one person can't use up the shared Groq quota.

Counts live in memory: that suits the single free Render instance, but they reset
when the service restarts. Move them to Postgres before running several instances.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque

from fastapi import HTTPException

from .config import AI_REQUESTS_PER_DAY, AI_REQUESTS_PER_DAY_PER_IP, AI_REQUESTS_PER_MINUTE

MINUTE = 60
DAY = 24 * 60 * 60

_requests: dict[str, deque[float]] = {}
_lock = threading.Lock()


def _reject(message: str, retry_after: float) -> None:
    raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(math.ceil(retry_after))})


def _wait_time(times: deque[float], limit: int, window: int, now: float) -> float:
    """Seconds until another request fits within `limit` per `window`; 0 if it fits now."""
    if len(times) < limit:
        return 0
    return max(0, times[-limit] + window - now)


def _in_hours(seconds: float) -> str:
    hours = math.ceil(seconds / 3600)
    return f"{hours} hour{'s' if hours != 1 else ''}"


def check_ai_limit(user_id: str, ip: str | None = None) -> None:
    """Record one AI request, or raise 429 if the user or their connection is over a limit."""
    now = time.time()
    with _lock:
        # Drop anything older than a day, so this can't grow forever.
        for key in list(_requests):
            while _requests[key] and _requests[key][0] <= now - DAY:
                _requests[key].popleft()
            if not _requests[key]:
                del _requests[key]

        user_key, ip_key = f"user:{user_id}", f"ip:{ip}"
        user_times = _requests.get(user_key, deque())

        if wait := _wait_time(user_times, AI_REQUESTS_PER_DAY, DAY, now):
            _reject(f"You've used all {AI_REQUESTS_PER_DAY} AI requests for today. Please try again in about {_in_hours(wait)}.", wait)
        if ip and (wait := _wait_time(_requests.get(ip_key, deque()), AI_REQUESTS_PER_DAY_PER_IP, DAY, now)):
            _reject(f"Your internet connection has reached today's limit for AI requests. Please try again in about {_in_hours(wait)}.", wait)
        if wait := _wait_time(user_times, AI_REQUESTS_PER_MINUTE, MINUTE, now):
            seconds = math.ceil(wait)
            _reject(f"You're asking too quickly. Please try again in {seconds} second{'s' if seconds != 1 else ''}.", wait)

        for key in [user_key, ip_key] if ip else [user_key]:
            _requests.setdefault(key, deque()).append(now)
