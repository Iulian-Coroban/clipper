"""
Coada RQ partajată de api/ (care pune joburi) și worker.py (care le consumă).
"""

from __future__ import annotations

from redis import Redis
from rq import Queue

from app.config import get_settings

QUEUE_NAME = "clipper"


def get_queue() -> Queue:
    settings = get_settings()
    return Queue(QUEUE_NAME, connection=Redis.from_url(settings.redis_url))
