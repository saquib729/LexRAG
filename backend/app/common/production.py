"""Admission controls for the single production worker."""
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import logging
from threading import Lock
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import text

from app.common.config import settings
from app.db.session import SessionLocal_users

DEMO_QUERIES = (
    "Explain the essentials of a valid contract under Indian law.",
    "What are the remedies for breach of contract?",
)


def check_query(value):
    if settings.production:
        if not value.strip() or len(value) > settings.MAX_QUERY_CHARS:
            raise HTTPException(422, "Question is empty or too long.")
        if settings.RELEASE_MODE == "demo" and value not in DEMO_QUERIES:
            raise HTTPException(403, "Choose one of the demonstration questions.")
    return value


def reject():
    raise HTTPException(429, "Usage limit reached. Please try later.", headers={"Retry-After": "60"})


class Admission:
    """Only invited UUIDs reach the counters. All updates are short and synchronous."""

    def __init__(self):
        self.lock = Lock()
        self.requests = defaultdict(deque)
        self.per_user = defaultdict(deque)
        self.global_ai = deque()
        self.active = 0

    @staticmethod
    def check(queue, now, limit):
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= limit:
            reject()

    def request(self, user):
        with self.lock:
            now = monotonic()
            self.check(self.requests[user], now, settings.REQUESTS_PER_MINUTE)
            self.requests[user].append(now)

    @asynccontextmanager
    async def generation(self, user):
        if not settings.production:
            yield
            return
        with self.lock:
            now = monotonic()
            if self.active >= settings.AI_CONCURRENT or not settings.AI_DAILY_LIMIT:
                reject()
            self.check(self.global_ai, now, settings.AI_GLOBAL_MINUTE)
            self.check(self.per_user[user], now, settings.AI_PER_USER_MINUTE)
            self.global_ai.append(now)
            self.per_user[user].append(now)
            self.active += 1
        try:
            # Count a title or a chat once, including failed and cancelled generations.
            async with SessionLocal_users.begin() as db:
                count = await db.scalar(text("""
                    INSERT INTO ai_usage(day, admitted) VALUES ((now() AT TIME ZONE 'UTC')::date, 1)
                    ON CONFLICT(day) DO UPDATE SET admitted = ai_usage.admitted + 1
                    WHERE ai_usage.admitted < :cap RETURNING admitted
                """), {"cap": settings.AI_DAILY_LIMIT})
                if count is None:
                    reject()
            yield
        finally:
            with self.lock:
                self.active -= 1


admission = Admission()


def safe_logs():
    # Keep severity and module names. Suppress parameters, provider URLs, SQL
    # values, tracebacks and request content, even in third-party records.
    original = logging.getLogRecordFactory()

    def sanitized(*args, **kwargs):
        record = original(*args, **kwargs)
        record.msg = "Service event (%s)" % record.module
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        return record

    logging.setLogRecordFactory(sanitized)
