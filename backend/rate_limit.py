"""Per-user limits on AI requests, so one person can't use up the shared Groq quota.

Counts live in memory: that suits the single free Render instance, but they reset
when the service restarts. Move them to Postgres before running several instances.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque

from fastapi import HTTPException

from .config import AI_REQUESTS_PER_DAY, AI_REQUESTS_PER_MINUTE

MINUTE = 60
DAY = 24 * 60 * 60

_requests: dict[str, deque[float]] = {}
_lock = threading.Lock()


def _reject(message: str, retry_after: float) -> None:
    raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(math.ceil(retry_after))})


def check_ai_limit(user_id: str) -> None:
    """Record one AI request for this user, or raise 429 if they are over a limit."""
    now = time.time()
    with _lock:
        # Forget users with nothing in the last day, so this can't grow forever.
        for uid in [uid for uid, times in _requests.items() if times[-1] <= now - DAY]:
            del _requests[uid]

        times = _requests.get(user_id, deque())
        while times and times[0] <= now - DAY:
            times.popleft()

        if len(times) >= AI_REQUESTS_PER_DAY:
            wait = times[-AI_REQUESTS_PER_DAY] + DAY - now
            hours = math.ceil(wait / 3600)
            _reject(f"You've used all {AI_REQUESTS_PER_DAY} AI requests for today. Please try again in about {hours} hour{'s' if hours != 1 else ''}.", wait)

        if len(times) >= AI_REQUESTS_PER_MINUTE and times[-AI_REQUESTS_PER_MINUTE] > now - MINUTE:
            wait = times[-AI_REQUESTS_PER_MINUTE] + MINUTE - now
            seconds = math.ceil(wait)
            _reject(f"You're asking too quickly. Please try again in {seconds} second{'s' if seconds != 1 else ''}.", wait)

        times.append(now)
        _requests[user_id] = times
