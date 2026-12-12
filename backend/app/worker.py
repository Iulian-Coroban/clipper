"""
Worker RQ care consumă joburi din Redis și rulează pipeline-ul complet
(app.pipeline.run.run_all) pentru fiecare job.

Responsabil: Persoana 3 (produs).
"""

from __future__ import annotations

from redis import Redis
from rq import Queue, Worker

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    redis_conn = Redis.from_url(settings.redis_url)
    # TODO: creează Queue("clipper", connection=redis_conn) și un Worker care o ascultă
    # TODO: la fiecare job, apelează app.pipeline.run.run_all(job_dir, settings)
    raise NotImplementedError


if __name__ == "__main__":
    main()
